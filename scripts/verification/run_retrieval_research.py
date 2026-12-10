"""Development-only, retrieval-stage experiment using existing tenant-scoped stores.

Run from repository root: python -m scripts.verification.run_retrieval_research
No production configuration, remote models, or held-out evaluation is used.
"""

from __future__ import annotations

import asyncio
import csv
import json
import time
from pathlib import Path
from statistics import mean
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING, Any

from ragbot.evaluation.corpus import (
    load_corpus_documents,
    load_eval_queries,
    verify_corpus_manifest,
)
from ragbot.evaluation.metrics import ndcg_at_k, recall_at_k, reciprocal_rank
from ragbot.evaluation.research_fusion import Candidate, fuse, paired_deltas
from ragbot.evaluation.runner import RAGEvaluationRunner, contextualize_eval_query

if TYPE_CHECKING:
    from ragbot.rag.store.base import VectorDocument

OUT = Path("docs/research/retrieval-optimization/artifacts")
WINDOWS = (5, 10, 20, 50, 100)
WEIGHTS = tuple(i / 10 for i in range(11))
METRICS = ("recall_at_5", "recall_at_10", "mrr_at_10", "ndcg_at_5", "ndcg_at_10")


def snapshot(docs: list[VectorDocument], tenant: str, *, sparse: bool) -> list[Candidate]:
    result = []
    for doc in docs:
        meta = doc.metadata
        if meta.get("tenant_id") != tenant:
            raise ValueError("Unauthorized candidate before fusion")
        score = meta.get("bm25_score") if sparse else doc.score
        if score is None:
            raise ValueError("Missing retriever score")
        result.append(Candidate(tenant, str(meta.get("passage_id") or doc.id), float(score)))
    return result


def ranks(items: list[Candidate], gold: set[str]) -> dict[str, int | None]:
    by_id = {x.passage_id: i for i, x in enumerate(items, 1)}
    return {pid: by_id.get(pid) for pid in sorted(gold)}


def serialize(items: list[Candidate]) -> list[dict[str, Any]]:
    return [{"id": x.passage_id, "score": x.score, "rank": i} for i, x in enumerate(items, 1)]


def measure(items: list[Candidate], gold: set[str]) -> dict[str, float]:
    ids = list(dict.fromkeys(x.passage_id for x in items))[:10]
    return {
        "recall_at_5": recall_at_k(ids, gold, 5),
        "recall_at_10": recall_at_k(ids, gold, 10),
        "mrr_at_10": reciprocal_rank(ids, gold),
        "ndcg_at_5": ndcg_at_k(ids, gold, 5),
        "ndcg_at_10": ndcg_at_k(ids, gold, 10),
    }


def failure(pid: str, sparse: list[Candidate], dense: list[Candidate],
            fused: list[Candidate], full: set[str], cutoff: int = 5) -> str:
    pool = {x.passage_id for x in sparse + dense}
    if pid not in pool:
        return "candidate_window_truncation" if pid in full else "absent_from_both_at_probe_limit"
    pos = next((i for i, x in enumerate(fused, 1) if x.passage_id == pid), None)
    if pos is None:
        return "excluded_by_fusion"
    if pos > cutoff:
        return "final_top_k_truncation"
    return "retrieved"


def summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    eligible = [r for r in rows if r["metrics"] is not None]
    return {
        "queries": len(rows),
        "answerable": len(eligible),
        **{m: mean(r["metrics"][m] for r in eligible) if eligible else None for m in METRICS},
    }


