"""Verify no raw query/provider payload in retrieval failure logging."""
from __future__ import annotations

import asyncio
import threading
from unittest.mock import AsyncMock, Mock

import numpy as np
import pytest

from ragbot.rag.exceptions import RetrievalError
from ragbot.rag.retrieve import advanced_retriever as advanced_module
from ragbot.rag.retrieve import reranker as reranker_module
from ragbot.rag.retrieve.advanced_retriever import AdvancedRetriever
from ragbot.rag.retrieve.reranker import CrossEncoderReranker
from ragbot.rag.store.base import VectorDocument


def doc(tenant="alpha"):
    return VectorDocument(id="d", content="synthetic retention", embedding=[1.0], metadata={"tenant_id": tenant})


def reranker(timeout=0.1):
    r = CrossEncoderReranker(enable_model_load=False, threshold=0.0)
    r.model = Mock()
    r.model_available = True
    r.rerank_timeout = timeout
    return r


@pytest.mark.asyncio
async def test_two_tenant_rerankers_share_bounded_native_inference():
    a, b = reranker(), reranker()
    entered, release = threading.Event(), threading.Event()

    def predict(_pairs):
        entered.set()
        release.wait(timeout=2)
        return np.array([0.9])

    a.model.predict.side_effect = predict
    b.model.predict.return_value = np.array([0.8])
    try:
        # A times out but its native inference is still running.
        await a.rerank("alpha", [doc("alpha")])
        assert entered.is_set()
        await b.rerank("beta", [doc("beta")])
        assert b.model.predict.call_count == 0
    finally:
        release.set()
    b.rerank_timeout = 3
    assert (await b.rerank("beta", [doc("beta")]))[0].metadata["tenant_id"] == "beta"
    assert b.model.predict.call_count == 1


@pytest.mark.asyncio
async def test_cancelled_waiting_tenant_never_dispatches_native_inference():
    a, b = reranker(3), reranker(3)
    entered, release = threading.Event(), threading.Event()

    def predict(_pairs):
        entered.set()
        release.wait(timeout=2)
        return np.array([0.9])

    a.model.predict.side_effect = predict
    b.model.predict.return_value = np.array([0.8])
    first = asyncio.create_task(a.rerank("alpha", [doc("alpha")]))
    second = None
    try:
        assert await asyncio.to_thread(entered.wait, .5)
        second = asyncio.create_task(b.rerank("beta", [doc("beta")]))
        await asyncio.sleep(.05)
        second.cancel()
        with pytest.raises(asyncio.CancelledError):
            await second
        assert b.model.predict.call_count == 0
    finally:
        release.set()
        await asyncio.gather(first, return_exceptions=True)
        if second is not None:
            await asyncio.gather(second, return_exceptions=True)


@pytest.mark.asyncio
async def test_advanced_search_failure_redacts_query_and_provider_message(monkeypatch):
    r = AdvancedRetriever(Mock(), enable_reranking=False, enable_hybrid=False, enable_expansion=False, tenant_id="alpha")
    logger = Mock()
    monkeypatch.setattr(advanced_module, "logger", logger)
    marker = "PRIVATE_SYNTHETIC_QUERY_MARKER"
    r._basic_search = AsyncMock(side_effect=RuntimeError(marker))
    with pytest.raises(RetrievalError) as error:
        await r.retrieve(marker)
    assert marker not in str(error.value)
    assert marker not in str(logger.mock_calls)


@pytest.mark.asyncio
async def test_rerank_failure_redacts_provider_message(monkeypatch):
    r = reranker(3)
    logger = Mock()
    monkeypatch.setattr(reranker_module, "logger", logger)
    marker = "PRIVATE_SYNTHETIC_PROVIDER_MARKER"
    r.model.predict.side_effect = RuntimeError(marker)
    await r.rerank(marker, [doc()])
    await r.rerank_with_metadata(marker, [doc()])
    assert marker not in str(logger.mock_calls)
