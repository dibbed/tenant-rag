"""Bounds, raw-query hygiene and import validation for the cache layer (P7-04-03).

The live answer cache records hit, miss, eviction and TTL telemetry through the
process-global ``CacheAnalytics``. These tests pin the contract that the
telemetry cannot grow without limit, cannot retain raw user text, and that an
imported cache snapshot cannot smuggle unbounded or mis-keyed entries.
"""

from __future__ import annotations

import unittest.mock

import pytest

from ragbot.caching.cache_manager import CacheConfig, CacheManager
from ragbot.caching.semantic_cache import SemanticCache
from ragbot.outputs import metrics as metrics_module
from ragbot.outputs.metrics import CacheAnalytics

RAW_QUERY = "patient record for Ali Rezaei national id 0012345678"


@pytest.fixture
def analytics() -> CacheAnalytics:
    """Return an isolated analytics instance instead of the process-global one."""
    return CacheAnalytics()


@pytest.fixture
async def semantic_cache() -> SemanticCache:
    """Return a small semantic cache with a deterministic embedder."""
    cache = SemanticCache(similarity_threshold=0.8, max_size=2, ttl_seconds=3600)
    yield cache
    await cache.clear_cache()


def test_analytics_collections_stay_bounded(analytics: CacheAnalytics) -> None:
    """Telemetry collections must not grow with the number of queries."""
    for index in range(4000):
        query = f"{RAW_QUERY} {index}"
        analytics.record_cache_miss(query)
        analytics.record_cache_hit(query, 0.9, 0.9)
        analytics.record_cache_eviction(query)
        analytics.record_ttl_expiration(query)

    assert len(analytics.cache_history) <= 1000
    assert len(analytics.access_patterns) <= 1000
    assert len(analytics.similarity_scores) <= 1000
    assert len(analytics.confidence_scores) <= 1000


def test_analytics_counts_stay_exact_when_history_is_trimmed(
    analytics: CacheAnalytics,
) -> None:
    """Trimming the history must not corrupt the counters or the rates."""
    for _ in range(1500):
        analytics.record_cache_hit("repeated question", 0.9, 0.9)

    assert analytics.cache_stats["hits"] == 1500
    assert analytics.cache_stats["total_accesses"] == 1500
    assert analytics.calculate_hit_rate() == 1.0
    # One distinct query counted 1500 times keeps the deduplication ratio exact.
    assert len(analytics.access_patterns) == 1
    assert analytics.calculate_deduplication_ratio() == pytest.approx(1 / 1500)


def test_analytics_retains_no_raw_query(analytics: CacheAnalytics) -> None:
    """No analytics collection may keep the raw query text."""
    analytics.record_cache_miss(RAW_QUERY)
    analytics.record_cache_hit(RAW_QUERY, 0.9, 0.9)
    analytics.record_cache_eviction(RAW_QUERY)
    analytics.record_ttl_expiration(RAW_QUERY)

    exposed = repr(analytics.cache_history) + repr(analytics.access_patterns)
    assert "Ali Rezaei" not in exposed
    assert "0012345678" not in exposed

    summary = repr(analytics.get_analytics_summary())
    assert "Ali Rezaei" not in summary


def test_analytics_logs_hide_raw_query(analytics: CacheAnalytics) -> None:
    """Debug logging must not write the raw query text."""
    calls: list[tuple[tuple[object, ...], dict[str, object]]] = []

    class _Recorder:
        def debug(self, *args: object, **kwargs: object) -> None:
            calls.append((args, kwargs))

        def info(self, *args: object, **kwargs: object) -> None:
            calls.append((args, kwargs))

        def warning(self, *args: object, **kwargs: object) -> None:
            calls.append((args, kwargs))

        def error(self, *args: object, **kwargs: object) -> None:
            calls.append((args, kwargs))

    with unittest.mock.patch.object(metrics_module, "logger", _Recorder()):
        analytics.record_cache_miss(RAW_QUERY)
        analytics.record_cache_eviction(RAW_QUERY)
        analytics.record_ttl_expiration(RAW_QUERY)

    rendered = repr(calls)
    assert "Ali Rezaei" not in rendered
    assert calls, "the events must still be logged"


async def test_import_rejects_non_mapping_entry(semantic_cache: SemanticCache) -> None:
    """An imported snapshot must contain cache-entry mappings only."""
    with pytest.raises(ValueError):
        await semantic_cache.import_cache({"cache_entries": {"k": ["not", "a", "mapping"]}})


