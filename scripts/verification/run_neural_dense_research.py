"""Pinned multilingual E5 experiment using real tenant-scoped FAISS and BM25.

Download the documented model revision separately, then run this module.
Only development data is read for evaluation; no provider inference is used.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import platform
import subprocess
import time
from collections import defaultdict
from importlib.metadata import version
from pathlib import Path
from statistics import mean
from tempfile import TemporaryDirectory
from typing import Any

import numpy as np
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
from scripts.verification.run_retrieval_research import (
    METRICS,
    OUT,
    measure,
    ranks,
    serialize,
    snapshot,
)

MODEL = "intfloat/multilingual-e5-small"
REVISION = "614241f622f53c4eeff9890bdc4f31cfecc418b3"
MODEL_FILES = [
    "model.safetensors", "config.json", "modules.json",
    "sentence_bert_config.json", "special_tokens_map.json",
    "tokenizer_config.json", "tokenizer.json", "sentencepiece.bpe.model",
    "1_Pooling/config.json",
]


async def run() -> None:
    torch.set_num_threads(min(4, os.cpu_count() or 1))
    model_dir = Path(snapshot_download(
        MODEL, revision=REVISION, local_files_only=True, allow_patterns=MODEL_FILES,
    ))
    if not all((model_dir / name).is_file() for name in MODEL_FILES):
        raise RuntimeError("Pinned E5 snapshot is missing required files")
    started = time.perf_counter()
    model = SentenceTransformer(str(model_dir), device="cpu", trust_remote_code=False, local_files_only=True)
    model_load_ms = (time.perf_counter() - started) * 1000
    dimension = model.get_sentence_embedding_dimension()
    if dimension != 384:
        raise RuntimeError("Unexpected E5 dimension")
    smoke_vectors = model.encode(
        ["query: How long is data retained?", "query: داده تا چه زمانی نگهداری می‌شود؟",
         "query: API محدودیت چیست؟", "passage: Data is retained for 30 days."],
        normalize_embeddings=True, show_progress_bar=False,
    )
    if (smoke_vectors.shape != (4, dimension) or not np.isfinite(smoke_vectors).all()
            or not np.allclose(np.linalg.norm(smoke_vectors, axis=1), 1, atol=1e-5)):
        raise RuntimeError("E5 offline multilingual smoke test failed")
    docs = defaultdict(list)
    for doc in load_corpus_documents():
        docs[doc.tenant_id].append(doc)
    queries = load_eval_queries("dev")
    process = psutil.Process()
    sampled_peak = process.memory_info().rss
    rows: list[dict[str, Any]] = []
    with TemporaryDirectory(prefix="neural_dense_research_") as tmp:
        engines: dict[str, tuple[FAISSStore, HybridRetriever]] = {}
        index_start = time.perf_counter()
        for tenant, tenant_docs in docs.items():
            vectors = model.encode(["passage: " + d.content for d in tenant_docs],
                                   normalize_embeddings=True, batch_size=32, show_progress_bar=False)
            store = FAISSStore(store_path=str(Path(tmp) / tenant), embedding_dimension=dimension)
            vdocs = [
                VectorDocument(id=d.passage_id, content=d.content, embedding=v.tolist(),
                               metadata={**d.metadata, "tenant_id": tenant, "doc_id": d.doc_id,
                                         "passage_id": d.passage_id, "language": d.language})
                for d, v in zip(tenant_docs, vectors, strict=True)
            ]
            await store.add_documents(vdocs)
            keywords = SimpleKeywordStore()
            await keywords.add_documents(vdocs)
            hybrid = HybridRetriever(store, keyword_store=keywords, embedder=None)
            engines[tenant] = (store, hybrid)
        index_ms = (time.perf_counter() - index_start) * 1000
        # Each query gets separate single and hybrid retrieval passes at matched
        # requested budgets: 20 candidates single; 10+10 hybrid.
        for i, q in enumerate(queries, 1):
            store, hybrid = engines[q.tenant_id]
            query = contextualize_eval_query(q.query, q.conversation_history)
            gold = set(q.gold_passage_ids)
            t0 = time.perf_counter()
            terms = hybrid._extract_keywords(query)
            sparse = snapshot(await hybrid.keyword_store.search(terms, k=20), q.tenant_id, sparse=True)
            sparse_ms = (time.perf_counter() - t0) * 1000
            t0 = time.perf_counter()
            embedding = model.encode(["query: " + query], normalize_embeddings=True, show_progress_bar=False)[0].tolist()
            dense = snapshot(list((await store.search(embedding, top_k=20)).documents), q.tenant_id, sparse=False)
            dense_ms = (time.perf_counter() - t0) * 1000
            # Reuse the same query embedding and prefixes to isolate ranking.
            # Combined latency estimate sums the larger-window probe and fusion.
            configs = {"bm25": (sparse, sparse_ms), "dense_e5": (dense, dense_ms)}
            for name, options in (("rrf_e5", {"method": "rrf"}), ("linear_e5_0.9", {"method": "linear", "sparse_weight": 0.9})):
                start = time.perf_counter()
                fused = fuse(sparse[:10], dense[:10], tenant=q.tenant_id, **options)
                elapsed = (time.perf_counter() - start) * 1000
                configs[name] = (fused, sparse_ms + dense_ms + elapsed)
            for name, (ranking, ms) in configs.items():
                rows.append({"id": q.id, "language": q.language, "category": q.category,
                             "strategy": name, "metrics": measure(ranking, gold) if gold else None,
                             "ranks": ranks(ranking, gold), "final": serialize(ranking[:10]),
                             "probe_or_estimated_ms": ms, "tenant_id": q.tenant_id})
            sampled_peak = max(sampled_peak, process.memory_info().rss)
            if i % 20 == 0:
                print(f"Embedded {i}/{len(queries)} development queries", flush=True)
    summary = {}
    for name in sorted({r["strategy"] for r in rows}):
        matched = [r for r in rows if r["strategy"] == name]
        stats = {}
        for lang in ("all", "en", "fa"):
            eligible = [r for r in matched if r["metrics"] is not None and (lang == "all" or r["language"] == lang)]
            stats[lang] = {m: mean(r["metrics"][m] for r in eligible) for m in METRICS}
        times = [r["probe_or_estimated_ms"] for r in matched]
        summary[name] = {"metrics": stats, "p50_ms": percentile_ms(times, 50),
                         "p95_ms": percentile_ms(times, 95), "p99_ms": percentile_ms(times, 99)}
    payload = {"model": MODEL, "revision": REVISION, "license": "MIT", "dimension": dimension,
               "weights_bytes": (model_dir / "model.safetensors").stat().st_size,
               "device": "cpu", "threads": torch.get_num_threads(), "model_load_ms": model_load_ms,
               "index_build_ms": index_ms, "sampled_peak_rss_bytes": sampled_peak, "split": "dev",
               "latency_note": "Single probe latency measured at 20; hybrid sums the single probe timings plus fusion, not directly timed 10+10.",
               "summary": summary, "rows": rows,
               "offline_local_only": True, "fallback": False,
               "max_sequence_length": model.max_seq_length,
               "pooling": "mean", "normalized_embeddings": True,
               "batch_size_documents": 32, "batch_size_queries": 1,
               "smoke": {"shape": list(smoke_vectors.shape),
                         "norms": np.linalg.norm(smoke_vectors, axis=1).tolist(),
                         "similarities": (smoke_vectors @ smoke_vectors.T).tolist()},
               "python": platform.python_version(), "platform": platform.platform(),
               "dependencies": {name: version(name) for name in (
                   "torch", "sentence-transformers", "transformers", "huggingface-hub", "numpy", "faiss-cpu"
               )},
               "runner_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
               "base_commit": subprocess.check_output(
                   ["git", "rev-parse", "HEAD"], text=True
               ).strip(),
               "corpus_sha256": {
                   str(path.relative_to(Path.cwd())): hashlib.sha256(path.read_bytes()).hexdigest()
                   for path in sorted((Path.cwd() / "evals/bilingual_corpus_v1").rglob("*"))
                   if path.is_file()
               },
               }
    (OUT / "neural-dense-dev.json").write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary), flush=True)


if __name__ == "__main__":
    asyncio.run(run())
