"""Second multilingual reranker, pinned and offline, on identical E5 dev candidates."""
from __future__ import annotations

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

import numpy as np
import psutil
import torch
from huggingface_hub import snapshot_download
from sentence_transformers import CrossEncoder

from ragbot.evaluation.corpus import (
    load_corpus_documents,
    load_eval_queries,
    verify_corpus_manifest,
)
from ragbot.evaluation.metrics import percentile_ms
from ragbot.evaluation.research_fusion import Candidate, paired_deltas
from ragbot.evaluation.research_statistics import (
    clustered_paired_stats,
    document_components,
    holm_adjust,
)
from ragbot.evaluation.runner import contextualize_eval_query
from scripts.verification.run_retrieval_research import METRICS, OUT, measure, serialize

MODEL = "Horizon-Labs/multilingual-reranker-small"
REVISION = "ab6e3ce89956cd33d919807137848b90a5cce77d"
FILES = ("model.safetensors", "config.json", "tokenizer.json", "tokenizer_config.json",
         "special_tokens_map.json", "LICENSE", "NOTICE", "README.md")
STRATEGIES = ("bm25", "dense_e5", "rrf_e5", "linear_e5_0.9")


def main() -> None:
    target = OUT / "second-reranker-dev.json"
    if target.exists():
        raise FileExistsError(target)
    verify_corpus_manifest()
    source = OUT / "neural-dense-dev.json"
    payload = json.loads(source.read_text(encoding="utf-8"))
    if payload["split"] != "dev" or payload["fallback"] or payload["revision"] != "614241f622f53c4eeff9890bdc4f31cfecc418b3":
        raise ValueError("Wrong candidate source")
    for rel, expected in payload["corpus_sha256"].items():
        raw = Path(rel.replace("\\", "/")).read_bytes()
        lf = raw.replace(b"\r\n", b"\n")
        if expected not in {hashlib.sha256(x).hexdigest() for x in (raw, lf, lf.replace(b"\n", b"\r\n"))}:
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
    torch.set_num_threads(min(4, os.cpu_count() or 1))
    path = Path(snapshot_download(MODEL, revision=REVISION, local_files_only=True,
                                  allow_patterns=list(FILES), token=False))
    if not all((path / name).is_file() for name in FILES):
        raise RuntimeError("Pinned snapshot incomplete")
    if json.loads((path / "config.json").read_text(encoding="utf-8")).get("auto_map"):
        raise ValueError("Remote code not permitted")
    t0 = time.perf_counter()
    model = CrossEncoder(str(path), device="cpu", trust_remote_code=False, local_files_only=True,
                         model_kwargs={"use_safetensors": True}, max_length=512)
    load_ms = (time.perf_counter() - t0) * 1000
    smoke = np.asarray(model.predict([("What is retention?", "Retention is 30 days."),
        ("مدت نگهداری چقدر است؟", "مدت نگهداری ۳۰ روز است.")],
        show_progress_bar=False), dtype=float)
    if smoke.shape != (2,) or not np.isfinite(smoke).all():
        raise RuntimeError("Multilingual smoke failed")
    process = psutil.Process()
    peak = process.memory_info().rss
    rows = []
    for i, (qid, q) in enumerate(queries.items(), 1):
        inputs = {}
        for name, row in traces[qid].items():
            candidates = [Candidate(q.tenant_id, x["id"], float(x["score"])) for x in row["final"]]
            if len(candidates) > 10 or len({c.passage_id for c in candidates}) != len(candidates):
                raise ValueError("Invalid candidate count")
            if any(not math.isfinite(c.score) or (q.tenant_id, c.passage_id) not in docs for c in candidates):
                raise ValueError("Invalid candidate scope/score")
            inputs[name] = candidates
        query = contextualize_eval_query(q.query, q.conversation_history)
        ids = sorted({c.passage_id for cs in inputs.values() for c in cs})
        pairs = [(query, docs[q.tenant_id, pid].content) for pid in ids]
        t0 = time.perf_counter()
        scores = np.asarray(model.predict(pairs, batch_size=8, show_progress_bar=False), dtype=float) if pairs else np.empty(0)
        union_ms = (time.perf_counter() - t0) * 1000
        if scores.shape != (len(ids),) or not np.isfinite(scores).all():
            raise ValueError("Invalid scalar scores")
        by_id = dict(zip(ids, map(float, scores), strict=True))
        gold = set(q.gold_passage_ids)
        for name, candidates in inputs.items():
            ranked = sorted((Candidate(q.tenant_id, c.passage_id, by_id[c.passage_id])
                             for c in candidates), key=lambda c: -c.score)
            rows.append({"id": qid, "tenant_id": q.tenant_id, "language": q.language,
                         "category": q.category, "strategy": name, "union_count": len(ids),
                         "union_scoring_ms": union_ms,
                         "before": measure(candidates, gold) if gold else None,
                         "after": measure(ranked, gold) if gold else None,
                         "ranked": serialize(ranked)})
        peak = max(peak, process.memory_info().rss)
        if i % 10 == 0:
            print(f"Scored {i}/{len(queries)}", flush=True)
    summary = {}
    groups = document_components({qid: q.gold_doc_ids for qid, q in queries.items()})
    comparisons = {}
    for name in STRATEGIES:
        matched = [r for r in rows if r["strategy"] == name]
        stats = {}
        for lang in ("all", "en", "fa"):
            eligible = [r for r in matched if r["before"] is not None and (lang == "all" or r["language"] == lang)]
            stats[lang] = {stage: {metric: mean(r[stage][metric] for r in eligible) for metric in METRICS}
                           for stage in ("before", "after")}
        summary[name] = stats
        eligible = [r for r in matched if r["before"] is not None]
        paired = paired_deltas({r["id"]: r["before"]["ndcg_at_5"] for r in eligible},
                               {r["id"]: r["after"]["ndcg_at_5"] for r in eligible})
        comparisons[name] = {"paired": paired, "clustered": clustered_paired_stats(paired["deltas"], groups)}
    p = {name: x["clustered"]["permutation_p"] for name, x in comparisons.items()
         if x["clustered"]["permutation_p"] is not None}
    union_times = [r["union_scoring_ms"] for r in rows if r["strategy"] == "bm25"]
    result = {"model": MODEL, "revision": REVISION, "license": "Apache-2.0",
              "source_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
              "runner_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
              "python": platform.python_version(), "platform": platform.platform(),
              "torch": torch.__version__, "threads": torch.get_num_threads(),
              "model_load_ms": load_ms, "weights_bytes": (path / "model.safetensors").stat().st_size,
              "weights_sha256": hashlib.file_digest((path / "model.safetensors").open("rb"), "sha256").hexdigest(),
              "sampled_peak_rss_bytes": peak, "split": "dev", "fallback": False,
              "union_p50_ms": percentile_ms(union_times, 50), "union_p95_ms": percentile_ms(union_times, 95),
              "union_p99_ms": percentile_ms(union_times, 99),
              "max_length": 512, "batch_size": 8, "summary": summary,
              "comparisons": comparisons, "holm_p": holm_adjust(p), "rows": rows,
              "limitation": "Rank-only stored top-10 candidates, shared union timing, no threshold, no held-out or production claim."}
    with target.open("x", encoding="utf-8") as file:
        json.dump(result, file, indent=2)
        file.write("\n")
    print(json.dumps({name: stats["all"]["after"]["ndcg_at_5"] for name, stats in summary.items()}), flush=True)


if __name__ == "__main__":
    main()
