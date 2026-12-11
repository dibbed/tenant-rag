"""Validate all six V3 HTTP arm artifacts and compare the exploratory tradeoffs."""
from __future__ import annotations

import json
from typing import Any

from ragbot.evaluation.corpus import _sha256_file
from scripts.verification.build_v3_ai_review_snapshot import (
    ARTIFACTS,
    CONFIG,
    TARGET,
    verify_snapshot,
)

ARMS = ("bm25", "dense_e5", "rrf_e5", "rank_linear_e5_0.9", "rrf_mmarco", "rrf_horizon")
OUTPUT = ARTIFACTS / "v3-http-combined.json"


def main() -> None:
    verify_snapshot()
    digest = _sha256_file(TARGET / "manifest.json")
    queries = CONFIG["generator_dev_query_ids"][:6]
    expected = {(q, phase, width) for q in queries for phase, widths in
                (("uncached", (1, 4, 8)), ("prime", (1,)), ("warm", (1, 4, 8))) for width in widths}
    quality = json.loads((ARTIFACTS / "v3-ai-pilot-combined-analysis.json").read_text(encoding="utf-8"))
    if quality["manifest_sha256"] != digest:
        raise ValueError("Mixed corpus")
    arms: dict[str, dict[str, Any]] = {}
    files = {}
    for arm in ARMS:
        path = ARTIFACTS / f"v3-http-{arm}.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        rows = data["rows"]
        if (data["arm"] != arm or data["manifest_sha256"] != digest or data["query_ids"] != queries
                or len(rows) != len(expected) or {(r["query_id"], r["phase"], r["width"]) for r in rows} != expected
                or data["fallback"] or data["scope_violations"] or data["http_errors"]
                or any(r["status"] != 200 or (r["phase"] == "uncached" and r["cached"]) for r in rows)):
            raise ValueError(f"Incomplete or invalid {arm} HTTP benchmark")
        files[path.name] = _sha256_file(path)
        arms[arm] = {"dev_corpus_ndcg": quality["results"]["dev"]["arms"][arm]["ndcg"],
                     "second_split_ndcg": quality["results"]["heldout"]["arms"][arm]["ndcg"],
                     "uncached_p95_ms": {width: v["p95_ms"] for width, v in data["summary"]["uncached"].items()},
                     "warm_p95_ms": {width: v["p95_ms"] for width, v in data["summary"]["warm"].items()},
                     "warm_hits": sum(r["cached"] for r in rows if r["phase"] == "warm"),
                     "rss_bytes": data["sampled_peak_rss_bytes"], "ready_after_setup_start_ms": data["ready_after_start_ms"],
                     "model_load_ms": data["model_load_ms"], "index_build_ms": data["index_build_ms"],
                     "runner_sha256": data["runner_sha256"], "rows": len(rows)}
    # Cross-experiment descriptive frontier, NOT a matched statistical estimate.
    def frontier() -> list[str]:
        return sorted(a for a, x in arms.items() if not any(
            y["dev_corpus_ndcg"] >= x["dev_corpus_ndcg"] and y["uncached_p95_ms"]["1"] <= x["uncached_p95_ms"]["1"]
            and y["rss_bytes"] <= x["rss_bytes"] and (y["dev_corpus_ndcg"] > x["dev_corpus_ndcg"]
                 or y["uncached_p95_ms"]["1"] < x["uncached_p95_ms"]["1"] or y["rss_bytes"] < x["rss_bytes"])
            for b, y in arms.items() if b != a))
    result = {"scope": "Six separate fresh Python processes; actual loopback HTTP query/auth/service path; matched experimental retriever adapter; deterministic QA; ephemeral authority; no Redis or external provider",
              "manifest_sha256": digest, "source_sha256": files, "rows": sum(a["rows"] for a in arms.values()),
              "arms": arms, "descriptive_cross_experiment_frontier": frontier(),
              "limitations": ["Six standalone development queries, different sample from dev corpus quality; no production-quality or significance claim.",
                              "Width 8 actually launches at most six simultaneous requests.",
                              "Nearest-rank p95 for n=6 is max, not a stable tail estimate.",
                              "RSS sampled at checkpoints, not OS high-water mark; setup timer starts after imports.",
                              "Horizon ran later, after correcting snapshot allow-list only; preserve both runner hashes and original failed attempt.",
                              "Warm semantic-cache hits may skip retrieval; BM25 warm 15/18 vs other arms 18/18.",
                              "No live LLM HTTP serving, multi-process database/cache coherence, sustained load, or default adoption.",
                              "Benchmark predates the subsequent Redis-configured semantic-answer bypass and version recheck."]}
    with OUTPUT.open("x", encoding="utf-8", newline="\n") as f:
        json.dump(result, f, indent=2)
        f.write("\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
