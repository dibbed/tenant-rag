"""Non-destructive real Redis checks; only UUID-scoped synthetic keys are used."""
from __future__ import annotations

import asyncio
import os
import uuid

import pytest

from ragbot.caching.base import CacheKey
from ragbot.caching.cache_manager import CacheConfig, CacheManager
from ragbot.caching.redis_cache import RedisCache
from ragbot.configs.settings import settings

URL = os.getenv("TEST_REDIS_URL", "")
pytestmark = [pytest.mark.integration, pytest.mark.skipif(not URL, reason="TEST_REDIS_URL required")]


@pytest.mark.asyncio
async def test_real_redis_two_worker_query_cache_invalidation(monkeypatch):
    from redis.asyncio import Redis

    monkeypatch.setattr(settings, "enable_redis", True)
    monkeypatch.setattr(settings.redis, "url", URL)
    prefix = "rr_" + uuid.uuid4().hex
    a, b = prefix + "_a", prefix + "_b"
    q = "same synthetic question"
    reader = CacheManager(CacheConfig(semantic_enabled=False))
    writer = CacheManager(CacheConfig(semantic_enabled=False))
    reader.query_cache_enabled = writer.query_cache_enabled = True
    client = Redis.from_url(URL)
    keys = [writer._build_query_cache_key(q, "en", "test", tenant_id=t) for t in (a, b)]
    sentinel = "rr:sentinel:" + prefix
    try:
        await client.set(sentinel, b"preserve", ex=60)
        await writer.initialize()
        await reader.initialize()
        assert writer._l2_cache is not None and reader._l2_cache is not None
        await asyncio.gather(*(
            writer.cache_query_result(q, "en", "test", {"answer": t}, ttl=60, tenant_id=t)
            for t in (a, b)
        ))
        for t in (a, b):
            assert await reader.get_cached_query_result(q, "en", "test", tenant_id=t) == {"answer": t}
        for key in keys:
            assert 0 < await client.ttl(key) <= 60
        await writer.clear_tenant_cache(a)
        assert not await client.exists(keys[0])
        assert await reader.get_cached_query_result(q, "en", "test", tenant_id=a) is None
        assert await reader.get_cached_query_result(q, "en", "test", tenant_id=b) == {"answer": b}
        assert await client.get(sentinel) == b"preserve"
    finally:
        await client.delete(*keys, sentinel)
        await reader.close()
        await writer.close()
        await client.aclose()


@pytest.mark.asyncio
async def test_real_redis_clear_covers_every_owned_namespace(monkeypatch):
    """A full clear must drop embedding and chunk entries and keep foreign keys."""
    from redis.asyncio import Redis

    monkeypatch.setattr(settings, "enable_redis", True)
    monkeypatch.setattr(settings.redis, "url", URL)
    text = "synthetic embedding text " + uuid.uuid4().hex
    source = "synthetic-source-" + uuid.uuid4().hex
    embedding_key = CacheKey.embedding(text, "test-model")
    chunks_key = CacheKey.document_chunks(source, 100, 10)
    sentinel = "ratelimit:v1:" + uuid.uuid4().hex
    manager = CacheManager(CacheConfig(semantic_enabled=False))
    client = Redis.from_url(URL)
    try:
        await client.set(sentinel, b"keep", ex=60)
        await manager.initialize()
        assert manager._l2_cache is not None
        assert await manager.cache_embedding(text, "test-model", [0.5, 0.5])
        assert await manager.cache_document_chunks(source, ["chunk"], 100, 10)
        assert await client.exists(embedding_key, chunks_key) == 2
        assert await manager.clear() is True
        assert await client.exists(embedding_key) == 0
        assert await client.exists(chunks_key) == 0
        assert await client.get(sentinel) == b"keep"
    finally:
        await client.delete(embedding_key, chunks_key, sentinel)
        await manager.close()
        await client.aclose()


@pytest.mark.asyncio
async def test_real_redis_ttl_and_malformed_payload():
    from redis.asyncio import Redis

    key = "rr:ttl:" + uuid.uuid4().hex
    cache = RedisCache(redis_url=URL)
    client = Redis.from_url(URL)
    try:
        assert await cache.set(key, {"answer": "synthetic"}, ttl=1)
        assert await cache.get(key) == {"answer": "synthetic"}
        assert 0 < await client.pttl(key) <= 1000
        await asyncio.sleep(1.2)
        assert await cache.get(key) is None
        await client.set(key, b"not a JSON envelope", ex=60)
        assert await cache.get(key) is None
    finally:
        await client.delete(key)
        await cache.close()
        await client.aclose()

