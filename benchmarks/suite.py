"""Reproducible end-to-end performance, fault-injection, soak, and profiling suite."""

from __future__ import annotations

import asyncio
import cProfile
import gc
import io
import os
import pstats
import random
import subprocess
import sys
import tempfile
import time
import tracemalloc
from pathlib import Path
from typing import Any

import psutil

from ragbot.caching.redis_cache import RedisCache
from ragbot.caching.semantic_cache import SemanticCache
from ragbot.configs.settings import settings
from ragbot.database.engine import DatabaseRuntime
from ragbot.evaluation.runner import DeterministicBilingualEmbedder
from ragbot.rag.chunkers.adaptive_chunker import AdaptiveChunker
from ragbot.rag.chunkers.token_chunker import TokenChunker
from ragbot.rag.error_handling import CircuitBreaker, CircuitBreakerConfig
from ragbot.rag.loaders.docx import DOCXLoader
from ragbot.rag.loaders.html_loader import HTMLLoader
from ragbot.rag.loaders.markdown_loader import MarkdownLoader
from ragbot.rag.loaders.pdf import PDFLoader
from ragbot.rag.loaders.text import TextLoader
from ragbot.rag.retrieve.hybrid_search import HybridRetriever, SimpleKeywordStore
from ragbot.rag.retrieve.reranker import CrossEncoderReranker
from ragbot.rag.store.base import VectorDocument
from ragbot.rag.store.faiss_store import FAISSStore
from ragbot.services.rag_service import RAGService

from .protocol import capture_environment_metadata, summarize_latencies_ms

REPO_ROOT = Path(__file__).resolve().parents[1]


def _rss_mb() -> float:
    return psutil.Process(os.getpid()).memory_info().rss / (1024 * 1024)


def _open_handle_count() -> int:
    proc = psutil.Process(os.getpid())
    if hasattr(proc, "num_handles"):
        return int(proc.num_handles())
    if hasattr(proc, "num_fds"):
        return int(proc.num_fds())
    return 0


def bench_cold_import_and_cli_startup(iterations: int = 3) -> dict[str, Any]:
    """Measure fresh subprocess cold import latency and RSS for lightweight entrypoints."""
    targets = {
        "import_ragbot_database_engine": [sys.executable, "-c", "import psutil, os, time; t0=time.perf_counter(); import ragbot.database.engine; dt=(time.perf_counter()-t0)*1000; rss=psutil.Process(os.getpid()).memory_info().rss/1048576; print(f'{dt:.3f},{rss:.3f}')"],
        "import_ragbot_configs_settings": [sys.executable, "-c", "import psutil, os, time; t0=time.perf_counter(); import ragbot.configs.settings; dt=(time.perf_counter()-t0)*1000; rss=psutil.Process(os.getpid()).memory_info().rss/1048576; print(f'{dt:.3f},{rss:.3f}')"],
        "cli_help_entrypoint": [sys.executable, "-c", "import psutil, os, sys, time; t0=time.perf_counter(); from ragbot.cli import _build_parser; _build_parser(); dt=(time.perf_counter()-t0)*1000; rss=psutil.Process(os.getpid()).memory_info().rss/1048576; print(f'{dt:.3f},{rss:.3f}')"],
    }
    env = {
        **os.environ,
        "CUDA_VISIBLE_DEVICES": "",
        "TORCH_DEVICE": "cpu",
        "PYTHONPATH": str(REPO_ROOT),
    }
    results: dict[str, Any] = {}
    for name, cmd in targets.items():
        latencies: list[float] = []
        rss_values: list[float] = []
        for _ in range(iterations):
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                env=env,
                cwd=str(REPO_ROOT),
                check=True,
                timeout=60,
            )
            last_line = proc.stdout.strip().splitlines()[-1]
            dt_str, rss_str = last_line.split(",")
            latencies.append(float(dt_str))
            rss_values.append(float(rss_str))
        results[name] = {
            **summarize_latencies_ms(latencies),
            "mean_rss_mb": round(sum(rss_values) / len(rss_values), 2),
        }
    return results


