"""Paired development-only analysis of the pinned E5 experiment."""

from __future__ import annotations

import csv
import hashlib
import json
from collections import Counter
from statistics import mean
from typing import Any

from ragbot.evaluation.corpus import load_eval_queries
from ragbot.evaluation.research_fusion import paired_deltas
from ragbot.evaluation.research_statistics import (
    clustered_paired_stats,
    document_components,
    holm_adjust,
)
from scripts.verification.run_retrieval_research import METRICS, OUT

STRATEGIES = ("bm25", "dense_e5", "rrf_e5", "linear_e5_0.9")


def main() -> None:
    source = OUT / "neural-dense-dev.json"
    payload = json.loads(source.read_text(encoding="utf-8"))
    queries = {q.id: q for q in load_eval_queries("dev")}
    groups = document_components({qid: q.gold_doc_ids for qid, q in queries.items()})
    by_strategy: dict[str, dict[str, Any]] = {name: {} for name in STRATEGIES}
    for row in payload["rows"]:
        qid = row["id"]
        query = queries[qid]
        rows = by_strategy[row["strategy"]]
        if qid in rows or row["tenant_id"] != query.tenant_id or row["language"] != query.language:
            raise ValueError("Duplicate or mismatched evaluation row")
        if (row["metrics"] is None) != (not query.gold_passage_ids):
            raise ValueError("Invalid answerability denominator")
        rows[qid] = row
    if any(rows.keys() != queries.keys() for rows in by_strategy.values()):
        raise ValueError("Incomplete paired evaluation")
    base = by_strategy["bm25"]
    eligible = [qid for qid in sorted(queries) if base[qid]["metrics"] is not None]
    comparisons = {}
    for name in STRATEGIES[1:]:
        rows = by_strategy[name]
        slices = {}
        for lang in ("all", "en", "fa"):
            ids = [qid for qid in eligible if lang == "all" or queries[qid].language == lang]
            if not ids:
                continue
            slices[lang] = {}
            for metric in METRICS:
                paired = paired_deltas(
                    {qid: base[qid]["metrics"][metric] for qid in ids},
                    {qid: rows[qid]["metrics"][metric] for qid in ids},
                )
                slices[lang][metric] = {
                    "paired": paired,
                    "clustered": clustered_paired_stats(paired["deltas"], groups),
                }
        categories = {}
        for category in sorted({queries[qid].category for qid in eligible}):
            ids = [qid for qid in eligible if queries[qid].category == category]
            categories[category] = {
                "count": len(ids),
                "bm25_ndcg_at_5": mean(base[qid]["metrics"]["ndcg_at_5"] for qid in ids),
                "alternative_ndcg_at_5": mean(rows[qid]["metrics"]["ndcg_at_5"] for qid in ids),
            }
        comparisons[name] = {"by_language": slices, "by_category": categories}
    p_values = {
        name: data["by_language"]["all"]["ndcg_at_5"]["clustered"]["permutation_p"]
        for name, data in comparisons.items()
        if data["by_language"]["all"]["ndcg_at_5"]["clustered"]["permutation_p"] is not None
    }
    result = {
        "source_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
        "split": "dev",
        "warning": "Exploratory; not a confirmatory held-out or independent human-reviewed benchmark.",
        "queries": len(queries),
        "answerable": len(eligible),
        "languages": dict(Counter(queries[qid].language for qid in eligible)),
        "comparisons": comparisons,
        "holm_ndcg_at_5": holm_adjust(p_values),
    }
    (OUT / "neural-dense-analysis-dev.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    fields = ["strategy", "id", "language", "category", "tenant_id", *METRICS,
              "ndcg_at_5_delta_vs_bm25", "probe_or_estimated_ms"]
    with (OUT / "neural-dense-per-query-dev.csv").open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=fields)
        writer.writeheader()
        for rows in by_strategy.values():
            for qid, row in sorted(rows.items()):
                metrics = row["metrics"]
                writer.writerow({
                    **{field: row[field] for field in ("strategy", "id", "language", "category", "tenant_id", "probe_or_estimated_ms")},
                    **(metrics or {}),
                    "ndcg_at_5_delta_vs_bm25": metrics["ndcg_at_5"] - base[qid]["metrics"]["ndcg_at_5"] if metrics else None,
                })
    print(json.dumps({
        name: {
            **{key: data["by_language"]["all"]["ndcg_at_5"]["paired"][key]
               for key in ("mean_delta", "wins", "ties", "losses", "severe_losses")},
            **{key: data["by_language"]["all"]["ndcg_at_5"]["clustered"][key]
               for key in ("mean_ci95", "clusters", "permutation_p", "effect_size_dz")},
            "holm_p": result["holm_ndcg_at_5"].get(name),
        } for name, data in comparisons.items()
    }, indent=2))


if __name__ == "__main__":
    main()
