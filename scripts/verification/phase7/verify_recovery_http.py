"""Verify restored candidate using the real ASGI lifespan and HTTP routes.

Only embeddings/QA are deterministic doubles. All auth, PostgreSQL, FAISS,
cache, request authorization, route and lifespan implementations are real.
No external provider call and no production network listener.
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path
from typing import Any
from unittest.mock import patch

import httpx

from ragbot.api.app import create_app
from ragbot.caching.semantic_cache import SemanticCache
from ragbot.configs.settings import settings
from ragbot.multi_tenant.tenant_auth import TenantAuth
from ragbot.multi_tenant.tenant_manager import TenantManager
from ragbot.rag.store.faiss_store import FAISSVectorStore
from ragbot.services.integration_service import IntegrationService
from ragbot.services.rag_service import RAGService


def require(condition: object, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


class FixtureEmbedder:
    model_name = "synthetic-fixed-vectors"

    async def embed_texts(self, texts: list[str]) -> list[list[float]]:
        return [[0., 1., 0., 0.] if "Persian" in t else [1., 0., 0., 0.] for t in texts]

    async def health_check(self) -> dict[str, Any]:
        vectors = await self.embed_texts(["English", "Persian"])
        successful = vectors == [[1., 0., 0., 0.], [0., 1., 0., 0.]]
        return {"status": "healthy" if successful else "unhealthy",
                "test_successful": successful}


class FixtureQA:
    async def answer(self, _question: str, *, language: str, context_docs: list[Any]) -> dict[str, str]:
        require(language in {"en", "fa"}, "unexpected language")
        return {"answer": " | ".join(d.content for d in context_docs) or "NO_CONTEXT"}

    async def health_check(self) -> dict[str, Any]:
        from types import SimpleNamespace
        results = [
            await self.answer("fixture", language="en", context_docs=[SimpleNamespace(content="fixture")]),
            await self.answer("fixture", language="fa", context_docs=[]),
        ]
        successful = results == [{"answer": "fixture"}, {"answer": "NO_CONTEXT"}]
        return {"status": "healthy" if successful else "unhealthy",
                "test_successful": successful}


async def run(root: Path, private: Path, scale_private: Path, report: Path) -> None:
    require(os.environ.get("GITHUB_ACTIONS") == "true", "Disposable runner required")
    require((root / "RECOVERY_ACTIVATED.json").is_file(), "No activation receipt")
    require(not (root / ".tenantrag-recovery-pending").exists()
            and not (root / "vectors/.tenantrag-recovery-pending").exists(), "Pending recovery")
    settings.data_dir = root
    settings.store.store_path = str(root / "vectors")
    settings.vector_db = "faiss"
    settings.enable_redis = False
    settings.database.url = os.environ["DATABASE_URL"]
    settings.multi_tenant.enabled = True
    settings.vector_store.enable_advanced_queries = False
    settings.vector_store.enable_encryption = False
    manager = TenantManager(settings)
    runtime = manager._database_runtime
    assert runtime is not None
    auth = TenantAuth(manager)
    embedder, qa = FixtureEmbedder(), FixtureQA()
    cache = SemanticCache(embedder=embedder)
    store = FAISSVectorStore(index_path=str(root / "vectors"), dimension=4)
    with patch.object(settings.multi_tenant, "enabled", False):
        rag = RAGService(loaders={"fixture": object()}, chunker=object(), embedder=embedder,
                         vector_store=store, qa_chain=qa, advanced_retriever=object(),
                         semantic_cache=cache, document_service=object())
    rag.tenant_manager = manager
    rag.tenant_auth = auth
    rag.plugin_manager = None
    integration = IntegrationService(config=settings)
    integration.components.update(rag_service=rag, vector_store=store, embedder=embedder, qa_chain=qa)
    integration._initialized = True
    application = create_app()
    application.state.integration_service = integration
    state = json.loads(private.read_text(encoding="utf-8"))
    state.update(json.loads(scale_private.read_text(encoding="utf-8")))
    results = {}
    try:
        with patch.object(rag, "get_retriever", return_value=None), patch("tiktoken.get_encoding", return_value=None):
            async with application.router.lifespan_context(application):
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=application),
                                             base_url="http://testserver") as client:
                    live = await client.get("/health/live")
                    require(live.status_code == 200 and live.json()["status"] == "alive",
                            "Actual liveness route did not report alive")
                    health = await client.get("/health")
                    require(health.status_code == 200 and health.json()["status"] == "healthy",
                            "Actual health route did not report healthy")
                    components = health.json()["components"]
                    require(all(components.get(name, {}).get("status") == "healthy"
                                for name in ("rag_service", "vector_store", "embedder", "qa_chain")),
                            "Actual required readiness probes did not pass")
                    for tenant, entry in state.items():
                        expected = ("alpha English" if tenant == "phase7-alpha" else
                                    "beta English" if tenant == "phase7-beta" else
                                    "NO_CONTEXT" if tenant == "phase7-empty" else
                                    f"{tenant} source-0000 chunk 0 / سند آزمایشی")
                        response = await client.post("/api/v1/query", json={"question":"fixture exact","top_k":1,"language":"en"},
                            headers={"X-API-Key":entry["keys"]["active"],"X-Tenant-ID":tenant})
                        require(response.status_code == 200, f"HTTP query status mismatch: {response.status_code}")
                        body = response.json()
                        require(body["answer"] == expected, "HTTP retrieval or tenant scope mismatch")
                        require(body["metadata"]["tenant_id"] == tenant, "HTTP tenant context mismatch")
                        if tenant == "phase7-empty":
                            require(not body["sources"] and not body["metadata"]["citations"], "Empty tenant leaked context")
                        else:
                            expected_id = "same" if tenant in ("phase7-alpha","phase7-beta") else "source-0000"
                            require(body["metadata"]["citations"][0]["document_id"] == expected_id,
                                    "HTTP citation identity mismatch")
                        results[tenant] = {"status":200,"scope_and_citations":"pass"}
                    for label in ("revoked","expired"):
                        denied = await client.post("/api/v1/query", json={"question":"fixture exact","top_k":1},
                            headers={"X-API-Key":state["phase7-alpha"]["keys"][label]})
                        require(denied.status_code == 401, "HTTP accepted invalid credential")
                    foreign = await client.post("/api/v1/query", json={"question":"fixture exact","top_k":1},
                        headers={"X-API-Key":state["phase7-alpha"]["keys"]["active"],"X-Tenant-ID":"phase7-beta"})
                    require(foreign.status_code == 403, "HTTP accepted cross-tenant scope")
                    anonymous = await client.post("/api/v1/query", json={"question":"fixture exact"})
                    require(anonymous.status_code == 401, "HTTP accepted anonymous query")
        require(len(results) == 10, "Incomplete tenant readiness checks")
        report.write_text(json.dumps({"status":"pass","health_status":"healthy",
            "tenant_http_queries":results,"revoked_expired_anonymous":401,"foreign_scope":403,
            "scope":"real ASGI lifespan/routes, actual PostgreSQL/FAISS/cache/auth, deterministic model doubles, no network listener"},
            indent=2)+"\n", encoding="utf-8")
    finally:
        if cache._cleanup_task is not None:
            cache._cleanup_task.cancel()
            await asyncio.gather(cache._cleanup_task, return_exceptions=True)
        await runtime.dispose()


if __name__ == "__main__":
    asyncio.run(run(*(Path(p) for p in sys.argv[1:])))
