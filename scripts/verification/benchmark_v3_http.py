"""Matched local HTTP benchmark through the actual TenantRAG query route.

Each arm runs in its own process. Pinned real neural retrieval/reranking; same
deterministic QA/ephemeral tenant authority. Never call external providers or use
owner Redis. This measures the serving path, not generative-LLM capacity.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import socket
import subprocess
import sys
import time
from collections import defaultdict
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

import httpx
import numpy as np
import psutil
import torch
import uvicorn
from huggingface_hub import snapshot_download
from sentence_transformers import CrossEncoder, SentenceTransformer

from benchmarks.protocol import capture_environment_metadata, summarize_latencies_ms
from examples.two_tenant_demo import (
    GroundedOfflineQAChain,
    _DemoIntegrationAdapter,
    _OfflineDemoTenantManager,
)
from ragbot.api.app import create_app
from ragbot.api.dependencies import get_integration_service_dep, get_rag_service_dep
from ragbot.caching.semantic_cache import SemanticCache
from ragbot.configs.settings import settings
from ragbot.evaluation.corpus import (
    _sha256_file,
    load_corpus_documents,
    load_eval_queries,
)
from ragbot.evaluation.runner import DeterministicBilingualEmbedder
from ragbot.multi_tenant.models import TenantPlan, TenantTier
from ragbot.multi_tenant.tenant_auth import Permission, TenantAuth
from ragbot.rag.chunkers.token_chunker import TokenChunker
from ragbot.rag.retrieve.fusion import Candidate, fuse
from ragbot.rag.retrieve.hybrid_search import HybridRetriever, SimpleKeywordStore
from ragbot.rag.retrieve.reranker import CrossEncoderReranker
from ragbot.rag.store.base import VectorDocument
from ragbot.rag.store.faiss_store import FAISSStore
from ragbot.services.rag_service import RAGService
from scripts.verification.build_v3_ai_review_snapshot import (
    ARTIFACTS,
    CONFIG,
    TARGET,
    verify_snapshot,
)
from scripts.verification.run_neural_dense_research import MODEL_FILES

ARMS = ("bm25", "dense_e5", "rrf_e5", "rank_linear_e5_0.9", "rrf_mmarco", "rrf_horizon")
QUERY_IDS = tuple(CONFIG["generator_dev_query_ids"][:6])
WIDTHS = (1, 4, 8)


class MatchedRetriever:
    def __init__(self, *, tenant: str, arm: str, store: FAISSStore, keyword: SimpleKeywordStore,
                 docs: dict[str, VectorDocument], embedder: Any, lock: asyncio.Lock,
                 reranker: CrossEncoderReranker | None):
        self.tenant_id = tenant
        self.arm = arm
        self.store = store
        self.hybrid_retriever = HybridRetriever(store, keyword_store=keyword, tenant_id=tenant)
        self.docs = docs
        self.embedder = embedder
        self.lock = lock
        self.reranker = reranker

    async def retrieve(self, query: str, top_k: int = 5) -> list[VectorDocument]:
        window = CONFIG["single_window"] if self.arm in ("bm25", "dense_e5") else CONFIG["hybrid_window_per_arm"]
        left, right = [], []
        if self.arm != "dense_e5":
            sparse = await self.hybrid_retriever.keyword_store.search(
                self.hybrid_retriever._extract_keywords(query), k=window)
            left = [Candidate(self.tenant_id, d.id, float(d.metadata["bm25_score"])) for d in sparse
                    if d.metadata["tenant_id"] == self.tenant_id]
        if self.arm != "bm25":
            async with self.lock:
                vectors = await asyncio.to_thread(self.embedder.encode, ["query: " + query],
                    normalize_embeddings=True, show_progress_bar=False)
            result = await self.store.search(vectors[0].tolist(), top_k=window)
            right = [Candidate(self.tenant_id, d.id, float(d.score)) for d in result.documents
                     if d.metadata["tenant_id"] == self.tenant_id and d.score is not None]
        if self.arm == "bm25":
            ranking = left
        elif self.arm == "dense_e5":
            ranking = right
        else:
            ranking = fuse(left, right, tenant=self.tenant_id,
                           method="linear" if self.arm.startswith("rank_linear") else "rrf",
                           sparse_weight=CONFIG["sparse_weight"], normalization=CONFIG["normalization"],
                           rank_constant=CONFIG["rank_constant"])
        if self.reranker is not None:
            ranking = ranking[:CONFIG["rerank_window"]]
            pairs = [(query, self.docs[d.passage_id].content) for d in ranking]
            if pairs:
                scores = await self.reranker._predict_async(pairs)
                ranking = sorted([Candidate(self.tenant_id, d.passage_id, score)
                                  for d, score in zip(ranking, scores, strict=True)], key=lambda d: -d.score)
        result = []
        for candidate in ranking[:top_k]:
            source = self.docs[candidate.passage_id]
            if source.metadata["tenant_id"] != self.tenant_id:
                raise ValueError("Foreign candidate")
            result.append(VectorDocument(id=source.id, content=source.content,
                                         embedding=source.embedding, metadata=dict(source.metadata),
                                         score=candidate.score))
        return result


async def run(arm: str, output: Path) -> None:
    if output.exists():
        raise FileExistsError(output)
    started = time.perf_counter()
    verify_snapshot()
    torch.set_num_threads(min(4, os.cpu_count() or 1))
    process = psutil.Process()
    peak = process.memory_info().rss
    docs = [d for d in load_corpus_documents(TARGET) if d.metadata["split"] == "dev"]
    by_tenant = defaultdict(list)
    for doc in docs:
        by_tenant[doc.tenant_id].append(doc)
    queries = {q.id: q for q in load_eval_queries("dev", TARGET)}
    selected = [queries[qid] for qid in QUERY_IDS]
    if any(q.conversation_history for q in selected):
        raise ValueError("HTTP route does not accept conversation history; select standalone queries")
    model = None
    load_times = {}
    if arm != "bm25":
        local = snapshot_download(CONFIG["embedding_model"], revision=CONFIG["embedding_revision"],
                                  allow_patterns=MODEL_FILES, local_files_only=True, token=False)
        t0 = time.perf_counter()
        model = SentenceTransformer(local, device="cpu", trust_remote_code=False, local_files_only=True)
        load_times["embedding_ms"] = (time.perf_counter()-t0)*1000
        peak = max(peak, process.memory_info().rss)
    ce = None
    if arm in ("rrf_mmarco", "rrf_horizon"):
        spec = CONFIG["rerankers"][arm.removeprefix("rrf_")]
        local = Path(snapshot_download(spec["model"], revision=spec["revision"], allow_patterns=["model.safetensors", "config.json", "tokenizer.json", "tokenizer_config.json", "special_tokens_map.json", "sentencepiece.bpe.model"], local_files_only=True, token=False))
        if not (local / "model.safetensors").is_file():
            raise ValueError("Missing safe pinned reranker")
        t0 = time.perf_counter()
        ce = CrossEncoderReranker(enable_model_load=False, threshold=0.0)
        ce.model = CrossEncoder(str(local), device="cpu", trust_remote_code=False, local_files_only=True,
                                model_kwargs={"use_safetensors": True}, max_length=CONFIG["rerank_max_length"])
        ce.model_available = True
        load_times["reranker_ms"] = (time.perf_counter()-t0)*1000
        peak = max(peak, process.memory_info().rss)
    os.environ.pop("SECURITY_RATE_LIMIT_STORAGE_URL", None)
    settings.enable_redis = False
    settings.security.rate_limit_requests = 10000
    settings.multi_tenant.enabled = False
    settings.vector_db = "faiss"
    settings.advanced_retrieval.enable_reranking = False
    settings.advanced_retrieval.enable_expansion = False
    settings.vector_store.enable_advanced_queries = False
    deterministic = DeterministicBilingualEmbedder(dimension=384)
    manager = _OfflineDemoTenantManager()
    auth = TenantAuth(manager)
    keys = {}
    perms = [Permission.API_ACCESS.value, Permission.ASK_QUESTIONS.value, Permission.VIEW_DOCUMENTS.value]
    with TemporaryDirectory(prefix="v3_http_bench_") as tmp:
        root = Path(tmp)
        settings.store_path = root / "store"
        settings.store.store_path = str(settings.store_path)
        settings.data_dir = root
        settings.multi_tenant.data_dir = root / "tenants"
        cache = SemanticCache(similarity_threshold=0.99999, embedder=deterministic)
        service = RAGService(loaders={}, chunker=TokenChunker(chunk_size=128, chunk_overlap=16),
            embedder=deterministic, vector_store=FAISSStore(store_path=str(root / "base"), dimension=384),
            qa_chain=GroundedOfflineQAChain(), semantic_cache=cache, config=settings)
        service.tenant_manager = manager
        service.tenant_auth = auth
        settings.multi_tenant.enabled = True
        index_started = time.perf_counter()
        lock = asyncio.Lock()
        allowed_sources = {}
        for tenant, source in by_tenant.items():
            await manager.create_tenant(name=tenant, tier=TenantTier.PREMIUM,
                                        plan=TenantPlan.MONTHLY, tenant_id=tenant)
            ok, key, _ = await auth.create_api_key(tenant, name="benchmark", permissions=perms)
            if not ok or not key:
                raise RuntimeError("Synthetic tenant key creation failed")
            keys[tenant] = key
            if model is not None:
                vectors = model.encode(["passage: " + d.content for d in source], normalize_embeddings=True,
                                       batch_size=32, show_progress_bar=False)
            else:
                vectors = np.zeros((len(source), 384), dtype=float)
                vectors[:, 0] = 1.0
            vdocs = [VectorDocument(id=d.passage_id, content=d.content, embedding=v.tolist(),
                       metadata={**d.metadata, "tenant_id": tenant, "doc_id": d.doc_id, "source": d.doc_id})
                     for d, v in zip(source, vectors, strict=True)]
            store = FAISSStore(store_path=str(root / tenant), embedding_dimension=384)
            await store.add_documents(vdocs)
            keyword = SimpleKeywordStore()
            await keyword.add_documents(vdocs)
            service._tenant_vector_stores[tenant] = store
            service._tenant_retrievers[tenant] = MatchedRetriever(tenant=tenant, arm=arm, store=store,
                keyword=keyword, docs={d.id:d for d in vdocs}, embedder=model, lock=lock, reranker=ce)
            allowed_sources[tenant] = {d.doc_id for d in source}
        index_ms = (time.perf_counter()-index_started)*1000
        peak = max(peak, process.memory_info().rss)
        service.semantic_cache = None
        adapter = _DemoIntegrationAdapter(service)
        app = create_app(lifespan_context=None)
        app.dependency_overrides[get_integration_service_dep] = lambda: adapter
        app.dependency_overrides[get_rag_service_dep] = lambda: service
        rows = []
        primed = {}
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
            server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port,
                lifespan="off", log_level="warning", access_log=False, proxy_headers=False))
            server_task = asyncio.create_task(server.serve(sockets=[sock]))
            try:
                for _ in range(100):
                    if server.started:
                        break
                    if server_task.done():
                        raise RuntimeError("HTTP server exited early")
                    await asyncio.sleep(.05)
                else:
                    raise RuntimeError("HTTP server did not start")
                ready_ms = (time.perf_counter()-started)*1000
                async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}", trust_env=False, timeout=60) as client:
                    assert (await client.get("/health")).status_code == 200
                    assert (await client.post("/api/v1/query", json={"question": "test"})).status_code == 401
                    wrong = await client.post("/api/v1/query", headers={"X-API-Key": keys[selected[0].tenant_id],
                        "X-Tenant-ID": next(t for t in keys if t != selected[0].tenant_id)}, json={"question":"test"})
                    assert wrong.status_code == 403
                    async def request(q, phase, width):
                        nonlocal peak
                        t0 = time.perf_counter()
                        response = await client.post("/api/v1/query", headers={"X-API-Key": keys[q.tenant_id]},
                            json={"question": q.query, "language": q.language if q.language in ("fa", "en") else "en",
                                  "top_k": CONFIG["top_k"]})
                        elapsed = (time.perf_counter()-t0)*1000
                        if response.status_code != 200:
                            raise RuntimeError(f"HTTP {response.status_code}")
                        body = response.json()
                        meta = body["metadata"]
                        if meta.get("tenant_id") != q.tenant_id:
                            raise ValueError("Response scope mismatch")
                        cached = bool(meta.get("cached"))
                        if cached:
                            if q.id not in primed or primed[q.id] != body["answer"]:
                                raise ValueError("Unexpected cached answer")
                        elif not set(body["sources"]) <= allowed_sources[q.tenant_id]:
                            raise ValueError("Foreign source")
                        if phase == "prime":
                            primed[q.id] = body["answer"]
                        peak = max(peak, process.memory_info().rss)
                        rows.append({"query_id": q.id, "tenant_id": q.tenant_id, "phase":phase, "width":width,
                                     "status":response.status_code, "cached":cached, "latency_ms":elapsed,
                                     "retrieved_count":meta.get("retrieved_count"), "server_processing_s":body["processing_time"]})
                    for width in WIDTHS:
                        for offset in range(0, len(selected), width):
                            await asyncio.gather(*(request(q, "uncached", width) for q in selected[offset:offset+width]))
                    service.semantic_cache = cache
                    for q in selected:
                        await request(q, "prime", 1)
                    for width in WIDTHS:
                        for offset in range(0, len(selected), width):
                            await asyncio.gather(*(request(q, "warm", width) for q in selected[offset:offset+width]))
            finally:
                server.should_exit = True
                await asyncio.wait_for(server_task, timeout=10)
                await app.state.rate_limiter.aclose()
                await cache.clear_cache()
                if cache._cleanup_task is not None:
                    cache._cleanup_task.cancel()
                    await asyncio.gather(cache._cleanup_task, return_exceptions=True)
                await manager.aclose()
        expected = len(selected)*(len(WIDTHS)*2+1)
        if len(rows) != expected:
            raise RuntimeError("Incomplete HTTP benchmark")
        summary = {}
        for phase in ("uncached", "prime", "warm"):
            summary[phase] = {}
            for width in WIDTHS:
                items = [r for r in rows if r["phase"] == phase and r["width"] == width]
                if items:
                    summary[phase][str(width)] = {**summarize_latencies_ms([r["latency_ms"] for r in items]),
                                                    "hits":sum(r["cached"] for r in items)}
        payload = {"arm":arm, "scope":"Real loopback Uvicorn, production query/auth/service route, experimental matched retriever adapter, pinned neural models, deterministic QA and ephemeral tenant directory, no provider or owner Redis",
                   "environment":capture_environment_metadata(), "manifest_sha256":_sha256_file(TARGET/"manifest.json"),
                   "runner_sha256":_sha256_file(Path(__file__)), "query_ids":QUERY_IDS, "widths":WIDTHS,
                   "model_load_ms":load_times, "index_build_ms":index_ms, "ready_after_start_ms":ready_ms,
                   "sampled_peak_rss_bytes":peak, "rows":rows, "summary":summary,
                   "fallback":False, "scope_violations":0, "http_errors":0}
        with output.open("x", encoding="utf-8", newline="\n") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
            f.write("\n")
        print(json.dumps({"arm":arm,"summary":summary,"rss":peak}), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--arm", choices=ARMS)
    args = parser.parse_args()
    if args.arm:
        asyncio.run(run(args.arm, ARTIFACTS/f"v3-http-{args.arm}.json"))
    else:
        for arm in ARMS:
            output = ARTIFACTS/f"v3-http-{arm}.json"
            if output.exists():
                raise FileExistsError(output)
        for arm in ARMS:
            subprocess.run([sys.executable, "-m", "scripts.verification.benchmark_v3_http", "--arm", arm], check=True, timeout=180)


if __name__ == "__main__":
    main()
