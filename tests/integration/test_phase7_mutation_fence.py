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
            # Seed through the live service, so even the older mutation
            # regression uses a genuine versioned citation snapshot.
            service._generate_answer.return_value = f"prior {tenant}"
            assert (await service.query_documents("fixture", top_k=1, tenant_id=tenant)).answer == f"prior {tenant}"
        assert len(cache.cache) == 2
        old_revision = service._index_revision_context("alpha")
        beta_revision = service._index_revision_context("beta")
        assert (await service.query_documents("fixture", top_k=1, tenant_id="alpha")).metadata["cached"] is True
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
                await service.query_documents("fixture", top_k=1, tenant_id="alpha")
            assert service._index_revision_context("beta") == beta_revision
            assert (await service.query_documents("fixture", top_k=1, tenant_id="beta")).answer == "prior beta"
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
        assert (await service.query_documents("fixture", top_k=1, tenant_id="beta")).answer == "prior beta"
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

async def _prepare_cache_contract(service_fixture, monkeypatch):
    service, _, _, alpha, _ = service_fixture
    assert (await service.ingest_document(
        "synthetic", "text", metadata={"source": "fixture.pdf", "page": 2}, tenant_id="alpha"
    )).success
    _prepare_query(service, alpha)
    embedder = MagicMock()
    embedder.embed_texts = AsyncMock(return_value=[[1., 0., 0., 0.]])
    cache = SemanticCache(embedder=embedder)
    service.semantic_cache = cache
    monkeypatch.setattr(settings, "enable_redis", False)
    return service, cache


@pytest.mark.asyncio
async def test_cache_hit_preserves_response_grounding(service_fixture, monkeypatch):
    service, cache = await _prepare_cache_contract(service_fixture, monkeypatch)
    try:
        first = await service.query_documents("fixture", top_k=1, tenant_id="alpha")
        second = await service.query_documents("fixture", top_k=1, tenant_id="alpha")
        assert service._generate_answer.await_count == 1
        assert second.metadata["cached"] is True
        assert second.sources == first.sources == ["fixture.pdf"]
        assert second.retrieved_chunks == first.retrieved_chunks
        assert second.metadata["citations"] == first.metadata["citations"]
        assert second.metadata["references"] == first.metadata["references"]
        assert second.metadata["citations"][0]["document_id"]
        assert second.metadata["tenant_id"] == "alpha"
    finally:
        if cache._cleanup_task is not None:
            cache._cleanup_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await cache._cleanup_task


@pytest.mark.asyncio
@pytest.mark.parametrize("changed", ["language", "top_k", "threshold", "model", "retrieval", "history"])
async def test_cache_answer_request_identity(service_fixture, monkeypatch, changed):
    service, cache = await _prepare_cache_contract(service_fixture, monkeypatch)
    question = "Which policy document gives the required retention duration for customer records?"
    kwargs = {"lang": "en", "top_k": 1, "similarity_threshold": 0.1, "tenant_id": "alpha"}
    try:
        first = await service.query_documents(question, **kwargs)
        assert first.answer == "synthetic prior answer"
        assert len(cache.cache) == 1
        if changed == "language":
            kwargs["lang"] = "fa"
        elif changed == "top_k":
            kwargs["top_k"] = 2
        elif changed == "threshold":
            kwargs["similarity_threshold"] = 0.9
        elif changed == "model":
            monkeypatch.setattr(settings.llm, "model", "synthetic-other-model")
        elif changed == "retrieval":
            monkeypatch.setattr(settings.retrieve, "hybrid_default_alpha", 0.13)
        else:
            kwargs["conversation_history"] = [{"role": "user", "content": "Previous user context"}]
            assert service._contextualize_retrieval_query(question, kwargs["conversation_history"]) == question
        service._generate_answer.return_value = "fresh answer"
        result = await service.query_documents(question, **kwargs)
        assert result.answer == "fresh answer"
        assert service._generate_answer.await_count == 2
    finally:
        if cache._cleanup_task is not None:
            cache._cleanup_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await cache._cleanup_task


