"""Aggregate the fixed V3 exploratory arms and all 36 actual generator calls."""
from __future__ import annotations

import json
from statistics import mean
from typing import Any

from benchmarks.protocol import summarize_latencies_ms
from ragbot.evaluation.corpus import _sha256_file
from ragbot.evaluation.research_fusion import paired_deltas
from ragbot.evaluation.research_statistics import clustered_paired_stats, holm_adjust
from scripts.verification.build_v3_ai_review_snapshot import (
    ARTIFACTS,
    CONFIG,
    TARGET,
    verify_snapshot,
)

OUTPUT = ARTIFACTS / "v3-ai-pilot-combined-analysis.json"


def load(name: str) -> dict[str, Any]:
    return json.loads((ARTIFACTS / name).read_text(encoding="utf-8"))


def frontier(arms: dict[str, dict[str, float]]) -> list[str]:
    return sorted(name for name, a in arms.items() if not any(
        b["ndcg"] >= a["ndcg"] and b["p95_ms"] <= a["p95_ms"]
        and (b["ndcg"] > a["ndcg"] or b["p95_ms"] < a["p95_ms"])
        for other, b in arms.items() if other != name))


def main() -> None:
    verify_snapshot()
    digest = _sha256_file(TARGET / "manifest.json")
    retrieval = load("v3-ai-pilot-retrieval.json")
    rr_names = ["v3-ai-pilot-rerank-mmarco.json", "v3-ai-pilot-rerank-horizon.json"]
    reranks = [load(name) for name in rr_names]
    generation_names = ["v3-ai-pilot-local-generation-sample6.json", "v3-ai-pilot-local-generation-remaining6.json"]
    generation = [load(name) for name in generation_names]
    for item in [retrieval, *reranks, *generation]:
        if item["manifest_sha256"] != digest or item["fallback"] or item["frozen_commit"] != retrieval["frozen_commit"]:
            raise ValueError("Mixed or fallback experiment")
    rows = retrieval["rows"] + [r for x in reranks for r in x["rows"]]
    if len(rows) != 1800 or len({(r["id"], r["strategy"]) for r in rows}) != 1800:
        raise ValueError("Incomplete strategy matrix")
    result: dict[str, Any] = {}
    for split in ("dev", "heldout"):
        selected = [r for r in rows if r["split"] == split and not r["excluded_primary"]]
        arms = {}
        scores = {}
        groups = {r["id"]: r["group"] for r in selected}
        for strategy in sorted({r["strategy"] for r in selected}):
            arm = [r for r in selected if r["strategy"] == strategy]
            a = [r for r in arm if r["metrics"] is not None]
            scores[strategy] = {r["id"]: r["metrics"]["ndcg_at_5"] for r in a}
            arms[strategy] = {"ndcg": mean(scores[strategy].values()), "recall": mean(r["metrics"]["recall_at_5"] for r in a),
                              "complete_evidence": mean(r["metrics"]["complete_evidence_at_5"] for r in a),
                              **summarize_latencies_ms([r["retrieval_ms"] for r in arm]),
                              "answerable": len(a), "language_ndcg": {lang: mean(r["metrics"]["ndcg_at_5"] for r in a if r["language"] == lang)
                                  for lang in sorted({r["language"] for r in a})}}
        comparisons = {}
        pairs = [(name, "bm25") for name in scores if name != "bm25"] + [(name, "rrf_e5") for name in scores if name.startswith("rrf_") and name != "rrf_e5"]
        for alt, baseline in pairs:
            pair = paired_deltas(scores[baseline], scores[alt])
            comparisons[alt + "_vs_" + baseline] = {"paired": pair, "clustered": clustered_paired_stats(pair["deltas"], groups, samples=CONFIG["bootstrap_samples"], seed=CONFIG["seed"])}
        result[split] = {"arms": arms, "pareto_quality_latency": frontier(arms), "comparisons": comparisons,
                         "holm_all_seven": holm_adjust({k: v["clustered"]["permutation_p"] for k, v in comparisons.items() if v["clustered"]["permutation_p"] is not None})}
    gen_rows = [r for x in generation for r in x["rows"]]
    review = load("v3-ai-generation-semantic-review.json")
    reviewed = {(r["id"], r["mode"]): r for r in review["rows"]}
    expected = {(qid, mode) for qid in CONFIG["generator_dev_query_ids"] for mode in CONFIG["generator_contexts"]}
    if {(r["id"], r["mode"]) for r in gen_rows} != expected or len(gen_rows) != len(expected) or reviewed.keys() != expected:
        raise ValueError("Incomplete fixed generator sample")
    gen_summary = {}
    attribution = []
    for mode in CONFIG["generator_contexts"]:
        arm = [r for r in gen_rows if r["mode"] == mode]
        for r in arm:
            j = reviewed[r["id"], mode]
            if j["answer"] != r["answer"] or j["missing_evidence"] != r["missing_evidence"]:
                raise ValueError("Review differs from raw output")
            oracle = reviewed[r["id"], "oracle"]
            if mode != "oracle":
                category = ("correct_core_fact" if j["rating"] == "correct" else
                    "oracle_also_incomplete_or_wrong" if oracle["rating"] != "correct" else
                    "abstention_context_failure" if r["should_abstain"] else
                    "missing_evidence_supported" if r["missing_evidence"] else "context_use_supported")
                attribution.append({"id": r["id"], "mode": mode, "category": category,
                                    "missing_evidence": r["missing_evidence"], "rating": j["rating"], "oracle_rating": oracle["rating"]})
        gen_summary[mode] = {"queries": len(arm), "semantic_review": {rating: sum(reviewed[r["id"], mode]["rating"] == rating for r in arm) for rating in ("correct","partial","wrong")},
                             "lexical_correctness": mean(r["lexical_correctness"] for r in arm),
                             "citation_f1": mean(r["citation_f1"] for r in arm),
                             "rows_with_parsed_citations": sum(bool(r["citations"]) for r in arm),
                             "abstention_accuracy": mean(r["abstention_accuracy"] for r in arm),
                             "missing_evidence_rows": sum(bool(r["missing_evidence"]) for r in arm),
                             "possibly_truncated": sum(r["possibly_truncated"] for r in arm),
                             "end_to_end": summarize_latencies_ms([r["end_to_end_ms"] for r in arm])}
    sources = ["v3-ai-pilot-retrieval.json", *rr_names, *generation_names, "v3-ai-generation-semantic-review.json"]
    payload = {"scope": "Exploratory AI-reviewed frozen V3, not independent gold; no default adoption",
               "manifest_sha256": digest, "source_sha256": {name: _sha256_file(ARTIFACTS / name) for name in sources},
               "retrieval_rows": len(rows), "generation_rows": len(gen_rows), "results": result, "generation": gen_summary,
               "attribution": attribution, "resource_measurements": {
                   "retrieval_shared_process_rss_bytes": retrieval["sampled_peak_rss_bytes"],
                   "reranker_process_rss_bytes": {x["model"]["model"]: x["sampled_peak_rss_bytes"] for x in reranks},
                   "reranker_model_load_ms": {x["model"]["model"]: x["model_load_ms"] for x in reranks},
                   "generator_process_rss_bytes": [x["sampled_peak_rss_bytes"] for x in generation]},
               "limitations": ["The reranked p95 is computed from per-query retrieval + separate rerank component timings, not integrated server time.",
                               "Shared retrieval RSS and separate reranker RSS cannot be summed as an observed per-arm resource value. No three-axis Pareto claim.",
                               "Second split has three clusters and is already evaluated; p-values are exploratory with family correction.",
                               "No independent human semantic grading; correct core fact can coexist with unsupported elaboration and missing citations.",
                               "The two generation runs share the frozen protocol and native BF16 weights but ran at different times with different host load."]}
    with OUTPUT.open("x", encoding="utf-8", newline="\n") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
        f.write("\n")
    print(json.dumps({"frontier": {k:v["pareto_quality_latency"] for k,v in result.items()}, "holm": {k:v["holm_all_seven"] for k,v in result.items()}, "generation":gen_summary}, indent=2))


if __name__ == "__main__":
    main()
