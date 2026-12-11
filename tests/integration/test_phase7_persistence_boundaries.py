"""Real local FAISS persistence regressions (P7-03-01)."""
from __future__ import annotations

import asyncio
import errno
import threading
from typing import TYPE_CHECKING

import pytest

from ragbot.multi_tenant.isolation import safe_resolve_under
from ragbot.rag.exceptions import TenantStorageError, VectorStoreError
from ragbot.rag.store import faiss_store as fs
from ragbot.rag.store.base import VectorDocument
from ragbot.rag.store.faiss_persistence import MANIFEST, PENDING

if TYPE_CHECKING:
    from pathlib import Path


def document(id_: str, text: str = "synthetic") -> VectorDocument:
    return VectorDocument(id_, text, [1.0, 0.0, 0.0, 0.0], {"tenant_id": "tenant-a"})


def store(path: Path) -> fs.FAISSVectorStore:
    return fs.FAISSVectorStore(index_path=str(path), dimension=4)


@pytest.mark.asyncio
@pytest.mark.parametrize("filename", ["faiss.index", "documents.json", "metadata.json", MANIFEST])
async def test_corrupt_committed_file_refuses_open(tmp_path: Path, filename: str) -> None:
    s = store(tmp_path)
    assert await s.add_documents([document("a")]) == ["a"]
    (tmp_path / filename).write_bytes(b"synthetic corrupt")
    with pytest.raises(VectorStoreError):
        store(tmp_path)


@pytest.mark.asyncio
@pytest.mark.parametrize("filename", ["faiss.index", "documents.json", "metadata.json", MANIFEST])
async def test_missing_committed_file_refuses_open(tmp_path: Path, filename: str) -> None:
    s = store(tmp_path)
    await s.add_documents([document("a")])
    (tmp_path / filename).unlink()
    with pytest.raises(VectorStoreError):
        store(tmp_path)


@pytest.mark.asyncio
async def test_interrupted_write_fences_live_and_reopen(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    s = store(tmp_path)
    await s.add_documents([document("a")])
    before = (tmp_path / MANIFEST).read_bytes()

    def fail(*_args: object, **_kwargs: object) -> None:
        raise OSError(errno.ENOSPC, "synthetic disk fault")

    monkeypatch.setattr(fs, "_write_documents_file", fail)
    with pytest.raises(VectorStoreError):
        await s.add_documents([document("b")])
    assert (tmp_path / PENDING).is_file()
    assert (tmp_path / MANIFEST).read_bytes() == before
    with pytest.raises(VectorStoreError):
        await s.get_document("a")
    with pytest.raises(VectorStoreError):
        await s.search([1.0, 0.0, 0.0, 0.0])
    with pytest.raises(VectorStoreError):
        store(tmp_path)
    with pytest.raises(VectorStoreError):
        await s.save()


@pytest.mark.asyncio
async def test_duplicate_batch_refuses_without_mutating(tmp_path: Path) -> None:
    s = store(tmp_path)
    with pytest.raises(VectorStoreError, match="Duplicate"):
        await s.add_documents([document("dup", "first"), document("dup", "second")])
    assert s.get_document_count() == s.index.ntotal == 0
    assert await s.add_documents([document("valid")]) == ["valid"]
    assert store(tmp_path).get_document_count() == 1


@pytest.mark.asyncio
async def test_legacy_clear_is_durable(tmp_path: Path) -> None:
    s = fs.FAISSStore(store_path=str(tmp_path), dimension=4)
    await s.add_documents([document("a")])
    await s.clear()
    fresh = fs.FAISSStore(store_path=str(tmp_path), dimension=4)
    assert fresh.get_document_count() == 0
    assert fresh.docid_to_faissid == {}
    assert await fresh.get_document("a") is None
    assert (tmp_path / MANIFEST).is_file()
    assert not (tmp_path / PENDING).exists()


@pytest.mark.asyncio
async def test_read_refuses_uncommitted_memory(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    s = store(tmp_path)
    await s.add_documents([document("a")])
    started = threading.Event()
    release = threading.Event()
    original = fs._write_documents_file

    def pause(*args: object, **kwargs: object) -> None:
        started.set()
        if not release.wait(10):
            raise TimeoutError("test release barrier")
        original(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(fs, "_write_documents_file", pause)
    writer = asyncio.create_task(s.add_documents([document("b")]))
    try:
        assert await asyncio.to_thread(started.wait, 10)
        with pytest.raises(VectorStoreError, match="not yet committed"):
            await s.get_document("b")
    finally:
        release.set()
        assert await writer == ["b"]
    assert await s.get_document("b") is not None
    assert store(tmp_path).get_document_count() == 2


def test_sibling_alias_refuses(tmp_path: Path) -> None:
    (tmp_path / "tenant-b").mkdir()
    try:
        (tmp_path / "tenant-a").symlink_to(tmp_path / "tenant-b", target_is_directory=True)
    except OSError:
        pytest.skip("symlink creation unavailable on this filesystem")
    with pytest.raises(TenantStorageError, match="aliases|Symlink"):
        safe_resolve_under(tmp_path, "tenant-a")


@pytest.mark.asyncio
async def test_valid_legacy_json_triple_upgrades_on_write(tmp_path: Path) -> None:
    """Model b2 triple shape without a manifest; actual old wheel migration is separate."""
    import json

    s = store(tmp_path)
    await s.add_documents([document("a")])
    (tmp_path / MANIFEST).unlink()
    path = tmp_path / "metadata.json"
    metadata = json.loads(path.read_text(encoding="utf-8"))
    del metadata["persistence_version"]
    path.write_text(json.dumps(metadata), encoding="utf-8")
    opened = store(tmp_path)
    assert await opened.get_document("a") is not None
    assert await opened.add_documents([document("b")]) == ["b"]
    assert (tmp_path / MANIFEST).is_file()
    assert store(tmp_path).get_document_count() == 2

@pytest.mark.asyncio
async def test_corrupt_store_never_triggers_factory_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from ragbot.rag.store.factory import VectorStoreFactory

    s = store(tmp_path)
    await s.add_documents([document("a")])
    (tmp_path / "faiss.index").write_bytes(b"synthetic corrupt")
    def forbidden(**_kwargs: object) -> None:
        pytest.fail("A corrupt persisted store must never trigger fallback")
    monkeypatch.setattr(VectorStoreFactory, "_create_fallback_store", forbidden)
    with pytest.raises(VectorStoreError, match="manifest|persisted"):
        VectorStoreFactory.create_store("faiss", allow_fallback=True, store_path=str(tmp_path), dimension=4)
