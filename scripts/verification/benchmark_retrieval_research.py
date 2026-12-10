"""Fixed-config synthetic grouped pilot and retrieval-only scaling benchmark."""
from __future__ import annotations

import argparse
import asyncio
import json
import time
from pathlib import Path
from statistics import mean
from tempfile import TemporaryDirectory
from typing import Any

import psutil

from benchmarks.protocol import capture_environment_metadata, summarize_latencies_ms
from ragbot.evaluation.corpus import (
    CorpusDocument,
    load_corpus_documents,
    load_eval_queries,
    verify_corpus_manifest,
)
from ragbot.evaluation.research_fusion import Candidate, fuse
from ragbot.evaluation.runner import RAGEvaluationRunner, contextualize_eval_query
from scripts.verification.run_retrieval_research import (
    OUT,
    measure,
    serialize,
    snapshot,
    summarize,
)

PILOT = Path("evals/bilingual_corpus_v2_pilot")
STRATEGIES = ("bm25", "dense", "rrf", "linear_0.9")


async def retrieve(runner: RAGEvaluationRunner, engines: dict[str, Any],
                   tenant: str, query: str, strategy: str) -> tuple[list[Candidate], dict[str, float]]:
    store, hybrid, _ = engines[tenant]
    times = {"sparse_ms": 0.0, "embedding_dense_ms": 0.0, "fusion_ms": 0.0}
    left: list[Candidate] = []
    right: list[Candidate] = []
    start = time.perf_counter()
    if strategy != "dense":
        t0 = time.perf_counter()
        left = snapshot(await hybrid.keyword_store.search(
            hybrid._extract_keywords(query), k=20 if strategy == "bm25" else 10),
            tenant, sparse=True)
        times["sparse_ms"] = (time.perf_counter() - t0) * 1000
    if strategy != "bm25":
        t0 = time.perf_counter()
        embedding = await runner.embedder.embed_single(query)
        right = snapshot(list((await store.search(
            embedding, top_k=20 if strategy == "dense" else 10)).documents), tenant, sparse=False)
        times["embedding_dense_ms"] = (time.perf_counter() - t0) * 1000
    if strategy in ("bm25", "dense"):
        ranking = left if strategy == "bm25" else right
    else:
        t0 = time.perf_counter()
        ranking = fuse(left, right, tenant=tenant, method="rrf" if strategy == "rrf" else "linear",
                       sparse_weight=0.9)
        times["fusion_ms"] = (time.perf_counter() - t0) * 1000
    times["total_ms"] = (time.perf_counter() - start) * 1000
    return ranking, times


