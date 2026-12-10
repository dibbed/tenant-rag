"""Fixed-config neural retrieval and rank-only replay on the AI-reviewed pilot.

Never use this experimental runner as the release or independent-human gate.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import math
import os
import subprocess
import time
from collections import defaultdict
from pathlib import Path
from statistics import mean
from tempfile import TemporaryDirectory
from typing import Any

import numpy as np
import psutil
import torch
from huggingface_hub import snapshot_download
from sentence_transformers import CrossEncoder, SentenceTransformer

from benchmarks.protocol import capture_environment_metadata, summarize_latencies_ms
from ragbot.evaluation.corpus import (
    _read_jsonl,
    _sha256_file,
    load_corpus_documents,
    load_eval_queries,
)
from ragbot.evaluation.research_fusion import Candidate, fuse, paired_deltas
from ragbot.evaluation.research_statistics import clustered_paired_stats, holm_adjust
from ragbot.evaluation.runner import contextualize_eval_query
from ragbot.rag.retrieve.hybrid_search import HybridRetriever, SimpleKeywordStore
from ragbot.rag.store.base import VectorDocument
from ragbot.rag.store.faiss_store import FAISSStore
from scripts.verification.build_v3_ai_review_snapshot import (
    ARTIFACTS,
    CONFIG,
    TARGET,
    verify_snapshot,
)
from scripts.verification.run_neural_dense_research import MODEL_FILES
from scripts.verification.run_retrieval_research import measure, serialize, snapshot

RETRIEVAL = ARTIFACTS / "v3-ai-pilot-retrieval.json"
FROZEN_COMMIT = "98143666223f2c5514e1388ec2656fc7c20f6f68"


def _dump(path: Path, payload: Any) -> None:
    with path.open("x", encoding="utf-8", newline="\n") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
        f.write("\n")


def _prepare() -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
    m = verify_snapshot()
    expected = subprocess.check_output(
        ["git", "show", FROZEN_COMMIT + ":" + TARGET.as_posix() + "/manifest.json"]
    ).replace(b"\r\n", b"\n")
    if expected != (TARGET / "manifest.json").read_bytes().replace(b"\r\n", b"\n"):
        raise ValueError("Frozen snapshot changed")
    queries = {q["id"]: q for split in ("dev", "heldout")
               for q in _read_jsonl(TARGET / f"{split}_queries.jsonl")}
    torch.set_num_threads(min(4, os.cpu_count() or 1))
    return m, queries


def graded_ndcg(ranking: list[Candidate], grades: dict[str, int], k: int = 5) -> float:
    actual = sum((2 ** grades.get(c.passage_id, 0) - 1) / math.log2(i + 2)
                 for i, c in enumerate(ranking[:k]))
    ideal = sum((2 ** grade - 1) / math.log2(i + 2)
                for i, grade in enumerate(sorted(grades.values(), reverse=True)[:k]))
    return actual / ideal if ideal else 0.0


def record(q: dict[str, Any], strategy: str, ranking: list[Candidate], ms: float) -> dict[str, Any]:
    gold = set(q["gold_passage_ids"])
    if any(c.tenant_id != q["tenant_id"] or not math.isfinite(c.score) for c in ranking):
        raise ValueError("Invalid candidate scope/score")
    if len({c.passage_id for c in ranking}) != len(ranking):
        raise ValueError("Duplicate candidate identity")
    metrics = measure(ranking, gold) if gold else None
    if metrics is not None:
        metrics["graded_ndcg_at_5"] = graded_ndcg(ranking, q["relevance_grades"])
        metrics["complete_evidence_at_5"] = float(gold <= {c.passage_id for c in ranking[:5]})
    return {"id": q["id"], "strategy": strategy, "split": q["split"], "tenant_id": q["tenant_id"],
            "language": q["language"], "category": q["category"], "group": q["dependency_group"],
            "family": q["family"], "excluded_primary": q["excluded_primary"], "metrics": metrics,
            "ranked": serialize(ranking[:10]), "retrieval_ms": ms}


def summarize(rows: list[dict[str, Any]], baseline: str) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for split in ("dev", "heldout"):
        selected = [r for r in rows if r["split"] == split and not r["excluded_primary"]]
        summary: dict[str, Any] = {}
        paired: dict[str, Any] = {}
        baseline_scores = {r["id"]: r["metrics"]["ndcg_at_5"] for r in selected
                           if r["strategy"] == baseline and r["metrics"] is not None}
        groups = {r["id"]: r["group"] for r in selected}
        for strategy in sorted({r["strategy"] for r in selected}):
            arm = [r for r in selected if r["strategy"] == strategy]
            def stats(items: list[dict[str, Any]]) -> dict[str, Any]:
                answered = [r for r in items if r["metrics"] is not None]
                keys = list(answered[0]["metrics"]) if answered else []
                return {"queries": len(items), "answerable": len(answered),
                        **{k: mean(r["metrics"][k] for r in answered) for k in keys},
                        **summarize_latencies_ms([r["retrieval_ms"] for r in items])}
            summary[strategy] = {"all": stats(arm)}
            for field in ("language", "tenant_id", "category"):
                summary[strategy]["by_" + field] = {
                    value: stats([r for r in arm if r[field] == value])
                    for value in sorted({r[field] for r in arm})}
            if strategy != baseline:
                alternative = {r["id"]: r["metrics"]["ndcg_at_5"] for r in arm if r["metrics"] is not None}
                comparison = paired_deltas(baseline_scores, alternative)
                paired[strategy] = {"paired": comparison,
                    "clustered": clustered_paired_stats(comparison["deltas"], groups,
                        samples=CONFIG["bootstrap_samples"], seed=CONFIG["seed"])}
        result[split] = {"summary": summary, "comparisons_vs_" + baseline: paired,
                         "holm_p": holm_adjust({k: v["clustered"]["permutation_p"] for k, v in paired.items()
                                                if v["clustered"]["permutation_p"] is not None})}
    return result


async def retrieval() -> None:
    if RETRIEVAL.exists():
        raise FileExistsError(RETRIEVAL)
    manifest, qraw = _prepare()
    model_dir = Path(snapshot_download(CONFIG["embedding_model"], revision=CONFIG["embedding_revision"],
                                       local_files_only=True, allow_patterns=MODEL_FILES, token=False))
    if not all((model_dir / name).is_file() for name in MODEL_FILES):
        raise RuntimeError("Pinned E5 snapshot incomplete")
    process = psutil.Process()
    started = time.perf_counter()
    model = SentenceTransformer(str(model_dir), device="cpu", trust_remote_code=False, local_files_only=True)
    model_load_ms = (time.perf_counter() - started) * 1000
    peak = process.memory_info().rss
    smoke = model.encode(["query: What is retention?", "query: مدت نگهداری چقدر است؟", "passage: Retention is 30 days."],
                         normalize_embeddings=True, show_progress_bar=False)
    if smoke.shape != (3, 384) or not np.isfinite(smoke).all() or not np.allclose(np.linalg.norm(smoke, axis=1), 1, atol=1e-5):
        raise ValueError("E5 multilingual smoke failed")
    rows = []
    builds = {}
    all_docs = load_corpus_documents(TARGET)
    for split in ("dev", "heldout"):
        with TemporaryDirectory(prefix="v3_ai_pilot_") as tmp:
            docs_by_tenant: dict[str, list[Any]] = defaultdict(list)
            for d in all_docs:
                if d.metadata["split"] == split:
                    docs_by_tenant[d.tenant_id].append(d)
            engines = {}
            start = time.perf_counter()
            for tenant, docs in docs_by_tenant.items():
                vectors = model.encode(["passage: " + d.content for d in docs], normalize_embeddings=True,
                                       batch_size=32, show_progress_bar=False)
                store = FAISSStore(store_path=str(Path(tmp) / tenant), embedding_dimension=384)
                vdocs = [VectorDocument(id=d.passage_id, content=d.content, embedding=v.tolist(),
                         metadata={**d.metadata, "tenant_id": tenant, "doc_id": d.doc_id,
                                   "passage_id": d.passage_id, "language": d.language})
                         for d, v in zip(docs, vectors, strict=True)]
                await store.add_documents(vdocs)
                keyword = SimpleKeywordStore()
                await keyword.add_documents(vdocs)
                hybrid = HybridRetriever(store, keyword_store=keyword, embedder=None, tenant_id=tenant)
                engines[tenant] = (store, hybrid)
            builds[split] = {"ms": (time.perf_counter() - start) * 1000,
                             "documents": sum(map(len, docs_by_tenant.values())),
                             "persisted_bytes": sum(p.stat().st_size for p in Path(tmp).rglob("*") if p.is_file())}
            strategies = tuple(CONFIG["strategies"])
            for i, q in enumerate(load_eval_queries(split, TARGET)):
                store, hybrid = engines[q.tenant_id]
                query = contextualize_eval_query(q.query, q.conversation_history)
                for strategy in strategies[i % 4:] + strategies[:i % 4]:
                    t0 = time.perf_counter()
                    left: list[Candidate] = []
                    right: list[Candidate] = []
                    if strategy != "dense_e5":
                        k = CONFIG["single_window"] if strategy == "bm25" else CONFIG["hybrid_window_per_arm"]
                        left = snapshot(await hybrid.keyword_store.search(hybrid._extract_keywords(query), k=k),
                                        q.tenant_id, sparse=True)
                    if strategy != "bm25":
                        k = CONFIG["single_window"] if strategy == "dense_e5" else CONFIG["hybrid_window_per_arm"]
                        vector = model.encode(["query: " + query], normalize_embeddings=True,
                                              show_progress_bar=False)[0].tolist()
                        right = snapshot(list((await store.search(vector, top_k=k)).documents),
                                         q.tenant_id, sparse=False)
                    if strategy == "bm25":
                        ranking = left
                    elif strategy == "dense_e5":
                        ranking = right
                    else:
                        ranking = fuse(left, right, tenant=q.tenant_id,
                            method="rrf" if strategy == "rrf_e5" else "linear",
                            sparse_weight=CONFIG["sparse_weight"], normalization=CONFIG["normalization"],
                            rank_constant=CONFIG["rank_constant"])
                    ms = (time.perf_counter() - t0) * 1000
                    rows.append(record(qraw[q.id], strategy, ranking, ms))
                peak = max(peak, process.memory_info().rss)
                if (i + 1) % 25 == 0:
                    print(f"{split}: {i+1} queries", flush=True)
    if len(rows) != len(qraw) * 4:
        raise RuntimeError("Incomplete retrieval run")
    result = {"scope": manifest["scope"], "frozen_commit": FROZEN_COMMIT,
              "manifest_sha256": _sha256_file(TARGET / "manifest.json"),
              "runner_sha256": _sha256_file(Path(__file__)), "protocol": CONFIG,
              "environment": capture_environment_metadata(), "threads": torch.get_num_threads(),
              "model_load_ms": model_load_ms, "index_build": builds, "sampled_peak_rss_bytes": peak,
              "fallback": False, "scope_violations": 0, "rows": rows,
              "results": summarize(rows, "bm25"),
              "limitation": "Independent per-strategy in-process timings; shared model/index; pooled RSS. "
                            "Five ambiguity rows retained but excluded from primary summaries. "
                            "Unjudged passages treated as zero for graded metric; not independent held-out evidence."}
    _dump(RETRIEVAL, result)
    print(json.dumps({split: {name: values["all"] for name, values in x["summary"].items()}
                     for split, x in result["results"].items()}), flush=True)


def rerank(name: str) -> None:
    target = ARTIFACTS / f"v3-ai-pilot-rerank-{name}.json"
    if target.exists():
        raise FileExistsError(target)
    manifest, qraw = _prepare()
    payload = json.loads(RETRIEVAL.read_text(encoding="utf-8"))
    if payload["manifest_sha256"] != _sha256_file(TARGET / "manifest.json") or payload["protocol"] != CONFIG or payload["fallback"]:
        raise ValueError("Unexpected retrieval source")
    source = {r["id"]: r for r in payload["rows"] if r["strategy"] == CONFIG["rerank_source"]}
    if source.keys() != qraw.keys():
        raise ValueError("Incomplete reranking source")
    model_spec = CONFIG["rerankers"][name]
    local = Path(snapshot_download(model_spec["model"], revision=model_spec["revision"], local_files_only=True,
                 allow_patterns=["model.safetensors", "config.json", "tokenizer.json", "tokenizer_config.json",
                                 "special_tokens_map.json", "sentencepiece.bpe.model"], token=False))
    if not (local / "model.safetensors").is_file() or json.loads((local / "config.json").read_text(encoding="utf-8")).get("auto_map"):
        raise ValueError("Missing safe local model/config")
    start = time.perf_counter()
    model = CrossEncoder(str(local), device="cpu", trust_remote_code=False, local_files_only=True,
                         model_kwargs={"use_safetensors": True}, max_length=CONFIG["rerank_max_length"])
    load_ms = (time.perf_counter() - start) * 1000
    process = psutil.Process()
    peak = process.memory_info().rss
    lookup = {(d.tenant_id, d.passage_id): d for d in load_corpus_documents(TARGET)}
    rows = []
    for i, (qid, prior) in enumerate(source.items(), 1):
        q = qraw[qid]
        if prior["tenant_id"] != q["tenant_id"] or prior["split"] != q["split"]:
            raise ValueError("Foreign/cross split source")
        candidates = [Candidate(q["tenant_id"], c["id"], float(c["score"])) for c in prior["ranked"][:CONFIG["rerank_window"]]]
        if any(lookup[(q["tenant_id"], c.passage_id)].metadata["split"] != q["split"] for c in candidates):
            raise ValueError("Cross split candidate")
        query = contextualize_eval_query(q["query"], q["conversation_history"])
        pairs = [(query, lookup[(q["tenant_id"], c.passage_id)].content) for c in candidates]
        t0 = time.perf_counter()
        scores = np.asarray(model.predict(pairs, batch_size=8, show_progress_bar=False), dtype=float) if pairs else np.empty(0)
        ms = (time.perf_counter() - t0) * 1000
        if scores.shape != (len(candidates),) or not np.isfinite(scores).all():
            raise ValueError("Invalid neural scores")
        ranked = sorted((Candidate(c.tenant_id, c.passage_id, float(score)) for c, score in zip(candidates, scores, strict=True)),
                        key=lambda c: -c.score)
        row = record(q, "rrf_" + name, ranked, prior["retrieval_ms"] + ms)
        row["rerank_ms"] = ms
        rows.append(row)
        peak = max(peak, process.memory_info().rss)
        if i % 25 == 0:
            print(f"{name}: {i}/{len(source)}", flush=True)
    result = {"scope": manifest["scope"], "model": model_spec, "frozen_commit": FROZEN_COMMIT,
              "manifest_sha256": _sha256_file(TARGET / "manifest.json"),
              "source_sha256": _sha256_file(RETRIEVAL), "runner_sha256": _sha256_file(Path(__file__)),
              "environment": capture_environment_metadata(), "threads": torch.get_num_threads(),
              "model_load_ms": load_ms, "sampled_peak_rss_bytes": peak, "fallback": False,
              "mode": CONFIG["rerank_mode"], "rows": rows,
              "results": summarize(list(source.values()) + rows, CONFIG["rerank_source"]),
              "limitation": "Rerank only fixed top-10 candidates. Retrieval + rerank ms is a component sum "
                            "across runs, not measured integrated server latency."}
    _dump(target, result)
    print(json.dumps({split: {arm: x["all"]["ndcg_at_5"] for arm, x in value["summary"].items()}
                      for split, value in result["results"].items()}), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("experiment", choices=["retrieval", "mmarco", "horizon"])
    args = parser.parse_args()
    if args.experiment == "retrieval":
        asyncio.run(retrieval())
    else:
        rerank(args.experiment)