async def bench_tenant_scale_and_concurrency() -> dict[str, Any]:
    """Benchmark 1/10/100/1000 tenant footprint, store access, concurrency, and SemanticCache lookup."""
    cardinalities = (1, 10, 100, 1000)
    scale_results: dict[str, Any] = {}
    embedder = DeterministicBilingualEmbedder(dimension=64)

    with tempfile.TemporaryDirectory(prefix="tenantrag_bench_scale_") as tmp:
        tmp_path = Path(tmp)
        store_cfg = getattr(settings, "store", None)
        orig_cfg_store_path = getattr(store_cfg, "store_path", None) if store_cfg is not None else None
        orig_top_store_path = settings.store_path
        orig_mt_enabled = settings.multi_tenant.enabled
        try:
            settings.multi_tenant.enabled = True
            for n_tenants in cardinalities:
                gc.collect()
                rss_before = _rss_mb()
                target_dir = tmp_path / f"stores_{n_tenants}"
                target_dir.mkdir(parents=True, exist_ok=True)
                if store_cfg is not None:
                    store_cfg.store_path = str(target_dir)
                settings.store_path = target_dir
                svc = RAGService.__new__(RAGService)
                svc.embedder = embedder
                svc.vector_store = FAISSStore(
                    store_path=str(tmp_path / f"base_{n_tenants}"),
                    embedding_dimension=64,
                )
                svc.semantic_cache = None
                svc.advanced_retriever = None
                svc.cache = None
                svc._tenant_vector_stores = {}
                svc._tenant_retrievers = {}
                svc.tenant_manager = None
                svc.component_error_counts = {}

                latencies: list[float] = []
                t_start = time.perf_counter()
                for i in range(n_tenants):
                    tid = f"tenant_{i:04d}"
                    s_t0 = time.perf_counter()
                    _store = svc.get_vector_store(tid)
                    latencies.append((time.perf_counter() - s_t0) * 1000.0)
                total_s = time.perf_counter() - t_start
                rss_after = _rss_mb()

                scale_results[str(n_tenants)] = {
                    "tenants": n_tenants,
                    "cached_stores_resident": len(svc._tenant_vector_stores),
                    "total_ms": round(total_s * 1000.0, 2),
                    "rss_delta_mb": round(max(0.0, rss_after - rss_before), 2),
                    **summarize_latencies_ms(latencies),
                }
                svc._tenant_vector_stores.clear()
                svc._tenant_retrievers.clear()
        finally:
            settings.multi_tenant.enabled = orig_mt_enabled
            if store_cfg is not None and orig_cfg_store_path is not None:
                store_cfg.store_path = orig_cfg_store_path
            settings.store_path = orig_top_store_path

        # Concurrent search scalability across 1, 8, and 32 asyncio workers
        concurrent_store = FAISSStore(
            store_path=str(tmp_path / "concurrent"),
            embedding_dimension=64,
        )
        rng = random.Random(42)
        docs = [
            VectorDocument(
                id=f"c_{i}",
                content=f"Document {i} policy rate limit {100 + i} for tenant workload.",
                embedding=[rng.uniform(-1.0, 1.0) for _ in range(64)],
                metadata={"tenant_id": f"tenant_{i % 20:02d}", "doc_id": f"doc_{i}"},
            )
            for i in range(400)
        ]
        await concurrent_store.add_documents(docs)
        q_vec = [rng.uniform(-1.0, 1.0) for _ in range(64)]

        concurrency_matrix: dict[str, Any] = {}
        for workers in (1, 8, 32):
            worker_latencies: list[float] = []

            async def _search_once(lat_out: list[float] = worker_latencies) -> None:
                for _ in range(10):
                    st = time.perf_counter()
                    await concurrent_store.search(q_vec, top_k=5)
                    lat_out.append((time.perf_counter() - st) * 1000.0)

            t0 = time.perf_counter()
            await asyncio.gather(*[_search_once() for _ in range(workers)])
            elapsed_s = max(time.perf_counter() - t0, 1e-6)
            concurrency_matrix[f"concurrency_{workers}"] = {
                "workers": workers,
                "total_queries": workers * 10,
                "qps": round((workers * 10) / elapsed_s, 2),
                **summarize_latencies_ms(worker_latencies),
            }

        # Multi-tenant SemanticCache scan benchmark (1,000 tenants x 2 entries = 2,000 entries)
        cache = SemanticCache(
            similarity_threshold=0.75,
            max_size=2500,
            ttl_seconds=3600,
            embedder=embedder,
        )
        for i in range(1000):
            tid = f"tenant_{i:04d}"
            for j in range(2):
                await cache.cache_answer(
                    query=f"Tenant {i} quota query {j}",
                    answer=f"Quota {i}-{j}",
                    context=["ctx"],
                    metadata={},
                    tenant_id=tid,
                )
        cache_latencies: list[float] = []
        for i in range(100):
            tid = f"tenant_{(i * 7) % 1000:04d}"
            c_t0 = time.perf_counter()
            await cache.get_similar_answer(f"Tenant {(i * 7) % 1000} quota query 0", tenant_id=tid)
            cache_latencies.append((time.perf_counter() - c_t0) * 1000.0)
        await cache.clear_cache()

    return {
        "cardinality_matrix": scale_results,
        "concurrency_search_matrix": concurrency_matrix,
        "semantic_cache_1000_tenants_lookup": summarize_latencies_ms(cache_latencies),
    }