@pytest.mark.asyncio
async def test_real_redis_concurrent_first_connection():
    cache = RedisCache(redis_url=URL)
    clients = []
    try:
        clients = await asyncio.gather(*(cache._get_redis() for _ in range(8)))
        assert len({id(client) for client in clients}) == 1
        assert all(await asyncio.gather(*(client.ping() for client in clients)))
    finally:
        # Even the pre-fix failure must not leak connections.
        for client in {id(c): c for c in clients}.values():
            await client.aclose()
            await client.connection_pool.disconnect()
        await cache.close()


@pytest.mark.asyncio
async def test_shared_cache_outage_does_not_fall_back_to_stale_local_entry(monkeypatch):
    import socket

    # Reserve but do not listen on a disposable loopback port. No service is stopped.
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        monkeypatch.setattr(settings, "enable_redis", True)
        monkeypatch.setattr(settings.redis, "url", f"redis://127.0.0.1:{port}/15")
        cm = CacheManager(CacheConfig(semantic_enabled=False))
        cm.query_cache_enabled = True
        tenant = "rr_" + uuid.uuid4().hex
        try:
            await cm.initialize()
            assert cm._l2_cache is None
            assert cm._l1_cache is not None
            key = cm._build_query_cache_key("q", "en", "test", tenant_id=tenant)
            await cm._l1_cache.set(key, {"answer": "old"}, ttl=60)
            assert await cm.get_cached_query_result("q", "en", "test", tenant_id=tenant) is None
            await cm.cache_query_result("q", "en", "test", {"answer": "new"}, tenant_id=tenant)
            assert await cm.get_cached_query_result("q", "en", "test", tenant_id=tenant) is None
        finally:
            await cm.close()

@pytest.mark.asyncio
async def test_real_redis_cache_manager_concurrent_startup(monkeypatch):
    import importlib

    module = importlib.import_module("ragbot.caching.cache_manager")

    monkeypatch.setattr(settings, "enable_redis", True)
    monkeypatch.setattr(settings.redis, "url", URL)
    created = []

    def factory(*args, **kwargs):
        cache = RedisCache(*args, **kwargs)
        created.append(cache)
        return cache

    monkeypatch.setattr(module, "RedisCache", factory)
    cm = CacheManager(CacheConfig(semantic_enabled=False))
    try:
        await asyncio.gather(*(cm.initialize() for _ in range(8)))
        assert len(created) == 1
        assert cm._l2_cache is created[0]
    finally:
        await cm.close()
        for cache in created:
            await cache.close()


@pytest.mark.asyncio
async def test_failed_redis_invalidation_reports_failure_and_can_retry(monkeypatch):
    from unittest.mock import AsyncMock

    from redis.asyncio import Redis

    monkeypatch.setattr(settings, "enable_redis", True)
    monkeypatch.setattr(settings.redis, "url", URL)
    cm = CacheManager(CacheConfig(semantic_enabled=False))
    cm.query_cache_enabled = True
    tenant = "rr_" + uuid.uuid4().hex
    key = cm._build_query_cache_key("q", "en", "test", tenant_id=tenant)
    client = Redis.from_url(URL)
    try:
        await cm.initialize()
        assert cm._l2_cache is not None
        await cm.cache_query_result("q", "en", "test", {"answer": "old"}, ttl=60, tenant_id=tenant)
        assert await client.exists(key)
        with monkeypatch.context() as fault:
            fault.setattr(cm._l2_cache, "_get_redis", AsyncMock(side_effect=ConnectionError("synthetic outage")))
            assert await cm.clear_tenant_cache(tenant) is False
            assert await cm.get_cached_query_result("q", "en", "test", tenant_id=tenant) is None
        assert await client.exists(key)
        assert await cm.clear_tenant_cache(tenant) is True
        assert not await client.exists(key)
    finally:
        await client.delete(key)
        await cm.close()
        await client.aclose()


@pytest.mark.asyncio
async def test_same_manager_clear_serializes_with_in_progress_write(monkeypatch):
    from unittest.mock import AsyncMock

    monkeypatch.setattr(settings, "enable_redis", False)
    cm = CacheManager(CacheConfig(semantic_enabled=False))
    cm.query_cache_enabled = True
    tenant = "rr_" + uuid.uuid4().hex
    entered, release = asyncio.Event(), asyncio.Event()
    real_set = cm.set

    async def delayed_set(*args, **kwargs):
        entered.set()
        await release.wait()
        return await real_set(*args, **kwargs)

    monkeypatch.setattr(cm, "set", delayed_set)
    real_invalidate = cm.invalidate_pattern
    invalidated = AsyncMock(wraps=real_invalidate)
    monkeypatch.setattr(cm, "invalidate_pattern", invalidated)
    writer = asyncio.create_task(cm.cache_query_result("q", "en", "test", {"answer": "old"}, tenant_id=tenant))
    clearer = None
    try:
        await asyncio.wait_for(entered.wait(), 2)
        clearer = asyncio.create_task(cm.clear_tenant_cache(tenant))
        await asyncio.sleep(.05)
        invalidated.assert_not_awaited()
    finally:
        release.set()
        await writer
        if clearer is not None:
            await clearer
        assert await cm.get_cached_query_result("q", "en", "test", tenant_id=tenant) is None
        await cm.close()