@pytest.mark.asyncio
async def test_semantic_cache_defensive_copy_and_bounded_embeddings():
    embedder = MagicMock()
    embedder.embed_texts = AsyncMock(return_value=[[1., 0., 0., 0.]])
    cache = SemanticCache(max_size=3, embedder=embedder)
    context = ["original"]
    metadata = {"sources": ["fixture.pdf"]}
    try:
        await cache.cache_answer("first", "answer", context, metadata, tenant_id="alpha")
        context.append("changed")
        metadata["sources"].append("changed")
        hit = await cache.get_similar_answer("first", tenant_id="alpha")
        assert hit.context == ["original"]
        assert hit.metadata == {"sources": ["fixture.pdf"]}
        hit.context.append("changed after read")
        hit.metadata["sources"].append("changed after read")
        again = await cache.get_similar_answer("first", tenant_id="alpha")
        assert again.context == ["original"]
        assert again.metadata == {"sources": ["fixture.pdf"]}
        for i in range(20):
            await cache.get_similar_answer(f"unique query {i}", tenant_id="alpha")
        assert len(cache.embedding_cache) <= cache.max_size
    finally:
        if cache._cleanup_task is not None:
            cache._cleanup_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await cache._cleanup_task


@pytest.mark.asyncio
async def test_semantic_cache_key_is_unambiguous():
    cache = SemanticCache()
    try:
        first = cache._generate_cache_key("query", [1.0], tenant_id="alpha", index_version="a|b", embedding_model="c")
        second = cache._generate_cache_key("query", [1.0], tenant_id="alpha", index_version="a", embedding_model="b|c")
        assert first != second
    finally:
        if cache._cleanup_task is not None:
            cache._cleanup_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await cache._cleanup_task

@pytest.mark.asyncio
async def test_live_cache_does_not_infer_equivalence_from_embedding_alone(service_fixture, monkeypatch):
    service, cache = await _prepare_cache_contract(service_fixture, monkeypatch)
    try:
        # The synthetic embedder produces the same vector; neither question
        # contains a distinct numeric/date/negation fact signature.
        await service.query_documents("fixture", top_k=1, tenant_id="alpha")
        service._generate_answer.return_value = "fresh answer"
        result = await service.query_documents("unrelated", top_k=1, tenant_id="alpha")
        assert result.answer == "fresh answer"
        assert service._generate_answer.await_count == 2
    finally:
        if cache._cleanup_task is not None:
            cache._cleanup_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await cache._cleanup_task


@pytest.mark.asyncio
@pytest.mark.parametrize("corruption", ["tenant", "source_shape", "missing_schema"])
async def test_live_cache_rejects_malformed_or_wrong_tenant_snapshot(service_fixture, monkeypatch, corruption):
    service, cache = await _prepare_cache_contract(service_fixture, monkeypatch)
    try:
        await service.query_documents("fixture", top_k=1, tenant_id="alpha")
        entry = next(iter(cache.cache.values()))
        if corruption == "tenant":
            entry.tenant_id = "beta"
        elif corruption == "source_shape":
            entry.metadata["sources"] = "not a source list"
        else:
            entry.metadata.pop("response_schema", None)
        service._generate_answer.return_value = "fresh answer"
        result = await service.query_documents("fixture", top_k=1, tenant_id="alpha")
        assert result.answer == "fresh answer"
        assert service._generate_answer.await_count == 2
    finally:
        if cache._cleanup_task is not None:
            cache._cleanup_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await cache._cleanup_task


@pytest.mark.asyncio
async def test_memory_cache_defensive_copy():
    from ragbot.caching.memory_cache import MemoryCache

    cache = MemoryCache(max_size=3)
    payload = {"sources": ["fixture.pdf"]}
    try:
        assert await cache.set("synthetic-key", payload)
        payload["sources"].append("changed after write")
        hit = await cache.get("synthetic-key")
        assert hit == {"sources": ["fixture.pdf"]}
        hit["sources"].append("changed after read")
        assert await cache.get("synthetic-key") == {"sources": ["fixture.pdf"]}
    finally:
        await cache.close()


@pytest.mark.asyncio
async def test_semantic_embedding_cache_bound_even_without_answer_hits():
    embedder = MagicMock()
    embedder.embed_texts = AsyncMock(return_value=[[1., 0., 0., 0.]])
    cache = SemanticCache(max_size=3, embedder=embedder)
    try:
        for i in range(20):
            assert await cache.get_similar_answer(f"unique query {i}", tenant_id="alpha") is None
        assert len(cache.embedding_cache) <= cache.max_size
    finally:
        if cache._cleanup_task is not None:
            cache._cleanup_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await cache._cleanup_task