async def test_import_rejects_invalid_entry_fields(semantic_cache: SemanticCache) -> None:
    """A well-typed mapping with a bad embedding is still refused."""
    payload = {
        "cache_entries": {
            "k": {
                "query": "q",
                "query_embedding": "not-a-vector",
                "answer": "a",
                "context": [],
                "metadata": {},
                "timestamp": 0.0,
                "access_count": 0,
                "last_access": 0.0,
                "confidence_score": 1.0,
            }
        }
    }
    with pytest.raises(ValueError):
        await semantic_cache.import_cache(payload)


async def test_import_refuses_payload_over_capacity(semantic_cache: SemanticCache) -> None:
    """A snapshot larger than the configured capacity is refused, not truncated."""
    source = SemanticCache(similarity_threshold=0.8, max_size=5, ttl_seconds=3600)
    try:
        for index in range(3):
            await source.cache_answer(
                query=f"question {index}",
                answer="answer",
                context=["ctx"],
                metadata={},
            )
        payload = await source.export_cache()
    finally:
        await source.clear_cache()

    assert len(payload["cache_entries"]) == 3
    with pytest.raises(ValueError):
        await semantic_cache.import_cache(payload)
    assert semantic_cache.cache == {}


async def test_import_rebuilds_content_identity(semantic_cache: SemanticCache) -> None:
    """A caller-supplied key must not become the stored identity."""
    payload = {
        "cache_entries": {
            "attacker-chosen-key": {
                "query": "what is the refund policy",
                "query_embedding": [1.0, 0.0, 0.0],
                "answer": "thirty days",
                "context": ["ctx"],
                "metadata": {},
                "timestamp": 0.0,
                "access_count": 0,
                "last_access": 0.0,
                "confidence_score": 1.0,
            }
        }
    }
    await semantic_cache.import_cache(payload)

    assert "attacker-chosen-key" not in semantic_cache.cache
    assert len(semantic_cache.cache) == 1
    entry = next(iter(semantic_cache.cache.values()))
    assert entry.query == "what is the refund policy"


async def test_import_round_trip_preserves_entry(semantic_cache: SemanticCache) -> None:
    """A snapshot exported by the same cache class imports unchanged."""
    await semantic_cache.cache_answer(
        query="round trip question",
        answer="round trip answer",
        context=["ctx"],
        metadata={"language": "en"},
        tenant_id="tenant_round_trip",
    )
    payload = await semantic_cache.export_cache()
    exported_keys = set(semantic_cache.cache)

    await semantic_cache.clear_cache()
    assert semantic_cache.cache == {}

    await semantic_cache.import_cache(payload)
    assert set(semantic_cache.cache) == exported_keys
    assert next(iter(semantic_cache.cache.values())).tenant_id == "tenant_round_trip"


async def test_manager_clear_resets_query_cache_bookkeeping() -> None:
    """A full cache clear must drop the bounded index that mirrors it."""
    manager = CacheManager(CacheConfig(l1_enabled=True, l2_enabled=False, semantic_enabled=False))
    manager.query_cache_enabled = True
    try:
        await manager.initialize()
        await manager.cache_query_result("q", "en", "test", {"answer": "a"})
        assert manager._query_cache_index
        assert await manager.clear() is True
        assert manager._query_cache_index == []
        assert await manager.get_cached_query_result("q", "en", "test") is None
    finally:
        await manager.close()


def _snapshot_entry(query: str, **overrides):
    import time

    return {
        "query": query,
        "query_embedding": [1.0, 0.0],
        "answer": "synthetic",
        "context": ["synthetic context"],
        "metadata": {"nested": ["original"]},
        "timestamp": time.time(),
        "access_count": 0,
        "last_access": time.time(),
        "confidence_score": 1.0,
        **overrides,
    }


async def test_import_combined_capacity(semantic_cache: SemanticCache) -> None:
    await semantic_cache.import_cache({"cache_entries": {"a": _snapshot_entry("a")}})
    before = await semantic_cache.export_cache()
    with pytest.raises(ValueError):
        await semantic_cache.import_cache({
            "cache_entries": {"b": _snapshot_entry("b"), "c": _snapshot_entry("c")}
        })
    assert await semantic_cache.export_cache() == before


async def test_import_detaches_nested_input(semantic_cache: SemanticCache) -> None:
    entry = _snapshot_entry("a")
    await semantic_cache.import_cache({"cache_entries": {"a": entry}})
    entry["metadata"]["nested"].append("caller mutation")
    entry["context"].append("caller mutation")
    result = next(iter(semantic_cache.cache.values()))
    assert result.metadata == {"nested": ["original"]}
    assert result.context == ["synthetic context"]