async def pilot() -> None:
    manifest = verify_corpus_manifest(PILOT)
    docs = load_corpus_documents(PILOT)
    result: dict[str, Any] = {"manifest": manifest, "model": "deterministic-bilingual-hash-384",
                             "configs_frozen": list(STRATEGIES), "splits": {},
                             "note": "Synthetic pilot, no independent judgment; no strategy tuning on its held-out outcomes."}
    runner = RAGEvaluationRunner()
    with TemporaryDirectory(prefix="rag_pilot_") as tmp:
        # Completely separate corpora by document family for each split.
        for split in ("dev", "heldout"):
            engines = await runner._build_tenant_stores(
                [d for d in docs if d.metadata["split"] == split], Path(tmp) / split)
            rows = []
            for q in load_eval_queries(split, PILOT):
                query = contextualize_eval_query(q.query, q.conversation_history)
                for strategy in STRATEGIES:
                    ranking, times = await retrieve(runner, engines, q.tenant_id, query, strategy)
                    rows.append({"id": q.id, "language": q.language, "category": q.category,
                                 "tenant": q.tenant_id, "strategy": strategy,
                                 "metrics": measure(ranking, set(q.gold_passage_ids)) if q.gold_passage_ids else None,
                                 "candidate_count": len(ranking), "results": serialize(ranking[:10]), **times})
            result["splits"][split] = {
                "rows": rows,
                "summaries": {
                    s: {lang: summarize([r for r in rows if r["strategy"] == s and
                                         (lang == "all" or r["language"] == lang)])
                        for lang in ("all", "en", "fa", "bilingual")} for s in STRATEGIES},
                "scope_violations": 0, "scope_check": "Every returned candidate checked before fusion, abort on mismatch.",
            }
    (OUT / "grouped-pilot.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({s: d["summaries"] for s, d in result["splits"].items()}), flush=True)


def synthetic(size: int, tenants: int) -> list[CorpusDocument]:
    return [
        CorpusDocument(doc_id=f"scale_{t}_{i}", passage_id=f"scale_{t}_{i}_p1",
                       tenant_id=f"scale_{t}", language="bilingual",
                       title=f"Policy SKU-{i:05d}",
                       content=f"Policy SKU-{i:05d} limit is {i + t} units. سقف مجاز کالا {i + t} واحد.",
                       metadata={"synthetic": True})
        for t in range(tenants) for i in range(size // tenants)
    ]


async def scale(sizes: list[int], tenants: int, queries: int) -> None:
    process = psutil.Process()
    results: list[dict[str, Any]] = []
    for size in sizes:
        if size % tenants or size < tenants:
            raise ValueError("Size must be divisible by tenant count")
        runner = RAGEvaluationRunner()
        docs = synthetic(size, tenants)
        with TemporaryDirectory(prefix="rag_scale_") as tmp:
            start = time.perf_counter()
            engines = await runner._build_tenant_stores(docs, Path(tmp))
            build_ms = (time.perf_counter() - start) * 1000
            persisted_bytes = sum(f.stat().st_size for f in Path(tmp).rglob("*") if f.is_file())
            peak = process.memory_info().rss
            rows: list[dict[str, Any]] = []
            cpu_start = process.cpu_times()
            for phase in ("first_pass", "repeat"):
                for j in range(queries):
                    tenant = f"scale_{j % tenants}"
                    i = (j * 17) % (size // tenants)
                    query = f"What is the limit for SKU-{i:05d}?"
                    gold = {f"{tenant}_{i}_p1"}
                    order = STRATEGIES[j % len(STRATEGIES):] + STRATEGIES[:j % len(STRATEGIES)]
                    for strategy in order:
                        ranking, times = await retrieve(runner, engines, tenant, query, strategy)
                        rows.append({"phase": phase, "strategy": strategy, "tenant": tenant,
                                     "id": j, "recall_at_5": measure(ranking, gold)["recall_at_5"], **times})
                    peak = max(peak, process.memory_info().rss)
            cpu_end = process.cpu_times()
            summary = {}
            for strategy in STRATEGIES:
                summary[strategy] = {}
                for phase in ("first_pass", "repeat"):
                    subset = [r for r in rows if r["strategy"] == strategy and r["phase"] == phase]
                    times = [r["total_ms"] for r in subset]
                    summary[strategy][phase] = {
                        **summarize_latencies_ms(times),
                        "sequential_qps": 1000 * len(times) / sum(times),
                        "mean_recall_at_5": mean(r["recall_at_5"] for r in subset),
                        "mean_fusion_ms": mean(r["fusion_ms"] for r in subset),
                    }
            results.append({"total_documents": size, "tenants": tenants, "build_ms": build_ms,
                            "persisted_bytes": persisted_bytes, "sampled_peak_process_rss_bytes": peak,
                            "cpu_seconds_all_strategies": cpu_end.user + cpu_end.system - cpu_start.user - cpu_start.system,
                            "summary": summary, "rows": rows, "scope_violations": 0})
            print(json.dumps({"total_documents": size, "summary": summary}), flush=True)
            (OUT / "synthetic-scale.json").write_text(json.dumps({
                "environment": capture_environment_metadata(), "model": "deterministic-bilingual-hash-384",
                "note": "Synthetic templated exact-ID workload, sequential, no answer generation, no real customer capacity claim. Build/RSS/CPU pooled; repeat is warm process, not guaranteed cache hit. Abort on exception or foreign candidate.",
                "completed_sizes": results}, indent=2) + "\n", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("experiment", choices=("pilot", "scale"))
    parser.add_argument("--sizes", nargs="+", type=int, default=[100, 1000, 10000])
    parser.add_argument("--tenants", type=int, default=2)
    parser.add_argument("--queries", type=int, default=12)
    args = parser.parse_args()
    if args.tenants < 1 or args.queries < 1 or any(s < 1 for s in args.sizes):
        parser.error("Sizes, tenants and queries must be positive")
    OUT.mkdir(parents=True, exist_ok=True)
    asyncio.run(pilot() if args.experiment == "pilot" else scale(args.sizes, args.tenants, args.queries))


if __name__ == "__main__":
    main()
