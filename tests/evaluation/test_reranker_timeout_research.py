"""Bounded neural timeout: do not block the event loop or queue abandoned inference."""
import asyncio
import threading
from unittest.mock import Mock

import numpy as np
import pytest

from ragbot.rag.retrieve.reranker import CrossEncoderReranker
from ragbot.rag.store.base import VectorDocument


def docs() -> list[VectorDocument]:
    return [
        VectorDocument(id="a", content="retention", embedding=[1.0], metadata={"tenant_id": "alpha"}),
        VectorDocument(id="b", content="unrelated", embedding=[1.0], metadata={"tenant_id": "alpha"}),
    ]


@pytest.mark.asyncio
async def test_timeout_keeps_loop_live_and_does_not_dispatch_abandoned_work() -> None:
    rr = CrossEncoderReranker(enable_model_load=False, enable_metadata_scoring=False, threshold=0.0)
    rr.rerank_timeout = 0.2
    release = threading.Event()
    entered = threading.Event()

    def predict(_pairs: list[tuple[str, str]]) -> np.ndarray:
        entered.set()
        release.wait(timeout=3)
        return np.array([0.1, 0.9])

    model = Mock()
    model.predict.side_effect = predict
    rr.model = model
    rr.model_available = True
    try:
        # The old synchronous prediction blocked the loop and returned b after
        # the configured timeout instead of the original top-k fallback.
        first = await rr.rerank("retention", docs(), top_k=1)
        assert entered.is_set()
        assert first[0].id == "a"
        assert not rr._rerank_cache

        second = await rr.rerank("another query", docs(), top_k=1)
        assert second[0].id == "a"
        assert model.predict.call_count == 1
        assert not rr._rerank_cache
    finally:
        release.set()

    rr.rerank_timeout = 5
    recovered = await rr.rerank("retention", docs(), top_k=1)
    assert recovered[0].id == "b"
    assert model.predict.call_count == 2


@pytest.mark.asyncio
async def test_parallel_requests_keep_single_model_inference_per_instance() -> None:
    rr = CrossEncoderReranker(enable_model_load=False, enable_metadata_scoring=False, threshold=0.0)
    rr.rerank_timeout = 5
    active = 0
    peak = 0
    gate = threading.Lock()
    delay = threading.Event()

    def predict(_pairs: list[tuple[str, str]]) -> np.ndarray:
        nonlocal active, peak
        with gate:
            active += 1
            peak = max(peak, active)
        try:
            delay.wait(timeout=0.03)
            return np.array([0.1, 0.9])
        finally:
            with gate:
                active -= 1

    model = Mock()
    model.predict.side_effect = predict
    rr.model = model
    rr.model_available = True
    outputs = await asyncio.gather(*(rr.rerank(f"query {i}", docs(), top_k=1) for i in range(8)))
    assert all(result[0].id == "b" for result in outputs)
    assert peak == 1
    assert model.predict.call_count == 8