async def run() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    manifest = verify_corpus_manifest()
    docs = load_corpus_documents()
    queries = load_eval_queries("dev")
    runner = RAGEvaluationRunner()
    # Candidate lists are generated once at the maximum probe window. Quality
    # comparisons use prefixes; measured probe times are NOT strategy latency.
    configs: dict[str, list[dict[str, Any]]] = {}
    traces = []
    with TemporaryDirectory(prefix="retrieval_research_") as tmp:
        engines = await runner._build_tenant_stores(docs, Path(tmp))
        for q in queries:
            store, hybrid, _ = engines[q.tenant_id]
            query = contextualize_eval_query(q.query, q.conversation_history)
            start = time.perf_counter()
            sparse = snapshot(await hybrid.keyword_store.search(hybrid._extract_keywords(query), k=100), q.tenant_id, sparse=True)
            sparse_ms = (time.perf_counter() - start) * 1000
            start = time.perf_counter()
            embedding = await runner.embedder.embed_single(query)
            dense = snapshot(list((await store.search(embedding, top_k=100)).documents), q.tenant_id, sparse=False)
            dense_ms = (time.perf_counter() - start) * 1000
            gold = set(q.gold_passage_ids)
            full = {x.passage_id for x in sparse + dense}
            traces.append({
                "id": q.id, "tenant_id": q.tenant_id, "language": q.language,
                "category": q.category, "should_abstain": q.should_abstain,
                "gold_passage_ids": sorted(gold), "gold_doc_ids": sorted(q.gold_doc_ids),
                "sparse": serialize(sparse), "dense": serialize(dense),
                "sparse_probe_ms": sparse_ms, "dense_probe_ms": dense_ms,
            })
            for window in WINDOWS:
                # Equal requested total budget: single 2*window (capped by probe),
                # hybrid window per arm. Actual counts may be smaller.
                left, right = sparse[:window], dense[:window]
                singles = {"bm25": sparse[:2 * window], "dense": dense[:2 * window]}
                results = {**singles, "rrf": fuse(left, right, tenant=q.tenant_id)}
                for weight in WEIGHTS:
                    for normalization in ("minmax", "rank"):
                        name = f"linear_{normalization}_{weight:.1f}"
                        results[name] = fuse(left, right, tenant=q.tenant_id, method="linear",
                                             sparse_weight=weight, normalization=normalization)
                for name, result in results.items():
                    active_left = singles["bm25"] if name == "bm25" else [] if name == "dense" else left
                    active_right = singles["dense"] if name == "dense" else [] if name == "bm25" else right
                    row = {
                        "id": q.id, "language": q.language, "category": q.category,
                        "metrics": measure(result, gold) if gold else None,
                        "ranks": {"sparse": ranks(active_left, gold), "dense": ranks(active_right, gold), "final": ranks(result, gold)},
                        "failure_at_5": {pid: failure(pid, active_left, active_right, result, full) for pid in sorted(gold)},
                        "final": serialize(result[:10]),
                    }
                    configs.setdefault(f"{window}:{name}", []).append(row)
    summaries = {}
    for config, rows in configs.items():
        window, _ = config.split(":", 1)
        baseline = configs[f"{window}:bm25"]
        paired = {}
        for metric in METRICS:
            b = {r["id"]: r["metrics"][metric] for r in baseline if r["metrics"] is not None}
            a = {r["id"]: r["metrics"][metric] for r in rows if r["metrics"] is not None}
            comparison = paired_deltas(b, a)
            paired[metric] = {k: v for k, v in comparison.items() if k != "deltas"}
        summaries[config] = {
            "overall": summarize(rows),
            "by_language": {lang: summarize([r for r in rows if r["language"] == lang]) for lang in sorted({r["language"] for r in rows})},
            "by_category": {cat: summarize([r for r in rows if r["category"] == cat]) for cat in sorted({r["category"] for r in rows})},
            "paired_vs_bm25": paired,
        }
    payload = {"split": "dev", "manifest": manifest, "model": "deterministic-bilingual-hash-384",
               "probe_limit": 100, "windows": WINDOWS, "weights": WEIGHTS,
               "budget_note": "Single requested 2*window capped at 100; hybrid window per arm; exclude window=100 from matched-budget claims.",
               "retrieval_only": True, "reranking": None, "summaries": summaries}
    (OUT / "fusion-dev-summary.json").write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    with (OUT / "fusion-dev-traces.jsonl").open("w", encoding="utf-8") as file:
        for trace in traces:
            file.write(json.dumps(trace, ensure_ascii=False) + "\n")
    with (OUT / "fusion-dev-per-query.jsonl").open("w", encoding="utf-8") as file:
        for name, rows in configs.items():
            for row in rows:
                file.write(json.dumps({"config": name, **row}, ensure_ascii=False) + "\n")
    with (OUT / "fusion-dev-summary.csv").open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=["config", "language", "queries", "answerable", *METRICS])
        writer.writeheader()
        for config, summary in summaries.items():
            writer.writerow({"config": config, "language": "all", **summary["overall"]})
            for lang, values in summary["by_language"].items():
                writer.writerow({"config": config, "language": lang, **values})
    best = sorted(summaries, key=lambda x: (-summaries[x]["overall"]["ndcg_at_5"], x))[:5]
    print(json.dumps({x: summaries[x]["overall"] for x in best}, indent=2))


if __name__ == "__main__":
    asyncio.run(run())
