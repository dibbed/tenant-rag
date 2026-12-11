"""Offline cross-encoder replay of pinned neural E5 development candidates."""
from __future__ import annotations

import asyncio
import hashlib
import json
import math
import os
import platform
import time
from collections import defaultdict
from pathlib import Path
from statistics import mean
from typing import Any

import psutil
import torch

from ragbot.evaluation.corpus import load_corpus_documents, load_eval_queries
from ragbot.evaluation.metrics import percentile_ms
from ragbot.evaluation.research_fusion import Candidate, paired_deltas
from ragbot.evaluation.research_statistics import (
    clustered_paired_stats,
    document_components,
    holm_adjust,
)
from ragbot.evaluation.runner import contextualize_eval_query
from ragbot.rag.retrieve.reranker import CrossEncoderReranker
from ragbot.rag.store.base import VectorDocument
from scripts.verification.run_neural_reranker_research import MODEL, REVISION
from scripts.verification.run_retrieval_research import (
    METRICS,
    OUT,
    measure,
    ranks,
    serialize,
)

STRATEGIES = ("bm25", "dense_e5", "rrf_e5", "linear_e5_0.9")


async def run() -> None:
    if os.environ.get("HF_HUB_OFFLINE") != "1" or os.environ.get("TRANSFORMERS_OFFLINE") != "1":
        raise RuntimeError("Set offline environment before Python starts")
    torch.set_num_threads(min(4, os.cpu_count() or 1))
    root = Path(os.environ["HF_HOME"]) / "hub"
    model_dir = root / ("models--" + MODEL.replace("/", "--")) / "snapshots" / REVISION
    if not all((model_dir / name).is_file() for name in (
        "model.safetensors", "config.json", "tokenizer.json", "tokenizer_config.json",
    )):
        raise RuntimeError("Pinned cross-encoder snapshot incomplete")
    source = OUT / "neural-dense-dev.json"
    payload = json.loads(source.read_text(encoding="utf-8"))
    if payload["split"] != "dev" or payload["fallback"] or payload["revision"] != "614241f622f53c4eeff9890bdc4f31cfecc418b3":
        raise ValueError("Wrong candidate source")
    for rel, expected in payload["corpus_sha256"].items():
        raw = Path(rel.replace("\\", "/")).read_bytes()
        if expected not in (hashlib.sha256(raw).hexdigest(),
                            hashlib.sha256(raw.replace(b"\r\n", b"\n")).hexdigest(),
                            hashlib.sha256(raw.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")).hexdigest()):
            raise ValueError(f"Corpus source changed: {rel}")
    docs = {(d.tenant_id, d.passage_id): d for d in load_corpus_documents()}
    queries = {q.id: q for q in load_eval_queries("dev")}
    traces: dict[str, dict[str, Any]] = defaultdict(dict)
    for row in payload["rows"]:
        q = queries[row["id"]]
        name = row["strategy"]
        if name not in STRATEGIES or name in traces[q.id] or row["tenant_id"] != q.tenant_id:
            raise ValueError("Unexpected/duplicate candidate row")
        traces[q.id][name] = row
    if traces.keys() != queries.keys() or any(set(x) != set(STRATEGIES) for x in traces.values()):
        raise ValueError("Incomplete candidates")
    print("Validated candidate traces; loading model", flush=True)
    t0 = time.perf_counter()
    rr = CrossEncoderReranker(model_name=str(model_dir), enable_metadata_scoring=False)
    if not rr.model_available or rr.model is None or str(rr.model.device) != "cpu":
        raise RuntimeError("CPU neural model unavailable")
    load_ms = (time.perf_counter() - t0) * 1000
    process = psutil.Process()
    peak = process.memory_info().rss
    rows = []
    for i, (qid, q) in enumerate(queries.items(), 1):
        inputs = {}
        for name, row in traces[qid].items():
            candidates = [Candidate(q.tenant_id, x["id"], float(x["score"])) for x in row["final"]]
            if len(candidates) > 10 or len({c.passage_id for c in candidates}) != len(candidates):
                raise ValueError("Unexpected candidate count")
            if any(not math.isfinite(c.score) or (q.tenant_id, c.passage_id) not in docs for c in candidates):
                raise ValueError("Invalid candidate scope/score")
            inputs[name] = candidates
        query = contextualize_eval_query(q.query, q.conversation_history)
        ids = sorted({c.passage_id for cs in inputs.values() for c in cs})
        pairs = [(query, docs[q.tenant_id, pid].content) for pid in ids]
        t0 = time.perf_counter()
        scores = await rr._batch_predict(pairs) if pairs else []
        union_ms = (time.perf_counter() - t0) * 1000
        if len(scores) != len(ids) or not all(math.isfinite(x) for x in scores):
            raise RuntimeError("Invalid neural scores")
        by_id = dict(zip(ids, scores, strict=True))
        gold = set(q.gold_passage_ids)
        for name, candidates in inputs.items():
            ranked = sorted(
                (Candidate(q.tenant_id, c.passage_id, by_id[c.passage_id]) for c in candidates),
                key=lambda c: -c.score,
            )
            # Independently time the real threshold-filtering component. This is
            # not the public timeout/cache wrapper or end-to-end retrieval.
            vdocs = [VectorDocument(id=c.passage_id, content=docs[q.tenant_id, c.passage_id].content,
                                    embedding=[], metadata={"tenant_id": q.tenant_id}, score=c.score)
                     for c in candidates]
            t0 = time.perf_counter()
            filtered, fallback = await rr._perform_reranking(query, vdocs, 10) if vdocs else ([], False)
            elapsed = (time.perf_counter() - t0) * 1000
            if fallback:
                raise RuntimeError("Fallback prohibited")
            filtered_rank = [Candidate(q.tenant_id, d.id, float(d.metadata["rerank_score"])) for d in filtered]
            if any(not math.isfinite(c.score) or c.score < rr.threshold or c.passage_id not in {x.passage_id for x in candidates} for c in filtered_rank):
                raise RuntimeError("Invalid filtered output")
            rows.append({"id": qid, "tenant_id": q.tenant_id, "language": q.language,
                         "category": q.category, "strategy": name,
                         "candidate_count": len(candidates), "union_count": len(ids),
                         "union_scoring_ms": union_ms, "component_ms": elapsed,
                         "before": measure(candidates, gold) if gold else None,
                         "rank_only": measure(ranked, gold) if gold else None,
                         "thresholded": measure(filtered_rank, gold) if gold else None,
                         "before_ranks": ranks(candidates, gold),
                         "rank_only_ranks": ranks(ranked, gold),
                         "thresholded_ranks": ranks(filtered_rank, gold),
                         "rank_only_candidates": serialize(ranked),
                         "thresholded_candidates": serialize(filtered_rank)})
        peak = max(peak, process.memory_info().rss)
        if i % 10 == 0:
            print(f"Scored {i}/{len(queries)} development queries", flush=True)
    summary = {}
    groups = document_components({qid: q.gold_doc_ids for qid, q in queries.items()})
    comparisons = {}
    for name in STRATEGIES:
        matched = [r for r in rows if r["strategy"] == name]
        stats = {}
        for lang in ("all", "en", "fa"):
            eligible = [r for r in matched if r["before"] is not None and (lang == "all" or r["language"] == lang)]
            stats[lang] = {stage: {metric: mean(r[stage][metric] for r in eligible) for metric in METRICS}
                           for stage in ("before", "rank_only", "thresholded")}
        times = [r["component_ms"] for r in matched]
        summary[name] = {"metrics": stats, "component_p50_ms": percentile_ms(times, 50),
                         "component_p95_ms": percentile_ms(times, 95),
                         "component_p99_ms": percentile_ms(times, 99),
                         "mean_candidates": mean(r["candidate_count"] for r in matched),
                         "empty_threshold_results": sum(not r["thresholded_candidates"] for r in matched)}
        eligible = [r for r in matched if r["before"] is not None]
        for stage in ("rank_only", "thresholded"):
            paired = paired_deltas({r["id"]: r["before"]["ndcg_at_5"] for r in eligible},
                                   {r["id"]: r[stage]["ndcg_at_5"] for r in eligible})
            comparisons[f"{name}:{stage}"] = {"paired": paired, "clustered": clustered_paired_stats(paired["deltas"], groups)}
    p = {name: x["clustered"]["permutation_p"] for name, x in comparisons.items()
         if x["clustered"]["permutation_p"] is not None}
    result = {"model": MODEL, "revision": REVISION, "license": "Apache-2.0",
              "source_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
              "runner_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
              "python": platform.python_version(), "platform": platform.platform(),
              "torch": torch.__version__, "threads": torch.get_num_threads(),
              "model_load_ms": load_ms, "weights_bytes": (model_dir / "model.safetensors").stat().st_size,
              "sampled_peak_rss_bytes": peak, "split": "dev", "fallback": False,
              "threshold": rr.threshold, "batch_size": rr.batch_size, "summary": summary,
              "comparisons": comparisons, "holm_p": holm_adjust(p), "rows": rows,
              "latency_note": "Union scores reused for rank-only quality; separate private thresholded component calls timed, sequential CPU; not wrapper or retrieval latency.",
              "limitation": "Top-10 stored candidates only; no held-out or production claims."}
    with (OUT / "e5-reranker-dev.json").open("x", encoding="utf-8") as file:
        json.dump(result, file, indent=2)
        file.write("\n")
    print(json.dumps(summary), flush=True)


if __name__ == "__main__":
    asyncio.run(run())
