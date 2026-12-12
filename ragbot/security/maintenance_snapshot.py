"""Offline whole-deployment PostgreSQL 17 + FAISS recovery.

Reference Linux/local PostgreSQL lane only. Requires operator-enforced shutdown
of *all* external writers and protected local plaintext staging. The output of
restore is a staged candidate, not an authorization to start serving.
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import tempfile
import time
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

import asyncpg
from filelock import FileLock, Timeout

from ragbot import __version__
from ragbot.multi_tenant.isolation import is_valid_tenant_id
from ragbot.rag.store.faiss_persistence import (
    FILES,
    MANIFEST,
    file_digest,
    inspect_committed,
    sync_directory,
    sync_file,
)
from ragbot.rag.store.faiss_store import FAISSVectorStore
from ragbot.security.snapshot_bundle import (
    MAX_PAYLOAD,
    SCHEMA,
    SnapshotError,
    open_snapshot,
    read_key,
    seal_snapshot,
)

if TYPE_CHECKING:
    from collections.abc import Iterator

ROW_QUERIES = {
    "tenants": (
        "SELECT to_jsonb(t)::text AS row FROM public.tenants "
        "t ORDER BY to_jsonb(t)::text"
    ),
    "tenant_users": (
        "SELECT to_jsonb(t)::text AS row FROM public.tenant_users "
        "t ORDER BY to_jsonb(t)::text"
    ),
    "tenant_api_keys": (
        "SELECT to_jsonb(t)::text AS row FROM public.tenant_api_keys "
        "t ORDER BY to_jsonb(t)::text"
    ),
    "tenant_quotas": (
        "SELECT to_jsonb(t)::text AS row FROM public.tenant_quotas "
        "t ORDER BY to_jsonb(t)::text"
    ),
    "tenant_usage": (
        "SELECT to_jsonb(t)::text AS row FROM public.tenant_usage "
        "t ORDER BY to_jsonb(t)::text"
    ),
    "tenant_audit_logs": (
        "SELECT to_jsonb(t)::text AS row FROM public.tenant_audit_logs "
        "t ORDER BY to_jsonb(t)::text"
    ),
    "tenant_sessions": (
        "SELECT to_jsonb(t)::text AS row FROM public.tenant_sessions "
        "t ORDER BY to_jsonb(t)::text"
    ),
}
TABLES = tuple(ROW_QUERIES)
OWNER_LOCK = ".tenantrag-api-owner.lock"
PENDING = ".tenantrag-recovery-pending"
AUTH_FUNCTIONS = {
    "lookup_api_key_auth", "lookup_session_auth", "list_tenant_ids_admin",
    "deactivate_expired_api_keys_admin", "delete_expired_sessions_admin",
}


def require(condition: object, message: str) -> None:
    if not condition:
        raise SnapshotError(message)


def directory(path: Path) -> Path:
    absolute = Path(os.path.abspath(path))
    require(absolute.is_dir() and absolute.resolve() == absolute,
            "Missing or aliased maintenance directory")
    return absolute


def name(value: str) -> str:
    require(re.fullmatch(r"[a-z][a-z0-9_]{0,62}", value), "Invalid database or role name")
    return value


def private_copy(source: Path, target: Path) -> None:
    require(not source.is_symlink() and source.is_file()
            and source.stat().st_nlink == 1, "Nonregular or linked snapshot file")
    require(source.stat().st_size <= MAX_PAYLOAD, "Source file exceeds limit")
    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    require(shutil.disk_usage(target.parent).free >= source.stat().st_size, "Insufficient staging space")
    with source.open("rb") as src, target.open("xb") as dst:
        shutil.copyfileobj(src, dst, length=1024 * 1024)
    target.chmod(0o600)
    require(file_digest(source) == file_digest(target), "Source changed during copy")


def canonical_digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                    separators=(",", ":"), default=str).encode()).hexdigest()


@contextmanager
def maintenance_fence(data_root: Path, vector_root: Path, *, activating: bool = False,
                      reconciling: bool = False) -> Iterator[None]:
    """Acquire the exact local API owner locks; no shared-host/distributed claim."""
    from contextlib import ExitStack

    require(not (activating and reconciling), "Incompatible maintenance mode")
    roots = {directory(data_root), directory(vector_root)}
    with ExitStack() as stack:
        for root in sorted(roots):
            lock = root / OWNER_LOCK
            try:
                info = lock.lstat()
            except FileNotFoundError:
                pass
            else:
                require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1,
                        "Invalid maintenance lock")
            try:
                stack.enter_context(FileLock(str(lock), timeout=0))
                from ragbot.rag.exceptions import TenantStorageError
                from ragbot.services.mutation_fence import assert_no_pending

                # Only the dedicated reconciliation path may acquire dirty
                # source roots. It separately authenticates and validates all
                # receipts; ordinary backup/activation still refuses them.
                if not reconciling or root != directory(data_root):
                    try:
                        assert_no_pending(root)
                    except TenantStorageError as exc:
                        raise SnapshotError("Pending mutation requires explicit recovery") from exc
                pending = root / PENDING
                if activating:
                    require(pending.is_file() and not pending.is_symlink(),
                            "Both recovery pending markers required")
                else:
                    require(not pending.exists() and not pending.is_symlink(),
                            "Recovery candidate is not ready")
            except Timeout as exc:
                raise SnapshotError("Stop the existing serving owner before backup") from exc
        yield


def _store_inventory(root: Path, tenant: str | None, dimension: int) -> dict[str, Any]:
    if not root.exists():
        return {"state": "empty", "chunks": 0, "source_ids": 0, "ids_sha256": canonical_digest([]), "files": {}}
    directory(root)
    if not inspect_committed(root):
        return {"state": "empty", "chunks": 0, "source_ids": 0, "ids_sha256": canonical_digest([]), "files": {}}
    require((root / MANIFEST).is_file(), "Convert legacy FAISS generation before snapshot")
    store = FAISSVectorStore(index_path=str(root), dimension=dimension)
    require(store.embedding_dimension == dimension, "FAISS embedding dimension mismatch")
    documents = list(store.documents.values())
    require(all(d.metadata.get("tenant_id") in (None, tenant) for d in documents),
            "Foreign ownership in vector partition")
    ids = sorted(d.id for d in documents)
    sources = {str(d.metadata.get("document_id") or d.metadata.get("source") or d.id)
               for d in documents}
    return {"state": "committed", "chunks": len(ids), "source_ids": len(sources),
            "ids_sha256": canonical_digest(ids),
            "files": {f: file_digest(root / f) for f in (*FILES, MANIFEST)}}


def validate_tenants(tenants: list[str]) -> None:
    require(isinstance(tenants, list) and all(isinstance(t, str) for t in tenants),
            "Invalid tenant inventory")
    require(len(tenants) <= 10 and len(set(tenants)) == len(tenants),
            "Unsupported tenant count or duplicate tenant identity")
    for tenant_id in tenants:
        require(is_valid_tenant_id(tenant_id), "Invalid tenant identity")
    require(len({t.casefold() for t in tenants}) == len(tenants), "Aliased tenant identity")


def vector_inventory(root: Path, tenants: list[str], dimension: int,
                     destination: Path | None = None) -> dict[str, Any]:
    validate_tenants(tenants)
    require(type(dimension) is int and dimension > 0, "Invalid embedding dimension")
    directory(root)
    allowed = {*FILES, MANIFEST, OWNER_LOCK, "tenants"}
    require(all(p.name in allowed and not p.is_symlink() for p in root.iterdir()),
            "Unexpected files or directories in vector root")
    partition = root / "tenants"
    if partition.exists():
        directory(partition)
        require(all(p.name in tenants and p.is_dir() and not p.is_symlink()
                    for p in partition.iterdir()), "Unknown or aliased tenant partition")
    result: dict[str, Any] = {}
    stores: list[tuple[str, Path, str | None]] = [("shared", root, None)] + [
        (f"tenants/{t}", partition / t, t) for t in sorted(tenants)
    ]
    for label, path, tenant in stores:
        if tenant is not None and path.exists():
            require(all(p.name in (*FILES, MANIFEST) and not p.is_symlink()
                        for p in path.iterdir()), "Unexpected tenant vector files")
        details = _store_inventory(path, tenant, dimension)
        result[label] = details
        if destination is not None and details["state"] == "committed":
            target = destination / label
            for file in (*FILES, MANIFEST):
                private_copy(path / file, target / file)
    require(sum(v["chunks"] for v in result.values()) <= 2000, "Snapshot chunk limit exceeded")
    require(sum(v["source_ids"] for v in result.values()) <= 1000, "Snapshot source limit exceeded")
    return result


def verify_vectors(payload: Path, manifest: dict[str, Any]) -> None:
    expected = manifest["vectors"]
    require(isinstance(expected, dict), "Invalid vector inventory")
    dimension = manifest["model"]["dimension"]
    tenants = manifest["database"]["tenants"]
    validate_tenants(tenants)
    require(type(dimension) is int and dimension > 0, "Invalid embedding dimension")
    require(set(expected) == {"shared", *(f"tenants/{t}" for t in tenants)},
            "Vector tenant inventory mismatch")
    for label, details in expected.items():
        tenant = None if label == "shared" else label.split("/", 1)[1]
        path = payload / "vectors" / label
        require(_store_inventory(path, tenant, dimension) == details,
                "Restored vector inventory differs")
    expected_files = {
        f"vectors/{label}/{file}"
        for label, details in expected.items() if details["state"] == "committed"
        for file in (*FILES, MANIFEST)
    }
    require(expected_files == {p for p in manifest["files"] if p.startswith("vectors/")},
            "Unexpected or missing vector generation files")


def copy_sources(root: Path, destination: Path | None = None) -> dict[str, Any]:
    result: dict[str, Any] = {}
    total = 0
    for parent, directories, files in os.walk(directory(root), followlinks=False):
        for d in directories:
            require(not (Path(parent) / d).is_symlink(), "Linked source directory")
        for f in files:
            path = Path(parent) / f
            require(not path.is_symlink() and path.is_file() and path.stat().st_nlink == 1,
                    "Invalid source file")
            relative = path.relative_to(root)
            item = file_digest(path)
            total += item["size"]
            require(total <= MAX_PAYLOAD and len(result) < 1000, "Source inventory exceeds scope")
            result[relative.as_posix()] = item
            if destination is not None:
                private_copy(path, destination / relative)
    return result


class Postgres:
    """Explicit local maintenance connection; standard PG credentials via env."""

    def __init__(self, owner: str, runtime: str) -> None:
        self.owner = name(owner)
        self.runtime = name(runtime)
        require(self.owner != self.runtime, "Database roles must be distinct")
        self.host = os.environ.get("PGHOST", "")
        self.port = int(os.environ.get("PGPORT", "5432"))
        self.user = name(os.environ.get("PGUSER", ""))
        self.password = os.environ.get("PGPASSWORD")
        require(self.host == "127.0.0.1" and self.password,
                "Reference lane requires explicit loopback PGHOST/PGUSER/PGPASSWORD")

    async def connect(self, database: str) -> asyncpg.Connection:
        conn = await asyncpg.connect(host=self.host, port=self.port, user=self.user,
                                      password=self.password, database=name(database),
                                      ssl=False, timeout=10, command_timeout=60)
        try:
            require(await conn.fetchval("SELECT rolsuper FROM pg_roles WHERE rolname=current_user"),
                    "Separate privileged database maintenance operator required")
            require(int(await conn.fetchval("SHOW server_version_num")) // 10000 == 17,
                    "Reference recovery supports PostgreSQL 17")
            await conn.execute("SET TIME ZONE 'UTC'")
            return conn
        except BaseException:
            await conn.close()
            raise

    def env(self) -> dict[str, str]:
        result = {k: v for k, v in os.environ.items() if not k.startswith("PG")}
        result.update(PGHOST=self.host, PGPORT=str(self.port), PGUSER=self.user,
                      PGPASSWORD=self.password or "", PGSSLMODE="disable",
                      PGPASSFILE="/dev/null", PGCONNECT_TIMEOUT="10")
        return result

    async def roles(self, conn: asyncpg.Connection) -> list[dict[str, Any]]:
        rows = await conn.fetch("""
            SELECT rolname, rolsuper, rolcreatedb, rolcreaterole, rolbypassrls,
                   rolcanlogin, rolinherit
            FROM pg_roles WHERE rolname=ANY($1::text[]) ORDER BY rolname
        """, [self.owner, self.runtime])
        result = [dict(row) for row in rows]
        require(len(result) == 2 and all(r["rolcanlogin"] and not any(
            r[k] for k in ("rolsuper", "rolcreatedb", "rolcreaterole", "rolbypassrls")
        ) for r in result), "Incompatible owner or runtime role privileges")
        require(await conn.fetchval("""
            SELECT count(*) FROM pg_auth_members m
            JOIN pg_roles r ON r.oid=m.member WHERE r.rolname=$1
        """, self.runtime) == 0, "Runtime role has inherited role memberships")
        require(await conn.fetchval("""
            SELECT pg_get_userbyid(datdba) FROM pg_database WHERE datname=current_database()
        """) == self.owner, "Unexpected database owner")
        return result

    async def dedicated_schema(self, conn: asyncpg.Connection) -> None:
        schemas = await conn.fetch("""
            SELECT nspname FROM pg_namespace
            WHERE nspname !~ '^pg_' AND nspname<>'information_schema'
        """)
        require({r["nspname"] for r in schemas} == {"public"},
                "Only the dedicated public TenantRAG schema is supported")
        extensions = await conn.fetch("SELECT extname FROM pg_extension")
        require({r["extname"] for r in extensions} == {"plpgsql"},
                "Unexpected database extensions")

    async def runtime_connect(self, conn: asyncpg.Connection) -> bool:
        return bool(await conn.fetchval(
            "SELECT has_database_privilege($1::name,current_database(),'CONNECT')",
            self.runtime,
        ))

    async def inventory(self, conn: asyncpg.Connection) -> dict[str, Any]:
        await self.dedicated_schema(conn)
        roles = await self.roles(conn)
        require(await conn.fetchval("SELECT version_num FROM public.alembic_version") == SCHEMA,
                "Incompatible Alembic revision")
        tables = [dict(r) for r in await conn.fetch("""
            SELECT relname, relrowsecurity, relforcerowsecurity, pg_get_userbyid(relowner) AS owner
            FROM pg_class WHERE relnamespace='public'::regnamespace AND relkind IN ('r','p')
            ORDER BY relname
        """)]
        require({r["relname"] for r in tables} == {*TABLES, "alembic_version"},
                "Database is not a dedicated TenantRAG schema")
        require(all(r["owner"] == self.owner and (r["relname"] == "alembic_version" or
                    (r["relrowsecurity"] and r["relforcerowsecurity"])) for r in tables),
                "Schema owner or RLS mismatch")
        functions = [dict(r) for r in await conn.fetch("""
            SELECT p.proname, pg_get_functiondef(p.oid) AS definition,
                   pg_get_userbyid(p.proowner) AS owner, p.prosecdef,
                   has_function_privilege($1::name,p.oid,'EXECUTE') AS app_execute,
                   EXISTS (SELECT 1 FROM aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) a
                           WHERE a.grantee=0 AND a.privilege_type='EXECUTE') AS public_execute
            FROM pg_proc p WHERE p.pronamespace='public'::regnamespace
            ORDER BY p.proname, pg_get_function_identity_arguments(p.oid)
        """, self.runtime)]
        require(len(functions) == 5 and {r["proname"] for r in functions} == AUTH_FUNCTIONS
                and all(r["owner"] == self.owner and r["prosecdef"] and r["app_execute"]
                        and not r["public_execute"] for r in functions), "Auth function ACL mismatch")
        catalogs = {
            "tables": tables,
            "functions": functions,
            "policies": [dict(r) for r in await conn.fetch(
                "SELECT * FROM pg_policies WHERE schemaname='public' ORDER BY tablename,policyname")],
            "constraints": [dict(r) for r in await conn.fetch("""
                SELECT c.relname,k.conname,k.convalidated,pg_get_constraintdef(k.oid) AS definition
                FROM pg_constraint k JOIN pg_class c ON c.oid=k.conrelid
                WHERE c.relnamespace='public'::regnamespace ORDER BY c.relname,k.conname
            """)],
            "indexes": [dict(r) for r in await conn.fetch("""
                SELECT i.relname,x.indisvalid,x.indisready,pg_get_indexdef(i.oid) AS definition
                FROM pg_index x JOIN pg_class i ON i.oid=x.indexrelid
                WHERE i.relnamespace='public'::regnamespace ORDER BY i.relname
            """)],
            "table_acl": [dict(r) for r in await conn.fetch("""
                SELECT c.relname,CASE WHEN a.grantee=0 THEN 'PUBLIC' ELSE pg_get_userbyid(a.grantee) END AS grantee,
                       pg_get_userbyid(a.grantor) AS grantor,a.privilege_type,a.is_grantable
                FROM pg_class c CROSS JOIN LATERAL
                  aclexplode(coalesce(c.relacl,acldefault(
                    CASE WHEN c.relkind='S' THEN 's'::"char" ELSE 'r'::"char" END,c.relowner))) a
                WHERE c.relnamespace='public'::regnamespace AND c.relkind IN ('r','S')
                ORDER BY 1,2,3,4,5
            """)],
            "extensions": [dict(r) for r in await conn.fetch(
                "SELECT extname,extversion FROM pg_extension ORDER BY extname")],
        }
        tenants = [r["tenant_id"] for r in await conn.fetch("SELECT tenant_id FROM tenants ORDER BY tenant_id")]
        row_digests = {}
        for table in TABLES:
            digest = hashlib.sha256()
            count = 0
            # Fixed internal table names only. Hash complete canonical rows, no raw data in manifest.
            async for row in conn.cursor(ROW_QUERIES[table]):
                raw = row["row"].encode()
                digest.update(len(raw).to_bytes(8, "big"))
                digest.update(raw)
                count += 1
            row_digests[table] = {"count": count, "sha256": digest.hexdigest()}
        return {"roles": roles, "tenants": tenants, "rows": row_digests,
                "catalog_sha256": canonical_digest(catalogs), "major": 17,
                "owner": self.owner, "runtime": self.runtime}

    async def no_clients(self, conn: asyncpg.Connection) -> None:
        await conn.execute("SELECT pg_stat_clear_snapshot()")
        require(await conn.fetchval("""
            SELECT count(*) FROM pg_stat_activity WHERE datname=current_database()
            AND pid<>pg_backend_pid() AND backend_type='client backend'
        """) == 0, "Other database clients are connected; quiesce first")

    async def dump(self, database: str, path: Path, snapshot: str) -> None:
        def run() -> None:
            with path.open("xb") as handle:
                subprocess.run(["pg_dump", "--no-password", "--format=custom", "--dbname", database,
                                "--snapshot", snapshot], stdout=handle,
                               stderr=subprocess.PIPE, env=self.env(), check=True, timeout=300)
            path.chmod(0o600)
        await asyncio.to_thread(run)

    async def restore(self, database: str, path: Path) -> None:
        def run() -> None:
            with path.open("rb") as handle:
                subprocess.run(["pg_restore", "--no-password", "--exit-on-error", "--single-transaction",
                                "--dbname", database], stdin=handle, stdout=subprocess.DEVNULL,
                               stderr=subprocess.PIPE, env=self.env(), check=True, timeout=300)
        await asyncio.to_thread(run)


async def backup(args: argparse.Namespace) -> dict[str, Any]:
    pg = Postgres(args.owner_role, args.runtime_role)
    data, vector, sources, staging = map(directory, (
        args.data_root, args.vector_root, args.sources, args.staging))
    require(not staging.is_relative_to(data) and not staging.is_relative_to(vector)
            and not staging.is_relative_to(sources) and not sources.is_relative_to(vector)
            and not vector.is_relative_to(sources) and not data.is_relative_to(sources),
            "Snapshot staging/source roots must not overlap authoritative roots")
    require(not args.output.resolve().is_relative_to(data)
            and not args.output.resolve().is_relative_to(vector)
            and not args.output.resolve().is_relative_to(sources), "Snapshot output overlaps source")
    require(not any(args.key_file.resolve().is_relative_to(root) for root in (data, vector, sources)),
            "Key file must be separate from authoritative roots")
    key = read_key(args.key_file)
    with maintenance_fence(data, vector), tempfile.TemporaryDirectory(
        prefix=".tenantrag-capture-", dir=staging
    ) as tmp:
        root = Path(tmp)
        conn = await pg.connect(args.database)
        try:
            async with conn.transaction(isolation="repeatable_read"):
                await pg.no_clients(conn)
                # SHARE conflicts with row mutations. NOWAIT refuses an active writer.
                await conn.execute("LOCK TABLE public.alembic_version, " +
                                   ", ".join(f"public.{t}" for t in TABLES) + " IN SHARE MODE NOWAIT")
                size = int(await conn.fetchval("SELECT pg_database_size(current_database())"))
                require(size <= MAX_PAYLOAD and shutil.disk_usage(staging).free >= 3 * size,
                        "Database outside supported size or insufficient staging space")
                require(await pg.runtime_connect(conn), "Source runtime cannot connect")
                inventory = await pg.inventory(conn)
                point = await conn.fetchval("SELECT transaction_timestamp()")
                snapshot = await conn.fetchval("SELECT pg_export_snapshot()")
                vectors = vector_inventory(vector, inventory["tenants"], args.dimension, root / "vectors")
                source_files = copy_sources(sources, root / "sources")
                await pg.dump(args.database, root / "database.dump", snapshot)
                await pg.no_clients(conn)
                # Re-read physical vector generations under the same owner fence.
                require(vector_inventory(vector, inventory["tenants"], args.dimension) == vectors,
                        "Vector inventory changed during capture")
                require(copy_sources(sources) == source_files, "Source inventory changed during capture")
                metadata = {
                    "source_revision": args.revision, "package_version": __version__,
                    "schema_revision": SCHEMA, "scope": "whole-deployment",
                    "key_ref": args.key_ref,
                    "model": {"name": args.model, "revision": args.model_revision, "dimension": args.dimension},
                    "database": {**inventory, "name": args.database, "snapshot_point_utc": point.astimezone(UTC).isoformat(),
                                 "source_files": source_files},
                    "vectors": vectors,
                }
                manifest = seal_snapshot(root, args.output, key, metadata)
                return {"status": "sealed", "generation": manifest["generation"],
                        "snapshot_point_utc": metadata["database"]["snapshot_point_utc"],
                        "tenants": len(inventory["tenants"]), "files": len(manifest["files"]),
                        "bytes": args.output.stat().st_size}
        finally:
            await conn.close()


async def restore(args: argparse.Namespace) -> dict[str, Any]:
    start = time.monotonic()
    pg = Postgres(args.owner_role, args.runtime_role)
    key = read_key(args.key_file)
    staging = directory(args.staging)
    parent = directory(args.destination.parent)
    destination = parent / args.destination.name
    require(not destination.exists() and not destination.is_symlink(), "Restore destination already exists")
    with open_snapshot(args.input, key, expected_revision=args.revision, work_dir=staging) as (root, manifest):
        expected = manifest["database"]
        require(args.database != expected["name"], "Restore must use a different database")
        require(expected["owner"] == pg.owner and expected["runtime"] == pg.runtime, "Role mismatch")
        require(manifest["key_ref"] == args.key_ref and manifest["model"] == {
            "name": args.model, "revision": args.model_revision, "dimension": args.dimension},
            "Model or key-reference mismatch")
        verify_vectors(root, manifest)
        require({p.removeprefix("sources/"): item for p, item in manifest["files"].items()
                 if p.startswith("sources/")} == expected["source_files"], "Source manifest mismatch")
        conn = await pg.connect(args.database)
        try:
            await pg.no_clients(conn)
            await pg.dedicated_schema(conn)
            require(not await pg.runtime_connect(conn), "Revoke destination runtime CONNECT before restore")
            require(await pg.roles(conn) == expected["roles"], "Destination role mismatch")
            require(await conn.fetchval("""
                SELECT count(*) FROM pg_class WHERE relnamespace='public'::regnamespace
            """) == 0 and await conn.fetchval("""
                SELECT count(*) FROM pg_proc WHERE pronamespace='public'::regnamespace
            """) == 0, "Destination database is not fresh")
            # Reserve a new root exclusively before any destination data write.
            destination.mkdir(mode=0o700)
            pending = destination / PENDING
            pending.write_text("staged recovery; do not serve\n", encoding="utf-8")
            sync_file(pending)
            sync_directory(destination)
            sync_directory(parent)
            vector_root = destination / "vectors"
            vector_root.mkdir(mode=0o700)
            vector_pending = vector_root / PENDING
            vector_pending.write_text("staged recovery; do not serve\n", encoding="utf-8")
            sync_file(vector_pending)
            sync_directory(vector_root)
            sync_directory(destination)
            await conn.close()
            await pg.restore(args.database, root / "database.dump")
            conn = await pg.connect(args.database)
            async with conn.transaction(isolation="repeatable_read"):
                await pg.no_clients(conn)
                require(not await pg.runtime_connect(conn), "Destination runtime access changed during restore")
                actual = await pg.inventory(conn)
                require(actual == {k: v for k, v in expected.items() if k not in ("name", "snapshot_point_utc", "source_files")},
                        "Restored database inventory mismatch")
            (destination / "sources").mkdir(mode=0o700)
            # Map the transport layout's shared store into the normal live FAISS root.
            for relative in manifest["files"]:
                if relative == "database.dump":
                    continue
                target = (relative.replace("vectors/shared/", "vectors/", 1)
                          if relative.startswith("vectors/shared/") else relative)
                file = destination / target
                private_copy(root / relative, file)
                sync_file(file)
            require(_store_inventory(vector_root, None, args.dimension) == manifest["vectors"]["shared"],
                    "Shared vector reopen failed")
            for tenant in expected["tenants"]:
                require(_store_inventory(vector_root / "tenants" / tenant, tenant, args.dimension)
                        == manifest["vectors"][f"tenants/{tenant}"], "Tenant vector reopen failed")
            for parent_dir, _, _ in os.walk(destination, topdown=False):
                sync_directory(Path(parent_dir))
            result = {"status": "staged-not-ready", "generation": manifest["generation"],
                      "snapshot_point_utc": expected["snapshot_point_utc"],
                      "snapshot_age_seconds": (datetime.now(UTC) - datetime.fromisoformat(expected["snapshot_point_utc"])).total_seconds(),
                      "stage_seconds": time.monotonic() - start,
                      "tenants": len(expected["tenants"]), "rows_and_catalog": "equal",
                      "vector_reopen": "pass", "runtime_connect": "disabled",
                      "target_database": args.database, "source_revision": args.revision,
                      "manifest_sha256": canonical_digest(manifest)}
            record = destination / "RECOVERY_STAGED.json"
            record.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
            sync_file(record)
            sync_directory(destination)
            return result
        finally:
            if not conn.is_closed():
                await conn.close()


def destination_inventory(destination: Path) -> dict[str, Any]:
    """Only restored authoritative files; refuse caches and extra/linked state."""
    result: dict[str, Any] = {}
    ignored = {PENDING, OWNER_LOCK, "RECOVERY_STAGED.json",
               f"vectors/{PENDING}", f"vectors/{OWNER_LOCK}"}
    for parent, directories, files in os.walk(directory(destination), followlinks=False):
        for d in directories:
            require(not (Path(parent) / d).is_symlink(), "Linked recovery destination")
        for f in files:
            path = Path(parent) / f
            relative = path.relative_to(destination).as_posix()
            require(not path.is_symlink() and path.is_file() and path.stat().st_nlink == 1,
                    "Invalid recovered file")
            if relative not in ignored:
                result[relative] = file_digest(path)
    return result


async def activate(args: argparse.Namespace) -> dict[str, Any]:
    """Operator-approved staged promotion after an independent verified drill.

    Recheck exact immutable snapshot parity, including a still-fenced database.
    Do not use a mutation-tested clone as the activation destination. Actual
    service readiness must be checked after this command; activation is not a
    distributed transaction or a substitute for an exclusive operator.
    """
    require(args.confirm_verified_drill, "Independent verified canary drill required")
    pg = Postgres(args.owner_role, args.runtime_role)
    destination = directory(args.destination)
    vector_root = directory(destination / "vectors")
    staging = directory(args.staging)
    key = read_key(args.key_file)
    with maintenance_fence(destination, vector_root, activating=True), open_snapshot(
        args.input, key, expected_revision=args.revision, work_dir=staging
    ) as (root, manifest):
        expected = manifest["database"]
        require(args.database != expected["name"] and expected["owner"] == pg.owner
                and expected["runtime"] == pg.runtime, "Recovery database identity mismatch")
        require(manifest["key_ref"] == args.key_ref and manifest["model"] == {
            "name": args.model, "revision": args.model_revision, "dimension": args.dimension},
            "Model or key-reference mismatch")
        receipt = destination / "RECOVERY_STAGED.json"
        require(receipt.is_file() and not receipt.is_symlink(), "Verified staging receipt missing")
        record = json.loads(receipt.read_text(encoding="utf-8"))
        require(record.get("status") == "staged-not-ready" and
                record.get("generation") == manifest["generation"] and
                record.get("target_database") == args.database and
                record.get("source_revision") == args.revision and
                record.get("manifest_sha256") == canonical_digest(manifest),
                "Staging receipt identity mismatch")
        verify_vectors(root, manifest)
        expected_files = {
            (relative.replace("vectors/shared/", "vectors/", 1)
             if relative.startswith("vectors/shared/") else relative): item
            for relative, item in manifest["files"].items() if relative != "database.dump"
        }
        require(destination_inventory(destination) == expected_files,
                "Recovered destination differs from sealed snapshot")
        conn = await pg.connect(args.database)
        try:
            async with conn.transaction(isolation="repeatable_read"):
                await pg.no_clients(conn)
                await conn.execute("LOCK TABLE public.alembic_version, " +
                                   ", ".join(f"public.{t}" for t in TABLES) + " IN SHARE MODE NOWAIT")
                require(not await pg.runtime_connect(conn), "Recovery runtime must remain fenced")
                actual = await pg.inventory(conn)
                require(actual == {k: v for k, v in expected.items()
                                   if k not in ("name", "snapshot_point_utc", "source_files")},
                        "Recovered database changed since staging")
                # Database and role identifiers have passed the strict ASCII name validator.
                await conn.execute(f'GRANT CONNECT ON DATABASE "{name(args.database)}" TO "{pg.runtime}"')
                require(await pg.runtime_connect(conn), "Runtime connection grant failed")
            # Keep the data marker until last, while both owner locks are held.
            # A crash during promotion leaves a pending marker or an already
            # verified activation. A failed response is an unknown outcome.
            (vector_root / PENDING).unlink()
            sync_directory(vector_root)
            (destination / PENDING).unlink()
            sync_directory(destination)
            result = {"status": "activated-awaiting-service-check",
                      "generation": manifest["generation"], "target_database": args.database,
                      "source_revision": args.revision, "snapshot_parity": "pass",
                      "runtime_connect": "enabled"}
            activation = destination / "RECOVERY_ACTIVATED.json"
            with activation.open("x", encoding="utf-8") as handle:
                json.dump(result, handle, sort_keys=True)
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())
            sync_directory(destination)
            return result
        finally:
            await conn.close()


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=("backup", "restore", "activate", "reconcile"))
    p.add_argument("--confirm-quiesced", action="store_true", required=True)
    p.add_argument("--confirm-verified-drill", action="store_true")
    p.add_argument("--database", required=True, type=name)
    p.add_argument("--scratch-database", type=name)
    p.add_argument("--owner-role", required=True, type=name)
    p.add_argument("--runtime-role", required=True, type=name)
    p.add_argument("--key-file", required=True, type=Path)
    p.add_argument("--key-ref", required=True)
    p.add_argument("--revision", required=True)
    p.add_argument("--model", required=True)
    p.add_argument("--model-revision", required=True)
    p.add_argument("--dimension", required=True, type=int)
    p.add_argument("--staging", required=True, type=Path)
    for flag in ("data-root", "vector-root", "sources", "output", "input", "destination"):
        p.add_argument(f"--{flag}", type=Path)
    return p


def main() -> int:
    p = parser()
    args = p.parse_args()
    require(os.name == "posix" and args.dimension > 0, "Linux maintenance lane required")
    require(re.fullmatch(r"[a-f0-9]{40}", args.revision), "Exact source revision required")
    require(bool(args.model) and bool(args.model_revision), "Model provenance required")
    fields = ("data_root", "vector_root", "sources", "output") if args.action in ("backup", "reconcile") else ("input", "destination")
    if args.action == "reconcile":
        fields += ("scratch_database",)
    if not all(getattr(args, f) is not None for f in fields):
        p.error("Missing action-specific paths")
    try:
        from ragbot.security.pending_recovery import reconcile

        result = asyncio.run({"backup": backup, "restore": restore, "activate": activate,
                              "reconcile": reconcile}[args.action](args))
    except Exception as exc:
        # Keep database credentials, paths, and raw query/data out of normal logs.
        print(json.dumps({"status": "failed", "error_type": type(exc).__name__,
                          **({"reason": str(exc)} if isinstance(exc, SnapshotError) else {})}))
        return 1
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