async def bench_ingestion_matrix() -> dict[str, Any]:
    """Benchmark multi-format chunking + embedding + indexing throughput and limits."""
    embedder = DeterministicBilingualEmbedder(dimension=64)
    token_chunker = TokenChunker(chunk_size=128, chunk_overlap=16)
    adaptive_chunker = AdaptiveChunker()

    samples = {
        "txt_small_2kb": "Tenant security compliance SLA retention rate limit policy.\n" * 35,
        "markdown_medium_25kb": "# Section Alpha\n\n- Rate limit: 1200 rpm.\n- Retention: 180 days.\n\n" * 350,
        "html_structured_30kb": "<html><body><h1>API Policy</h1><p>AES-256-GCM encryption and TLS 1.3.</p></body></html>\n" * 300,
        "persian_bilingual_20kb": "سیاست نگهداری نسخه‌های پشتیبان ۱۴۰۴ برابر ۱۸۰ روز با رمزنگاری AES-256-GCM است.\n" * 140,
    }
    matrix: dict[str, Any] = {}
    with tempfile.TemporaryDirectory(prefix="tenantrag_bench_ingest_") as tmp:
        tmp_path = Path(tmp)
        for label, text in samples.items():
            gc.collect()
            rss_before = _rss_mb()
            store = FAISSStore(store_path=str(tmp_path / label), embedding_dimension=64)
            t0 = time.perf_counter()
            chunks = (
                adaptive_chunker.chunk(text)
                if "markdown" in label
                else token_chunker.chunk(text)
            )
            chunk_ms = (time.perf_counter() - t0) * 1000.0

            t_emb = time.perf_counter()
            texts = [c.content for c in chunks]
            vectors = await embedder.embed_texts(texts)
            emb_ms = (time.perf_counter() - t_emb) * 1000.0

            t_idx = time.perf_counter()
            vdocs = [
                VectorDocument(
                    id=f"{label}_{i}",
                    content=t,
                    embedding=vec,
                    metadata={"source": label, "chunk_id": i, "tenant_id": "bench_tenant"},
                )
                for i, (t, vec) in enumerate(zip(texts, vectors, strict=True))
            ]
            await store.add_documents(vdocs)
            idx_ms = (time.perf_counter() - t_idx) * 1000.0
            total_s = time.perf_counter() - t0
            rss_after = _rss_mb()
            kb = len(text.encode("utf-8")) / 1024.0
            matrix[label] = {
                "payload_kb": round(kb, 2),
                "chunks": len(vdocs),
                "chunk_ms": round(chunk_ms, 3),
                "embed_ms": round(emb_ms, 3),
                "index_and_persist_ms": round(idx_ms, 3),
                "total_ms": round(total_s * 1000.0, 3),
                "chunks_per_sec": round(len(vdocs) / max(total_s, 1e-6), 2),
                "kb_per_sec": round(kb / max(total_s, 1e-6), 2),
                "rss_delta_mb": round(max(0.0, rss_after - rss_before), 2),
            }

        # Real multi-format file loader probes (TXT, MD, HTML, optional DOCX/PDF, malformed rejection)
        format_results: dict[str, Any] = {}
        txt_file = tmp_path / "sample.txt"
        txt_file.write_text(samples["txt_small_2kb"], encoding="utf-8")
        md_file = tmp_path / "sample.md"
        md_file.write_text(samples["markdown_medium_25kb"], encoding="utf-8")
        html_file = tmp_path / "sample.html"
        html_file.write_text(samples["html_structured_30kb"], encoding="utf-8")

        for fmt_name, loader_obj, fpath in (
            ("txt", TextLoader(), txt_file),
            ("markdown", MarkdownLoader(), md_file),
            ("html", HTMLLoader(), html_file),
        ):
            t0 = time.perf_counter()
            doc = await loader_obj.load(str(fpath))
            format_results[fmt_name] = {
                "available": True,
                "chars": len(doc.text),
                "load_ms": round((time.perf_counter() - t0) * 1000.0, 3),
            }

        # Malformed PDF rejection check
        bad_pdf = tmp_path / "corrupt.pdf"
        bad_pdf.write_bytes(b"%NOT_A_VALID_PDF%")
        t0 = time.perf_counter()
        malformed_rejected = False
        try:
            await PDFLoader().load(str(bad_pdf))
        except Exception:
            malformed_rejected = True
        format_results["malformed_pdf_rejection"] = {
            "rejected": malformed_rejected,
            "reject_ms": round((time.perf_counter() - t0) * 1000.0, 3),
        }

        # Optional DOCX check
        try:
            import docx  # type: ignore[import-untyped]

            docx_file = tmp_path / "sample.docx"
            document = docx.Document()
            document.add_heading("Tenant Policy", level=1)
            document.add_paragraph("Tenant retention period is 180 days.")
            document.save(str(docx_file))
            t0 = time.perf_counter()
            ddoc = await DOCXLoader().load(str(docx_file))
            format_results["docx"] = {
                "available": True,
                "chars": len(ddoc.text),
                "load_ms": round((time.perf_counter() - t0) * 1000.0, 3),
            }
        except ImportError:
            format_results["docx"] = {"available": False}

        matrix["loader_formats"] = format_results
    return matrix