@pytest.mark.asyncio
async def test_cache_manager_cancellation_releases_partial_backends(monkeypatch):
    import importlib

    from ragbot.caching.cache_manager import CacheConfig, CacheManager
    from ragbot.caching.memory_cache import MemoryCache
    from ragbot.caching.redis_cache import RedisCache

    module = importlib.import_module("ragbot.caching.cache_manager")
    monkeypatch.setattr(settings, "enable_redis", True)
    entered, release = asyncio.Event(), asyncio.Event()
    memory_backends, redis_backends = [], []

    def memory_factory(*args, **kwargs):
        backend = MemoryCache(*args, **kwargs)
        memory_backends.append(backend)
        return backend

    async def blocked_ping():
        entered.set()
        await release.wait()
        return True

    def redis_factory(*args, **kwargs):
        backend = RedisCache(*args, **kwargs)
        backend.ping = blocked_ping if not redis_backends else AsyncMock(return_value=True)
        backend.close = AsyncMock(wraps=backend.close)
        redis_backends.append(backend)
        return backend

    monkeypatch.setattr(module, "MemoryCache", memory_factory)
    monkeypatch.setattr(module, "RedisCache", redis_factory)
    manager = CacheManager(CacheConfig(semantic_enabled=False))
    startup = asyncio.create_task(manager.initialize())
    try:
        await asyncio.wait_for(entered.wait(), 5)
        startup.cancel()
        with pytest.raises(asyncio.CancelledError):
            await startup
        assert not manager._initialized
        assert manager._l1_cache is None and manager._l2_cache is None
        assert memory_backends[0]._cleanup_task.done()
        redis_backends[0].close.assert_awaited_once()
        await manager.initialize()
        assert manager._initialized and manager._l2_cache is redis_backends[1]
    finally:
        release.set()
        await manager.close()
        for backend in memory_backends:
            await backend.close()
        for backend in redis_backends:
            await backend.close()


@pytest.mark.asyncio
async def test_cache_manager_failed_ping_closes_unpublished_client(monkeypatch):
    import importlib

    from ragbot.caching.cache_manager import CacheConfig, CacheManager
    from ragbot.caching.redis_cache import RedisCache

    module = importlib.import_module("ragbot.caching.cache_manager")
    monkeypatch.setattr(settings, "enable_redis", True)
    candidate = RedisCache()
    candidate.ping = AsyncMock(return_value=False)
    candidate.close = AsyncMock(wraps=candidate.close)
    monkeypatch.setattr(module, "RedisCache", lambda **_kwargs: candidate)
    manager = CacheManager(CacheConfig(l1_enabled=False, semantic_enabled=False))
    try:
        await manager.initialize()
        assert manager._initialized and manager._l2_cache is None
        candidate.close.assert_awaited_once()
    finally:
        await manager.close()
        await candidate.close()


@pytest.mark.asyncio
async def test_cache_manager_close_stops_semantic_cleanup(monkeypatch):
    from ragbot.caching.cache_manager import CacheConfig, CacheManager

    monkeypatch.setattr(settings.semantic_cache, "enable_semantic_cache", True)
    manager = CacheManager(CacheConfig(l1_enabled=False, l2_enabled=False))
    await manager.initialize()
    cache = manager._semantic_cache
    assert cache is not None
    task = cache._cleanup_task
    assert task is not None
    try:
        await manager.close()
        assert task.done()
        assert manager._semantic_cache is None
    finally:
        if not task.done():
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task


@pytest.mark.asyncio
async def test_adaptive_cache_bookkeeping_stays_bounded():
    from ragbot.caching.adaptive_cache import AdaptiveCache

    embedder = MagicMock()
    embedder.embed_texts = AsyncMock(return_value=[[1., 0., 0., 0.]])
    cache = AdaptiveCache(max_size=3, embedder=embedder, eviction_strategy="adaptive")
    try:
        for i in range(12):
            await cache.cache_answer(f"unique {i}", "answer", [], {}, tenant_id="alpha")
        for _ in range(12):
            await cache.cache_answer("repeat", "answer", [], {}, tenant_id="alpha")
        assert len(cache.cache) <= 3
        assert len(cache.access_patterns) <= 3
        assert len(cache.temporal_patterns) <= 3
        assert len(cache.quality_scores) <= 3
        assert len(cache.eviction_history) <= 3
        assert len(cache.temporal_patterns["repeat"]) <= 3
        assert len(cache._key_bucket) == len(cache.cache)
        await cache.clear_cache("alpha")
        assert not cache.access_patterns and not cache.temporal_patterns and not cache.quality_scores
    finally:
        if cache._cleanup_task is not None:
            cache._cleanup_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await cache._cleanup_task


@pytest.mark.asyncio
async def test_semantic_cache_bounded_epochs_do_not_reuse_prior_revision():
    cache = SemanticCache(max_size=2)
    try:
        old_alpha = cache.bump_index_version("alpha")
        cache.bump_index_version("beta")
        cache.bump_index_version("gamma")
        assert len(cache._tenant_epochs) <= 2
        assert cache.get_index_version("alpha") != old_alpha
        old_unseen = cache.get_index_version("unseen")
        cache.bump_index_version()
        assert cache.get_index_version("unseen") != old_unseen
    finally:
        if cache._cleanup_task is not None:
            cache._cleanup_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await cache._cleanup_task


