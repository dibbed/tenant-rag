"""Analyze development traces without rerunning retrieval or inspecting held-out outcomes."""
from __future__ import annotations

import csv
import json
import re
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

COMPARED = ("10:dense", "10:rrf", "10:linear_minmax_0.5", "10:linear_minmax_0.9", "50:linear_minmax_0.9")
TAXONOMY = re.compile(r"\d|\b[A-Za-z]+[-_.][A-Za-z0-9._-]+\b")


def read_lines(name: str) -> list[dict[str, Any]]:
    with (OUT / name).open(encoding="utf-8") as file:
        return [json.loads(line) for line in file]


def main() -> None:
    dev = load_eval_queries("dev")
    heldout = load_eval_queries("heldout")
    ddocs = {d for q in dev for d in q.gold_doc_ids}
    hdocs = {d for q in heldout for d in q.gold_doc_ids}
    gold = {q.id: q.gold_doc_ids for q in dev}
    groups = document_components(gold)
    query_by_id = {q.id: q for q in dev}
    traces = {r["id"]: r for r in read_lines("fusion-dev-traces.jsonl")}
    all_rows = read_lines("fusion-dev-per-query.jsonl")
    selected = {}
    diagnostics = Counter()
    severe_examples = []
    fields = ["config", "id", "language", "category", *METRICS,
              "gold_passage_ids", "sparse_ranks", "dense_ranks", "fused_ranks", "failure_at_5"]
    with (OUT / "fusion-dev-per-query.csv").open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=fields)
        writer.writeheader()
        for row in all_rows:
            config, qid = row["config"], row["id"]
            method = config.split(":", 1)[1]
            trace = traces[qid]
            active = {"sparse"} if method == "bm25" else {"dense"} if method == "dense" else {"sparse", "dense"}
            full = {c["id"] for name in active for c in trace[name]}
            failures = {}
            for pid in trace["gold_passage_ids"]:
                stages = row["ranks"]
                ranks = [stages[name][pid] for name in active]
                final = stages["final"][pid]
                if final is not None and final <= 5:
                    status = "retrieved"
                elif all(rank is None for rank in ranks):
                    status = "candidate_window_truncation" if pid in full else "absent_from_active_probe"
                elif final is None:
                    status = "excluded_by_fusion"
                elif len(active) == 2 and any(rank is not None and rank <= 5 for rank in ranks):
                    status = "fusion_demotion"
                else:
                    status = "final_top_k_truncation"
                failures[pid] = status
                diagnostics[(config, status)] += 1
            if config in (*COMPARED, "10:bm25"):
                selected.setdefault(config, {})[qid] = row
            writer.writerow({
                "config": config, "id": qid, "language": row["language"], "category": row["category"],
                **(row["metrics"] or {}),
                "gold_passage_ids": json.dumps(trace["gold_passage_ids"]),
                "sparse_ranks": json.dumps(row["ranks"]["sparse"]),
                "dense_ranks": json.dumps(row["ranks"]["dense"]),
                "fused_ranks": json.dumps(row["ranks"]["final"]),
                "failure_at_5": json.dumps(failures),
            })

    base = selected["10:bm25"]
    # Fixed, interpretable development-only hypotheses. No labels enter routing.
    rule_weights = {}
    adaptive = {}
    for qid, q in query_by_id.items():
        exact = bool(TAXONOMY.search(q.query))
        # Conservative routing: exact-like queries use BM25; others use the
        # 90% sparse fixed fusion candidate. No claim of independent validation.
        adaptive[qid] = base[qid] if exact else selected["10:linear_minmax_0.9"][qid]
        rule_weights[qid] = selected["10:linear_minmax_0.9"][qid] if exact else selected["10:linear_minmax_0.5"][qid]
    selected["adaptive_rule"] = adaptive
    selected["query_weight_rule"] = rule_weights

    neural = json.loads((OUT / "neural-reranker-dev.json").read_text(encoding="utf-8"))
    for row in neural["rows"]:
        selected.setdefault(f'neural:{row["strategy"]}', {})[row["id"]] = {
            "id": row["id"], "language": row["language"], "category": row["category"],
            "metrics": row["after"],
        }

    comparisons = {}
    for name, rows in selected.items():
        if name == "10:bm25":
            continue
        comparisons[name] = {}
        for lang in ("all", "en", "fa"):
            comparisons[name][lang] = {}
            for metric in METRICS:
                b = {q: r["metrics"][metric] for q, r in base.items() if r["metrics"] is not None and (lang == "all" or r["language"] == lang)}
                a = {q: rows[q]["metrics"][metric] for q in b}
                pair = paired_deltas(b, a)
                comparisons[name][lang][metric] = {
                    "paired": pair,
                    "clustered": clustered_paired_stats(pair["deltas"], groups),
                }
                if lang == "all" and metric == "ndcg_at_5":
                    severe_examples.extend({"strategy": name, "id": q, "delta": delta}
                                           for q, delta in pair["deltas"].items() if delta <= -0.25)

    p_values = {name: x["all"]["ndcg_at_5"]["clustered"]["permutation_p"] for name, x in comparisons.items()
                if x["all"]["ndcg_at_5"]["clustered"]["permutation_p"] is not None}
    # This family was selected after inspecting development results. Treat the
    # adjusted p-values as exploratory, not a held-out significance test.
    legacy = {}
    old_base = json.loads((OUT / "baseline-dev-bm25.json").read_text(encoding="utf-8"))["results"]
    for strategy in ("dense", "hybrid", "hybrid_reranked"):
        rows = json.loads((OUT / f"baseline-dev-{strategy}.json").read_text(encoding="utf-8"))["results"]
        legacy[strategy] = {}
        for metric in ("recall_at_5", "mrr", "ndcg_at_5", "citation_f1", "abstention_accuracy"):
            legacy[strategy][metric] = paired_deltas(
                {r["id"]: r[metric] for r in old_base if metric in r},
                {r["id"]: r[metric] for r in rows if metric in r},
            )
    payload = {
        "split": "dev", "method": "gold-document connected components; 2000 cluster bootstrap and sign-flip replicates",
        "warning": "Exploratory; v1 topics shared across splits, no new held-out outcomes examined, no independent annotation asserted.",
        "corpus_audit": {
            "dev_reference_documents": len(ddocs), "heldout_reference_documents": len(hdocs),
            "shared_reference_documents": len(ddocs & hdocs),
            "dev_language": dict(Counter(q.language for q in dev)),
            "heldout_language": dict(Counter(q.language for q in heldout)),
            "dev_tenants": dict(Counter(q.tenant_id for q in dev)),
            "heldout_tenants": dict(Counter(q.tenant_id for q in heldout)),
            "answerable_dev_groups": len({groups[q.id] for q in dev if q.gold_doc_ids}),
        },
        "comparisons": comparisons, "holm_ndcg_at_5": holm_adjust(p_values),
        "legacy_paired": legacy,
        "failure_counts": {f"{config}:{status}": count for (config, status), count in sorted(diagnostics.items())},
        "severe_examples": sorted(severe_examples, key=lambda x: (x["strategy"], x["delta"], x["id"])),
        "adaptive_rule": {
            "exact_like_count": sum(bool(TAXONOMY.search(q.query)) for q in dev),
            "other_count": sum(not TAXONOMY.search(q.query) for q in dev),
            "mean_ndcg_at_5": mean(r["metrics"]["ndcg_at_5"] for r in adaptive.values() if r["metrics"] is not None),
            "cost": "Query-only rule; counterfactual quality on cached lists, not measured end-to-end routing latency.",
        },
    }
    (OUT / "research-analysis-dev.json").write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"audit": payload["corpus_audit"], "adaptive": payload["adaptive_rule"], "holm": payload["holm_ndcg_at_5"]}))


if __name__ == "__main__":
    main()
