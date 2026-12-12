"""Reference-lane durable cross-store fencing (real files and FAISS).

PostgreSQL commit/kill qualification is separate. These tests inject failures
at the usage API boundary; they do not pretend a mock is actual PostgreSQL.
"""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from ragbot.api.serving_topology import serving_owner
from ragbot.configs.settings import settings
from ragbot.multi_tenant.tenant_manager import TenantManager
from ragbot.rag.exceptions import TenantStorageError
from ragbot.rag.store.faiss_store import FAISSVectorStore
from ragbot.security.maintenance_snapshot import maintenance_fence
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
