"""P7-03-01 executable baseline characterization, not a recovery acceptance gate.

Run outside the checkout with an installed package or explicit candidate PYTHONPATH.
All roots are owned by this invocation. --capture returns success only when the
baseline observations match the known defects; normal mode requires the contract.
No owner services, legacy pickle execution, model downloads, or real credentials.
"""
from __future__ import annotations

import argparse
import asyncio
import errno
import importlib.metadata
import json
import os
import tempfile
from pathlib import Path
from unittest.mock import patch


async def run(root: Path) -> list[dict[str, object]]:
    from ragbot.multi_tenant.isolation import safe_resolve_under
    from ragbot.rag.exceptions import TenantStorageError, VectorStoreError
    from ragbot.rag.store import faiss_store as fs
    from ragbot.rag.store.base import VectorDocument

    rows: list[dict[str, object]] = []
    vec = [1.0, 0.0, 0.0, 0.0]
    def store(p: Path) -> fs.FAISSVectorStore:
        return fs.FAISSVectorStore(index_path=str(p), dimension=4)

    def doc(id_: str, text: str, owner: str = "tenant-a") -> VectorDocument:
        return VectorDocument(id=id_, content=text, embedding=vec, metadata={"tenant_id": owner})

    def add(id_: str, observed: object, ok: bool, expected: str) -> None:
        rows.append({"id": id_, "observed": observed, "contract_pass": ok, "expected": expected})

    async def filled(name: str) -> tuple[Path, fs.FAISSVectorStore]:
        p = root / name
        s = store(p)
        assert await s.add_documents([doc("same", "synthetic alpha")]) == ["same"]
        return p, s

    def reopened(p: Path) -> dict[str, object]:
        try:
            s = store(p)
            return {"outcome": "opened", "documents": sorted(s.documents), "index_count": int(s.index.ntotal)}
        except (VectorStoreError, OSError, ValueError, RuntimeError) as exc:
            return {"outcome": "refused", "error_type": type(exc).__name__}

    # Positive control: normal write/reopen and independent physical roots with same IDs.
    pa, sa = await filled("control-a")
    pb = root / "control-b"
    sb = store(pb)
    assert await sb.add_documents([doc("same", "synthetic beta", "tenant-b")]) == ["same"]
    a, b = store(pa), store(pb)
    av, bv = await a.get_document("same"), await b.get_document("same")
    assert av is not None and bv is not None
    good = av.content == "synthetic alpha" and bv.content == "synthetic beta" and a.index.ntotal == b.index.ntotal == 1
    add("P7-PERSIST-CONTROL", {"a_count": int(a.index.ntotal), "b_count": int(b.index.ntotal), "isolated": good}, good, "Independent identical IDs remain isolated after reopen")

    p, _ = await filled("corrupt-index")
    (p / "faiss.index").write_bytes(b"synthetic corrupt index")
    obs = reopened(p)
    add("P7-PERSIST-001", obs, obs["outcome"] == "refused", "Corrupt nonempty index must refuse open")

    p, _ = await filled("missing-index")
    (p / "faiss.index").unlink()
    obs = reopened(p)
    add("P7-PERSIST-002", obs, obs["outcome"] == "refused", "Existing documents without index must refuse open")

    p, _ = await filled("bad-metadata")
    (p / "metadata.json").write_text("{invalid", encoding="utf-8")
    obs = reopened(p)
    add("P7-PERSIST-003", obs, obs["outcome"] == "refused", "Malformed persisted metadata must refuse open")

    p, s = await filled("interrupted-save")
    def disk_full(*_args: object, **_kwargs: object) -> None:
        raise OSError(errno.ENOSPC, "synthetic fault at document write")
    failed = False
    with patch.object(fs, "_write_documents_file", side_effect=disk_full):
        try:
            await s.add_documents([doc("new", "synthetic new")])
        except VectorStoreError:
            failed = True
    obs = reopened(p)
    # No success acknowledgement was returned. Reopen may refuse or show a
    # complete old/new generation, but never a mixed count/ID set.
    obs["write_raised"] = failed
    obs["live_count_after_failure"] = len(s.documents)
    consistent = obs["outcome"] == "refused" or (
        obs.get("documents") in (["same"], ["new", "same"]) and obs.get("index_count") == len(obs["documents"])
    )
    add("P7-PERSIST-004", obs, failed and consistent, "Failed write leaves a consistent committed generation or explicit refusal")

    p = root / "duplicate-batch"
    s = store(p)
    duplicate_raised = False
    try:
        ids = await s.add_documents([doc("duplicate", "first"), doc("duplicate", "second")])
    except VectorStoreError:
        ids = []
        duplicate_raised = True
    obs = {"returned_count": len(ids), "document_count": len(s.documents), "index_count": int(s.index.ntotal), "write_raised": duplicate_raised}
    add("P7-PERSIST-005", obs, obs["document_count"] == obs["index_count"] and len(ids) == len(set(ids)), "Duplicate batch must reject or deduplicate without orphan vectors")

    # A same-root sibling symlink is still an alias of another tenant, even
    # though the canonical path remains beneath the allowed parent.
    base = root / "tenant-paths"
    base.mkdir()
    (base / "tenant-b").mkdir()
    (base / "tenant-a").symlink_to(base / "tenant-b", target_is_directory=True)
    try:
        resolved = safe_resolve_under(base, "tenant-a")
        alias = resolved == base / "tenant-b"
        obs = {"outcome": "resolved", "aliases_sibling": alias}
        good = not alias
    except TenantStorageError:
        obs = {"outcome": "refused"}
        good = True
    add("P7-PERSIST-006", obs, good, "Tenant A path must not resolve to tenant B partition")

    # Failed same-ID retry is not required to be an upsert; however the store
    # returns only inserted IDs and the service must not treat a short ack as full.
    p, s = await filled("retry")
    returned = await s.add_documents([doc("same", "synthetic retry"), doc("second", "synthetic second")])
    obs = {"requested": 2, "returned": returned, "document_count": len(s.documents)}
    add("P7-PERSIST-CONTROL-RETRY", obs, returned == ["second"] and len(s.documents) == 2, "Document actual add semantics: existing IDs skipped; caller must reconcile")

    return rows


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--capture", action="store_true", help="Record baseline defects, do not claim contract pass")
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="tenantrag-p7-persist-") as tmp:
        root = Path(tmp).resolve()
        os.chdir(root)
        os.environ.update({
            "TESTING": "true", "ENABLE_REDIS": "false", "DATABASE_URL": "sqlite:///:memory:",
            "DATA_DIR": str(root / "data"), "STORE_PATH": str(root / "default-store"),
            "CUDA_VISIBLE_DEVICES": "", "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1",
            "OMP_NUM_THREADS": "2", "TOKENIZERS_PARALLELISM": "false",
        })
        rows = asyncio.run(run(root))
    failures = [r["id"] for r in rows if not r["contract_pass"]]
    result = {
        "version": importlib.metadata.version("tenant-rag"),
        "mode": "baseline_capture" if args.capture else "contract",
        "contract_pass": not failures,
        "failure_ids": failures,
        "cases": rows,
        "scope": "Real FAISS local synthetic roots; controlled exceptions, not process-kill or PostgreSQL recovery evidence.",
    }
    args.report.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2))
    if args.capture:
        return 0 if set(failures) == {f"P7-PERSIST-{i:03d}" for i in range(1, 7)} else 1
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