async def bench_query_and_cache_paths() -> dict[str, Any]:
    """Compare cold RAG pipeline vs warm SemanticCache vs Redis L2 cache (separating simulated LLM)."""
    embedder = DeterministicBilingualEmbedder(dimension=64)
    simulated_llm_delay_ms = 25.0

    with tempfile.TemporaryDirectory(prefix="tenantrag_bench_query_") as tmp:
        store = FAISSStore(store_path=tmp, embedding_dimension=64)
        docs = [
            VectorDocument(
                id=f"qdoc_{i}",
                content=f"Section {i}: Tenant rate limit is {100 + i} rpm and retention is 180 days.",
                embedding=await embedder.embed_single(
                    f"Section {i}: Tenant rate limit is {100 + i} rpm and retention is 180 days."
                ),
                metadata={"tenant_id": "bench_t", "doc_id": f"d_{i}", "chunk_id": i},
            )
            for i in range(60)
        ]
        await store.add_documents(docs)
        kw = SimpleKeywordStore()
        await kw.add_documents(docs)
        hybrid = HybridRetriever(store, keyword_store=kw, embedder=embedder, alpha=0.45)
        hybrid._indexed_doc_count = len(docs)
        reranker = CrossEncoderReranker(enable_metadata_scoring=False, enable_model_load=False)
        sem_cache = SemanticCache(
            similarity_threshold=0.72, max_size=200, ttl_seconds=3600, embedder=embedder
        )

        # Cold queries (uncached internal pipeline time vs simulated LLM time)
        cold_internal_ms: list[float] = []
        warm_semantic_ms: list[float] = []
        for i in range(20):
            q = f"What is tenant rate limit in Section {i % 10}?"
            t0 = time.perf_counter()
            cands = await hybrid.search(q, top_k=10)
            _top = await reranker.rerank(q, cands, top_k=4)
            cold_internal_ms.append((time.perf_counter() - t0) * 1000.0)
            if i < 10:
                await sem_cache.cache_answer(
                    query=q,
                    answer=f"Rate limit is {100 + i} rpm.",
                    context=["ctx"],
                    metadata={},
                    tenant_id="bench_t",
                )

        for i in range(20):
            q = f"What is tenant rate limit in Section {i % 10}?"
            t0 = time.perf_counter()
            entry = await sem_cache.get_similar_answer(q, tenant_id="bench_t")
            warm_semantic_ms.append((time.perf_counter() - t0) * 1000.0)
            assert entry is not None

        await sem_cache.clear_cache()

    # Optional real Redis benchmark when TEST_REDIS_URL is configured
    redis_summary: dict[str, Any] = {"available": False}
    redis_url = os.getenv("TEST_REDIS_URL")
    if redis_url:
        rc = RedisCache(redis_url=redis_url)
        connected = await rc.ping()
        if connected:
            try:
                set_ms: list[float] = []
                get_ms: list[float] = []
                for i in range(30):
                    t0 = time.perf_counter()
                    await rc.set(f"bench_perf:tenant:bench_t:q:{i}", {"answer": "ok", "idx": i}, ttl=60)
                    set_ms.append((time.perf_counter() - t0) * 1000.0)
                for i in range(30):
                    t0 = time.perf_counter()
                    await rc.get(f"bench_perf:tenant:bench_t:q:{i}")
                    get_ms.append((time.perf_counter() - t0) * 1000.0)
                t_scan = time.perf_counter()
                cleared = await rc.clear_namespace("bench_perf:tenant:bench_t:*")
                scan_ms = (time.perf_counter() - t_scan) * 1000.0
                redis_summary = {
                    "available": True,
                    "redis_set": summarize_latencies_ms(set_ms),
                    "redis_get": summarize_latencies_ms(get_ms),
                    "scan_invalidate_ms": round(scan_ms, 3),
                    "cleared_keys": cleared,
                }
            finally:
                await rc.close()
        else:
            await rc.close()

    return {
        "cold_internal_retrieval_and_rerank": summarize_latencies_ms(cold_internal_ms),
        "warm_semantic_cache_hit": summarize_latencies_ms(warm_semantic_ms),
        "simulated_llm_delay_ms_excluded_from_internal": simulated_llm_delay_ms,
        "redis_l2_cache": redis_summary,
    }


