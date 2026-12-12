"""Explicit experimental production fusion: fixed budget, scope, and cache identity."""
from __future__ import annotations

from unittest.mock import AsyncMock, Mock

import pytest
from pydantic import ValidationError

from ragbot.configs.settings import AdvancedRetrievalSettings, settings
from ragbot.rag.retrieve.hybrid_search import HybridRetriever
from ragbot.rag.store.base import VectorDocument
from ragbot.services.rag_service import RAGService


def doc(pid, tenant="alpha", score=0.8):
    return VectorDocument(id=pid, content=pid, embedding=[1.0], metadata={"tenant_id": tenant, "bm25_score": score}, score=score)


@pytest.mark.parametrize("method", ["rrf", "linear"])
@pytest.mark.asyncio
async def test_experimental_fusion_fixed_budget_and_scope(monkeypatch, method):
    cfg = AdvancedRetrievalSettings(experimental_fusion=method, experimental_candidate_window=2)
    monkeypatch.setattr(settings, "advanced_retrieval", cfg)
    r = HybridRetriever(Mock(), tenant_id="alpha")
    a, b = doc("a"), doc("b")
    foreign = doc("foreign", "beta")
    unlabelled = doc("legacy", None)
    r._semantic_search = AsyncMock(return_value=[a, foreign, unlabelled])
    r._keyword_search = AsyncMock(return_value=[b, a, foreign])
    out = await r.search("short", top_k=5)
    assert r._semantic_search.await_args.args[1] == 2
    assert r._keyword_search.await_args.args[1] == 2
    assert [d.id for d in out] == ["a", "b"] if method == "rrf" else [d.id for d in out] == ["b", "a"]
    assert all(0 <= d.score <= 1 for d in out)
    assert all(d.metadata["hybrid_breakdown"]["fusion_method"] == method for d in out)
    assert "hybrid_breakdown" not in a.metadata


@pytest.mark.parametrize("kwargs", [
    {"experimental_fusion": "unknown"},
    {"experimental_candidate_window": 0},
    {"experimental_candidate_window": 51},
    {"experimental_sparse_weight": float("nan")},
    {"experimental_sparse_weight": 1.1},
    {"experimental_normalization": "unknown"},
    {"experimental_fusion": "rrf", "min_hybrid_score": 0.1},
])
def test_experimental_config_rejects_invalid_values(kwargs):
    with pytest.raises(ValidationError):
        AdvancedRetrievalSettings(**kwargs)


def test_strategy_change_invalidates_semantic_cache_identity(monkeypatch):
    s = RAGService.__new__(RAGService)
    s.embedder = Mock(model_name="test")
    s.semantic_cache = None
    legacy = AdvancedRetrievalSettings()
    monkeypatch.setattr(settings, "advanced_retrieval", legacy)
    before = s._cache_version_context(tenant_id="alpha", has_retriever=True)
    assert before["retrieval_strategy"].startswith("advanced:")
    monkeypatch.setattr(settings, "advanced_retrieval", AdvancedRetrievalSettings(experimental_fusion="rrf"))
    after = s._cache_version_context(tenant_id="alpha", has_retriever=True)
    assert after["retrieval_strategy"] != before["retrieval_strategy"]
    monkeypatch.setattr(settings, "advanced_retrieval", AdvancedRetrievalSettings(experimental_fusion="rrf", experimental_candidate_window=20))
    assert s._cache_version_context(tenant_id="alpha", has_retriever=True)["retrieval_strategy"] != after["retrieval_strategy"]
