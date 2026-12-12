"""Extend the real three-tenant recovery fixture to the frozen small-scope limit.

Only synthetic documents/credentials. The existing upgrade fixture covers
the first three tenants; this adds seven, 997 source IDs and 1997 chunks.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import secrets
from pathlib import Path
from typing import Any

from sqlalchemy import text

from ragbot.configs.settings import DatabaseSettings, MultiTenantSettings, Settings
from ragbot.database.tenant_context import set_tenant_context
from ragbot.multi_tenant.models import TenantPlan, TenantTier
from ragbot.multi_tenant.tenant_auth import TenantAuth, UserRole
from ragbot.multi_tenant.tenant_manager import TenantManager
from ragbot.rag.store.base import VectorDocument
from ragbot.rag.store.faiss_store import FAISSVectorStore

COUNTS = [143] * 6 + [139]


def require(condition: object, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


def fixture(index: int) -> tuple[str, list[VectorDocument], dict[str, str]]:
    tenant = f"phase7-scale-{index}"
    docs: list[VectorDocument] = []
    sources: dict[str, str] = {}
    for i in range(COUNTS[index]):
        doc_id = f"source-{i:04d}"
        source = f"{tenant}/{doc_id}.txt"
        contents = []
        chunks = 3 if index < 3 and i == 0 else 2
        for c in range(chunks):
            content = f"{tenant} {doc_id} chunk {c} / سند آزمایشی"
            contents.append(content)
            docs.append(VectorDocument(
                id=f"{doc_id}-chunk-{c}", content=content,
                embedding=[1., 0., 0., 0.] if i == c == 0 else [0., 1., 0., 0.],
                metadata={"tenant_id": tenant, "document_id": doc_id,
                          "chunk_id": f"{doc_id}-chunk-{c}", "source": source},
            ))
        sources[source] = "\n".join(contents) + "\n"
    return tenant, docs, sources


async def run(args: argparse.Namespace) -> dict[str, Any]:
    cfg = Settings(database=DatabaseSettings(url=os.environ["DATABASE_URL"]),
                   multi_tenant=MultiTenantSettings(enabled=True, default_tier="enterprise"))
    mgr = TenantManager(cfg)
    auth = TenantAuth(mgr)
    runtime = mgr._database_runtime
    assert runtime is not None
    private: dict[str, Any] = {}
    if args.mode == "verify":
        private = json.loads(args.private.read_text(encoding="utf-8"))
    results = {}
    try:
        for index in range(len(COUNTS)):
            tenant, docs, sources = fixture(index)
            path = args.vector_root / "tenants" / tenant
            store = FAISSVectorStore(index_path=str(path), dimension=4)
            role = UserRole.ADMIN if index % 2 == 0 else UserRole.MANAGER
            if args.mode == "seed":
                created = await mgr.create_tenant(name=tenant, tenant_id=tenant,
                                                   tier=TenantTier.ENTERPRISE, plan=TenantPlan.TRIAL)
                require(created.tenant_id == tenant, "tenant creation failed")
                password = "Fixture-" + secrets.token_urlsafe(24) + "!9"
                ok, user, _ = await auth.create_user(tenant, "fixture", f"{tenant}@example.test", password, role)
                require(ok and user is not None, "user creation failed")
                assert user is not None
                keys = {}
                for label, days in (("active", 365), ("revoked", 365), ("expired", -1)):
                    ok, raw, _ = await auth.create_api_key(tenant, user.user_id, name=label, expires_days=days)
                    require(ok and raw is not None, "key creation failed")
                    keys[label] = raw
                require(await auth.revoke_api_key(tenant, keys["revoked"], revoked_by=user.user_id), "revoke failed")
                ok, _, session = await auth.authenticate_user(tenant, "fixture", password)
                require(ok and session is not None, "session creation failed")
                private[tenant] = {"keys": keys, "session": session, "role": role.value}
                for relative, content in sources.items():
                    file = args.sources / relative
                    file.parent.mkdir(parents=True, exist_ok=True)
                    with file.open("x", encoding="utf-8") as handle:
                        handle.write(content)
                    require(await mgr.reserve_tenant_usage(tenant, "document"), "quota reservation failed")
                    await mgr.finalize_tenant_usage(tenant, "document", {"size_gb": len(content.encode()) / 1e9})
                require(await store.add_documents(docs) == [d.id for d in docs], "FAISS seed mismatch")
                await store.save()
            fresh = TenantAuth(mgr)
            entry = private[tenant]
            ok, principal, _ = await fresh.authenticate_principal(entry["keys"]["active"])
            require(ok and principal is not None and principal.tenant_id == tenant
                    and principal.role == role.value, "active principal mismatch")
            require(not (await fresh.authenticate_principal(entry["keys"]["active"],
                         tenant_id="phase7-alpha"))[0], "foreign tenant accepted key")
            for label in ("revoked", "expired"):
                require(not (await fresh.authenticate_principal(entry["keys"][label]))[0],
                        "revoked or expired credential accepted")
            ok, principal, _ = await fresh.authenticate_principal(entry["session"])
            require(ok and principal is not None and principal.tenant_id == tenant, "session mismatch")
            async with runtime.session_factory.begin() as db:
                await set_tenant_context(db, tenant)
                require(await db.scalar(text("SELECT count(*) FROM tenants")) == 1, "tenant count mismatch")
                require(await db.scalar(text("SELECT count(*) FROM tenant_api_keys")) == 3, "key count mismatch")
                require(await db.scalar(text("SELECT count(*) FROM tenants WHERE tenant_id != :t"), {"t":tenant}) == 0,
                        "foreign row visible")
                require(int(await db.scalar(text("SELECT coalesce(sum(documents_count),0) FROM tenant_usage")) or 0)
                        == len(sources), "document usage mismatch")
            reopened = FAISSVectorStore(index_path=str(path), dimension=4)
            actual = {d.id: (d.content, d.metadata) for d in await reopened.get_all_documents()}
            require(actual == {d.id: (d.content, d.metadata) for d in docs}, "restored chunk identity mismatch")
            query = await reopened.search([1., 0., 0., 0.], top_k=1)
            require(query.documents[0].id == "source-0000-chunk-0"
                    and query.documents[0].metadata["tenant_id"] == tenant
                    and query.documents[0].content == docs[0].content, "retrieval or isolation mismatch")
            for relative, content in sources.items():
                require((args.sources / relative).read_text(encoding="utf-8") == content,
                        "source file mismatch")
            results[tenant] = {"source_ids": len(sources), "chunks": len(docs),
                               "auth_rls_retrieval": "pass"}
        if args.mode == "seed":
            fd = os.open(args.private, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(private, handle)
        return {"status": "pass", "tenants": results,
                "source_ids": sum(r["source_ids"] for r in results.values()),
                "chunks": sum(r["chunks"] for r in results.values())}
    finally:
        await runtime.dispose()


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--mode", choices=("seed", "verify"), required=True)
    for name in ("vector-root", "sources", "private", "report"):
        p.add_argument(f"--{name}", type=Path, required=True)
    args = p.parse_args()
    result = asyncio.run(run(args))
    assert result["source_ids"] == 997 and result["chunks"] == 1997
    args.report.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(f"Recovery scale {args.mode}: pass")


if __name__ == "__main__":
    main()
