"""Remaining managed provider, retrieval, and aggregate admission boundaries."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import httpx
import pytest

from ragbot.configs.settings import settings
from ragbot.rag.exceptions import EmbeddingError
from ragbot.rag.qa import chain as chain_module
from ragbot.rag.qa.chain import QAChain
from ragbot.rag.retrieve.advanced_retriever import AdvancedRetriever
from ragbot.rag.retrieve.hybrid_search import HybridRetriever
from ragbot.rag.store.base import VectorDocument
from ragbot.services.rag_service import RAGService
from ragbot.utils.batch_processor import bounded_map
from ragbot.utils.runtime_admission import RuntimeCapacityError


async def test_ollama_honors_configured_url_and_transport_deadline(monkeypatch):
    monkeypatch.setattr(settings.llm, "base_url", "http://fixture.invalid:11434")
    monkeypatch.setattr(settings.llm, "timeout", .2)
    calls = []

    async def respond(request):
        calls.append(request)
        assert str(request.url) == "http://fixture.invalid:11434/api/generate"
        assert request.extensions["timeout"]["read"] == .2
        return httpx.Response(200, json={"response":"synthetic answer","done":True})

    # No actual network, even on the pre-fix SDK path.
    monkeypatch.setattr(chain_module.ollama, "generate", Mock(side_effect=RuntimeError("old SDK path")), raising=False)
    real_client = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: real_client(
        transport=httpx.MockTransport(respond), **kwargs))
    chain = QAChain(llm_provider="ollama")
    assert await chain._generate_answer("synthetic") == "synthetic answer"
    assert len(calls) == 1


async def test_ollama_elapsed_timeout_closes_owned_transport(monkeypatch):
    monkeypatch.setattr(settings.llm, "timeout", .04)
    cancelled = asyncio.Event()
    calls = 0

    async def respond(_request):
        nonlocal calls
        calls += 1
        try:
            await asyncio.sleep(10)
        finally:
            cancelled.set()

    monkeypatch.setattr(chain_module.ollama, "generate", Mock(side_effect=RuntimeError("old SDK path")), raising=False)
    real_client = httpx.AsyncClient
    clients = []

    def create(**kwargs):
        client = real_client(transport=httpx.MockTransport(respond), **kwargs)
        clients.append(client)
        return client

    monkeypatch.setattr(httpx, "AsyncClient", create)
    chain = QAChain(llm_provider="ollama")
    async with asyncio.timeout(.6):
        with pytest.raises(TimeoutError):
            await chain._generate_answer("synthetic")
    assert calls == 1
    assert cancelled.is_set()
    assert len(clients) == 1 and clients[0].is_closed


@pytest.mark.parametrize("kind", ["advanced", "hybrid"])
async def test_retrieval_rejects_nonfinite_provider_vector_before_search(kind):
    store = Mock()
    store.search = AsyncMock(return_value=SimpleNamespace(documents=[]))
    embedder = SimpleNamespace(embed_texts=AsyncMock(return_value=[[float("nan"),1.0]]))
    if kind == "advanced":
        retriever = AdvancedRetriever(store, embedder=embedder,
            enable_expansion=False, enable_hybrid=False, enable_reranking=False)
        call = retriever._basic_search("synthetic", 1)
    else:
        retriever = HybridRetriever(vector_store=store, embedder=embedder)
        call = retriever._semantic_search("synthetic", 1)
    with pytest.raises(EmbeddingError):
        await call
    store.search.assert_not_awaited()


async def test_confidence_helper_does_not_invent_scores_on_provider_failure():
    embedder = SimpleNamespace(embed_texts=AsyncMock(side_effect=RuntimeError("PRIVATE-CANARY")))
    retriever = AdvancedRetriever(Mock(), embedder=embedder,
        enable_expansion=False, enable_hybrid=False, enable_reranking=False)
    doc = VectorDocument(id="d", content="synthetic", embedding=[1.0], metadata={})
    with pytest.raises(EmbeddingError) as error:
        await retriever._calculate_confidence_scores_batch("synthetic", [doc])
    assert "PRIVATE-CANARY" not in str(error.value)
    embedder.embed_texts.assert_awaited_once()


async def test_aggregate_batch_capacity_rejects_excess_before_consuming():
    entered, release = asyncio.Event(), asyncio.Event()
    active = 0
    peak = 0

    async def mapper(item):
        nonlocal active, peak
        active += 1
        peak = max(active, peak)
        if active == 32:
            entered.set()
        try:
            await release.wait()
            return item
        finally:
            active -= 1

    batches = [asyncio.create_task(bounded_map(range(16), mapper, 16)) for _ in range(2)]
    excess = None
    consumed = []

    def items():
        consumed.append(True)
        yield 1

    try:
        await asyncio.wait_for(entered.wait(), 2)
        excess = asyncio.create_task(bounded_map(items(), mapper, 1))
        await asyncio.sleep(0)
        assert excess.done()
        with pytest.raises(RuntimeCapacityError):
            await excess
        assert consumed == []
    finally:
        release.set()
        await asyncio.gather(*batches, *([excess] if excess else []), return_exceptions=True)
    assert peak == 32 and active == 0
    assert await bounded_map([1], mapper, 1) == [1]


async def test_ingest_chunk_limit_is_enforced_before_embedding(monkeypatch):
    monkeypatch.setattr(settings.rag, "max_chunks_per_document", 2)
    service = object.__new__(RAGService)
    service.tenant_manager = None
    service._assert_mutation_access = Mock()
    service._increment_counter = Mock()
    service._trigger_plugin_hooks = AsyncMock()
    service._record_metric = Mock()
    service._begin_tenant_mutation = Mock(return_value=None)
    service._leave_tenant_mutation = Mock()
    service.document_service = SimpleNamespace(
        validate_document=AsyncMock(return_value=SimpleNamespace(is_valid=True)))
    service._load_document = AsyncMock(return_value=SimpleNamespace(text="synthetic"))
    service._chunk_document = AsyncMock(return_value=[SimpleNamespace(text="chunk")] * 3)
    service._generate_embeddings = AsyncMock(side_effect=EmbeddingError("should not run"))
    service.component_error_counts = {"loader":0,"chunker":0,"embedder":0,"vector_store":0}
    result = await service.ingest_document("synthetic", "text")
    assert not result.success
    service._generate_embeddings.assert_not_awaited()

async def test_whole_query_deadline_releases_admission(monkeypatch):
    from ragbot.services import rag_service
    monkeypatch.setattr(rag_service, "QUERY_DEADLINE_SECONDS", .05, raising=False)
    service = object.__new__(RAGService)
    entered, cancelled = asyncio.Event(), asyncio.Event()

    async def slow(*_args):
        entered.set()
        try:
            await asyncio.sleep(10)
        finally:
            cancelled.set()

    service._query_documents_admitted = slow
    task = asyncio.create_task(service.query_documents("synthetic"))
    try:
        await asyncio.wait_for(entered.wait(), 1)
        done, _ = await asyncio.wait([task], timeout=.5)
        assert task in done
        with pytest.raises(TimeoutError):
            await task
        assert cancelled.is_set()
        assert service._admission().active == 0
    finally:
        if not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


@pytest.mark.parametrize("stage", ["count", "populate"])
async def test_keyword_store_storage_fence_is_not_swallowed(stage):
    from ragbot.rag.exceptions import TenantStorageError

    store = Mock()
    store.count = Mock(return_value=1)
    store.get_all_documents = AsyncMock(return_value=[])
    if stage == "count":
        store.count.side_effect = TenantStorageError("PRIVATE-CANARY")
    else:
        store.get_all_documents.side_effect = TenantStorageError("PRIVATE-CANARY")
    embedder = SimpleNamespace(embed_texts=AsyncMock(return_value=[[1.0]]))
    retriever = HybridRetriever(vector_store=store, embedder=embedder)
    with pytest.raises(TenantStorageError):
        await retriever._keyword_search("synthetic", 1)
    assert retriever.keyword_search_enabled is True


async def test_keyword_index_failure_is_explicit_dense_only_and_recovers(monkeypatch):
    monkeypatch.setattr(settings.advanced_retrieval, "experimental_fusion", "legacy")
    doc = VectorDocument(id="d", content="synthetic", embedding=[1.0], metadata={}, score=.8)
    store = Mock()
    store.count = Mock(return_value=1)
    store.get_all_documents = AsyncMock(return_value=[doc])
    embedder = SimpleNamespace(embed_texts=AsyncMock(return_value=[[1.0]]))
    retriever = HybridRetriever(vector_store=store, embedder=embedder)
    retriever._semantic_search = AsyncMock(return_value=[doc])
    original_add = retriever.keyword_store.add_documents
    retriever.keyword_store.add_documents = AsyncMock(side_effect=RuntimeError("PRIVATE-CANARY"))
    result = await retriever.search("synthetic", top_k=1)
    assert result[0].id == "d"
    assert result[0].metadata["hybrid_breakdown"]["degraded_reason"] == "keyword_index_unavailable"
    assert "PRIVATE-CANARY" not in repr(result)
    assert retriever.keyword_search_enabled
    assert doc.metadata == {}
    retriever.keyword_store.add_documents = original_add
    result = await retriever.search("synthetic", top_k=1)
    assert "degraded_reason" not in result[0].metadata["hybrid_breakdown"]
