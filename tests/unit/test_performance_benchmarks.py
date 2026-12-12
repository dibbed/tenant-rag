"""Characterization and invariant tests for Phase 4.3 performance optimizations."""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
import time
from collections import OrderedDict
from pathlib import Path
from unittest.mock import patch

import pytest

from benchmarks.protocol import percentile_ms, summarize_latencies_ms
from ragbot.caching.redis_cache import RedisCache
from ragbot.caching.semantic_cache import CacheEntry, SemanticCache
from ragbot.configs.settings import settings
from ragbot.evaluation.runner import DeterministicBilingualEmbedder
from ragbot.rag.store.base import VectorDocument
from ragbot.rag.store.faiss_store import FAISSStore
from ragbot.services.rag_service import RAGService
from ragbot.utils.memory_optimizer import MemoryOptimizer

REPO_ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize(
    "statement",
    [
        "import sys, ragbot.database.engine; assert 'torch' not in sys.modules and 'sentence_transformers' not in sys.modules",
        "import sys, ragbot.configs.settings; assert 'torch' not in sys.modules and 'sentence_transformers' not in sys.modules",
        "import sys; from ragbot.cli import _build_parser; _build_parser(); assert 'torch' not in sys.modules and 'sentence_transformers' not in sys.modules",
    ],
)
def test_lightweight_entrypoints_skip_heavy_ml_imports(statement: str) -> None:
    """Importing DB, settings, or CLI parser must not eagerly import PyTorch/SentenceTransformers."""
    env = {
        **{
            key: value
            for key, value in os.environ.items()
            if not key.startswith("COV_CORE_")
        },
        "CUDA_VISIBLE_DEVICES": "",
        "TORCH_DEVICE": "cpu",
        "PYTHONPATH": str(REPO_ROOT),
    }
    proc = subprocess.run(
        [sys.executable, "-c", statement],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr or proc.stdout


def test_lazy_root_and_package_exports_remain_accessible() -> None:
    """PEP 562 lazy package exports resolve identically to eager imports."""
    import ragbot
    import ragbot.caching

    assert ragbot.VectorStoreFactory is not None
    assert ragbot.EncryptionManager is not None
    assert ragbot.caching.SemanticCache is SemanticCache
    assert ragbot.caching.cache_manager is not None


def test_memory_optimizer_safe_outside_event_loop() -> None:
    """MemoryOptimizer initializes cleanly without an active asyncio event loop."""
    optimizer = MemoryOptimizer()
    assert optimizer._optimization_task is None


def test_rag_service_tenant_store_lru_eviction(tmp_path: Path) -> None:
    """RAGService enforces bounded LRU capacity across multi-tenant vector stores and retrievers."""
    orig_store_cfg = getattr(settings, "store", None)
    orig_cfg_path = getattr(orig_store_cfg, "store_path", None) if orig_store_cfg is not None else None
    orig_top_path = settings.store_path
    orig_mt = settings.multi_tenant.enabled
    try:
        settings.multi_tenant.enabled = True
        if orig_store_cfg is not None:
            orig_store_cfg.store_path = str(tmp_path)
        settings.store_path = tmp_path

        svc = RAGService.__new__(RAGService)
        svc.vector_store = FAISSStore(store_path=str(tmp_path / "base"), embedding_dimension=64)
        svc.embedder = DeterministicBilingualEmbedder(dimension=64)
        svc.semantic_cache = None
        svc.advanced_retriever = None
        svc.cache = None
        svc.tenant_manager = None
        svc.component_error_counts = {}
        svc._max_cached_tenant_stores = 3
        svc._tenant_vector_stores = OrderedDict()
        svc._tenant_retrievers = OrderedDict()

        for tid in ("t1", "t2", "t3"):
            svc.get_vector_store(tid)
            svc._lru_set_retriever(tid, object())  # type: ignore[arg-type]

        # Touch t1 so it becomes MRU; t2 becomes LRU and should be evicted next.
        assert svc.get_vector_store("t1") is not None
        svc.get_vector_store("t4")

        assert len(svc._tenant_vector_stores) == 3
        assert "t2" not in svc._tenant_vector_stores
        assert "t2" not in svc._tenant_retrievers
        assert set(svc._tenant_vector_stores) == {"t1", "t3", "t4"}
    finally:
        settings.multi_tenant.enabled = orig_mt
        if orig_store_cfg is not None and orig_cfg_path is not None:
            orig_store_cfg.store_path = orig_cfg_path
        settings.store_path = orig_top_path


@pytest.mark.asyncio
async def test_semantic_cache_tenant_index_isolation_and_sync_mutation() -> None:
    """SemanticCache isolates indexed buckets per tenant and reconciles direct dict edits."""
    embedder = DeterministicBilingualEmbedder(dimension=64)
    cache = SemanticCache(similarity_threshold=0.75, max_size=50, ttl_seconds=60, embedder=embedder)

    await cache.cache_answer(
        query="Tenant alpha retention policy?",
        answer="Alpha 180 days",
        context=["ctx"],
        metadata={},
        tenant_id="tenant_alpha",
    )
    await cache.cache_answer(
        query="Tenant beta retention policy?",
        answer="Beta 90 days",
        context=["ctx"],
        metadata={},
        tenant_id="tenant_beta",
    )

    hit_a = await cache.get_similar_answer("Tenant alpha retention policy?", tenant_id="tenant_alpha")
    assert hit_a is not None
    assert hit_a.answer == "Alpha 180 days"
    assert await cache.get_similar_answer("Tenant alpha retention policy?", tenant_id="tenant_beta") is None

    # Direct cache dict mutation must still be indexed cleanly.
    manual_vec = await embedder.embed_single("Manual policy query")
    now = time.time()
    cache.cache["manual_key"] = CacheEntry(
        query="Manual policy query",
        query_embedding=manual_vec,
        answer="Manual answer",
        context=["ctx"],
        metadata={},
        timestamp=now,
        access_count=0,
        last_access=now,
        confidence_score=1.0,
        tenant_id="tenant_gamma",
    )
    # Untagged legacy entries cannot establish a current generation.
    assert await cache.get_similar_answer("Manual policy query", tenant_id="tenant_gamma") is None
    cache.cache["manual_key"].index_version = cache.get_index_version("tenant_gamma")
    hit_g = await cache.get_similar_answer("Manual policy query", tenant_id="tenant_gamma")
    assert hit_g is not None
    assert hit_g.answer == "Manual answer"

    await cache.clear_cache(tenant_id="tenant_alpha")
    assert cache._tenant_bucket_key("tenant_alpha") not in cache._tenant_index
    assert cache._tenant_bucket_key("tenant_beta") in cache._tenant_index
    await cache.clear_cache()


@pytest.mark.asyncio
async def test_faiss_store_concurrent_search_and_save(tmp_path: Path) -> None:
    """FAISSStore handles concurrent searches alongside async disk persistence without error."""
    embedder = DeterministicBilingualEmbedder(dimension=64)
    store = FAISSStore(store_path=str(tmp_path / "concurrent_store"), embedding_dimension=64)
    texts = [f"Concurrent policy chunk {i} retention limit" for i in range(40)]
    vecs = await embedder.embed_texts(texts)
    docs = [
        VectorDocument(id=f"doc_{i}", content=t, embedding=v, metadata={"idx": i})
        for i, (t, v) in enumerate(zip(texts, vecs, strict=True))
    ]
    await store.add_documents(docs)

    q_vec = await embedder.embed_single("retention limit")
    results = await asyncio.gather(
        *[store.search(q_vec, top_k=5) for _ in range(12)],
        store.save(),
    )
    for res in results[:-1]:
        assert res.total_results == 5


@pytest.mark.asyncio
async def test_redis_cache_connect_failure_backoff() -> None:
    """Unreachable Redis engages connect backoff instead of repeating slow connection stalls."""
    rc = RedisCache(redis_url="redis://127.0.0.1:6399/15")
    with patch("redis.asyncio.ConnectionPool.from_url", side_effect=OSError("connection refused")) as mock_pool:
        assert await rc.ping() is False
        assert await rc.get("missing_key") is None
        # Only the first call attempts socket pool creation while within backoff window.
        assert mock_pool.call_count == 1
    await rc.close()


def test_benchmark_protocol_statistics() -> None:
    """Percentile and summary helpers handle empty and populated sample lists cleanly."""
    assert summarize_latencies_ms([])["count"] == 0
    summary = summarize_latencies_ms([1.0, 2.0, 3.0, 4.0, 10.0])
    assert summary["count"] == 5
    assert summary["p50_ms"] == 3.0
    assert percentile_ms([1.0, 2.0, 3.0, 4.0, 10.0], 95.0) == 10.0
