"""Actual local FAISS/Chroma/Qdrant stores through the tenant service factory."""
from __future__ import annotations

import asyncio
import os
import uuid
from collections import OrderedDict
from contextlib import closing
from typing import TYPE_CHECKING
from unittest.mock import AsyncMock

import pytest

from ragbot.configs.settings import settings
from ragbot.rag.retrieve.advanced_retriever import AdvancedRetriever
from ragbot.rag.store.base import VectorDocument
from ragbot.services.rag_service import RAGService

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.integration
SERVER_URL = os.getenv("TEST_QDRANT_URL", "")


@pytest.mark.asyncio
@pytest.mark.parametrize("backend,dependency", [("faiss", "faiss"), ("chromadb", "chromadb"), ("qdrant", "qdrant_client"), ("qdrant_server", "qdrant_client")])
async def test_tenant_backend_same_ids_concurrent_search_delete_and_reset(backend, dependency, tmp_path: Path, monkeypatch):
    if backend == "chromadb":
        pytest.skip("Phase 7: Chroma backend excluded by accepted support contract; historical test retained")
    pytest.importorskip(dependency)
    monkeypatch.setattr(settings.multi_tenant, "enabled", True)
    remote = backend == "qdrant_server"
    if remote:
        if not SERVER_URL:
            pytest.skip("TEST_QDRANT_URL required for disposable server test")
        from qdrant_client import QdrantClient

        with closing(QdrantClient(url=SERVER_URL, timeout=2)) as probe:
            for attempt in range(20):
                try:
                    probe.get_collections()
                    break
                except Exception:
                    if attempt == 19:
                        raise
                    await asyncio.sleep(.5)
    monkeypatch.setattr(settings, "vector_db", "qdrant" if remote else backend)
    monkeypatch.setattr(settings.store, "store_path", str(tmp_path / "faiss"))
    monkeypatch.setattr(settings.store, "chroma_persist_directory", str(tmp_path / "chroma"))
    monkeypatch.setattr(settings.store, "qdrant_path", None if remote else str(tmp_path / "qdrant"))
    if remote:
        monkeypatch.setattr(settings.store, "qdrant_url", SERVER_URL)
    monkeypatch.setattr(settings.store, "qdrant_vector_size", 384)
    service = RAGService.__new__(RAGService)
    service.vector_store = None
    service.semantic_cache = None
    service.cache = None
    service.advanced_retriever = None
    service._tenant_vector_stores = OrderedDict()
    service._tenant_retrievers = OrderedDict()
    service._max_cached_tenant_stores = 8
    namespace = "rr_" + uuid.uuid4().hex
    tenant_a, tenant_b = namespace + "_a", namespace + "_b"
    alpha = service.get_vector_store(tenant_a)
    beta = service.get_vector_store(tenant_b)
    assert alpha is not None and beta is not None and alpha is not beta
    vec = [1.0] + [0.0] * 383

    def doc(t, did):
        return VectorDocument(id=did, content=f"Retention policy {t} {did}", embedding=vec,
                              metadata={"tenant_id": t, "source": "same.txt"})

    await asyncio.gather(alpha.add_documents([doc(tenant_a, "same"), doc(tenant_a, "alpha_only")]),
                         beta.add_documents([doc(tenant_b, "same"), doc(tenant_b, "beta_only")]))
    await asyncio.gather(alpha.save(), beta.save())

    embedder = AsyncMock()
    embedder.embed_texts.return_value = [vec]
    async def verify(tenant, store):
        retriever = AdvancedRetriever(store, embedder=embedder, enable_reranking=False,
                                      enable_hybrid=False, enable_expansion=False, tenant_id=tenant)
        result = await retriever.retrieve("retention policy", top_k=5)
        assert result
        assert all(d.metadata["tenant_id"] == tenant for d in result)
        assert all(tenant in d.content for d in result)
        return {d.id for d in result}

    reopened = None
    try:
        results = await asyncio.gather(*(verify(tenant_a if i % 2 == 0 else tenant_b,
                                                alpha if i % 2 == 0 else beta) for i in range(12)))
        assert all(r == ({"same", "alpha_only"} if i % 2 == 0 else {"same", "beta_only"})
                   for i, r in enumerate(results))
        await alpha.delete_documents(["same", "beta_only"])
        assert await verify(tenant_a, alpha) == {"alpha_only"}
        assert await verify(tenant_b, beta) == {"same", "beta_only"}
        await alpha.save()
        # Clear via actual service reset. Reopen to check durable state, not just memory.
        assert await service.reset_store(tenant_a)
        if backend.startswith("qdrant"):
            alpha.client.close()
        reopened = service.get_vector_store(tenant_a)
        assert reopened is not None
        assert not (await reopened.search(vec, top_k=5)).documents
        assert await verify(tenant_b, beta) == {"same", "beta_only"}
    finally:
        if backend.startswith("qdrant"):
            if remote:
                from qdrant_client import QdrantClient

                with closing(QdrantClient(url=SERVER_URL, timeout=5)) as cleanup:
                    for tenant in (tenant_a, tenant_b):
                        cleanup.delete_collection(f"tenant_{tenant}")
            alpha.client.close()
            beta.client.close()
            if reopened is not None:
                reopened.client.close()
