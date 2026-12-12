"""Local quiescence and vector-generation recovery boundary."""
from __future__ import annotations

import os
from types import SimpleNamespace

import pytest

from ragbot import __version__
from ragbot.api.serving_topology import serving_owner
from ragbot.rag.store.base import VectorDocument
from ragbot.rag.store.faiss_store import FAISSVectorStore
from ragbot.security.maintenance_snapshot import (
    PENDING,
    maintenance_fence,
    vector_inventory,
    verify_vectors,
)
from ragbot.security.snapshot_bundle import SnapshotError, open_snapshot, seal_snapshot

pytestmark = pytest.mark.skipif(os.name != "posix", reason="Linux maintenance lane")


@pytest.mark.asyncio
async def test_real_generations_preserved_and_foreign_partition_refused(tmp_path):
    root = tmp_path / "index"
    root.mkdir()
    for tenant, text in (("alpha", "Persian سند"), ("beta", "English source")):
        store = FAISSVectorStore(index_path=str(root / "tenants" / tenant), dimension=4)
        await store.add_documents([
            VectorDocument("same", text, [1., 0., 0., 0.],
                           {"tenant_id": tenant, "document_id": "same"})
        ])
    payload = tmp_path / "payload"
    payload.mkdir(mode=0o700)
    (payload / "database.dump").write_bytes(b"synthetic fixture only")
    inventory = vector_inventory(root, ["alpha", "beta", "empty"], 4, payload / "vectors")
    assert inventory["shared"]["chunks"] == inventory["tenants/empty"]["chunks"] == 0
    assert inventory["tenants/alpha"]["chunks"] == inventory["tenants/beta"]["chunks"] == 1
    metadata = {"source_revision": "a" * 40, "package_version": __version__,
                "schema_revision": "phase5_0005", "scope": "whole-deployment",
                "key_ref": "test-key", "model": {"dimension": 4},
                "database": {"tenants": ["alpha", "beta", "empty"]}, "vectors": inventory}
    key = os.urandom(32)
    bundle = tmp_path / "snapshot.trag"
    seal_snapshot(payload, bundle, key, metadata)
    with open_snapshot(bundle, key, expected_revision="a" * 40) as (restored, manifest):
        verify_vectors(restored, manifest)
        for tenant, text in (("alpha", "Persian سند"), ("beta", "English source")):
            store = FAISSVectorStore(index_path=str(restored / "vectors" / "tenants" / tenant), dimension=4)
            result = await store.search([1., 0., 0., 0.], top_k=1)
            assert result.documents[0].content == text
            assert result.documents[0].metadata["tenant_id"] == tenant
    assert vector_inventory(root, ["alpha", "beta", "empty"], 4) == inventory
    bad = FAISSVectorStore(index_path=str(root / "tenants" / "alpha"), dimension=4)
    await bad.add_documents([VectorDocument("wrong", "foreign", [0., 1., 0., 0.], {"tenant_id": "beta"})])
    with pytest.raises(SnapshotError, match="Foreign ownership"):
        vector_inventory(root, ["alpha", "beta", "empty"], 4)


def test_same_owner_lock_and_pending_marker_exclude_serving(tmp_path):
    data = tmp_path / "data"
    vector = tmp_path / "index"
    data.mkdir()
    vector.mkdir()
    settings = SimpleNamespace(vector_db="faiss", multi_tenant=SimpleNamespace(enabled=True),
                               data_dir=data, store=SimpleNamespace(store_path=str(vector)))
    with serving_owner(settings), pytest.raises(SnapshotError, match="Stop"), maintenance_fence(data, vector):
        pytest.fail("capture while API owns root")
    with maintenance_fence(data, vector), pytest.raises(RuntimeError, match="owner"), serving_owner(settings):
        pytest.fail("API opened maintenance-owned root")
    (vector / PENDING).write_text("staged", encoding="utf-8")
    with pytest.raises(RuntimeError, match="not ready"), serving_owner(settings):
        pytest.fail("staged root was admitted")
    with pytest.raises(SnapshotError, match="not ready"), maintenance_fence(data, vector):
        pytest.fail("staged root was backed up")

def test_activation_fence_requires_both_pending_markers(tmp_path):
    data = tmp_path / "data"
    vector = data / "vectors"
    vector.mkdir(parents=True)
    (data / PENDING).write_text("staged", encoding="utf-8")
    with pytest.raises(SnapshotError, match="Both"), maintenance_fence(data, vector, activating=True):
        pytest.fail("Incomplete stage activation allowed")
    (vector / PENDING).write_text("staged", encoding="utf-8")
    settings = SimpleNamespace(vector_db="faiss", multi_tenant=SimpleNamespace(enabled=True),
                               data_dir=data, store=SimpleNamespace(store_path=str(vector)))
    with maintenance_fence(data, vector, activating=True), pytest.raises(RuntimeError, match="owner"), serving_owner(settings):
        pytest.fail("Serving overlapped activation")
    assert (data / PENDING).exists() and (vector / PENDING).exists()