async def test_import_invalid_stats_is_atomic(semantic_cache: SemanticCache) -> None:
    before = await semantic_cache.export_cache()
    with pytest.raises(ValueError):
        await semantic_cache.import_cache({
            "cache_entries": {"a": _snapshot_entry("a")},
            "stats": {"hit_count": "invalid"},
        })
    assert await semantic_cache.export_cache() == before


async def test_import_invalid_access_count_is_atomic(semantic_cache: SemanticCache) -> None:
    before = await semantic_cache.export_cache()
    with pytest.raises(ValueError):
        await semantic_cache.import_cache({
            "cache_entries": {"a": _snapshot_entry("a", access_count="invalid")}
        })
    assert await semantic_cache.export_cache() == before


async def test_cache_publication_does_not_cross_local_invalidation(
    semantic_cache: SemanticCache, monkeypatch: pytest.MonkeyPatch,
) -> None:
    import asyncio

    entered = asyncio.Event()
    release = asyncio.Event()

    async def blocked_embedding(_query: str) -> list[float]:
        entered.set()
        await release.wait()
        return [1.0, 0.0]

    monkeypatch.setattr(semantic_cache, "_get_query_embedding", blocked_embedding)
    writer = asyncio.create_task(semantic_cache.cache_answer(
        "q", "old answer", [], {}, tenant_id="tenant_a"
    ))
    try:
        await asyncio.wait_for(entered.wait(), 2)
        await semantic_cache.clear_cache("tenant_a")
    finally:
        release.set()
        assert await writer is False
    assert await semantic_cache.get_similar_answer("q", tenant_id="tenant_a") is None


async def test_incompatible_embedding_dimensions_are_cache_miss(
    semantic_cache: SemanticCache, monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def embed(_query: str) -> list[float]:
        return [1.0, 0.0, 0.0]

    monkeypatch.setattr(semantic_cache, "_get_query_embedding", embed)
    await semantic_cache.import_cache({"cache_entries": {"a": _snapshot_entry("a")}})
    assert await semantic_cache.get_similar_answer("a") is None


async def test_global_clear_reports_unavailable_shared_backend(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from ragbot.configs.settings import settings

    monkeypatch.setattr(settings, "enable_redis", True)
    with unittest.mock.patch("ragbot.caching.redis_cache.RedisCache.ping", return_value=False):
        manager = CacheManager(CacheConfig(semantic_enabled=False))
        try:
            await manager.initialize()
            assert manager._l2_cache is None
            assert await manager.clear() is False
        finally:
            await manager.close()


async def test_failed_tenant_bookkeeping_is_bounded_and_fail_closed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    manager = CacheManager(CacheConfig(l2_enabled=False, semantic_enabled=False))
    manager.query_cache_enabled = True
    manager.query_cache_max_size = 2
    try:
        await manager.initialize()
        await manager.cache_query_result("q", "en", "test", {"answer": "old"}, tenant_id="other")
        with monkeypatch.context() as fault:
            fault.setattr(
                manager, "invalidate_pattern",
                unittest.mock.AsyncMock(side_effect=ConnectionError("synthetic outage")),
            )
            for tenant in ("tenant_a", "tenant_b", "tenant_c"):
                assert await manager.clear_tenant_cache(tenant) is False
        assert len(manager._failed_tenant_invalidations) <= 2
        assert await manager.get_cached_query_result("q", "en", "test", tenant_id="other") is None
        assert await manager.clear() is True
        await manager.cache_query_result("q", "en", "test", {"answer": "fresh"}, tenant_id="other")
        assert await manager.get_cached_query_result("q", "en", "test", tenant_id="other") == {"answer": "fresh"}
    finally:
        await manager.close()


async def test_global_clear_serializes_with_helper_write(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import asyncio

    manager = CacheManager(CacheConfig(l2_enabled=False, semantic_enabled=False))
    manager.query_cache_enabled = True
    await manager.initialize()
    entered, release = asyncio.Event(), asyncio.Event()
    real_set = manager.set

    async def blocked_set(*args, **kwargs):
        entered.set()
        await release.wait()
        return await real_set(*args, **kwargs)

    monkeypatch.setattr(manager, "set", blocked_set)
    writer = asyncio.create_task(manager.cache_query_result("q", "en", "test", {"answer": "old"}))
    clearer = None
    try:
        await asyncio.wait_for(entered.wait(), 2)
        clearer = asyncio.create_task(manager.clear())
        await asyncio.sleep(0)
    finally:
        release.set()
        await writer
        if clearer is not None:
            assert await clearer is True
        assert await manager.get_cached_query_result("q", "en", "test") is None
        await manager.close()
