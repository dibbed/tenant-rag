"""Partial P7-03-02: actual public-wheel vector migration smoke.

Uses a shared prequalified dependency runtime, not a fully isolated resolution
of each historical dependency set. No PostgreSQL or application auth proof.
Run on Linux with downloaded wheel files and a candidate checkout.
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import importlib.metadata
import json
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

EXPECTED = {
    "1.0.0": "540adf22f008c81d32fb031de8a0b8ae5084dc99f918fc171ef81eaa2a45ac8f",
    "2.0.0b1": "301dcdd6db11b6bf2f7b7031ea938a3aa8b8c71bae9ffc753101ee3bd8caa7b9",
}
VEC = [1.0, 0.0, 0.0, 0.0]
ROWS = {
    "tenant-a": [("same", "alpha English", VEC), ("extra", "سند فارسی", [0.0, 1.0, 0.0, 0.0])],
    "tenant-b": [("same", "beta only", VEC)],
    "tenant-empty": [],
}


def tree_hashes(root: Path) -> dict[str, str]:
    return {
        p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(root.rglob("*")) if p.is_file()
    }


async def worker(root: Path, code_root: Path, version: str, mode: str) -> dict[str, object]:
    import ragbot.rag.store.faiss_store as fs
    from ragbot.rag.store.base import VectorDocument
    from ragbot.rag.store.faiss_store import FAISSVectorStore

    assert Path(fs.__file__).resolve().is_relative_to(code_root.resolve())
    if mode == "legacy":
        assert importlib.metadata.version("tenant-rag") == version
    results = {}
    for tenant, rows in ROWS.items():
        path = root / "داده" / tenant
        store = FAISSVectorStore(index_path=str(path), dimension=4)
        if mode == "legacy":
            docs = [VectorDocument(i, t, e, {"tenant_id": tenant}) for i, t, e in rows]
            if docs:
                assert await store.add_documents(docs) == [i for i, _, _ in rows]
            await store.save()
        expected = {i: (t, tenant) for i, t, _ in rows}
        for attempt in range(2):
            reopened = FAISSVectorStore(index_path=str(path), dimension=4)
            assert reopened.get_document_count() == reopened.index.ntotal == len(rows)
            actual = {d.id: (d.content, d.metadata["tenant_id"]) for d in await reopened.get_all_documents()}
            assert actual == expected
            if rows:
                result = await reopened.search(VEC, top_k=1)
                assert [d.id for d in result.documents] == ["same"]
                assert result.documents[0].content == rows[0][1]
            if mode == "candidate" and attempt == 0:
                await reopened.save()
                assert (path / "faiss-manifest.json").is_file()
                assert not (path / ".faiss-write-pending").exists()
        results[tenant] = {"documents": len(rows), "reopens": 2, "query_identity_pass": bool(rows), "empty_store_pass": not rows}
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wheel-dir", type=Path)
    parser.add_argument("--candidate", type=Path)
    parser.add_argument("--report", type=Path)
    parser.add_argument("--worker", choices=["legacy", "candidate"])
    parser.add_argument("--root", type=Path)
    parser.add_argument("--code-root", type=Path)
    parser.add_argument("--version")
    args = parser.parse_args()
    if args.worker:
        assert args.root and args.code_root and args.version
        result = asyncio.run(worker(args.root, args.code_root, args.version, args.worker))
        assert args.report
        args.report.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
        return 0
    assert args.wheel_dir and args.candidate and args.report
    candidate = args.candidate.resolve()
    report = args.report.resolve()
    with tempfile.TemporaryDirectory(prefix="tenantrag-public-vector-") as tmp:
        base = Path(tmp)
        observations = []
        for version, expected_hash in EXPECTED.items():
            wheel = args.wheel_dir / f"tenant_rag-{version}-py3-none-any.whl"
            assert hashlib.sha256(wheel.read_bytes()).hexdigest() == expected_hash
            source = base / version / "wheel-code"
            source.mkdir(parents=True)
            with zipfile.ZipFile(wheel) as archive:
                for name in archive.namelist():
                    assert (source / name).resolve().is_relative_to(source.resolve())
                archive.extractall(source)
            original = base / version / "original"
            target = base / version / "migrated"
            original.mkdir()
            env = dict(os.environ)
            for name in ("TEST_DATABASE_URL", "TEST_REDIS_URL", "TEST_QDRANT_URL"):
                env.pop(name, None)
            env.update({"TESTING": "true", "ENABLE_REDIS": "false", "DATABASE_URL": "sqlite:///:memory:", "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1", "CUDA_VISIBLE_DEVICES": "", "OMP_NUM_THREADS": "2", "TOKENIZERS_PARALLELISM": "false"})
            for mode, code, root in (("legacy", source, original), ("candidate", candidate, target)):
                if mode == "candidate":
                    before = tree_hashes(original)
                    shutil.copytree(original, target)
                cwd = base / version / mode
                cwd.mkdir()
                env.update({"PYTHONPATH": str(code), "DATA_DIR": str(cwd / "data"), "STORE_PATH": str(cwd / "store")})
                output = cwd / "result.json"
                subprocess.run([sys.executable, str(Path(__file__).resolve()), "--worker", mode, "--root", str(root), "--code-root", str(code), "--version", version, "--report", str(output)], cwd=cwd, env=env, check=True, timeout=100)
                observations.append({"version": version, "mode": mode, "wheel_sha256": expected_hash, "tenants": json.loads(output.read_text())})
                if mode == "candidate":
                    assert before == tree_hashes(original)
                    observations[-1]["original_unchanged"] = True
        report.write_text(json.dumps({"status": "pass", "scope": "public wheel source execution with shared dependency runtime; vector roots only", "observations": observations}, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
