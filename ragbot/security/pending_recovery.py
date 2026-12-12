"""Offline reconciliation of version-2 durable mutation receipts.

Never repair a source deployment in place. Select the prior generation for
uncommitted intents and the current generation for committed receipts. Clone
the database into a fresh fenced scratch DB, reconcile only the recorded
document-accounting fields, and seal an ordinary authenticated snapshot.
Requires the same exclusive owner, local PostgreSQL 17 and protected staging
contract as maintenance_snapshot. Legacy/ambiguous receipts are refused.
"""
from __future__ import annotations

import json
import math
import shutil
import tempfile
import uuid
from datetime import UTC, date
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ragbot import __version__
from ragbot.rag.store.faiss_persistence import FILES, MANIFEST
from ragbot.security.maintenance_snapshot import (
    OWNER_LOCK,
    TABLES,
    Postgres,
    copy_sources,
    directory,
    maintenance_fence,
    private_copy,
    require,
    validate_tenants,
    vector_inventory,
)
from ragbot.security.snapshot_bundle import MAX_PAYLOAD, SCHEMA, read_key, seal_snapshot
from ragbot.services.mutation_fence import JOURNAL_DIR, generation_files

if TYPE_CHECKING:
    import argparse

    import asyncpg


def read_receipts(data: Path, tenants: list[str]) -> dict[str, dict[str, Any]]:
    """Strictly enumerate known tenant receipts; never infer intent from leftovers."""
    validate_tenants(tenants)
    journal = directory(data / JOURNAL_DIR)
    receipts: dict[str, dict[str, Any]] = {}
    for path in sorted(journal.iterdir()):
        require(not path.is_symlink(), "Linked mutation journal entry")
        if path.name.endswith(".prior"):
            require(path.name.removesuffix(".prior") in tenants and path.is_dir(),
                    "Unknown mutation before-image")
            continue
        require(path.name.endswith(".json") and path.is_file()
                and path.stat().st_nlink == 1 and path.stat().st_size <= 65536,
                "Unrecognized or incomplete mutation receipt")
        tenant = path.name.removesuffix(".json")
        require(tenant in tenants, "Unknown mutation tenant")
        receipt = json.loads(path.read_text(encoding="utf-8"))
        require(isinstance(receipt, dict), "Invalid mutation receipt")
        fields = {"version", "tenant_id", "operation", "phase", "mutation_id"}
        require(fields <= receipt.keys() <= fields | {"prior", "current", "usage_before", "ingest_bytes"},
                "Invalid mutation receipt fields")
        require(type(receipt["version"]) is int and receipt["version"] == 2
                and receipt["tenant_id"] == tenant
                and receipt["operation"] in ("ingest", "delete", "reset")
                and receipt["phase"] in ("created", "prepared", "committed")
                and uuid.UUID(receipt["mutation_id"]).hex == receipt["mutation_id"],
                "Unsupported mutation receipt")
        phase = receipt["phase"]
        require(("prior" in receipt) == (phase != "created")
                and ("current" in receipt) == (phase == "committed"),
                "Mutation phase mismatch")
        if "usage_before" in receipt:
            before = receipt["usage_before"]
            require(phase != "created" and receipt["operation"] == "ingest"
                    and isinstance(before, dict) and set(before) == {"date", "documents", "storage"}
                    and date.fromisoformat(before["date"]).isoformat() == before["date"]
                    and type(before["documents"]) is int and before["documents"] >= 0
                    and type(before["storage"]) in (int, float)
                    and math.isfinite(before["storage"]) and before["storage"] >= 0,
                    "Invalid accounting receipt")
        if "ingest_bytes" in receipt:
            require("usage_before" in receipt and type(receipt["ingest_bytes"]) is int
                    and 0 <= receipt["ingest_bytes"] <= MAX_PAYLOAD, "Invalid ingest byte receipt")
        receipts[tenant] = receipt
    require(bool(receipts), "No recoverable pending mutation")
    require(all(p.name.removesuffix(".prior") in receipts
                for p in journal.iterdir() if p.name.endswith(".prior")), "Orphan mutation before-image")
    return receipts