async def bench_fault_injection_and_recovery() -> dict[str, Any]:
    """Measure circuit-breaker tripping, Redis disconnect degradation, and vector-store isolation."""
    # 1. CircuitBreaker fault & half-open recovery timing
    breaker = CircuitBreaker(
        name="bench_breaker",
        config=CircuitBreakerConfig(
            failure_threshold=2,
            recovery_timeout=0.05,
            success_threshold=1,
            timeout=1.0,
        ),
    )
    failures = 0
    async def _boom() -> None:
        raise RuntimeError("transient backend failure")

    async def _attempt_boom() -> bool:
        try:
            await breaker.call(_boom)
            return False
        except Exception:
            return True

    for _ in range(3):
        if await _attempt_boom():
            failures += 1

    short_circuit_t0 = time.perf_counter()
    blocked_fast = False
    try:
        async def _ok() -> str:
            return "recovered"

        await breaker.call(_ok)
    except Exception:
        blocked_fast = True
    short_circuit_ms = (time.perf_counter() - short_circuit_t0) * 1000.0

    await asyncio.sleep(0.06)
    rec_t0 = time.perf_counter()

    async def _recover() -> str:
        return "recovered"

    rec_val = await breaker.call(_recover)
    recovery_ms = (time.perf_counter() - rec_t0) * 1000.0

    # 2. Redis dead-port graceful fallback latency
    dead_redis = RedisCache(redis_url="redis://127.0.0.1:6399/15")
    r_t0 = time.perf_counter()
    ok = await dead_redis.ping()
    dead_get = await dead_redis.get("missing")
    dead_fallback_ms = (time.perf_counter() - r_t0) * 1000.0
    await dead_redis.close()

    # 3. Real PostgreSQL pooled query, fault rollback, and recovery timing
    pg_fault: dict[str, Any] = {"available": False}
    db_url = os.getenv("TEST_DATABASE_URL")
    if db_url:
        from sqlalchemy import text as sa_text

        rt = DatabaseRuntime(url=db_url, pool_size=4, max_overflow=2)
        try:
            fault_caught = False
            t0 = time.perf_counter()
            try:
                async with rt.session_factory() as session:
                    await session.execute(sa_text("SELECT 1 FROM nonexistent_bench_table"))
            except Exception:
                fault_caught = True
            fault_ms = (time.perf_counter() - t0) * 1000.0

            rec_ok = False
            t1 = time.perf_counter()
            async with rt.session_factory() as session:
                val = await session.scalar(sa_text("SELECT 1"))
                rec_ok = val == 1
            rec_ms = (time.perf_counter() - t1) * 1000.0
            pg_fault = {
                "available": True,
                "fault_rollback_caught": fault_caught,
                "fault_ms": round(fault_ms, 3),
                "recovered_pool_query_ok": rec_ok,
                "recovery_ms": round(rec_ms, 3),
            }
        finally:
            await rt.dispose()

    return {
        "circuit_breaker": {
            "tripped_attempts": failures,
            "open_short_circuit_enforced": blocked_fast,
            "open_short_circuit_ms": round(short_circuit_ms, 4),
            "half_open_recovery_value": rec_val,
            "recovery_call_ms": round(recovery_ms, 4),
        },
        "redis_unreachable_fallback": {
            "connected": ok,
            "get_result": dead_get,
            "fallback_ms": round(dead_fallback_ms, 4),
        },
        "postgres_pool_fault_recovery": pg_fault,
    }


