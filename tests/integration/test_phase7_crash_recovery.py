"""Real process termination at FAISS persistence boundaries, synthetic roots only.

The harness owns the child and acknowledgment journal. This verifies local
vector-store durability, not PostgreSQL/FAISS transactional atomicity.
"""
from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from ragbot.rag.exceptions import DocumentProcessingError, VectorStoreError
from ragbot.rag.store.base import VectorDocument
from ragbot.rag.store.faiss_persistence import (
    BEFORE_IMAGE,
    FILES,
    MANIFEST,
    PENDING,
    export_recovery_generation,
    file_digest,
)
from ragbot.rag.store.faiss_store import FAISSVectorStore
from ragbot.services.rag_service import RAGService


@pytest.mark.asyncio
async def test_partial_chunk_acknowledgment_is_not_success(tmp_path):
    store = FAISSVectorStore(index_path=str(tmp_path), dimension=4)
    await store.add_documents([
        VectorDocument("same", "prior", [1., 0., 0., 0.], {"tenant_id": "alpha"})
    ])
    service = SimpleNamespace(get_vector_store=lambda _tenant: store)
    with pytest.raises(DocumentProcessingError, match="complete chunk batch"):
        await RAGService._store_chunks(
            service, ["prior", "new"], [[1., 0., 0., 0.], [0., 1., 0., 0.]],
            [{"chunk_id": "same"}, {"chunk_id": "new"}], tenant_id="alpha",
        )
    # A rejected partial write is not a rollback. The service-level
    # cross-store recovery protocol must separately fence/reconcile it.
    assert FAISSVectorStore(index_path=str(tmp_path), dimension=4).get_document_count() == 2


CHILD = """
import asyncio,json,os,pathlib,sys,time
from ragbot.rag.store import faiss_store as fs
from ragbot.rag.store import faiss_persistence as persistence
from ragbot.rag.store.base import VectorDocument

root,ready,ack=map(pathlib.Path,sys.argv[1:4])
operation,point=sys.argv[4:6]
def barrier():
    ready.touch()
    while True:
        time.sleep(0.1)
store=fs.FAISSVectorStore(index_path=str(root),dimension=4)
if point=="before":
    original=fs.begin_write
    def before(path):
        barrier()
        original(path)
    fs.begin_write=before
elif point=="temp":
    original=fs._write_documents_file
    def temp(*args,**kwargs):
        barrier()
        return original(*args,**kwargs)
    fs._write_documents_file=temp
elif point=="rename":
    original=persistence.os.replace
    def replace(src,dst):
        original(src,dst)
        if pathlib.Path(dst).name=="faiss.index":
            barrier()
    persistence.os.replace=replace
elif point=="cleanup":
    original=persistence._discard_before_image
    def cleanup(*args):
        barrier()
        original(*args)
    persistence._discard_before_image=cleanup
elif point=="commit":
    original=fs.commit_write
    def commit(path):
        original(path)
        barrier()
    fs.commit_write=commit

async def run():
    if operation=="add":
        result=await store.add_documents([VectorDocument("new","new alpha",[0.,1.,0.,0.],{"tenant_id":"alpha"})])
        assert result==["new"]
    elif operation=="delete":
        result=await store.delete_documents(["same"])
        assert result==["same"]
    else:
        await store.clear()
        result=[]
    assert point=="ack"
    # The acknowledged result is recorded independently of the store files.
    with ack.open("x",encoding="utf-8") as handle:
        json.dump({"operation":operation,"result":result},handle)
        handle.flush()
        os.fsync(handle.fileno())
    barrier()

asyncio.run(run())
"""


