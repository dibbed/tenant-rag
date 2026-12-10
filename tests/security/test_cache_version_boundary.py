"""Versioned requests must never consume entries with missing or obsolete labels."""
import pytest

from ragbot.caching.semantic_cache import SemanticCache
from ragbot.evaluation.runner import RAGEvaluationRunner
from ragbot.services.rag_service import RAGService

QUERY = "What is the retention limit?"


@pytest.mark.asyncio
@pytest.mark.parametrize("field", ["index_version", "embedding_model", "prompt_version", "retrieval_strategy"])
async def test_missing_requested_cache_version_is_a_miss(field: str) -> None:
    cache = SemanticCache(similarity_threshold=0.65, embedder=RAGEvaluationRunner().embedder)
    try:
        # Legacy, unlabelled entry in the non-tenant scope; index_version is absent too.
        await cache.cache_answer(QUERY, "Legacy answer", ["Legacy context"], {})
        assert await cache.get_similar_answer(QUERY) is not None
        assert await cache.get_similar_answer(QUERY, **{field: "v-new"}) is None
    finally:
        await cache.clear_cache()


@pytest.mark.asyncio
async def test_old_generation_boundary_cache_is_not_reused() -> None:
    embedder = RAGEvaluationRunner().embedder
    cache = SemanticCache(similarity_threshold=0.65, embedder=embedder)
    service = RAGService.__new__(RAGService)
    service.embedder = embedder
    service.semantic_cache = cache
    try:
        ctx = service._cache_version_context(tenant_id="tenant_a", has_retriever=True)
        old_ctx = {**ctx, "prompt_version": "v2_untrusted_boundary"}
        await cache.cache_answer(QUERY, "Old answer", ["Old context"], {},
                                 tenant_id="tenant_a", **old_ctx)
        assert await cache.get_similar_answer(QUERY, tenant_id="tenant_a", **ctx) is None
        await cache.cache_answer(QUERY, "Fresh answer", ["Fresh context"], {},
                                 tenant_id="tenant_a", **ctx)
        hit = await cache.get_similar_answer(QUERY, tenant_id="tenant_a", **ctx)
        assert hit is not None and hit.answer == "Fresh answer"
    finally:
        await cache.clear_cache()