async def bench_soak_and_memory(cycles: int = 80) -> dict[str, Any]:
    """Run sustained multi-tenant ingest/query/eviction/reset cycles checking tracemalloc & RSS."""
    embedder = DeterministicBilingualEmbedder(dimension=64)
    cache = SemanticCache(similarity_threshold=0.75, max_size=32, ttl_seconds=60, embedder=embedder)

    gc.collect()
    tracemalloc.start()
    start_cur, _ = tracemalloc.get_traced_memory()
    rss_start = _rss_mb()
    handles_start = _open_handle_count()

    with tempfile.TemporaryDirectory(prefix="tenantrag_bench_soak_") as tmp:
        for i in range(cycles):
            tid = f"soak_{i % 10:02d}"
            store = FAISSStore(store_path=str(Path(tmp) / tid), embedding_dimension=64)
            doc = VectorDocument(
                id=f"sdoc_{i}",
                content=f"Soak cycle {i} tenant {tid} retention policy.",
                embedding=await embedder.embed_single(f"Soak cycle {i}"),
                metadata={"tenant_id": tid, "chunk_id": i},
            )
            await store.add_documents([doc])
            await store.search(doc.embedding, top_k=2)
            await cache.cache_answer(
                query=f"Soak question {i}",
                answer=f"Soak answer {i}",
                context=["ctx"],
                metadata={},
                tenant_id=tid,
            )
            await cache.get_similar_answer(f"Soak question {i}", tenant_id=tid)
            if i % 20 == 19:
                await cache.clear_cache(tenant_id=tid)
    await cache.clear_cache()

    gc.collect()
    end_cur, peak_traced = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    rss_end = _rss_mb()
    handles_end = _open_handle_count()

    return {
        "cycles": cycles,
        "tracemalloc_start_kb": round(start_cur / 1024.0, 2),
        "tracemalloc_end_kb": round(end_cur / 1024.0, 2),
        "tracemalloc_peak_mb": round(peak_traced / (1024.0 * 1024.0), 2),
        "rss_start_mb": round(rss_start, 2),
        "rss_end_mb": round(rss_end, 2),
        "rss_delta_mb": round(rss_end - rss_start, 2),
        "handles_start": handles_start,
        "handles_end": handles_end,
        "handle_delta": handles_end - handles_start,
    }