@pytest.mark.asyncio
async def test_exact_cache_helper_has_unambiguous_identity_and_payload(monkeypatch):
    from ragbot.caching.cache_manager import CacheConfig, CacheManager

    monkeypatch.setattr(settings, "enable_redis", False)
    manager = CacheManager(CacheConfig(semantic_enabled=False, l2_enabled=False))
    manager.query_cache_enabled = True
    try:
        one = manager._build_query_cache_key("q", "en", "p|top_k=1", tenant_id="alpha")
        two = manager._build_query_cache_key("q", "en", "p", top_k=1, tenant_id="alpha")
        assert one != two
        await manager.initialize()
        assert await manager._l1_cache.set(two, ["malformed payload"])
        assert await manager.get_cached_query_result("q", "en", "p", top_k=1, tenant_id="alpha") is None
    finally:
        await manager.close()


def test_redis_envelope_rejects_boolean_version():
    from ragbot.caching.redis_cache import RedisCache

    cache = RedisCache()
    with pytest.raises(ValueError):
        cache._deserialize(b'{"version":true,"value":{"answer":"synthetic"}}')


@pytest.mark.asyncio
@pytest.mark.parametrize("tenant", [None, "alpha"], ids=["global", "tenant"])
async def test_reset_reports_incomplete_cache_invalidation(monkeypatch, tenant):
    from ragbot.api.routes import documents

    service = SimpleNamespace(reset_store=AsyncMock(return_value=True))
    shared_cache = SimpleNamespace(
        clear=AsyncMock(return_value=False),
        clear_semantic_cache=AsyncMock(return_value=True),
        clear_tenant_cache=AsyncMock(return_value=False),
        initialize=AsyncMock(),
    )
    integration = SimpleNamespace(components={})
    monkeypatch.setattr(documents, "cache_manager", shared_cache)
    response = await documents.reset_store(service, integration, tenant, None)
    assert response.success is True
    assert response.cache_cleared is False

@pytest.mark.asyncio
async def test_http_cache_and_empty_context_response_contract(service_fixture, monkeypatch):
    """Actual service/cache and persisted fixtures; deterministic generator, no live auth."""
    service, cache = await _prepare_cache_contract(service_fixture, monkeypatch)
    app = FastAPI()
    app.include_router(query_router)
    app.dependency_overrides[get_rag_service_dep] = lambda: service
    app.dependency_overrides[get_integration_service_dep] = lambda: SimpleNamespace(
        track_user_action=AsyncMock()
    )
    app.dependency_overrides[get_tenant_context] = lambda: "alpha"
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            payload = {"question": "fixture", "language": "en", "top_k": 1}
            first = await client.post("/api/v1/query", json=payload)
            second = await client.post("/api/v1/query", json=payload)
            assert first.status_code == second.status_code == 200
            miss, hit = first.json(), second.json()
            assert first.headers["content-type"].startswith("application/json")
            assert service._generate_answer.await_count == 1
            assert hit["metadata"]["cached"] is True
            assert not miss["metadata"].get("cached", False)
            for key in ("answer", "sources", "retrieved_chunks", "confidence_score", "language"):
                assert hit[key] == miss[key]
            for key in ("citations", "references", "tenant_id"):
                assert hit["metadata"][key] == miss["metadata"][key]
            assert hit["sources"] == ["fixture.pdf"]
            assert hit["metadata"]["citations"][0]["document_id"]
            assert hit["metadata"]["references"] == ["fixture.pdf (page 2)"]

            service._tenant_retrievers["alpha"].retrieve.return_value = []
            service._generate_answer.return_value = "Insufficient context"
            empty = await client.post(
                "/api/v1/query",
                json={"question": "Unrelated synthetic question", "language": "fa", "top_k": 1},
            )
            assert empty.status_code == 200
            body = empty.json()
            assert body["answer"] == "Insufficient context"
            assert body["sources"] == body["retrieved_chunks"] == []
            assert body["metadata"]["citations"] == body["metadata"]["references"] == []
            assert body["confidence_score"] == 0.0
            assert body["language"] == "fa"
            assert service._generate_answer.await_args.args[0] == []
            assert service._generate_answer.await_count == 2

            invalid = await client.post(
                "/api/v1/query", content=b'{"question":', headers={"Content-Type": "application/json"}
            )
            assert invalid.status_code == 422
            assert isinstance(invalid.json()["detail"], list)
            assert service._generate_answer.await_count == 2
    finally:
        if cache._cleanup_task is not None:
            cache._cleanup_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await cache._cleanup_task
