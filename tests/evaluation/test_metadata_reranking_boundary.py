"""Regression checks for the metadata reranking and advanced dedup boundaries."""
import math
import threading
from unittest.mock import AsyncMock, Mock

import numpy as np
import pytest

from ragbot.rag.retrieve.advanced_retriever import AdvancedRetriever
from ragbot.rag.retrieve.reranker import CrossEncoderReranker
from ragbot.rag.store.base import VectorDocument


def docs():
    return [
        VectorDocument(id="a", content="retention", embedding=[1.0], metadata={"tenant_id": "alpha"}),
        VectorDocument(id="b", content="unrelated", embedding=[1.0], metadata={"tenant_id": "alpha"}),
    ]


def new_reranker():
    rr = CrossEncoderReranker(enable_model_load=False, enable_metadata_scoring=True, threshold=0.0)
    rr.model = Mock()
    rr.model_available = True
    rr.rerank_timeout = 0.1
    return rr


@pytest.mark.asyncio
async def test_metadata_timeout_does_not_dispatch_second_native_worker():
    rr = new_reranker()
    entered, release = threading.Event(), threading.Event()

    def predict(_pairs):
        entered.set()
        release.wait(timeout=2)
        return np.array([0.1, 0.9])

    rr.model.predict.side_effect = predict
    try:
        first = await rr.rerank_with_metadata("retention", docs())
        assert entered.is_set()
        assert [d.id for d in first] == ["a", "b"]
        second = await rr.rerank("other query", docs(), top_k=1)
        assert [d.id for d in second] == ["a"]
        assert rr.model.predict.call_count == 1
    finally:
        release.set()
    rr.rerank_timeout = 3
    recovered = await rr.rerank_with_metadata("retention", docs())
    assert recovered[0].id == "b"


@pytest.mark.asyncio
@pytest.mark.parametrize("bad", [[float("nan"), 0.9], [0.1], [[0.1], [0.9]], [0.1, float("inf")]])
async def test_metadata_scores_reject_invalid_short_batch(bad):
    rr = new_reranker()
    rr.rerank_timeout = 3
    rr.model.predict.return_value = np.array(bad)
    results = await rr.rerank_with_metadata("retention", docs())
    assert results[0].id == "a"
    assert all(math.isfinite(d.metadata["reranking"]["final_score"]) for d in results)


@pytest.mark.asyncio
async def test_advanced_dedup_keeps_distinct_content_after_identical_prefix():
    advanced = AdvancedRetriever(Mock(), enable_reranking=False, enable_hybrid=False,
                                  enable_expansion=False, tenant_id="alpha")
    advanced.enable_content_dedup = True
    a, b = docs()
    a.content = "Common policy preamble. " * 8 + "Retention: 30 days"
    b.content = "Common policy preamble. " * 8 + "Retention: 45 days"
    duplicate = VectorDocument(id="c", content=a.content, embedding=[1.0], metadata={"tenant_id": "alpha"})
    advanced._basic_search = AsyncMock(return_value=[a, b, duplicate])
    result = await advanced.retrieve("retention", top_k=3)
    assert [d.id for d in result] == ["a", "b"]
