"""Reference-lane durable cross-store fencing (real files and FAISS).

PostgreSQL commit/kill qualification is separate. These tests inject failures
at the usage API boundary; they do not pretend a mock is actual PostgreSQL.
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import threading
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from fastapi import FastAPI

from ragbot.api.dependencies import (
    get_integration_service_dep,
    get_rag_service_dep,
    get_tenant_context,
)
from ragbot.api.routes.query import router as query_router
from ragbot.api.serving_topology import serving_owner
from ragbot.caching.semantic_cache import SemanticCache
from ragbot.configs.settings import settings
from ragbot.multi_tenant.tenant_manager import TenantManager
from ragbot.rag.exceptions import TenantStorageError, VectorStoreError
from ragbot.rag.retrieve.advanced_retriever import AdvancedRetriever
from ragbot.rag.store.factory import VectorStoreFactory
from ragbot.rag.store.faiss_store import FAISSVectorStore
from ragbot.security.maintenance_snapshot import maintenance_fence
from ragbot.security.pending_recovery import (
    prior_accounting,
    read_receipts,
    select_vectors,
)
from ragbot.security.snapshot_bundle import SnapshotError
from ragbot.services.mutation_fence import PendingMutation, assert_no_pending
from ragbot.services.rag_service import RAGService


def test_pending_marker_is_exclusive_and_survives_abandoned_writer(tmp_path):
    root = tmp_path / "data"
    root.mkdir()
    first = PendingMutation.begin(root, "alpha", "ingest")
    with pytest.raises(TenantStorageError):
        PendingMutation.begin(root, "alpha", "delete")
    other = PendingMutation.begin(root, "beta", "reset")
    other.complete()
    # Leaving a failed writer is not an implicit rollback.
    with pytest.raises(TenantStorageError):
        assert_no_pending(root)
    assert first.path.is_file()
    first.complete()
    assert_no_pending(root)


def test_linked_marker_directory_refused(tmp_path):
    root = tmp_path / "data"
    root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    try:
        (root / ".tenantrag-mutations").symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("symlink support unavailable")
    with pytest.raises(TenantStorageError):
        PendingMutation.begin(root, "alpha", "ingest")
    with pytest.raises(TenantStorageError):
        assert_no_pending(root)
    assert not list(outside.iterdir())


@pytest.fixture
def service_fixture(tmp_path, monkeypatch):
    data = tmp_path / "data"
    vector = tmp_path / "vectors"
    data.mkdir()
    vector.mkdir()
    monkeypatch.setattr(settings, "data_dir", data)
    monkeypatch.setattr(settings, "vector_db", "faiss")
    monkeypatch.setattr(settings.store, "store_path", str(vector))
    monkeypatch.setattr(settings.vector_store, "enable_encryption", False)
    shared = FAISSVectorStore(index_path=str(vector), dimension=4)
    alpha = FAISSVectorStore(index_path=str(vector / "tenants" / "alpha"), dimension=4)
    beta = FAISSVectorStore(index_path=str(vector / "tenants" / "beta"), dimension=4)
    with patch.object(settings.multi_tenant, "enabled", False):
        service = RAGService(
            loaders={"fixture": object()}, chunker=MagicMock(), embedder=MagicMock(),
            vector_store=shared, qa_chain=MagicMock(), advanced_retriever=MagicMock(),
            semantic_cache=MagicMock(), document_service=MagicMock(),
        )
    monkeypatch.setattr(settings.multi_tenant, "enabled", True)
    manager = TenantManager(settings, session_factory=object())
    manager.get_tenant = AsyncMock(return_value=SimpleNamespace(status="active"))
    manager.reserve_tenant_usage = AsyncMock(return_value=True)
    manager.finalize_tenant_usage = AsyncMock()
    manager.release_tenant_usage = AsyncMock()
    service.tenant_manager = manager
    service._tenant_vector_stores["alpha"] = alpha
    service._tenant_vector_stores["beta"] = beta
    service._trigger_plugin_hooks = AsyncMock()
    service.invalidate_tenant_caches = AsyncMock()
    service.document_service.validate_document = AsyncMock(return_value=SimpleNamespace(is_valid=True))
    doc = SimpleNamespace(text="synthetic", metadata={})
    service._load_document = AsyncMock(return_value=doc)
    service._chunk_document = AsyncMock(return_value=[doc])
    service._generate_embeddings = AsyncMock(return_value=[[1., 0., 0., 0.]])
    return service, manager, data, alpha, beta


@pytest.mark.asyncio
async def test_finalize_failure_fences_committed_vector_and_restart(service_fixture):
    service, manager, data, alpha, beta = service_fixture
    manager.finalize_tenant_usage.side_effect = RuntimeError("synthetic commit failure")
    with pytest.raises(TenantStorageError, match="recovery"):
        await service.ingest_document("synthetic", "text", tenant_id="alpha")
    assert alpha.get_document_count() == 1
    manager.release_tenant_usage.assert_not_awaited()
    with pytest.raises(TenantStorageError):
        service.get_vector_store("alpha")
    assert service.get_vector_store("beta") is beta
    with pytest.raises(TenantStorageError):
        service.get_retriever("alpha")
    with pytest.raises(TenantStorageError):
        await service.ingest_document("retry", "text", tenant_id="alpha")
    with pytest.raises(SnapshotError, match="Pending mutation"), maintenance_fence(data, data.parent / "vectors"):
        pytest.fail("dirty source was admitted to backup")
    with pytest.raises(TenantStorageError):
        await service.query_documents("fixture", tenant_id="alpha")
    with pytest.raises(TenantStorageError):
        assert_no_pending(data)
    with pytest.raises(RuntimeError, match="recovery"), serving_owner(settings):
        pytest.fail("uncertain deployment served after restart")


@pytest.mark.asyncio
async def test_success_and_safe_prewrite_failure_clear_marker(service_fixture):
    service, manager, data, alpha, _ = service_fixture
    result = await service.ingest_document("synthetic", "text", tenant_id="alpha")
    assert result.success and alpha.get_document_count() == 1
    assert_no_pending(data)
    reserved_date = manager.reserve_tenant_usage.await_args.kwargs["usage_date"]
    assert manager.finalize_tenant_usage.await_args.kwargs["usage_date"] == reserved_date
    service._load_document.side_effect = RuntimeError("synthetic validation failure")
    result = await service.ingest_document("other", "text", tenant_id="alpha")
    assert not result.success and alpha.get_document_count() == 1
    manager.release_tenant_usage.assert_awaited_once()
    assert manager.release_tenant_usage.await_args.kwargs["usage_date"] == manager.reserve_tenant_usage.await_args.kwargs["usage_date"]
    assert_no_pending(data)


@pytest.mark.asyncio
async def test_reset_and_delete_failure_remain_fenced(service_fixture):
    service, _, data, alpha, beta = service_fixture
    await service.ingest_document("synthetic", "text", tenant_id="alpha")
    ids = list(alpha.documents)
    service.invalidate_tenant_caches.side_effect = RuntimeError("synthetic cache failure")
    with pytest.raises(TenantStorageError):
        await service.delete_documents(ids, tenant_id="alpha")
    assert alpha.get_document_count() == 0
    with pytest.raises(TenantStorageError):
        assert_no_pending(data)
    assert service.get_vector_store("beta") is beta
    assert not await service.reset_store("beta")
    with pytest.raises(TenantStorageError):
        service.get_vector_store("beta")

@pytest.mark.asyncio
async def test_quota_denial_is_not_a_dirty_mutation(service_fixture):
    service, manager, data, alpha, _ = service_fixture
    manager.reserve_tenant_usage.return_value = False
    result = await service.ingest_document("synthetic", "text", tenant_id="alpha")
    assert not result.success and alpha.get_document_count() == 0
    manager.finalize_tenant_usage.assert_not_awaited()
    manager.release_tenant_usage.assert_not_awaited()
    assert_no_pending(data)

@pytest.mark.asyncio
async def test_uncertain_delete_preserves_service_prior_generation(service_fixture):
    service, _, data, alpha, _ = service_fixture
    await service.ingest_document("synthetic", "text", tenant_id="alpha")
    ids = list(alpha.documents)
    service.invalidate_tenant_caches.side_effect = RuntimeError("synthetic late failure")
    with pytest.raises(TenantStorageError):
        await service.delete_documents(ids, tenant_id="alpha")
    assert alpha.get_document_count() == 0
    journal = data / ".tenantrag-mutations"
    receipt = json.loads((journal / "alpha.json").read_text())
    assert receipt["phase"] == "prepared"
    assert receipt["prior"]["files"]
    prior = FAISSVectorStore(index_path=str(journal / "alpha.prior"), dimension=4)
    assert list(prior.documents) == ids
    assert prior.documents[ids[0]].content == "synthetic"


@pytest.mark.asyncio
async def test_mutation_id_and_tenant_metadata_are_not_user_controlled(service_fixture):
    service, _, _, alpha, _ = service_fixture
    a = await service.ingest_document("synthetic", "text", tenant_id="alpha",
                                      metadata={"document_id": "forged", "chunk_id": "forged",
                                                "tenant_id": "beta", "chunk_index": 99,
                                                "source": "synthetic display title"})
    b = await service.ingest_document("synthetic", "text", tenant_id="alpha")
    assert a.success and b.success and a.document_id != b.document_id
    assert set(alpha.documents) == {a.document_id + "_chunk_0", b.document_id + "_chunk_0"}
    assert alpha.documents[a.document_id + "_chunk_0"].metadata["source"] == "synthetic display title"
    for doc in alpha.documents.values():
        assert doc.metadata["tenant_id"] == "alpha"
        assert doc.metadata["chunk_id"] == doc.id
        assert doc.metadata["chunk_index"] == 0

@pytest.mark.asyncio
async def test_offline_selection_and_corrupt_prior_refusal(service_fixture, tmp_path):
    service, _, data, alpha, beta = service_fixture
    baseline = await service.ingest_document("synthetic", "text", tenant_id="alpha")
    await service.ingest_document("synthetic", "text", tenant_id="beta")
    service.invalidate_tenant_caches.side_effect = RuntimeError("synthetic late failure")
    with pytest.raises(TenantStorageError):
        await service.delete_documents(list(alpha.documents), tenant_id="alpha")
    receipts = read_receipts(data, ["alpha", "beta"])
    target = tmp_path / "selected"
    select_vectors(data, data.parent / "vectors", target, ["alpha", "beta"], receipts)
    reopened = FAISSVectorStore(index_path=str(target / "tenants" / "alpha"), dimension=4)
    other = FAISSVectorStore(index_path=str(target / "tenants" / "beta"), dimension=4)
    assert list(reopened.documents) == [baseline.document_id + "_chunk_0"]
    assert other.documents.keys() == beta.documents.keys()
    assert alpha.get_document_count() == 0
    (data / ".tenantrag-mutations" / "alpha.prior" / "documents.json").write_bytes(b"damage")
    with pytest.raises((SnapshotError, VectorStoreError), match="manifest|generation"):
        select_vectors(data, data.parent / "vectors", tmp_path / "corrupt", ["alpha", "beta"], receipts)


def test_accounting_reconciliation_refuses_unrecognized_state():
    receipt = {"usage_before": {"documents": 3, "storage": 0.125, "date": "2026-01-01"},
               "ingest_bytes": 1000}
    assert prior_accounting(receipt, (3, 0.125)) == (3, 0.125)
    assert prior_accounting(receipt, (4, 0.125)) == (3, 0.125)
    assert prior_accounting(receipt, (4, 0.125 + 1000 / 1e9)) == (3, 0.125)
    with pytest.raises(SnapshotError, match="Unrecognized"):
        prior_accounting(receipt, (5, 0.125))


def _prepare_query(service, alpha):
    """Use actual persisted candidates, with deterministic synthetic generation."""
    service.semantic_cache = None
    service.performance_monitor = None
    service._tenant_retrievers["alpha"] = SimpleNamespace(
        retrieve=AsyncMock(return_value=list(alpha.documents.values()))
    )
    service._generate_answer = AsyncMock(return_value="synthetic prior answer")


@pytest.mark.asyncio
async def test_api_mutation_during_analytics_rejects_old_response(service_fixture):
    service, _, _, alpha, _ = service_fixture
    assert (await service.ingest_document("synthetic", "text", tenant_id="alpha")).success
    _prepare_query(service, alpha)
    entered, release = asyncio.Event(), asyncio.Event()

    async def delayed_analytics(**_kwargs):
        entered.set()
        await release.wait()

    integration = SimpleNamespace(track_user_action=delayed_analytics)
    app = FastAPI()
    app.include_router(query_router)
    app.dependency_overrides[get_rag_service_dep] = lambda: service
    app.dependency_overrides[get_integration_service_dep] = lambda: integration
    app.dependency_overrides[get_tenant_context] = lambda: "alpha"
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        query = asyncio.create_task(client.post(
            "/api/v1/query", json={"question": "fixture", "top_k": 1}
        ))
        try:
            await asyncio.wait_for(entered.wait(), 5)
            assert await service.reset_store("alpha")
        finally:
            release.set()
        response = await asyncio.wait_for(query, 5)
    assert response.status_code == 503
    assert "synthetic prior answer" not in response.text


@pytest.mark.asyncio
async def test_query_cancellation_releases_reserved_usage(service_fixture):
    service, manager, _, alpha, _ = service_fixture
    _prepare_query(service, alpha)
    entered, release = asyncio.Event(), asyncio.Event()

    async def delayed_answer(*_args):
        entered.set()
        await release.wait()
        return "unexpected"

    service._generate_answer.side_effect = delayed_answer
    query = asyncio.create_task(service.query_documents("fixture", tenant_id="alpha"))
    try:
        await asyncio.wait_for(entered.wait(), 5)
        query.cancel()
        with pytest.raises(asyncio.CancelledError):
            await query
        manager.release_tenant_usage.assert_awaited_once_with("alpha", "query")
        manager.finalize_tenant_usage.assert_not_awaited()
    finally:
        release.set()


@pytest.mark.asyncio
async def test_cancelled_faiss_save_holds_write_permit_until_thread_exits(service_fixture, monkeypatch):
    _, _, _, alpha, _ = service_fixture
    loop = asyncio.get_running_loop()
    entered, delivered = asyncio.Event(), asyncio.Event()
    release = threading.Event()
    original = alpha._save_sync

    def controlled_save(path):
        loop.call_soon_threadsafe(entered.set)
        if not release.wait(10):
            raise RuntimeError("test barrier timed out")
        original(path)

    monkeypatch.setattr(alpha, "_save_sync", controlled_save)
    writer = asyncio.create_task(alpha.save())
    try:
        await asyncio.wait_for(entered.wait(), 5)
        writer.cancel()
        loop.call_soon(delivered.set)
        await delivered.wait()
        assert alpha.async_lock.locked()
        assert alpha._write_in_progress
        assert not writer.done()
        writer.cancel()  # A second cancellation cannot release the permit either.
        delivered.clear()
        loop.call_soon(delivered.set)
        await delivered.wait()
        assert alpha.async_lock.locked()
    finally:
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(writer, 10)
    assert not alpha.async_lock.locked()
    assert not alpha._write_in_progress
    assert alpha._persistence_failed


@pytest.mark.asyncio
async def test_active_query_keeps_store_and_retriever_pinned_at_capacity(service_fixture, monkeypatch):
    service, _, _, alpha, _ = service_fixture
    assert (await service.ingest_document("synthetic", "text", tenant_id="alpha")).success
    ids = set(alpha.documents)
    service._max_cached_tenant_stores = 1
    service._tenant_vector_stores.pop("beta")
    _prepare_query(service, alpha)
    old_retriever = service._tenant_retrievers["alpha"]
    entered, release = asyncio.Event(), asyncio.Event()

    def open_store(_provider, **kwargs):
        return FAISSVectorStore(index_path=kwargs["store_path"], dimension=4)

    monkeypatch.setattr(VectorStoreFactory, "create_store", open_store)

    async def delayed_answer(*_args):
        entered.set()
        await release.wait()
        return "synthetic prior answer"

    service._generate_answer.side_effect = delayed_answer
    query = asyncio.create_task(service.query_documents("fixture", tenant_id="alpha"))
    try:
        await asyncio.wait_for(entered.wait(), 5)
        with pytest.raises(TenantStorageError):
            service.get_vector_store("beta")
        assert service.get_vector_store("alpha") is alpha
        assert service.get_retriever("alpha") is old_retriever
        assert len(service._tenant_vector_stores) == 1
    finally:
        release.set()
        await asyncio.wait_for(query, 5)
    assert service.get_vector_store("beta") is not None
    assert "alpha" not in service._tenant_vector_stores
    assert "alpha" not in service._tenant_retrievers
    reopened = service.get_vector_store("alpha")
    assert reopened is not alpha and set(reopened.documents) == ids


@pytest.mark.asyncio
async def test_mutation_after_search_prevents_reranker_from_receiving_old_candidates(service_fixture):
    service, _, _, alpha, _ = service_fixture
    assert (await service.ingest_document("synthetic", "text", tenant_id="alpha")).success
    _prepare_query(service, alpha)
    candidates = list(alpha.documents.values())
    entered, release = asyncio.Event(), asyncio.Event()
    retriever = AdvancedRetriever(
        alpha, embedder=service.embedder, tenant_id="alpha",
        enable_reranking=False, enable_hybrid=False, enable_expansion=False,
    )
    retriever.enable_reranking = True
    reranker = SimpleNamespace(
        rerank_with_metadata=AsyncMock(return_value=candidates),
        rerank=AsyncMock(return_value=candidates),
    )
    retriever.reranker = reranker

    async def controlled_search(*_args):
        entered.set()
        await release.wait()
        return candidates

    retriever._basic_search = controlled_search
    service._tenant_retrievers["alpha"] = retriever
    query = asyncio.create_task(service.query_documents("fixture", tenant_id="alpha"))
    try:
        await asyncio.wait_for(entered.wait(), 5)
        assert await service.reset_store("alpha")
    finally:
        release.set()
    with pytest.raises(TenantStorageError):
        await asyncio.wait_for(query, 5)
    reranker.rerank_with_metadata.assert_not_awaited()
    reranker.rerank.assert_not_awaited()
    service._generate_answer.assert_not_awaited()


@pytest.mark.asyncio
async def test_mutation_during_semantic_cache_write_cannot_publish_old_entry(service_fixture, monkeypatch):
    from ragbot.caching.cache_manager import cache_manager

    service, _, _, alpha, _ = service_fixture
    assert (await service.ingest_document("synthetic", "text", tenant_id="alpha")).success
    _prepare_query(service, alpha)
    entered, release = asyncio.Event(), asyncio.Event()
    embedder = MagicMock()

    async def delayed_embedding(*_args):
        entered.set()
        await release.wait()
        return [[1., 0., 0., 0.]]

    embedder.embed_texts = delayed_embedding
    cache = SemanticCache(embedder=embedder)
    cache.get_similar_answer = AsyncMock(return_value=None)
    service.semantic_cache = cache
    service.invalidate_tenant_caches = RAGService.invalidate_tenant_caches.__get__(service)
    monkeypatch.setattr(cache_manager, "_initialized", False)
    query = asyncio.create_task(service.query_documents("fixture", top_k=1, tenant_id="alpha"))
    try:
        await asyncio.wait_for(entered.wait(), 5)
        assert await service.reset_store("alpha")
        release.set()
        with pytest.raises(TenantStorageError):
            await asyncio.wait_for(query, 5)
        assert not cache.cache
    finally:
        release.set()
        if not query.done():
            query.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await query
        if cache._cleanup_task is not None:
            cache._cleanup_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await cache._cleanup_task


@pytest.mark.asyncio
async def test_active_writer_rejects_same_tenant_but_allows_other_tenant(service_fixture):
    service, _, data, alpha, beta = service_fixture
    _prepare_query(service, alpha)
    service._tenant_retrievers["beta"] = SimpleNamespace(
        retrieve=AsyncMock(return_value=list(beta.documents.values()))
    )
    entered, release = asyncio.Event(), asyncio.Event()

    async def delayed_embedding(*_args):
        entered.set()
        await release.wait()
        return [[1., 0., 0., 0.]]

    service._generate_embeddings.side_effect = delayed_embedding
    writer = asyncio.create_task(service.ingest_document("synthetic", "text", tenant_id="alpha"))
    try:
        await asyncio.wait_for(entered.wait(), 5)
        with pytest.raises(TenantStorageError):
            await service.query_documents("fixture", tenant_id="alpha")
        with pytest.raises(TenantStorageError):
            await service.ingest_document("overlap", "text", tenant_id="alpha")
        with pytest.raises(TenantStorageError):
            await service.delete_documents(["overlap"], tenant_id="alpha")
        assert not await service.reset_store("alpha")
        result = await service.query_documents("fixture", tenant_id="beta")
        assert result.answer == "synthetic prior answer"
        assert service.get_vector_store("beta") is beta
        with pytest.raises(SnapshotError, match="Pending mutation"), maintenance_fence(data, data.parent / "vectors"):
            pytest.fail("active writer was admitted to maintenance")
    finally:
        release.set()
        outcome = await asyncio.wait_for(writer, 5)
    assert outcome.success
    assert_no_pending(data)


@pytest.mark.asyncio
async def test_mutation_during_cache_lookup_rejects_before_retrieval(service_fixture):
    service, _, _, alpha, _ = service_fixture
    _prepare_query(service, alpha)
    retriever = service._tenant_retrievers["alpha"]
    entered, release = asyncio.Event(), asyncio.Event()
    service.semantic_cache = MagicMock()

    async def delayed_lookup(*_args, **_kwargs):
        entered.set()
        await release.wait()
        return None

    service.semantic_cache.get_similar_answer = delayed_lookup
    query = asyncio.create_task(service.query_documents("fixture", tenant_id="alpha"))
    try:
        await asyncio.wait_for(entered.wait(), 5)
        assert await service.reset_store("alpha")
    finally:
        release.set()
    with pytest.raises(TenantStorageError):
        await asyncio.wait_for(query, 5)
    retriever.retrieve.assert_not_awaited()
    service._generate_answer.assert_not_awaited()


@pytest.mark.asyncio
async def test_global_reset_refuses_active_query_without_eviction(service_fixture):
    service, _, _, alpha, _ = service_fixture
    _prepare_query(service, alpha)
    entered, release = asyncio.Event(), asyncio.Event()

    async def delayed_answer(*_args):
        entered.set()
        await release.wait()
        return "synthetic prior answer"

    service._generate_answer.side_effect = delayed_answer
    query = asyncio.create_task(service.query_documents("fixture", tenant_id="alpha"))
    try:
        await asyncio.wait_for(entered.wait(), 5)
        assert not await service.reset_store(None)
        assert service.get_vector_store("alpha") is alpha
    finally:
        release.set()
        result = await asyncio.wait_for(query, 5)
    assert result.answer == "synthetic prior answer"
    assert await service.reset_store(None)


@pytest.mark.asyncio
async def test_global_reset_refuses_new_work_until_completion(service_fixture, monkeypatch):
    service, _, _, alpha, _ = service_fixture
    _prepare_query(service, alpha)
    entered, release = asyncio.Event(), asyncio.Event()
    original = service.vector_store.clear

    async def controlled_clear():
        entered.set()
        await release.wait()
        await original()

    monkeypatch.setattr(service.vector_store, "clear", controlled_clear)
    reset = asyncio.create_task(service.reset_store(None))
    try:
        await asyncio.wait_for(entered.wait(), 5)
        with pytest.raises(TenantStorageError):
            await service.query_documents("fixture", tenant_id="alpha")
        with pytest.raises(TenantStorageError):
            await service.ingest_document("fixture", "text", tenant_id="alpha")
        assert not await service.reset_store(None)
    finally:
        release.set()
        assert await asyncio.wait_for(reset, 5)


@pytest.mark.asyncio
async def test_cancelled_ingest_keeps_dirty_marker_and_no_ack(service_fixture, monkeypatch):
    service, manager, data, alpha, beta = service_fixture
    loop = asyncio.get_running_loop()
    entered = asyncio.Event()
    release = threading.Event()
    original = alpha._save_sync

    def controlled_save(path):
        loop.call_soon_threadsafe(entered.set)
        if not release.wait(10):
            raise RuntimeError("test barrier timed out")
        original(path)

    monkeypatch.setattr(alpha, "_save_sync", controlled_save)
    writer = asyncio.create_task(service.ingest_document("synthetic", "text", tenant_id="alpha"))
    try:
        await asyncio.wait_for(entered.wait(), 5)
        writer.cancel()
        assert (data / ".tenantrag-mutations" / "alpha.json").is_file()
        with pytest.raises(TenantStorageError):
            service.get_vector_store("alpha")
        assert service.get_vector_store("beta") is beta
    finally:
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(writer, 10)
    manager.finalize_tenant_usage.assert_not_awaited()
    manager.release_tenant_usage.assert_not_awaited()
    assert not service._mutation_owners
    assert not alpha.async_lock.locked()
    with pytest.raises(TenantStorageError):
        service.get_vector_store("alpha")


@pytest.mark.asyncio
async def test_local_semantic_invalidation_failure_leaves_tenant_dirty(service_fixture, monkeypatch):
    from ragbot.caching.cache_manager import cache_manager

    service, _, data, alpha, beta = service_fixture
    await service.ingest_document("synthetic", "text", tenant_id="alpha")
    service.semantic_cache.clear_cache = AsyncMock(side_effect=RuntimeError("local invalidation failed"))
    service.invalidate_tenant_caches = RAGService.invalidate_tenant_caches.__get__(service)
    monkeypatch.setattr(cache_manager, "_initialized", False)
    assert not await service.reset_store("alpha")
    assert alpha.get_document_count() == 0
    with pytest.raises(TenantStorageError):
        assert_no_pending(data)
    with pytest.raises(TenantStorageError):
        await service.query_documents("fixture", tenant_id="alpha")
    assert service.get_vector_store("beta") is beta


@pytest.mark.asyncio
async def test_rejected_reset_does_not_clear_route_caches(monkeypatch):
    from fastapi import HTTPException

    from ragbot.api.routes import documents

    service = SimpleNamespace(reset_store=AsyncMock(return_value=False))
    shared_cache = SimpleNamespace(clear=AsyncMock(), clear_semantic_cache=AsyncMock(),
                                   clear_tenant_cache=AsyncMock(), initialize=AsyncMock())
    integration = SimpleNamespace(components={"cache": shared_cache})
    monkeypatch.setattr(documents, "cache_manager", shared_cache)
    for tenant in (None, "alpha"):
        with pytest.raises(HTTPException) as exc:
            await documents.reset_store(service, integration, tenant, None)
        assert exc.value.status_code == 500
    shared_cache.clear.assert_not_awaited()
    shared_cache.clear_semantic_cache.assert_not_awaited()
    shared_cache.clear_tenant_cache.assert_not_awaited()
    shared_cache.initialize.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("clear_failure", [True, False], ids=["dirty-fence", "no-op-clear-aba"])
async def test_semantic_invalidation_cannot_reuse_prior_generation(service_fixture, monkeypatch, clear_failure):
    from ragbot.caching.cache_manager import cache_manager

    service, _, data, alpha, beta = service_fixture
    assert (await service.ingest_document("synthetic", "text", tenant_id="alpha")).success
    assert (await service.ingest_document("synthetic", "text", tenant_id="beta")).success
    _prepare_query(service, alpha)
    service._tenant_retrievers["beta"] = SimpleNamespace(
        retrieve=AsyncMock(return_value=list(beta.documents.values()))
    )
    embedder = MagicMock()
    embedder.embed_texts = AsyncMock(return_value=[[1., 0., 0., 0.]])
    cache = SemanticCache(embedder=embedder)
    service.semantic_cache = cache
    monkeypatch.setattr(cache_manager, "_initialized", False)
    monkeypatch.setattr(settings, "enable_redis", False)
    service.invalidate_tenant_caches = RAGService.invalidate_tenant_caches.__get__(service)
    try:
        for tenant in ("alpha", "beta"):
            await cache.cache_answer(
                "fixture", f"prior {tenant}", ["synthetic"], {},
                confidence_score=1.0, tenant_id=tenant,
                **service._cache_version_context(tenant_id=tenant, has_retriever=True),
            )
        old_revision = service._index_revision_context("alpha")
        beta_revision = service._index_revision_context("beta")
        assert (await service.query_documents("fixture", tenant_id="alpha")).answer == "prior alpha"
        if clear_failure:
            # Explicit failure must never ACK: the durable dirty fence rejects
            # even a known-good prior cache entry while beta remains available.
            monkeypatch.setattr(cache, "clear_cache", AsyncMock(side_effect=RuntimeError("synthetic clear failure")))
            with pytest.raises(TenantStorageError, match="recovery"):
                await service.delete_documents(list(alpha.documents), tenant_id="alpha")
            assert not alpha.documents
            assert len(cache.cache) == 2
            with pytest.raises(TenantStorageError):
                assert_no_pending(data)
            with pytest.raises(TenantStorageError):
                await service.query_documents("fixture", tenant_id="alpha")
            assert service._index_revision_context("beta") == beta_revision
            assert (await service.query_documents("fixture", tenant_id="beta")).answer == "prior beta"
            return

        # A cache implementation that returns success without deleting or
        # advancing its own epoch cannot defeat the service revision fence.
        monkeypatch.setattr(cache, "clear_cache", AsyncMock(return_value=None))
        assert await service.delete_documents(list(alpha.documents), tenant_id="alpha")
        intermediate_revision = service._index_revision_context("alpha")
        assert (await service.ingest_document("replacement", "text", tenant_id="alpha")).success
        assert old_revision[1] < intermediate_revision[1] < service._index_revision_context("alpha")[1]
        assert service._index_revision_context("beta") == beta_revision
        assert len(alpha.documents) == 1  # Same cardinality, different generation.
        assert_no_pending(data)
        service._tenant_retrievers["alpha"].retrieve.return_value = list(alpha.documents.values())
        service._generate_answer.return_value = "fresh alpha"
        assert (await service.query_documents("fixture", top_k=1, tenant_id="alpha")).answer == "fresh alpha"
        assert (await service.query_documents("fixture", tenant_id="beta")).answer == "prior beta"
    finally:
        if cache._cleanup_task is not None:
            cache._cleanup_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await cache._cleanup_task


@pytest.mark.asyncio
async def test_global_reset_refuses_active_writer_and_preserves_tenant_generations(service_fixture):
    service, _, _, alpha, beta = service_fixture
    assert (await service.ingest_document("synthetic", "text", tenant_id="beta")).success
    beta_ids = set(beta.documents)
    entered, release = asyncio.Event(), asyncio.Event()

    async def delayed_embedding(*_args):
        entered.set()
        await release.wait()
        return [[1., 0., 0., 0.]]

    service._generate_embeddings.side_effect = delayed_embedding
    writer = asyncio.create_task(service.ingest_document("synthetic", "text", tenant_id="alpha"))
    try:
        await asyncio.wait_for(entered.wait(), 5)
        assert not await service.reset_store(None)
        assert service.get_vector_store("beta") is beta
    finally:
        release.set()
        assert (await asyncio.wait_for(writer, 5)).success
    alpha_ids = set(alpha.documents)
    assert await service.reset_store(None)
    # Global reset clears the default store and derived caches, not tenant data.
    assert set(FAISSVectorStore(index_path=str(alpha.index_path), dimension=4).documents) == alpha_ids
    assert set(FAISSVectorStore(index_path=str(beta.index_path), dimension=4).documents) == beta_ids
    assert not service._active_mutations
    assert not service._global_reset_in_progress