def select_vectors(data: Path, vector: Path, target: Path,
                   tenants: list[str], receipts: dict[str, dict[str, Any]]) -> None:
    """Copy only verified complete generations into an isolated normalized root."""
    require(not target.exists(), "Recovery vector staging must be fresh")
    target.mkdir(mode=0o700)
    require(all(p.name in {*FILES, MANIFEST, OWNER_LOCK, "tenants"} and not p.is_symlink()
                for p in vector.iterdir()), "Unexpected shared vector entry")
    partition = vector / "tenants"
    if partition.exists():
        directory(partition)
        require(all(p.name in tenants and p.is_dir() and not p.is_symlink()
                    for p in partition.iterdir()), "Unknown vector partition")
    for tenant in [None, *tenants]:
        source = vector if tenant is None else partition / tenant
        destination = target if tenant is None else target / "tenants" / tenant
        receipt = receipts.get(tenant) if tenant is not None else None
        if receipt and receipt["phase"] == "prepared":
            assert tenant is not None
            source = directory(data / JOURNAL_DIR / (tenant + ".prior"))
            files = generation_files(source)
            require(receipt["prior"] == {"files": files}
                    and {p.name for p in source.iterdir()} == set(files),
                    "Prior generation receipt mismatch")
        else:
            files = generation_files(source)
            if receipt and receipt["phase"] == "committed":
                require(receipt["current"] == {"files": files}, "Committed receipt mismatch")
            if tenant is not None and source.exists():
                require(all(p.name in files and not p.is_symlink() for p in source.iterdir()),
                        "Unexpected committed tenant files")
        require(not files or set(files) == {*FILES, MANIFEST}, "Recovery requires verified manifest format")
        for filename in files:
            private_copy(source / filename, destination / filename)
        require(generation_files(destination) == files, "Selected generation copy mismatch")


def prior_accounting(receipt: dict[str, Any], observed: tuple[int, float]) -> tuple[int, float]:
    """Accept only the known reserve/finalize/compensation outcomes."""
    before = receipt["usage_before"]
    prior = (before["documents"], float(before["storage"]))
    reserved = (prior[0] + 1, prior[1])
    finalized = (reserved[0], prior[1] + receipt.get("ingest_bytes", 0) / 1e9)
    require(observed in (prior, reserved, finalized), "Unrecognized accounting state")
    return prior


async def reconcile_usage(conn: asyncpg.Connection, receipts: dict[str, dict[str, Any]]) -> int:
    """Execute only in an already isolated scratch clone, inside its transaction."""
    changed = 0
    for tenant, receipt in receipts.items():
        if receipt["phase"] != "prepared" or "usage_before" not in receipt:
            continue
        day = date.fromisoformat(receipt["usage_before"]["date"])
        row = await conn.fetchrow("""
            SELECT documents_count, storage_used_gb FROM tenant_usage
            WHERE tenant_id=$1 AND usage_date=$2 FOR UPDATE
        """, tenant, day)
        observed = (int(row["documents_count"]), float(row["storage_used_gb"])) if row else (0, 0.0)
        prior = prior_accounting(receipt, observed)
        if observed != prior:
            require(row is not None, "Missing accounting row")
            require(await conn.execute("""
                UPDATE tenant_usage SET documents_count=$3, storage_used_gb=$4
                WHERE tenant_id=$1 AND usage_date=$2
            """, tenant, day, *prior) == "UPDATE 1", "Accounting reconciliation failed")
            changed += 1
        actual = await conn.fetchrow("""
            SELECT documents_count, storage_used_gb FROM tenant_usage
            WHERE tenant_id=$1 AND usage_date=$2
        """, tenant, day)
        require(((int(actual[0]), float(actual[1])) if actual else (0, 0.0)) == prior,
                "Reconciled accounting mismatch")
    return changed


async def usage_rows(conn: asyncpg.Connection) -> dict[tuple[str, str], dict[str, Any]]:
    rows = await conn.fetch("""
        SELECT tenant_id, usage_date::text AS day, to_jsonb(t)::text AS row
        FROM tenant_usage t ORDER BY tenant_id, usage_date
    """)
    return {(r["tenant_id"], r["day"]): json.loads(r["row"]) for r in rows}


