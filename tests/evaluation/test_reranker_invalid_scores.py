"""Invalid neural outputs must be transient failures, never cached rankings."""
from unittest.mock import Mock

import numpy as np
import pytest

from ragbot.rag.retrieve.reranker import CrossEncoderReranker
from ragbot.rag.store.base import VectorDocument


@pytest.mark.asyncio
@pytest.mark.parametrize("bad", [
    [0.1],
    [0.1, 0.9, 0.3],
    [float("nan"), 0.9],
    [0.1, float("inf")],
    [[0.1], [0.9]],
])
async def test_invalid_scores_fallback_and_recover(bad: list) -> None:
    reranker = CrossEncoderReranker(enable_model_load=False, enable_metadata_scoring=False, threshold=0.0)
    model = Mock()
    model.predict.side_effect = [np.array(bad), np.array([0.1, 0.9])]
    reranker.model = model
    reranker.model_available = True

    def candidates() -> list[VectorDocument]:
        return [
            VectorDocument(id="a", content="retention", embedding=[1.0], metadata={"tenant_id": "a"}),
            VectorDocument(id="b", content="unrelated", embedding=[1.0], metadata={"tenant_id": "a"}),
        ]

    first = await reranker.rerank("retention", candidates(), top_k=1)
    assert first[0].id == "a"
    assert not reranker._rerank_cache
    second = await reranker.rerank("retention", candidates(), top_k=1)
    assert second[0].id == "b"
    assert model.predict.call_count == 2


@pytest.mark.asyncio
async def test_batch_scores_reject_misaligned_per_batch_lengths() -> None:
    reranker = CrossEncoderReranker(enable_model_load=False, enable_metadata_scoring=False, threshold=0.0)
    reranker.batch_size = 1
    model = Mock()
    model.predict.side_effect = [np.array([]), np.array([0.1, 0.9])]
    reranker.model = model
    reranker.model_available = True
    docs = [
        VectorDocument(id="a", content="retention", embedding=[1.0], metadata={"tenant_id": "a"}),
        VectorDocument(id="b", content="unrelated", embedding=[1.0], metadata={"tenant_id": "a"}),
    ]
    ranked, fallback = await reranker._perform_reranking("retention", docs, 1)
    assert fallback
    assert ranked[0].id == "a"
