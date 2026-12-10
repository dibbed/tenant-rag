"""Reranker cache must not return documents from an earlier candidate set."""

from unittest.mock import AsyncMock

import pytest

from ragbot.rag.retrieve.reranker import CrossEncoderReranker
from ragbot.rag.store.base import VectorDocument


def doc(pid: str, content: str, tenant: str) -> VectorDocument:
    return VectorDocument(id=pid, content=content, embedding=[1.0], metadata={"tenant_id": tenant})


@pytest.mark.asyncio
async def test_same_query_and_count_different_candidates() -> None:
    reranker = CrossEncoderReranker(enable_model_load=False, enable_metadata_scoring=False)
    first = await reranker.rerank("retention", [doc("same", "retention 10 days", "a")], top_k=1)
    second = await reranker.rerank("retention", [doc("same", "retention 20 days", "a")], top_k=1)
    assert first[0].content == "retention 10 days"
    assert second[0].content == "retention 20 days"


@pytest.mark.asyncio
async def test_same_candidate_id_in_different_tenants() -> None:
    reranker = CrossEncoderReranker(enable_model_load=False, enable_metadata_scoring=False)
    await reranker.rerank("retention", [doc("same", "retention 10 days", "a")], top_k=1)
    second = await reranker.rerank("retention", [doc("same", "retention 20 days", "b")], top_k=1)
    assert second[0].metadata["tenant_id"] == "b"


@pytest.mark.asyncio
async def test_cached_documents_cannot_be_mutated_by_caller() -> None:
    reranker = CrossEncoderReranker(enable_model_load=False, enable_metadata_scoring=False)
    first = await reranker.rerank("retention", [doc("same", "retention 10 days", "a")], top_k=1)
    first[0].metadata["tenant_id"] = "b"
    first[0].content = "changed"
    second = await reranker.rerank("retention", [doc("same", "retention 10 days", "a")], top_k=1)
    assert second[0].metadata["tenant_id"] == "a"
    assert second[0].content == "retention 10 days"


@pytest.mark.asyncio
async def test_cache_hit_and_explicit_invalidation(monkeypatch: pytest.MonkeyPatch) -> None:
    reranker = CrossEncoderReranker(enable_model_load=False, enable_metadata_scoring=False)
    await reranker.rerank("retention", [doc("same", "retention 10 days", "a")], top_k=1)
    scorer = AsyncMock(return_value=[doc("same", "retention 10 days", "a")])
    monkeypatch.setattr(reranker, "_perform_reranking", scorer)
    await reranker.rerank("retention", [doc("same", "retention 10 days", "a")], top_k=1)
    scorer.assert_not_awaited()
    reranker.invalidate_cache()
    await reranker.rerank("retention", [doc("same", "retention 10 days", "a")], top_k=1)
    scorer.assert_awaited_once()


@pytest.mark.asyncio
async def test_inflight_cache_write_cannot_survive_invalidation(monkeypatch: pytest.MonkeyPatch) -> None:
    reranker = CrossEncoderReranker(enable_model_load=False, enable_metadata_scoring=False)

    async def scoring(query: str, documents: list[VectorDocument], top_k: int | None) -> list[VectorDocument]:
        del query, top_k
        reranker.invalidate_cache()
        return documents

    monkeypatch.setattr(reranker, "_perform_reranking", scoring)
    await reranker.rerank("retention", [doc("same", "retention 10 days", "a")], top_k=1)
    assert not reranker._rerank_cache


def test_cache_key_does_not_alias_lossy_metadata() -> None:
    reranker = CrossEncoderReranker(enable_model_load=False, enable_metadata_scoring=False)
    first = doc("same", "retention 10 days", "a")
    second = doc("same", "retention 10 days", "a")
    first.metadata["values"] = (1, 2)
    second.metadata["values"] = [1, 2]
    assert reranker._candidate_cache_key("retention", [first], 1) is None
    assert reranker._candidate_cache_key("retention", [second], 1) is not None
