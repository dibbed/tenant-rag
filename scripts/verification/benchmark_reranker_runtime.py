"""Bounded public reranker cache/concurrency and batch-size CPU probe, dev only."""
from __future__ import annotations

import asyncio
import hashlib
import json
import math
import os
import time
from pathlib import Path
from statistics import mean
from typing import Any

import psutil
import torch

from ragbot.evaluation.corpus import load_corpus_documents, load_eval_queries
from ragbot.evaluation.metrics import percentile_ms
from ragbot.evaluation.runner import contextualize_eval_query
from ragbot.rag.retrieve.reranker import CrossEncoderReranker
from ragbot.rag.store.base import VectorDocument
from scripts.verification.run_neural_reranker_research import MODEL, REVISION
from scripts.verification.run_retrieval_research import OUT


async def run() -> None:
    if os.environ.get("HF_HUB_OFFLINE") != "1" or os.environ.get("TRANSFORMERS_OFFLINE") != "1":
        raise RuntimeError("Set offline environment before Python starts")
    torch.set_num_threads(min(4, os.cpu_count() or 1))
    path = Path(os.environ["HF_HOME"]) / "hub" / ("models--" + MODEL.replace("/", "--")) / "snapshots" / REVISION
    if not (path / "model.safetensors").is_file():
        raise FileNotFoundError("Pinned weights")
    rr = CrossEncoderReranker(model_name=str(path), enable_metadata_scoring=False)
    if not rr.model_available or rr.model is None or str(rr.model.device) != "cpu":
        raise RuntimeError("Real CPU model required")
    source = OUT / "e5-reranker-dev.json"
    payload = json.loads(source.read_text(encoding="utf-8"))
    docs = {(d.tenant_id, d.passage_id): d for d in load_corpus_documents()}
    queries = {q.id: q for q in load_eval_queries("dev")}
    dense = json.loads((OUT / "neural-dense-dev.json").read_text(encoding="utf-8"))
    traces = {r["id"]: r for r in dense["rows"] if r["strategy"] == "rrf_e5"}
    expected = {r["id"]: r for r in payload["rows"] if r["strategy"] == "rrf_e5"}
    selected = list(queries)[::4][:24]
    process = psutil.Process()
    model_calls = 0
    original = rr.model.predict
    original_record = rr._record_reranker_metrics
    events: list[dict[str, Any]] = []

    def counted(*args: Any, **kwargs: Any) -> Any:
        nonlocal model_calls
        model_calls += 1
        return original(*args, **kwargs)

    def recorded(*args: Any, **kwargs: Any) -> None:
        events.append({key: bool(kwargs.get(key, False)) for key in ("cache_hit", "timeout", "fallback")})
        original_record(*args, **kwargs)

    rr.model.predict = counted
    rr._record_reranker_metrics = recorded  # type: ignore[method-assign]

    def inputs(qid: str) -> tuple[str, list[VectorDocument]]:
        q = queries[qid]
        if traces[qid]["tenant_id"] != q.tenant_id:
            raise ValueError("Source tenant mismatch")
        items = [VectorDocument(id=c["id"], content=docs[q.tenant_id, c["id"]].content,
                                embedding=[], metadata={"tenant_id": q.tenant_id}, score=c["score"])
                 for c in traces[qid]["final"]]
        return contextualize_eval_query(q.query, q.conversation_history), items

    async def request(qid: str, arrival: float) -> dict[str, Any]:
        query, items = inputs(qid)
        ranked = await rr.rerank(query, items, top_k=10)
        expected_ids = [c["id"] for c in expected[qid]["thresholded_candidates"]]
        if [x.id for x in ranked] != expected_ids:
            raise ValueError(f"Unexpected real-model ranking after async change: {qid}")
        if any(x.metadata.get("tenant_id") != queries[qid].tenant_id for x in ranked):
            raise ValueError("Tenant mismatch")
        return {"id": qid, "arrival_ms": (time.perf_counter() - arrival) * 1000, "returned": len(ranked)}

    runs = []
    peak = process.memory_info().rss
    for phase, width in (("cold_cache", 1), ("warm_cache", 1), ("cold_cache", 4), ("cold_cache", 8)):
        if phase == "cold_cache":
            rr.invalidate_cache()
        calls0, events0 = model_calls, len(events)
        cpu0 = process.cpu_times()
        t0 = time.perf_counter()
        rows = []
        for i in range(0, len(selected), width):
            arrival = time.perf_counter()
            rows.extend(await asyncio.gather(*(request(qid, arrival) for qid in selected[i:i + width])))
            peak = max(peak, process.memory_info().rss)
        wall = time.perf_counter() - t0
        cpu1 = process.cpu_times()
        logs = events[events0:]
        if len(logs) != len(selected) or any(x["fallback"] or x["timeout"] for x in logs):
            raise RuntimeError("Unexpected fallback, timeout or missing event")
        if phase == "warm_cache" and (model_calls != calls0 or not all(x["cache_hit"] for x in logs)):
            raise RuntimeError("Warm replay was not a genuine cache hit")
        runs.append({"phase": phase, "width": width, "queries": len(rows),
                     "inference_calls": model_calls - calls0, "cache_hits": sum(x["cache_hit"] for x in logs),
                     "p50_ms": percentile_ms([r["arrival_ms"] for r in rows], 50),
                     "p95_ms": percentile_ms([r["arrival_ms"] for r in rows], 95),
                     "p99_ms": percentile_ms([r["arrival_ms"] for r in rows], 99),
                     "qps": len(rows) / wall, "cpu_seconds": cpu1.user + cpu1.system - cpu0.user - cpu0.system,
                     "rows": rows})
        print(json.dumps({k: v for k, v in runs[-1].items() if k != "rows"}), flush=True)

    batch_rows = []
    for qid in selected[:6]:
        query, items = inputs(qid)
        pairs = [(query, x.content) for x in items]
        baseline = None
        for size in (1, 4, 8, 32):
            rr.batch_size = size
            start = time.perf_counter()
            scores = await rr._batch_predict(pairs)
            elapsed = (time.perf_counter() - start) * 1000
            if len(scores) != len(pairs) or not all(math.isfinite(x) for x in scores):
                raise RuntimeError("Invalid prediction")
            if baseline is None:
                baseline = scores
            delta = max((abs(a - b) for a, b in zip(baseline, scores, strict=True)), default=0.0)
            batch_rows.append({"id": qid, "batch_size": size, "pairs": len(pairs),
                               "ms": elapsed, "max_abs_delta_vs_batch1": delta})
    result = {"model": MODEL, "revision": REVISION, "split": "dev", "threshold": rr.threshold,
              "threads": torch.get_num_threads(), "query_ids": selected, "runs": runs,
              "batch_size_probe": batch_rows, "batch_summary": {
                  str(size): {"mean_ms": mean(r["ms"] for r in batch_rows if r["batch_size"] == size),
                              "max_abs_delta": max(r["max_abs_delta_vs_batch1"] for r in batch_rows if r["batch_size"] == size)}
                  for size in (1, 4, 8, 32)},
              "sampled_peak_rss_bytes": peak, "source_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
              "runner_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
              "reranker_sha256": hashlib.sha256(Path("ragbot/rag/retrieve/reranker.py").read_bytes()).hexdigest(),
              "note": "Public wrapper, real CPU model, one reranker instance, cold cache and confirmed warm hits. Batch arrivals are in-process, not HTTP load. The source artifact precedes async change; selected thresholded ranking IDs must match. No default changes."}
    with (OUT / "reranker-runtime-dev.json").open("x", encoding="utf-8") as file:
        json.dump(result, file, indent=2)
        file.write("\n")
    print(json.dumps(result["batch_summary"]), flush=True)


if __name__ == "__main__":
    asyncio.run(run())