@pytest.mark.skipif(os.name != "posix", reason="Linux reference process-kill lane")
@pytest.mark.parametrize(("operation", "point", "expected"), [
    ("add", "before", {"same"}),
    ("add", "temp", None),
    ("add", "rename", None),
    ("add", "cleanup", None),
    ("add", "commit", {"same", "new"}),
    ("add", "ack", {"same", "new"}),
    ("delete", "ack", set()),
    ("reset", "temp", None),
    ("reset", "rename", None),
    ("delete", "rename", None),
    ("reset", "ack", set()),
])
def test_actual_process_kill_at_vector_boundary(tmp_path, operation, point, expected):
    alpha = tmp_path / "alpha"
    beta = tmp_path / "beta"

    async def seed():
        for path, tenant in ((alpha, "alpha"), (beta, "beta")):
            store = FAISSVectorStore(index_path=str(path), dimension=4)
            assert await store.add_documents([
                VectorDocument("same", tenant + " original", [1., 0., 0., 0.],
                               {"tenant_id": tenant})
            ]) == ["same"]

    asyncio.run(seed())
    alpha_before = {name: file_digest(alpha / name) for name in (*FILES, MANIFEST)}
    foreign_before = {name: file_digest(beta / name) for name in (*FILES, MANIFEST)}
    original = tmp_path / "baseline-ack.json"
    with original.open("x", encoding="utf-8") as handle:
        json.dump({"alpha": ["same"], "beta": ["same"]}, handle)
        handle.flush()
        os.fsync(handle.fileno())
    ready = tmp_path / "ready"
    ack = tmp_path / "mutation-ack.json"
    env = dict(os.environ)
    env["PYTHONPATH"] = str(Path(__file__).resolve().parents[2])
    with subprocess.Popen(
        [sys.executable, "-c", CHILD, str(alpha), str(ready), str(ack), operation, point],
        cwd=tmp_path, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    ) as proc:
        deadline = time.monotonic() + 60
        try:
            while not ready.exists():
                assert proc.poll() is None, "child exited before deterministic boundary"
                assert time.monotonic() < deadline, "child boundary timeout"
                time.sleep(0.05)
        finally:
            if proc.poll() is None:
                proc.kill()
            proc.wait(timeout=10)
        assert proc.returncode == -9

    assert ack.exists() is (point == "ack")
    if ack.exists():
        assert json.loads(ack.read_text())["operation"] == operation
    assert {name: file_digest(beta / name) for name in (*FILES, MANIFEST)} == foreign_before
    reopened_beta = FAISSVectorStore(index_path=str(beta), dimension=4)
    assert set(reopened_beta.documents) == {"same"}
    assert reopened_beta.documents["same"].content == "beta original"
    if expected is None:
        assert (alpha / PENDING).is_file()
        with pytest.raises(VectorStoreError, match="interrupted"):
            FAISSVectorStore(index_path=str(alpha), dimension=4)
        # A dirty marker alone is not data recovery. Every byte of the
        # acknowledged preceding generation must still be independently recoverable.
        image = alpha / BEFORE_IMAGE
        assert image.is_dir(), "acknowledged prior generation was not preserved"
        assert {name: file_digest(image / name) for name in (*FILES, MANIFEST)} == alpha_before
        fresh = tmp_path / "recovered"
        exported = export_recovery_generation(alpha, fresh, choice="prior")
        assert exported["files"] == alpha_before
        recovered = FAISSVectorStore(index_path=str(fresh), dimension=4)
        assert set(recovered.documents) == {"same"}
        assert recovered.documents["same"].content == "alpha original"
        assert recovered.index.ntotal == 1
        assert (alpha / PENDING).is_file()
        assert {name: file_digest(image / name) for name in (*FILES, MANIFEST)} == alpha_before
        with pytest.raises(VectorStoreError):
            export_recovery_generation(alpha, fresh, choice="prior")
        if point == "cleanup":
            current = tmp_path / "recovered-current"
            export_recovery_generation(alpha, current, choice="current")
            reopened_current = FAISSVectorStore(index_path=str(current), dimension=4)
            assert set(reopened_current.documents) == {"same", "new"}
        elif point == "rename":
            with pytest.raises(VectorStoreError):
                export_recovery_generation(alpha, tmp_path / "bad-current", choice="current")
            assert not (tmp_path / "bad-current").exists()
        # Corrupt only the disposable image; no new target may be created.
        (image / "documents.json").write_bytes(b"synthetic damage")
        with pytest.raises(VectorStoreError):
            export_recovery_generation(alpha, tmp_path / "bad-image", choice="prior")
        assert not (tmp_path / "bad-image").exists()
        assert recovered.get_document_count() == 1
    else:
        reopened = FAISSVectorStore(index_path=str(alpha), dimension=4)
        assert set(reopened.documents) == expected
        assert reopened.index.ntotal == len(expected)
        assert all(doc.metadata["tenant_id"] == "alpha" for doc in reopened.documents.values())
        assert not (alpha / PENDING).exists()
        assert not (alpha / BEFORE_IMAGE).exists()
