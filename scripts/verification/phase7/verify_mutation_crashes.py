"""Real PG17 + FAISS service mutation/acknowledgment crash qualification.

Run only on the dedicated disposable CI database. No raw credentials,
documents, database dumps or index bytes are emitted in the report.
"""
from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from sqlalchemy import text

from ragbot.api.serving_topology import serving_owner
from ragbot.configs.settings import settings
from ragbot.database.tenant_context import set_tenant_context
from ragbot.multi_tenant.models import TenantPlan, TenantTier
from ragbot.multi_tenant.tenant_manager import TenantManager
from ragbot.rag.exceptions import TenantStorageError
from ragbot.rag.store.faiss_persistence import FILES, MANIFEST, file_digest
from ragbot.rag.store.faiss_store import FAISSVectorStore
from ragbot.security.maintenance_snapshot import maintenance_fence
from ragbot.security.snapshot_bundle import SnapshotError
from ragbot.services.mutation_fence import PendingMutation, assert_no_pending
from ragbot.services.rag_service import RAGService

CASES = ("before-reserve", "after-reserve", "after-vector", "after-finalize",
         "after-ack", "delete-ack", "reset-ack", "delete-before-return", "reset-before-return")
BASELINE = "synthetic alpha original"
NEW = "synthetic second document"


