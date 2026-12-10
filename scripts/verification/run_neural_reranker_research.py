"""Strict offline cross-encoder comparison on the frozen development probe.

Usage: python -m scripts.verification.run_neural_reranker_research
Requires an already cached, pinned model snapshot. No silent fallback.
"""
from __future__ import annotations

import asyncio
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
from ragbot.evaluation.research_fusion import Candidate, fuse
from ragbot.evaluation.runner import contextualize_eval_query
from ragbot.rag.retrieve.reranker import CrossEncoderReranker
from scripts.verification.run_retrieval_research import METRICS, OUT, measure, ranks

MODEL = "cross-encoder/mmarco-mMiniLMv2-L12-H384-v1"
REVISION = "1427fd652930e4ba29e8149678df786c240d8825"


async def run() -> None:
    # Disable all model downloads and provider calls in this experiment.
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    torch.set_num_threads(min(4, os.cpu_count() or 1))
    root = Path(os.environ.get("HF_HOME", str(Path.home() / ".cache/huggingface")))
    snapshot = root / "hub" / ("models--" + MODEL.replace("/", "--")) / "snapshots" / REVISION
    if not (snapshot / "model.safetensors").is_file():
        raise FileNotFoundError("Pinned neural model snapshot not cached")
    process = psutil.Process()
    started = time.perf_counter()
    reranker = CrossEncoderReranker(model_name=str(snapshot), enable_metadata_scoring=False)
    if not reranker.model_available or reranker.model is None:
        raise RuntimeError("Neural model unavailable; heuristic fallback is prohibited")
    load_ms = (time.perf_counter() - started) * 1000
    docs = {(d.tenant_id, d.passage_id): d.content for d in load_corpus_documents()}
    queries = {q.id: q for q in load_eval_queries("dev")}
    traces = [json.loads(line) for line in (OUT / "fusion-dev-traces.jsonl").read_text(encoding="utf-8").splitlines()]
    rows: list[dict[str, Any]] = []
    peak_rss = process.memory_info().rss
    # Compare identical requested reranker budgets (20 candidates); union scores
    # are reused across strategies for quality, not per-strategy latency claims.
    for index, trace in enumerate(traces, 1):
        q = queries[trace["id"]]
        tenant = q.tenant_id
        sparse = [Candidate(tenant, x["id"], x["score"]) for x in trace["sparse"]]
        dense = [Candidate(tenant, x["id"], x["score"]) for x in trace["dense"]]
        inputs = {
            "bm25": sparse[:20], "dense": dense[:20],
            "rrf": fuse(sparse[:10], dense[:10], tenant=tenant)[:20],
            "linear_0.9": fuse(sparse[:10], dense[:10], tenant=tenant, method="linear", sparse_weight=0.9)[:20],
        }
        ids = sorted({x.passage_id for values in inputs.values() for x in values})
        query = contextualize_eval_query(q.query, q.conversation_history)
        pairs = [(query, docs[(tenant, pid)]) for pid in ids]
        t0 = time.perf_counter()
        # Reuse the production abstraction's batch prediction, which does not
        # silently switch to heuristics. Require one finite score per pair.
        scores = await reranker._batch_predict(pairs)
        neural_ms = (time.perf_counter() - t0) * 1000
        if len(scores) != len(ids) or not all(math.isfinite(x) for x in scores):
            raise RuntimeError("Invalid neural scores")
        by_id = dict(zip(ids, scores, strict=True))
        gold = set(q.gold_passage_ids)
        for name, candidates in inputs.items():
            ranked = sorted(
                (Candidate(tenant, x.passage_id, by_id[x.passage_id]) for x in candidates),
                key=lambda x: (-x.score, x.passage_id),
            )
            rows.append({
                "id": q.id, "language": q.language, "category": q.category, "strategy": name,
                "candidate_count": len(candidates),
                "before": measure(candidates, gold) if gold else None,
                "after": measure(ranked, gold) if gold else None,
                "ranks_before": ranks(candidates, gold), "ranks_after": ranks(ranked, gold),
                "ranked": [{"id": x.passage_id, "score": x.score} for x in ranked],
                "union_pairs": len(ids), "union_scoring_ms": neural_ms,
            })
        peak_rss = max(peak_rss, process.memory_info().rss)
        if index % 10 == 0:
            print(f"Scored {index}/{len(traces)} development queries", flush=True)
    summary = {}
    for name in sorted({r["strategy"] for r in rows}):
        subsets = [r for r in rows if r["strategy"] == name and r["after"] is not None]
        summary[name] = {
            lang: {stage: {m: mean(r[stage][m] for r in selected) for m in METRICS}
                   for stage in ("before", "after")}
            for lang, selected in (("all", subsets), ("en", [r for r in subsets if r["language"] == "en"]), ("fa", [r for r in subsets if r["language"] == "fa"]))
            if selected
        }
    times = [r["union_scoring_ms"] for r in rows if r["strategy"] == "bm25"]
    payload = {
        "model": MODEL, "revision": REVISION, "license": "Apache-2.0",
        "model_weights_bytes": (snapshot / "model.safetensors").stat().st_size,
        "split": "dev", "embedding": "deterministic-bilingual-hash-384",
        "threshold": None, "fallback": False, "torch_threads": torch.get_num_threads(),
        "device": str(reranker.model.device), "model_load_ms": load_ms,
        "sampled_peak_process_rss_bytes": peak_rss,
        "union_scoring_p50_ms": percentile_ms(times, 50), "union_scoring_p95_ms": percentile_ms(times, 95),
        "union_scoring_p99_ms": percentile_ms(times, 99),
        "latency_note": "Shared union inference, not strategy-specific; RSS sampled after each query, not OS high-water mark.",
        "summary": summary, "rows": rows,
    }
    (OUT / "neural-reranker-dev.json").write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({name: data["all"] for name, data in summary.items()}), flush=True)


if __name__ == "__main__":
    asyncio.run(run())
