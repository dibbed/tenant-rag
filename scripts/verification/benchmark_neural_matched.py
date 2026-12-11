"""Independent CPU E5 retrieval timings; development queries only, no LLM."""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import platform
import time
from collections import defaultdict
from pathlib import Path
from statistics import mean
from tempfile import TemporaryDirectory
from typing import Any

import psutil
import torch
from huggingface_hub import snapshot_download
from sentence_transformers import SentenceTransformer

from ragbot.evaluation.corpus import load_corpus_documents, load_eval_queries
from ragbot.evaluation.metrics import percentile_ms
from ragbot.evaluation.research_fusion import fuse
from ragbot.evaluation.runner import contextualize_eval_query
from ragbot.rag.retrieve.hybrid_search import HybridRetriever, SimpleKeywordStore
from ragbot.rag.store.base import VectorDocument
from ragbot.rag.store.faiss_store import FAISSStore
from scripts.verification.run_neural_dense_research import MODEL, MODEL_FILES, REVISION
from scripts.verification.run_retrieval_research import METRICS, OUT, measure, snapshot

# (sparse budget, dense budget, fusion method, sparse weight, normalization)
CONFIGS = {
    "bm25_20": (20, 0, "linear", 1.0, "minmax"),
    "dense_20": (0, 20, "linear", 0.0, "minmax"),
    "rrf_10_10": (10, 10, "rrf", 0.5, "minmax"),
    "linear_minmax_10_10": (10, 10, "linear", 0.9, "minmax"),
    "bm25_10": (10, 0, "linear", 1.0, "minmax"),
    "dense_10": (0, 10, "linear", 0.0, "minmax"),
    "linear_rank_5_5": (5, 5, "linear", 0.6, "rank"),
}