def require(condition: object, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


def configure(root: Path) -> None:
    settings.data_dir = root / "data"
    settings.store.store_path = str(root / "vectors")
    settings.vector_db = "faiss"
    settings.multi_tenant.enabled = True
    settings.enable_redis = False
    settings.vector_store.enable_encryption = False


def write_json(path: Path, value: object) -> None:
    with path.open("x", encoding="utf-8") as handle:
        json.dump(value, handle, sort_keys=True)
        handle.flush()
        os.fsync(handle.fileno())


def barrier(root: Path) -> None:
    write_json(root / "ready.json", {"boundary": "reached"})
    while True:
        time.sleep(0.1)


def build_service(root: Path, manager: TenantManager, tenant: str, foreign: str) -> RAGService:
    shared = FAISSVectorStore(index_path=str(root / "vectors"), dimension=4)
    with patch.object(settings.multi_tenant, "enabled", False):
        rag = RAGService(
            loaders={"fixture": object()}, chunker=MagicMock(), embedder=MagicMock(),
            vector_store=shared, qa_chain=MagicMock(), advanced_retriever=MagicMock(),
            semantic_cache=MagicMock(), document_service=MagicMock(),
        )
    rag.tenant_manager = manager
    rag.plugin_manager = None
    for identity in (tenant, foreign):
        rag._tenant_vector_stores[identity] = FAISSVectorStore(
            index_path=str(root / "vectors" / "tenants" / identity), dimension=4,
        )
    rag.document_service.validate_document = AsyncMock(return_value=SimpleNamespace(is_valid=True))
    rag._load_document = AsyncMock(side_effect=lambda source, _type: SimpleNamespace(text=source, metadata={}))
    rag._chunk_document = AsyncMock(side_effect=lambda document: [document])
    rag._generate_embeddings = AsyncMock(return_value=[[1., 0., 0., 0.]])
    # Only non-authoritative cache cleanup is substituted; the actual local
    # revision transition is retained, no provider/network in this drill.
    async def invalidate(identity: str | None) -> None:
        if identity is not None:
            rag._tenant_index_revisions[identity] = rag._tenant_index_revisions.get(identity, 0) + 1
    rag.invalidate_tenant_caches = invalidate
    return rag


async def usage(manager: TenantManager, tenant: str) -> tuple[int, float]:
    runtime = manager._database_runtime
    assert runtime is not None
    async with runtime.session_factory.begin() as session:
        await set_tenant_context(session, tenant)
        row = (await session.execute(text("""
            SELECT coalesce(sum(documents_count),0),coalesce(sum(storage_used_gb),0)
            FROM tenant_usage
        """))).one()
        return int(row[0]), float(row[1])


async def dispose(manager: TenantManager) -> None:
    assert manager._database_runtime is not None
    await manager._database_runtime.dispose()


async def seed(root: Path, tenant: str, foreign: str) -> dict:
    configure(root)
    manager = TenantManager(settings)
    try:
        for identity in (tenant, foreign):
            created = await manager.create_tenant(name=identity, tenant_id=identity,
                                                  tier=TenantTier.ENTERPRISE, plan=TenantPlan.TRIAL)
            require(created.tenant_id == identity, "tenant fixture creation failed")
        with serving_owner(settings):
            rag = build_service(root, manager, tenant, foreign)
            for identity, source in ((tenant, BASELINE), (foreign, "synthetic beta original")):
                result = await rag.ingest_document(source, "text", tenant_id=identity)
                require(result.success and result.chunks_created == 1, "baseline service ingest failed")
                require((await usage(manager, identity))[0] == 1, "baseline quota mismatch")
            assert_no_pending(settings.data_dir)
        base = {}
        for identity in (tenant, foreign):
            path = root / "vectors" / "tenants" / identity
            store = FAISSVectorStore(index_path=str(path), dimension=4)
            base[identity] = {"ids": sorted(store.documents),
                              "files": {name: file_digest(path / name) for name in (*FILES, MANIFEST)},
                              "usage": list(await usage(manager, identity))}
        write_json(root / "baseline-ack.json", base)
        return base
    finally:
        await dispose(manager)


async def child(root: Path, tenant: str, foreign: str, case: str) -> None:
    configure(root)
    manager = TenantManager(settings)
    try:
        with serving_owner(settings):
            rag = build_service(root, manager, tenant, foreign)
            if case in {"before-reserve", "after-reserve"}:
                original = manager.reserve_tenant_usage
                async def reserve(*args, **kwargs):
                    if case == "before-reserve":
                        barrier(root)
                    result = await original(*args, **kwargs)
                    barrier(root)
                    return result
                manager.reserve_tenant_usage = reserve
            if case == "after-vector":
                original_store = rag._store_chunks
                async def store(*args, **kwargs):
                    await original_store(*args, **kwargs)
                    barrier(root)
                rag._store_chunks = store
            if case == "after-finalize":
                original_finalize = manager.finalize_tenant_usage
                async def finalize(*args, **kwargs):
                    await original_finalize(*args, **kwargs)
                    barrier(root)
                manager.finalize_tenant_usage = finalize
            if case == "committed-cleanup":
                original_record = PendingMutation._record
                def record(self, **fields):
                    original_record(self, **fields)
                    if fields.get("phase") == "committed":
                        barrier(root)
                PendingMutation._record = record
            if case.endswith("before-return"):
                async def interrupt_invalidation(_identity):
                    barrier(root)
                rag.invalidate_tenant_caches = interrupt_invalidation
            if case.startswith("delete"):
                before = json.loads((root / "baseline-ack.json").read_text())
                result = await rag.delete_documents(before[tenant]["ids"], tenant_id=tenant)
                require(result == before[tenant]["ids"], "delete ack mismatch")
                ack = {"operation": "delete", "success": True}
            elif case.startswith("reset"):
                require(await rag.reset_store(tenant), "reset ack mismatch")
                ack = {"operation": "reset", "success": True}
            else:
                result = await rag.ingest_document(NEW, "text", tenant_id=tenant)
                require(result.success and result.chunks_created == 1, "ingest ack mismatch")
                ack = {"operation": "ingest", "success": True, "document_id": result.document_id}
            require(case.endswith("ack"), "unexpected mutation completion before fault")
            write_json(root / "mutation-ack.json", ack)
            barrier(root)
    finally:
        await dispose(manager)


async def verify(root: Path, tenant: str, foreign: str, case: str, before: dict) -> dict:
    configure(root)
    manager = TenantManager(settings)
    try:
        alpha_path = root / "vectors" / "tenants" / tenant
        beta_path = root / "vectors" / "tenants" / foreign
        alpha = FAISSVectorStore(index_path=str(alpha_path), dimension=4)
        beta = FAISSVectorStore(index_path=str(beta_path), dimension=4)
        require({name:file_digest(beta_path / name) for name in (*FILES, MANIFEST)} == before[foreign]["files"],
                "foreign vector bytes changed")
        require(sorted(beta.documents) == before[foreign]["ids"], "foreign IDs changed")
        require(list(await usage(manager, foreign)) == before[foreign]["usage"], "foreign usage changed")
        observed_count, observed_size = await usage(manager, tenant)
        # Daily documents_count and ingested logical bytes are historical
        # accounting, not the current FAISS inventory. Reset/delete never
        # refunds historical consumption in this qualification.
        expected_usage = 1 if case == "before-reserve" or case.startswith(("delete", "reset")) else 2
        expected_chunks = 0 if case.startswith(("delete", "reset")) else 1 if case in {"before-reserve","after-reserve"} else 2
        expected_size = before[tenant]["usage"][1]
        if case in {"after-finalize", "after-ack", "committed-cleanup"}:
            expected_size += len(NEW.encode()) / 1e9
        require(observed_count == expected_usage and abs(observed_size - expected_size) < 1e-12,
                "actual usage outcome mismatch")
        require(alpha.get_document_count() == expected_chunks, "actual FAISS outcome mismatch")
        require(all(d.metadata["tenant_id"] == tenant for d in alpha.documents.values()), "foreign ownership")
        if expected_chunks > 0:
            require(set(before[tenant]["ids"]).issubset(alpha.documents), "acknowledged baseline missing")
        ack = case.endswith("ack")
        require((root / "mutation-ack.json").exists() is ack, "ack journal mismatch")
        if ack:
            with serving_owner(settings):
                assert_no_pending(settings.data_dir)
                # Reopen through actual managed service after the child died.
                fresh = build_service(root, manager, tenant, foreign)
                require(fresh.get_vector_store(tenant).get_document_count() == expected_chunks,
                        "acknowledged generation unavailable after restart")
            outcome = "committed-and-reopened"
        else:
            try:
                with serving_owner(settings):
                    raise AssertionError("uncertain deployment served")
            except RuntimeError as exc:
                require("recovery" in str(exc), "startup refused for wrong reason")
            try:
                with maintenance_fence(settings.data_dir, root / "vectors"):
                    raise AssertionError("uncertain source backed up")
            except SnapshotError:
                pass
            fresh = build_service(root, manager, tenant, foreign)
            try:
                fresh.get_vector_store(tenant)
            except TenantStorageError:
                pass
            else:
                raise RuntimeError("dirty tenant store exposed")
            require(fresh.get_vector_store(foreign).get_document_count() == 1, "foreign live scope fenced")
            outcome = "uncertain-fenced"
        return {"case":case,"exit":-9,"acknowledged":ack,"outcome":outcome,
                "actual_documents_usage":observed_count,"actual_chunks":expected_chunks,
                "logical_size_matches":True,"foreign_state_unchanged":True}
    finally:
        await dispose(manager)


def main() -> None:
    require(os.environ.get("GITHUB_ACTIONS") == "true", "dedicated disposable CI only")
    if len(sys.argv) == 6 and sys.argv[1] == "--child":
        asyncio.run(child(Path(sys.argv[2]), sys.argv[3], sys.argv[4], sys.argv[5]))
        return
    root, report = map(Path, sys.argv[1:3])
    require(root.is_dir() and not list(root.iterdir()), "fresh crash root required")
    require("phase7_crash" in os.environ.get("DATABASE_URL",""), "disposable crash DB required")
    results = []
    for index, case in enumerate(CASES):
        case_root = root / case
        (case_root / "data").mkdir(parents=True, mode=0o700)
        (case_root / "vectors").mkdir(mode=0o700)
        tenant, foreign = f"crash-{index}-alpha", f"crash-{index}-beta"
        before = asyncio.run(seed(case_root, tenant, foreign))
        with subprocess.Popen(
            [sys.executable,str(Path(__file__).resolve()),"--child",str(case_root),tenant,foreign,case],
            cwd=case_root,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
        ) as process:
            deadline = time.monotonic() + 90
            try:
                while not (case_root / "ready.json").is_file():
                    require(process.poll() is None, f"{case}: child exited early")
                    require(time.monotonic() < deadline, f"{case}: boundary timeout")
                    time.sleep(0.05)
            finally:
                if process.poll() is None:
                    process.kill()
                process.wait(timeout=10)
            require(process.returncode == -9, "actual SIGKILL required")
        results.append(asyncio.run(verify(case_root,tenant,foreign,case,before)))
        print(f"Mutation crash {case}: pass", flush=True)
    write_json(report,{"status":"pass","source_sha":os.environ["GITHUB_SHA"],
               "postgres":"actual 17","cases":results,
               "scope":"real managed service, actual DB+FAISS; model/cache doubles, fail-closed uncertain commits, not automatic rollback or power-loss proof"})


if __name__ == "__main__":
    main()
