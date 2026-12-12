"""Seed and verify an actual installed-package upgrade fixture.

Run only against the dedicated disposable upgrade databases provisioned by
phase7_upgrade.sh. Synthetic credentials are kept in a private local file,
never stdout, reports, artifacts or git. No application import from checkout.
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import importlib.metadata
import json
import os
import secrets
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

TENANTS = ("phase7-alpha", "phase7-beta", "phase7-empty")
DOCS = {
    TENANTS[0]: [("same", "alpha English", [1., 0., 0., 0.]), ("distinct", "سند فارسی", [0., 1., 0., 0.])],
    TENANTS[1]: [("same", "beta English", [1., 0., 0., 0.])],
    TENANTS[2]: [],
}
TABLES = (
    "tenants", "tenant_users", "tenant_api_keys", "tenant_quotas",
    "tenant_usage", "tenant_audit_logs", "tenant_sessions",
)
HEAD = "phase5_0005"


def require(condition: object, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


def hashes(root: Path) -> dict[str, str]:
    return {
        p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(root.rglob("*")) if p.is_file()
    }


def write_private(path: Path, data: dict[str, Any]) -> None:
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        json.dump(data, handle)


async def verify(args: argparse.Namespace) -> dict[str, Any]:
    from sqlalchemy import text

    import ragbot
    from ragbot.configs.settings import DatabaseSettings, MultiTenantSettings, Settings
    from ragbot.database.tenant_context import set_tenant_context
    from ragbot.multi_tenant.models import TenantPlan, TenantTier
    from ragbot.multi_tenant.tenant_auth import TenantAuth, UserRole
    from ragbot.multi_tenant.tenant_manager import TenantManager
    from ragbot.rag.store.base import VectorDocument
    from ragbot.rag.store.faiss_store import FAISSVectorStore

    require(importlib.metadata.version("tenant-rag") == args.version, "unexpected distribution version")
    require(Path(ragbot.__file__).resolve().is_relative_to(Path(sys.prefix).resolve()), "checkout or foreign package import")
    cfg = Settings(
        database=DatabaseSettings(url=os.environ["DATABASE_URL"]),
        multi_tenant=MultiTenantSettings(enabled=True, default_tier="enterprise"),
    )
    defaults = {"vector_db": cfg.vector_db, "top_k": cfg.rag.top_k, "keep_embeddings": cfg.store.store_keep_embeddings, "embedding_model": cfg.embedding.model, "enable_redis": cfg.enable_redis}
    mgr = TenantManager(cfg)
    auth = TenantAuth(mgr)
    runtime = mgr._database_runtime
    require(runtime is not None, "database runtime missing")
    assert runtime is not None
    root = args.root
    vector_root = args.vector_root or (root / "داده")
    state: dict[str, Any] = {}
    try:
        # The runtime connection must not be a superuser, schema owner or
        # bypass-RLS role; without a tenant context it must see zero rows.
        async with runtime.engine.begin() as conn:
            role = (await conn.execute(text(
                "SELECT current_user AS name, rolsuper, rolcreatedb, rolcreaterole, rolbypassrls "
                "FROM pg_roles WHERE rolname=current_user"
            ))).mappings().one()
            require(role["name"] == "upgrade_app", "wrong runtime role")
            require(not any(role[k] for k in ("rolsuper", "rolcreatedb", "rolcreaterole", "rolbypassrls")), "privileged runtime")
            schema = (await conn.execute(text(
                "SELECT relname, relrowsecurity, relforcerowsecurity, pg_get_userbyid(relowner) AS owner "
                "FROM pg_class WHERE relnamespace='public'::regnamespace"
            ))).mappings().all()
            relevant = {r["relname"]: r for r in schema if r["relname"] in TABLES}
            require(set(relevant) == set(TABLES), "tenant tables missing")
            require(all(r["relrowsecurity"] and r["relforcerowsecurity"] and r["owner"] == "upgrade_owner" for r in relevant.values()), "RLS or owner mismatch")
            require(await conn.scalar(text("SELECT count(*) FROM tenants")) == 0, "unscoped tenant read")
            functions = (await conn.execute(text("""
                SELECT p.proname, p.prosecdef, pg_get_userbyid(p.proowner) AS owner,
                       has_function_privilege(current_user,p.oid,'EXECUTE') AS app_can_execute,
                       EXISTS (
                         SELECT 1 FROM aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) a
                         WHERE a.grantee=0 AND a.privilege_type='EXECUTE'
                       ) AS public_can_execute
                FROM pg_proc p WHERE p.pronamespace='public'::regnamespace
                AND p.proname IN ('lookup_api_key_auth','lookup_session_auth','list_tenant_ids_admin',
                                  'deactivate_expired_api_keys_admin','delete_expired_sessions_admin')
            """))).mappings().all()
            require(len(functions) == 5, "auth/admin functions missing")
            require(all(r["prosecdef"] and r["owner"] == "upgrade_owner" and r["app_can_execute"] and not r["public_can_execute"] for r in functions), "auth/admin function ACL mismatch")
            await conn.execute(text("SELECT pg_catalog.set_config('app.is_system_admin','true',true)"))
            require(await conn.scalar(text("SELECT count(*) FROM tenants")) == 0, "runtime forged admin RLS context")

        if args.mode == "seed":
            for tenant in TENANTS:
                created = await mgr.create_tenant(name=tenant, tenant_id=tenant, tier=TenantTier.ENTERPRISE, plan=TenantPlan.TRIAL)
                require(created.tenant_id == tenant, "tenant creation failed")
                password = "Fixture-" + secrets.token_urlsafe(24) + "!9"
                role_value = UserRole.ADMIN if tenant == TENANTS[0] else UserRole.MANAGER
                ok, user, _ = await auth.create_user(tenant, "fixture", f"{tenant}@example.test", password, role_value)
                require(ok and user is not None, "user creation failed")
                assert user is not None
                entry: dict[str, Any] = {"user": user.user_id, "role": role_value.value, "password": password, "keys": {}}
                for label, days in (("active", 365), ("revoked", 365), ("expired", -1)):
                    ok, raw, _ = await auth.create_api_key(tenant, user.user_id, name=label, expires_days=days)
                    require(ok and raw is not None, "key creation failed")
                    entry["keys"][label] = raw
                require(await auth.revoke_api_key(tenant, entry["keys"]["revoked"], revoked_by=user.user_id), "revocation failed")
                ok, _, session = await auth.authenticate_user(tenant, "fixture", password)
                require(ok and session is not None, "login failed")
                entry["session"] = session
                state[tenant] = entry
                rows = DOCS[tenant]
                store = FAISSVectorStore(index_path=str(vector_root / "tenants" / tenant), dimension=4)
                if rows:
                    ids = await store.add_documents([
                        VectorDocument(i, value, vec, {"source": f"{tenant}.txt", "document_id": i, "chunk_id": i, **({"tenant_id": tenant} if i != "distinct" else {})})
                        for i, value, vec in rows
                    ])
                    require(ids == [i for i, _, _ in rows], "seed vector IDs mismatch")
                    for _row in rows:
                        require(await mgr.reserve_tenant_usage(tenant, "document"), "quota reservation failed")
                        await mgr.finalize_tenant_usage(tenant, "document", {"size_gb": 0.00001})
                await store.save()
            write_private(args.private, state)
        elif args.mode == "verify":
            state = json.loads(args.private.read_text(encoding="utf-8"))
        else:
            return {"status": "pass", "mode": "fresh", "rls": True, "unscoped_default_deny": True, "function_acl": "pass", "defaults": defaults}
        result: dict[str, Any] = {}
        for tenant in TENANTS:
            entry = state[tenant]
            other = TENANTS[(TENANTS.index(tenant) + 1) % len(TENANTS)]
            config = await mgr.get_tenant(tenant)
            require(config is not None and config.tenant_id == tenant, "tenant identity mismatch")
            # Fresh auth instance: do not rely on a warm key cache.
            fresh = TenantAuth(mgr)
            ok, principal, _ = await fresh.authenticate_principal(entry["keys"]["active"])
            require(ok and principal is not None and principal.tenant_id == tenant and principal.role == entry["role"], "active key identity or role mismatch")
            require(not (await fresh.authenticate_principal(entry["keys"]["active"], tenant_id=other))[0], "foreign tenant accepted key")
            for label in ("revoked", "expired"):
                require(not (await fresh.authenticate_principal(entry["keys"][label]))[0], f"{label} key accepted")
            ok, principal, _ = await fresh.authenticate_principal(entry["session"])
            require(ok and principal is not None and principal.tenant_id == tenant and principal.role == entry["role"], "session identity mismatch")
            counts: dict[str, int] = {}
            async with runtime.session_factory.begin() as db:
                await set_tenant_context(db, tenant)
                for table in TABLES:
                    # table names are fixed internal constants, no external input.
                    counts[table] = int(await db.scalar(text(f"SELECT count(*) FROM public.{table}")) or 0)
                    require(await db.scalar(text(f"SELECT count(*) FROM public.{table} WHERE tenant_id != :t"), {"t": tenant}) == 0, "foreign rows visible")
                require(counts["tenants"] == counts["tenant_users"] == counts["tenant_quotas"] == 1, "tenant records missing")
                require(counts["tenant_api_keys"] == 3, "key records missing")
                key_rows = (await db.execute(text("SELECT key_hash FROM tenant_api_keys"))).scalars().all()
                require(all(h and h not in entry["keys"].values() for h in key_rows), "raw key persisted")
                require(int(await db.scalar(text("SELECT coalesce(sum(documents_count),0) FROM tenant_usage")) or 0) == len(DOCS[tenant]), "usage count mismatch")
            path = vector_root / "tenants" / tenant
            store = FAISSVectorStore(index_path=str(path), dimension=4)
            expected = {i: (value, tenant if i != "distinct" else None, i) for i, value, _ in DOCS[tenant]}
            actual = {d.id: (d.content, d.metadata.get("tenant_id"), d.metadata["document_id"]) for d in await store.get_all_documents()}
            require(actual == expected and store.index.ntotal == len(expected), "vector identity/count mismatch")
            if expected:
                found = await store.search([1., 0., 0., 0.], top_k=1)
                require([d.id for d in found.documents] == ["same"] and found.documents[0].metadata["tenant_id"] == tenant, "retrieval mismatch")
            if args.mode == "verify":
                await store.save()
                before = hashes(path)
                reopened = FAISSVectorStore(index_path=str(path), dimension=4)
                require(reopened.get_document_count() == len(expected), "reopen count mismatch")
                await reopened.save()
                require(hashes(path) == before, "repeat save changed generation bytes")
                require((path / "faiss-manifest.json").is_file(), "missing candidate manifest")
            result[tenant] = {"table_counts": counts, "documents": len(expected), "role": entry["role"], "active_revoked_expired_session": "pass", "foreign_scope": "refused"}
        service_checks = None
        if args.mode == "verify":
            service_checks = await exercise_service(root, mgr, vector_root)
        return {"status": "pass", "mode": args.mode, "version": args.version, "python": sys.version.split()[0], "tenants": result, "rls": True, "function_acl": "pass", "service_checks": service_checks, "defaults": defaults}
    finally:
        await runtime.dispose()


async def exercise_service(root: Path, mgr: Any, vector_root: Path) -> dict[str, Any]:
    """Real service, FAISS, PostgreSQL and semantic cache; deterministic model doubles.

    The legacy unlabelled chunk is accepted only from its verified isolated root.
    Delete/reset here verify vector persistence and cache behavior, not cross-store
    accounting or crash-safe service acknowledgments (later G03 fault work).
    """
    from unittest.mock import patch

    from ragbot.caching.semantic_cache import SemanticCache
    from ragbot.configs.settings import settings
    from ragbot.configs.store_policy import require_supported_store
    from ragbot.rag.store.faiss_store import FAISSVectorStore
    from ragbot.services.rag_service import RAGService
    from ragbot.utils.config_migration import migrate_env_content

    class FixtureEmbedder:
        model_name = "synthetic-fixed-vectors"

        async def embed_texts(self, texts: list[str]) -> list[list[float]]:
            return [[0., 1., 0., 0.] if "Persian" in t else [1., 0., 0., 0.] for t in texts]

    class FixtureQA:
        async def answer(self, _question: str, *, language: str, context_docs: list[Any]) -> dict[str, str]:
            require(language in {"en", "fa"}, "unexpected language")
            return {"answer": " | ".join(d.content for d in context_docs) or "NO_CONTEXT"}

    before_config = "VECTOR_STORE_DEFAULT_STORE=faiss\nSTORE_KEEP_EMBEDDINGS=true\n"
    migrated_config, changed = migrate_env_content(before_config)
    require(changed == 1 and "VECTOR_DB=faiss" in migrated_config and "STORE_KEEP_EMBEDDINGS=true" in migrated_config, "configuration migration mismatch")
    require(migrate_env_content(migrated_config)[1] == 0, "configuration retry changed keys")
    for excluded in ("chroma", "chromadb", "weaviate"):
        try:
            require_supported_store(excluded)
        except ValueError:
            pass
        else:
            raise RuntimeError("unsupported backend accepted")

    embedder = FixtureEmbedder()
    cache = SemanticCache(embedder=embedder)
    default_store = FAISSVectorStore(index_path=str(root / "shared-unused"), dimension=4)
    settings.vector_db = "faiss"
    settings.enable_redis = False
    settings.store.store_path = str(vector_root)
    settings.vector_store.enable_advanced_queries = False
    settings.vector_store.enable_encryption = False
    with patch.object(settings.multi_tenant, "enabled", False):
        service = RAGService(
            loaders={"fixture": object()}, chunker=object(), embedder=embedder,
            vector_store=default_store, qa_chain=FixtureQA(),
            advanced_retriever=object(), semantic_cache=cache, document_service=object(),
        )
    service.tenant_manager = mgr
    service.plugin_manager = None
    settings.multi_tenant.enabled = True
    alpha, beta, empty = TENANTS
    try:
        # Basic retrieval lane, real store factory, real query/citation generation,
        # real cache and database. Stage 06 separately qualifies actual models.
        with patch.object(service, "get_retriever", return_value=None), patch("tiktoken.get_encoding", return_value=None):
            async def query(tenant: str, question: str = "fixture exact") -> Any:
                result = await service.query_documents(question, top_k=1, tenant_id=tenant)
                require(not result.metadata.get("error"), "service query failed")
                return result

            for tenant, expected in ((alpha, "alpha English"), (beta, "beta English")):
                q = await query(tenant)
                require(q.answer == expected and q.sources == [f"{tenant}.txt"], "wrong tenant answer/source")
                require(q.metadata["citations"][0]["document_id"] == "same", "wrong citation document")
                require(q.metadata["citations"][0]["chunk_id"] == "same", "wrong citation chunk")
                require(q.metadata["tenant_id"] == tenant, "wrong citation tenant")
            legacy = await query(alpha, "fixture Persian")
            require(legacy.answer == "سند فارسی" and legacy.metadata["citations"][0]["document_id"] == "distinct", "legacy unlabelled chunk not recovered")
            require((await query(empty)).answer == "NO_CONTEXT", "empty tenant returned context")
            warm = await query(alpha)
            require(warm.answer == "alpha English" and warm.metadata.get("cached"), "expected warm alpha cache")
            beta_revision = service._index_revision_context(beta)
            require(await service.delete_documents(["same"], tenant_id=alpha) == ["same"], "delete failed")
            after = await query(alpha)
            require("alpha English" not in after.answer and not after.metadata.get("cached"), "deleted answer survived cache invalidation")
            require(all(c.get("document_id") != "same" for c in after.metadata["citations"]), "deleted citation survived")
            alpha_path = vector_root / "tenants" / alpha
            require(FAISSVectorStore(index_path=str(alpha_path), dimension=4).get_document_count() == 1, "delete not persistent")
            require(await service.reset_store(alpha), "tenant reset failed")
            require((await query(alpha)).answer == "NO_CONTEXT", "reset returned old content")
            require(FAISSVectorStore(index_path=str(alpha_path), dimension=4).get_document_count() == 0, "reset not persistent")
            require((await query(beta)).answer == "beta English", "foreign tenant changed after reset")
            require(service._index_revision_context(beta) == beta_revision, "foreign tenant revision changed")
            require(FAISSVectorStore(index_path=str(vector_root / "tenants" / beta), dimension=4).get_document_count() == 1, "foreign tenant disk changed")
        return {"status": "pass", "scope": "basic service retrieval, deterministic model doubles, actual local semantic cache/FAISS/PostgreSQL", "citations": "pass", "legacy_unlabelled_physically_isolated": "pass", "delete_reset_reopen": "pass", "warm_cache_invalidation": "pass", "foreign_reset_isolation": "pass", "config_retry": "pass", "unsupported_backend_refusal": "pass", "accounting_reconciliation": "not certified"}
    finally:
        if cache._cleanup_task is not None:
            cache._cleanup_task.cancel()
            await asyncio.gather(cache._cleanup_task, return_exceptions=True)


def interrupt_child(root: Path, ready: Path) -> None:
    from ragbot.rag.store import faiss_store as fs

    def stop_after_pending(*_args: object, **_kwargs: object) -> None:
        ready.write_text("pending write reached", encoding="utf-8")
        while True:
            time.sleep(1)

    store = fs.FAISSVectorStore(index_path=str(root), dimension=4)
    fs._write_documents_file = stop_after_pending
    asyncio.run(store.save())


def exercise_interruption(original: Path, work: Path) -> dict[str, Any]:
    """Kill only our disposable child after it reaches the pending-write boundary."""
    from ragbot.rag.exceptions import VectorStoreError
    from ragbot.rag.store.faiss_store import FAISSVectorStore

    original_hashes = hashes(original)
    failed = work / "interrupted"
    retry = work / "retry"
    ready = work / "ready"
    shutil.copytree(original, failed)
    with subprocess.Popen(
        [sys.executable, str(Path(__file__).resolve()), "--interrupt-child", str(failed), str(ready)],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    ) as proc:
        deadline = time.monotonic() + 60
        try:
            while not ready.is_file():
                require(proc.poll() is None and time.monotonic() < deadline, "child did not reach migration write boundary")
                time.sleep(0.05)
        finally:
            if proc.poll() is None:
                proc.kill()
            proc.wait(timeout=10)
        require(proc.returncode == -9, "migration child was not SIGKILLed")
    require((failed / ".faiss-write-pending").is_file(), "missing interrupted marker")
    try:
        FAISSVectorStore(index_path=str(failed), dimension=4)
    except VectorStoreError:
        pass
    else:
        raise RuntimeError("interrupted migration reopened")
    shutil.copytree(original, retry)
    reopened = FAISSVectorStore(index_path=str(retry), dimension=4)
    require(reopened.get_document_count() == 2, "original retry count")
    asyncio.run(reopened.save())
    require(FAISSVectorStore(index_path=str(retry), dimension=4).get_document_count() == 2, "retry reopen")
    require(hashes(original) == original_hashes, "source changed during interrupted migration")
    return {"status": "pass", "process_exit": -9, "interrupted_target": "refused", "fresh_copy_retry": "pass", "source_unchanged": True, "scope": "actual migration FAISS process termination; cross-store acknowledgment crash matrix separate"}


def main() -> int:
    if len(sys.argv) == 4 and sys.argv[1] == "--interrupt-child":
        interrupt_child(Path(sys.argv[2]), Path(sys.argv[3]))
        return 2
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--mode", choices=["seed", "verify", "fresh", "interrupt"], required=True)
    p.add_argument("--version", required=True)
    p.add_argument("--root", type=Path, required=True)
    p.add_argument("--vector-root", type=Path)
    p.add_argument("--private", type=Path, required=True)
    p.add_argument("--report", type=Path, required=True)
    args = p.parse_args()
    if args.mode == "interrupt":
        result = exercise_interruption(args.root / "داده" / "tenants" / TENANTS[0], args.private)
    else:
        result = asyncio.run(verify(args))
    args.report.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(f"Upgrade fixture {args.mode}: pass ({args.version})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