async def run() -> None:
    if os.environ.get("HF_HUB_OFFLINE") != "1" or os.environ.get("TRANSFORMERS_OFFLINE") != "1":
        raise RuntimeError("Set offline environment before Python starts")
    torch.set_num_threads(min(4, os.cpu_count() or 1))
    process = psutil.Process()
    t0 = time.perf_counter()
    model_dir = Path(snapshot_download(MODEL, revision=REVISION, local_files_only=True, allow_patterns=MODEL_FILES))
    if not all((model_dir / name).is_file() for name in MODEL_FILES):
        raise RuntimeError("Incomplete pinned model")
    model = SentenceTransformer(str(model_dir), device="cpu", trust_remote_code=False, local_files_only=True)
    model_ms = (time.perf_counter() - t0) * 1000
    docs = defaultdict(list)
    for doc in load_corpus_documents():
        docs[doc.tenant_id].append(doc)
    queries = load_eval_queries("dev")
    inputs = [(q, contextualize_eval_query(q.query, q.conversation_history)) for q in queries]
    peak = process.memory_info().rss
    rows: list[dict[str, Any]] = []
    concurrent: list[dict[str, Any]] = []
    with TemporaryDirectory(prefix="matched_e5_") as tmp:
        engines = {}
        t0 = time.perf_counter()
        for tenant, ds in docs.items():
            vectors = model.encode(["passage: " + d.content for d in ds], batch_size=32,
                                   normalize_embeddings=True, show_progress_bar=False)
            vs = FAISSStore(store_path=str(Path(tmp) / tenant), embedding_dimension=384)
            vdocs = [VectorDocument(id=d.passage_id, content=d.content, embedding=v.tolist(),
                                   metadata={**d.metadata, "tenant_id": tenant, "doc_id": d.doc_id,
                                             "passage_id": d.passage_id})
                     for d, v in zip(ds, vectors, strict=True)]
            await vs.add_documents(vdocs)
            keywords = SimpleKeywordStore()
            await keywords.add_documents(vdocs)
            engines[tenant] = vs, HybridRetriever(vs, keyword_store=keywords, embedder=None)
        build_ms = (time.perf_counter() - t0) * 1000
        persisted_bytes = sum(f.stat().st_size for f in Path(tmp).rglob("*") if f.is_file())

        async def retrieve(q: Any, query: str, name: str) -> dict[str, Any]:
            vs, hybrid = engines[q.tenant_id]
            sparse_k, dense_k, method, weight, norm = CONFIGS[name]
            start = time.perf_counter()
            left, right = [], []
            sparse_ms = dense_ms = fusion_ms = 0.0
            if sparse_k:
                t = time.perf_counter()
                left = snapshot(await hybrid.keyword_store.search(hybrid._extract_keywords(query), k=sparse_k),
                                q.tenant_id, sparse=True)
                sparse_ms = (time.perf_counter() - t) * 1000
            if dense_k:
                t = time.perf_counter()
                emb = model.encode(["query: " + query], normalize_embeddings=True, show_progress_bar=False)[0].tolist()
                right = snapshot(list((await vs.search(emb, top_k=dense_k)).documents), q.tenant_id, sparse=False)
                dense_ms = (time.perf_counter() - t) * 1000
            if sparse_k and dense_k:
                t = time.perf_counter()
                ranked = fuse(left, right, tenant=q.tenant_id, method=method, sparse_weight=weight, normalization=norm)
                fusion_ms = (time.perf_counter() - t) * 1000
            else:
                ranked = left or right
            total = (time.perf_counter() - start) * 1000
            if any(c.tenant_id != q.tenant_id for c in ranked):
                raise ValueError("Candidate scope violation")
            return {"id": q.id, "tenant": q.tenant_id, "language": q.language, "strategy": name,
                    "sparse_ms": sparse_ms, "dense_ms": dense_ms, "fusion_ms": fusion_ms, "total_ms": total,
                    "sparse_count": len(left), "dense_count": len(right), "unique_count": len(ranked),
                    "metrics": measure(ranked, set(q.gold_passage_ids)) if q.gold_passage_ids else None}

        names = tuple(CONFIGS)
        for phase in ("first_pass", "repeat"):
            for i, (q, query) in enumerate(inputs):
                offset = i % len(names)
                rows.extend([
                    {"phase": phase, **await retrieve(q, query, name)}
                    for name in names[offset:] + names[:offset]
                ])
                peak = max(peak, process.memory_info().rss)
            print(f"Completed {phase}: {len(inputs)} queries per strategy", flush=True)

        # Batch arrival simulation on the same event loop. Model.encode is
        # synchronous; queue latency is deliberately included. This is not an
        # HTTP server/load balancer or a claim of parallel model execution.
        selected = inputs[::4][:24]
        for name in names:
            for width in (1, 4, 8):
                start = time.perf_counter()
                cpu0 = process.cpu_times()
                request_times = []
                for i in range(0, len(selected), width):
                    arrived = time.perf_counter()

                    async def arrived_request(q: Any, query: str, arrival: float = arrived, strategy: str = name) -> dict[str, Any]:
                        row = await retrieve(q, query, strategy)
                        return {**row, "arrival_to_complete_ms": (time.perf_counter() - arrival) * 1000}

                    request_times.extend(await asyncio.gather(*(arrived_request(q, query) for q, query in selected[i:i + width])))
                    peak = max(peak, process.memory_info().rss)
                wall = time.perf_counter() - start
                cpu1 = process.cpu_times()
                concurrent.append({"strategy": name, "batch_arrival_width": width, "queries": len(request_times),
                                   "wall_seconds": wall, "completed_per_second": len(request_times) / wall,
                                   "cpu_seconds": cpu1.user + cpu1.system - cpu0.user - cpu0.system,
                                   "p95_arrival_ms": percentile_ms([r["arrival_to_complete_ms"] for r in request_times], 95),
                                   "p95_service_ms": percentile_ms([r["total_ms"] for r in request_times], 95),
                                   "rows": request_times})
            print(f"Completed batch arrivals: {name}", flush=True)

    summary = {}
    for name in CONFIGS:
        summary[name] = {}
        for phase in ("first_pass", "repeat"):
            selected_rows = [r for r in rows if r["strategy"] == name and r["phase"] == phase]
            eligible = [r for r in selected_rows if r["metrics"] is not None]
            times = [r["total_ms"] for r in selected_rows]
            summary[name][phase] = {
                "p50_ms": percentile_ms(times, 50), "p95_ms": percentile_ms(times, 95),
                "p99_ms": percentile_ms(times, 99), "sequential_qps": 1000 * len(times) / sum(times),
                "mean_unique_count": mean(r["unique_count"] for r in selected_rows),
                "metrics": {m: mean(r["metrics"][m] for r in eligible) for m in METRICS},
            }
    result = {"model": MODEL, "revision": REVISION, "split": "dev", "device": "cpu",
              "threads": torch.get_num_threads(), "python": platform.python_version(),
              "platform": platform.platform(), "torch": torch.__version__,
              "model_load_ms": model_ms, "index_build_ms": build_ms, "pooled_index_bytes": persisted_bytes,
              "sampled_peak_rss_bytes": peak, "configs": CONFIGS, "rows": rows, "summary": summary,
              "batch_arrivals": concurrent, "scope_violations": 0, "fallback": False,
              "runner_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
              "note": "Actual independent retrieval passes at requested budgets; first pass not per-strategy cold process. Pooled RSS/build. No cache wrapper, LLM or API. Batch arrivals share synchronous E5/event loop, no production throughput claim."}
    with (OUT / "neural-matched-performance-dev.json").open("x", encoding="utf-8") as file:
        json.dump(result, file, indent=2)
        file.write("\n")
    print(json.dumps({name: row["repeat"] for name, row in summary.items()}), flush=True)


if __name__ == "__main__":
    asyncio.run(run())
