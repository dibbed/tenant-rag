"""Non-destructive real Redis checks; only UUID-scoped synthetic keys are used."""
from __future__ import annotations

import asyncio
import os
import uuid

import pytest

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