@pytest.mark.asyncio
async def test_real_redis_failed_startup_recovers_on_explicit_invalidation(monkeypatch):
    from unittest.mock import AsyncMock

    from redis.asyncio import Redis

    monkeypatch.setattr(settings, "enable_redis", True)
    monkeypatch.setattr(settings.redis, "url", URL)
    tenant = "rr_" + uuid.uuid4().hex
    cm = CacheManager(CacheConfig(semantic_enabled=False))
    cm.query_cache_enabled = True
    client = Redis.from_url(URL)
    key = cm._build_query_cache_key("q", "en", "test", tenant_id=tenant)
    try:
        # Seed an old entry as if another process wrote it before the outage.
        cache = RedisCache(redis_url=URL)
        try:
            assert await cache.set(key, {"answer": "old"}, ttl=60)
        finally:
            await cache.close()
        with monkeypatch.context() as fault:
            fault.setattr(RedisCache, "ping", AsyncMock(return_value=False))
            await cm.initialize()
            assert cm._l2_cache is None
            assert await cm.clear_tenant_cache(tenant) is False
        assert await cm.get_cached_query_result("q", "en", "test", tenant_id=tenant) is None
        assert await cm.clear_tenant_cache(tenant) is True
        assert not await client.exists(key)
        await cm.cache_query_result("q", "en", "test", {"answer": "fresh"}, ttl=60, tenant_id=tenant)
        assert await cm.get_cached_query_result("q", "en", "test", tenant_id=tenant) == {"answer": "fresh"}
    finally:
        await client.delete(key)
        await cm.close()
        await client.aclose()


@pytest.mark.asyncio
async def test_real_redis_cross_process_invalidation(monkeypatch):
    import subprocess
    import sys

    from redis.asyncio import Redis

    monkeypatch.setattr(settings, "enable_redis", True)
    monkeypatch.setattr(settings.redis, "url", URL)
    cm = CacheManager(CacheConfig(semantic_enabled=False))
    cm.query_cache_enabled = True
    tenant = "rr_" + uuid.uuid4().hex
    other = tenant + "_other"
    client = Redis.from_url(URL)
    keys = [cm._build_query_cache_key("q", "en", "test", tenant_id=t) for t in (tenant, other)]
    child = None
    # The independent process reads the shared cache, waits for stdin, then
    # checks invalidation again using the very same manager/client.
    script = """
import asyncio, os, sys
from ragbot.caching.cache_manager import CacheConfig, CacheManager
from ragbot.configs.settings import settings
async def main():
    settings.enable_redis = True
    settings.redis.url = os.environ["TEST_REDIS_URL"]
    cache = CacheManager(CacheConfig(semantic_enabled=False))
    cache.query_cache_enabled = True
    tenant, other = sys.argv[1:]
    try:
        assert await cache.get_cached_query_result("q", "en", "test", tenant_id=tenant) == {"answer": tenant}
        assert await cache.get_cached_query_result("q", "en", "test", tenant_id=other) == {"answer": other}
        print("RR_READY", flush=True)
        assert await asyncio.to_thread(sys.stdin.readline)
        assert await cache.get_cached_query_result("q", "en", "test", tenant_id=tenant) is None
        assert await cache.get_cached_query_result("q", "en", "test", tenant_id=other) == {"answer": other}
    finally:
        await cache.close()
asyncio.run(main())
"""
    try:
        await cm.initialize()
        for t in (tenant, other):
            await cm.cache_query_result("q", "en", "test", {"answer": t}, ttl=90, tenant_id=t)
        child = subprocess.Popen(
            [sys.executable, "-c", script, tenant, other],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
        assert child.stdout is not None and child.stdin is not None

        async def ready():
            while line := await asyncio.to_thread(child.stdout.readline):
                if line.strip() == b"RR_READY":
                    return
            raise AssertionError("Independent process exited before readiness")

        await asyncio.wait_for(ready(), 40)
        assert await cm.clear_tenant_cache(tenant)
        child.stdin.write(b"continue\n")
        child.stdin.flush()
        assert await asyncio.to_thread(child.wait, timeout=20) == 0
    finally:
        if child is not None and child.poll() is None:
            child.kill()
            await asyncio.to_thread(child.wait)
        if child is not None:
            if child.stdin is not None:
                child.stdin.close()
            if child.stdout is not None:
                child.stdout.close()
        await client.delete(*keys)
        await cm.close()
        await client.aclose()