async def profile_hotspots() -> dict[str, Any]:
    """Run cProfile over hybrid search + semantic cache lookups to identify top hotspots."""
    embedder = DeterministicBilingualEmbedder(dimension=64)
    cache = SemanticCache(similarity_threshold=0.75, max_size=500, ttl_seconds=3600, embedder=embedder)
    for i in range(250):
        await cache.cache_answer(
            query=f"Profile query {i} retention limits",
            answer=f"Answer {i}",
            context=["ctx"],
            metadata={},
            tenant_id=f"p_tenant_{i % 25}",
        )

    profiler = cProfile.Profile()
    profiler.enable()
    for i in range(100):
        await cache.get_similar_answer(
            f"Profile query {i % 250} retention limits",
            tenant_id=f"p_tenant_{(i % 250) % 25}",
        )
    profiler.disable()
    await cache.clear_cache()

    buf = io.StringIO()
    stats = pstats.Stats(profiler, stream=buf).sort_stats("tottime")
    top_entries: list[dict[str, Any]] = []
    # Extract sorted entries cleanly from pstats dict
    ordered = sorted(stats.stats.items(), key=lambda kv: kv[1][2], reverse=True)[:10]
    for (filename, lineno, funcname), (cc, _nc, tt, ct, _callers) in ordered:
        top_entries.append(
            {
                "function": f"{Path(filename).name}:{lineno}:{funcname}",
                "calls": cc,
                "tottime_ms": round(tt * 1000.0, 3),
                "cumtime_ms": round(ct * 1000.0, 3),
            }
        )
    return {
        "top_cache_cprofile": top_entries,
        "module_complexity": _inspect_module_complexity(),
    }


def _inspect_module_complexity() -> dict[str, dict[str, int]]:
    """Measure LOC, function count, and AST branch nodes for core modules."""
    import ast

    targets = [
        REPO_ROOT / "ragbot" / "services" / "rag_service.py",
        REPO_ROOT / "ragbot" / "configs" / "settings.py",
        REPO_ROOT / "ragbot" / "rag" / "store" / "faiss_store.py",
        REPO_ROOT / "ragbot" / "caching" / "semantic_cache.py",
    ]
    report: dict[str, dict[str, int]] = {}
    branch_types = (ast.If, ast.For, ast.AsyncFor, ast.While, ast.Try, ast.ExceptHandler, ast.With)
    for path in targets:
        src = path.read_text(encoding="utf-8")
        tree = ast.parse(src)
        funcs = sum(1 for n in ast.walk(tree) if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef))
        branches = sum(1 for n in ast.walk(tree) if isinstance(n, branch_types))
        report[str(path.relative_to(REPO_ROOT)).replace("\\", "/")] = {
            "lines": len(src.splitlines()),
            "functions": funcs,
            "branch_nodes": branches,
        }
    return report


async def run_all_benchmarks(*, quick: bool = False) -> dict[str, Any]:
    """Run all Phase 4.3 benchmarks and return full structured telemetry dictionary."""
    return {
        "environment": capture_environment_metadata(),
        "cold_startup": bench_cold_import_and_cli_startup(iterations=2 if quick else 3),
        "tenant_scale": await bench_tenant_scale_and_concurrency(),
        "ingestion_matrix": await bench_ingestion_matrix(),
        "query_and_cache": await bench_query_and_cache_paths(),
        "fault_injection": await bench_fault_injection_and_recovery(),
        "soak_memory": await bench_soak_and_memory(cycles=30 if quick else 80),
        "cprofile_top_hotspots": await profile_hotspots(),
    }