async def reconcile(args: argparse.Namespace) -> dict[str, Any]:
    """Seal a recovered snapshot; never activate or overwrite source/scratch."""
    pg = Postgres(args.owner_role, args.runtime_role)
    require(args.database != args.scratch_database, "Scratch database must differ from source")
    data, vector, sources, staging = map(directory, (
        args.data_root, args.vector_root, args.sources, args.staging))
    require(data != vector and all(not staging.is_relative_to(r) for r in (data, vector, sources))
            and not sources.is_relative_to(vector) and not vector.is_relative_to(sources)
            and not data.is_relative_to(sources), "Overlapping recovery roots")
    require(all(not args.output.resolve().is_relative_to(r) and
                not args.key_file.resolve().is_relative_to(r) for r in (data, vector, sources)),
            "Recovery output/key overlaps source")
    require(not args.output.exists() and not args.output.is_symlink(), "Recovery output exists")
    key = read_key(args.key_file)
    with maintenance_fence(data, vector, reconciling=True), tempfile.TemporaryDirectory(
        prefix=".tenantrag-reconcile-", dir=staging
    ) as temporary:
        root = Path(temporary)
        payload = root / "payload"
        payload.mkdir(mode=0o700)
        source = await pg.connect(args.database)
        try:
            scratch = await pg.connect(args.scratch_database)
        except BaseException:
            await source.close()
            raise
        lock_sql = "LOCK TABLE public.alembic_version, " + ", ".join(f"public.{t}" for t in TABLES)
        try:
            async with source.transaction(isolation="repeatable_read"):
                await pg.no_clients(source)
                await source.execute(lock_sql + " IN SHARE MODE NOWAIT")
                size = int(await source.fetchval("SELECT pg_database_size(current_database())"))
                require(size <= MAX_PAYLOAD and shutil.disk_usage(staging).free >= 3 * size,
                        "Database outside recovery bounds")
                original = await pg.inventory(source)
                receipts = read_receipts(data, original["tenants"])
                point = await source.fetchval("SELECT transaction_timestamp()")
                snapshot = await source.fetchval("SELECT pg_export_snapshot()")
                normalized = root / "normalized"
                select_vectors(data, vector, normalized, original["tenants"], receipts)
                vectors = vector_inventory(normalized, original["tenants"], args.dimension, payload / "vectors")
                source_files = copy_sources(sources, payload / "sources")
                await pg.no_clients(scratch)
                await pg.dedicated_schema(scratch)
                require(not await pg.runtime_connect(scratch) and await pg.roles(scratch) == original["roles"],
                        "Scratch runtime or roles unsafe")
                require(await scratch.fetchval("SELECT count(*) FROM pg_class WHERE relnamespace='public'::regnamespace") == 0
                        and await scratch.fetchval("SELECT count(*) FROM pg_proc WHERE pronamespace='public'::regnamespace") == 0,
                        "Scratch database must be fresh")
                await pg.dump(args.database, root / "source.dump", snapshot)
                await scratch.close()
                await pg.restore(args.scratch_database, root / "source.dump")
                scratch = await pg.connect(args.scratch_database)
                async with scratch.transaction(isolation="repeatable_read"):
                    await pg.no_clients(scratch)
                    await scratch.execute(lock_sql + " IN EXCLUSIVE MODE NOWAIT")
                    require(not await pg.runtime_connect(scratch), "Scratch runtime access changed")
                    require(await pg.inventory(scratch) == original, "Scratch clone parity failed")
                    expected_usage = await usage_rows(scratch)
                    for tenant, receipt in receipts.items():
                        if receipt["phase"] == "prepared" and "usage_before" in receipt:
                            before = receipt["usage_before"]
                            row = expected_usage.get((tenant, before["date"]))
                            if row is not None:
                                row.update(documents_count=before["documents"], storage_used_gb=before["storage"])
                    corrected = await reconcile_usage(scratch, receipts)
                    require(await usage_rows(scratch) == expected_usage, "Unexpected usage row change")
                    inventory = await pg.inventory(scratch)
                    require({k:v for k,v in inventory.items() if k != "rows"} ==
                            {k:v for k,v in original.items() if k != "rows"}
                            and all(inventory["rows"][t] == original["rows"][t]
                                    for t in TABLES if t != "tenant_usage"), "Unexpected clone state change")
                async with scratch.transaction(isolation="repeatable_read"):
                    await pg.no_clients(scratch)
                    await scratch.execute(lock_sql + " IN SHARE MODE NOWAIT")
                    require(await pg.inventory(scratch) == inventory and not await pg.runtime_connect(scratch),
                            "Scratch changed before sealing")
                    scratch_snapshot = await scratch.fetchval("SELECT pg_export_snapshot()")
                    await pg.dump(args.scratch_database, payload / "database.dump", scratch_snapshot)
                    require(copy_sources(sources) == source_files and read_receipts(data, original["tenants"]) == receipts,
                            "Source changed during reconciliation")
                    # Re-evaluate the exact selected generation, not a stale
                    # in-memory list, while the source owner remains fenced.
                    selected_again = root / "selected-again"
                    select_vectors(data, vector, selected_again, original["tenants"], receipts)
                    require(vector_inventory(selected_again, original["tenants"], args.dimension) == vectors,
                            "Selected vector generation changed")
                    await pg.no_clients(source)
                    require(await pg.inventory(source) == original, "Source database changed")
                    manifest = seal_snapshot(payload, args.output, key, {
                        "source_revision": args.revision, "package_version": __version__,
                        "schema_revision": SCHEMA, "scope": "whole-deployment", "key_ref": args.key_ref,
                        "model": {"name": args.model, "revision": args.model_revision, "dimension": args.dimension},
                        "database": {**inventory, "name": args.scratch_database,
                                     "snapshot_point_utc": point.astimezone(UTC).isoformat(),
                                     "source_files": source_files},
                        "vectors": vectors,
                    })
                return {"status": "sealed-reconciled", "generation": manifest["generation"],
                        "tenants": len(original["tenants"]), "reconciled_receipts": len(receipts),
                        "corrected_usage_rows": corrected, "source_unchanged": True,
                        "scratch_runtime_connect": "disabled", "bytes": args.output.stat().st_size}
        finally:
            if not scratch.is_closed():
                await scratch.close()
            await source.close()
