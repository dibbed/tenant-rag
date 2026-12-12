"""Non-destructive real Redis checks; only UUID-scoped synthetic keys are used."""
from __future__ import annotations

import asyncio
import contextlib
import os
import uuid
from urllib.parse import urlsplit, urlunsplit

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
        await client.set(key, b'{"version":true,"value":{"answer":"invalid"}}', ex=60)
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
    # checks invalidation again using the very same manager/client. It also
    # attempts a late write from the pre-invalidation snapshot. The exact
    # helper is deliberately experimental, not a distributed fenced cache;
    # the supported Redis-enabled live answer path bypasses this helper.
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
        old = await cache.get_cached_query_result("q", "en", "test", tenant_id=tenant)
        assert old == {"answer": tenant}
        assert await cache.get_cached_query_result("q", "en", "test", tenant_id=other) == {"answer": other}
        print("RR_READY", flush=True)
        assert await asyncio.to_thread(sys.stdin.readline)
        assert await cache.get_cached_query_result("q", "en", "test", tenant_id=tenant) is None
        assert await cache.get_cached_query_result("q", "en", "test", tenant_id=other) == {"answer": other}
        await cache.cache_query_result("q", "en", "test", old, ttl=60, tenant_id=tenant)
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
        # Demonstrated limitation: a separate process can publish an old
        # helper snapshot. This is not a supported serving consistency claim.
        assert await cm.get_cached_query_result("q", "en", "test", tenant_id=tenant) == {"answer": tenant}
        assert await cm.clear_tenant_cache(tenant)
        assert await cm.get_cached_query_result("q", "en", "test", tenant_id=tenant) is None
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

class _RedisFaultProxy:
    """Loopback-only transport fault injection against the disposable Redis service.

    No Redis command is intercepted or fabricated. Pause server replies to
    synchronize an actual in-flight command; cut sockets to simulate outage.
    """

    def __init__(self) -> None:
        self.parts = urlsplit(URL)
        self.down = False
        self.paused = False
        self.response_seen = asyncio.Event()
        self.release = asyncio.Event()
        self.release.set()
        self.connections: set[asyncio.StreamWriter] = set()
        self.handlers: set[asyncio.Task] = set()

    async def __aenter__(self):
        if self.parts.scheme != "redis":
            raise ValueError("Fault proxy requires the disposable plain TCP Redis service")
        self.server = await asyncio.start_server(self._handle, "127.0.0.1", 0)
        port = self.server.sockets[0].getsockname()[1]
        credentials = self.parts.netloc.rpartition("@")[0]
        address = f"127.0.0.1:{port}"
        if credentials:
            address = f"{credentials}@{address}"
        self.url = urlunsplit(self.parts._replace(netloc=address))
        return self

    def pause(self):
        self.response_seen.clear()
        self.release.clear()
        self.paused = True

    def resume(self):
        self.down = False
        self.paused = False
        self.release.set()

    def cut(self):
        self.down = True
        self.paused = False
        self.release.set()
        for writer in tuple(self.connections):
            writer.transport.abort()

    async def __aexit__(self, *_exc):
        self.cut()
        self.server.close()
        await self.server.wait_closed()
        tasks = list(self.handlers)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    async def _handle(self, reader, writer):
        task = asyncio.current_task()
        assert task is not None
        self.handlers.add(task)
        self.connections.add(writer)
        upstream = None
        relays = []
        try:
            if self.down:
                return
            upstream_reader, upstream = await asyncio.open_connection(
                self.parts.hostname, self.parts.port or 6379
            )
            self.connections.add(upstream)

            async def relay(source, target, *, response=False):
                while data := await source.read(65536):
                    if response and self.paused:
                        self.response_seen.set()
                        await self.release.wait()
                    if self.down:
                        return
                    target.write(data)
                    await target.drain()

            relays = [
                asyncio.create_task(relay(reader, upstream)),
                asyncio.create_task(relay(upstream_reader, writer, response=True)),
            ]
            await asyncio.wait(relays, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for relay_task in relays:
                relay_task.cancel()
            await asyncio.gather(*relays, return_exceptions=True)
            for connection in (writer, upstream):
                if connection is not None:
                    self.connections.discard(connection)
                    connection.close()
                    with contextlib.suppress(OSError):
                        await connection.wait_closed()
            self.handlers.discard(task)


@pytest.mark.asyncio
async def test_real_redis_disconnect_timeout_and_reconnect(monkeypatch):
    from redis.asyncio import Redis

    monkeypatch.setattr(settings.redis, "socket_timeout", 0.3)
    client = Redis.from_url(URL)
    key = "rr:transport:" + uuid.uuid4().hex
    try:
        async with _RedisFaultProxy() as proxy:
            cache = RedisCache(redis_url=proxy.url)
            try:
                assert await cache.set(key, {"answer": "synthetic"}, ttl=60)
                assert await cache.get(key) == {"answer": "synthetic"}
                proxy.pause()
                pending = asyncio.create_task(cache.get(key))
                try:
                    await asyncio.wait_for(proxy.response_seen.wait(), 2)
                    proxy.cut()
                    assert await asyncio.wait_for(pending, 3) is None
                finally:
                    proxy.resume()
                    if not pending.done():
                        pending.cancel()
                        await asyncio.gather(pending, return_exceptions=True)
                assert await cache.get(key) == {"answer": "synthetic"}

                proxy.pause()
                pending = asyncio.create_task(cache.get(key))
                try:
                    await asyncio.wait_for(proxy.response_seen.wait(), 2)
                    assert await asyncio.wait_for(pending, 3) is None
                finally:
                    proxy.resume()
                    if not pending.done():
                        pending.cancel()
                        await asyncio.gather(pending, return_exceptions=True)
                assert await cache.get(key) == {"answer": "synthetic"}
            finally:
                await cache.close()
    finally:
        await client.delete(key)
        await client.aclose()


@pytest.mark.asyncio
async def test_real_redis_transport_invalidation_failure_and_retry(monkeypatch):
    from redis.asyncio import Redis

    monkeypatch.setattr(settings, "enable_redis", True)
    monkeypatch.setattr(settings.redis, "socket_timeout", 0.5)
    client = Redis.from_url(URL)
    tenant = "rr_" + uuid.uuid4().hex
    manager = CacheManager(CacheConfig(semantic_enabled=False))
    manager.query_cache_enabled = True
    key = manager._build_query_cache_key("q", "en", "test", tenant_id=tenant)
    try:
        async with _RedisFaultProxy() as proxy:
            monkeypatch.setattr(settings.redis, "url", proxy.url)
            try:
                await manager.initialize()
                assert manager._l2_cache is not None
                await manager.cache_query_result("q", "en", "test", {"answer": "old"}, tenant_id=tenant)
                assert await client.exists(key)
                proxy.cut()
                assert await manager.clear_tenant_cache(tenant) is False
                assert await manager.get_cached_query_result("q", "en", "test", tenant_id=tenant) is None
                assert await client.exists(key)
                proxy.resume()
                # Restored transport alone must not restore stale helper reads.
                assert await manager.get_cached_query_result("q", "en", "test", tenant_id=tenant) is None
                assert await manager.clear_tenant_cache(tenant) is True
                assert not await client.exists(key)
            finally:
                await manager.close()
    finally:
        await client.delete(key)
        await client.aclose()


@pytest.mark.asyncio
async def test_real_redis_cancel_manager_startup_and_reinitialize(monkeypatch):
    monkeypatch.setattr(settings, "enable_redis", True)
    monkeypatch.setattr(settings.redis, "socket_timeout", 5.0)
    async with _RedisFaultProxy() as proxy:
        monkeypatch.setattr(settings.redis, "url", proxy.url)
        manager = CacheManager(CacheConfig(semantic_enabled=False))
        proxy.pause()
        pending = asyncio.create_task(manager.initialize())
        try:
            await asyncio.wait_for(proxy.response_seen.wait(), 5)
            pending.cancel()
            with pytest.raises(asyncio.CancelledError):
                await asyncio.wait_for(pending, 5)
            assert not manager._initialized
            assert manager._l1_cache is None
            assert manager._l2_cache is None
            proxy.resume()
            await manager.initialize()
            assert manager._initialized
            assert manager._l2_cache is not None
            assert await manager._l2_cache.ping()
        finally:
            proxy.resume()
            if not pending.done():
                pending.cancel()
                await asyncio.gather(pending, return_exceptions=True)
            await manager.close()


@pytest.mark.asyncio
async def test_real_redis_unavailable_startup_recovers_after_transport_returns(monkeypatch):
    from redis.asyncio import Redis

    monkeypatch.setattr(settings, "enable_redis", True)
    monkeypatch.setattr(settings.redis, "socket_timeout", 0.5)
    client = Redis.from_url(URL)
    manager = CacheManager(CacheConfig(semantic_enabled=False))
    manager.query_cache_enabled = True
    tenant = "rr_" + uuid.uuid4().hex
    key = manager._build_query_cache_key("q", "en", "test", tenant_id=tenant)
    try:
        await client.set(key, b'{"version":1,"value":{"answer":"old"}}', ex=60)
        async with _RedisFaultProxy() as proxy:
            monkeypatch.setattr(settings.redis, "url", proxy.url)
            proxy.cut()
            try:
                await manager.initialize()
                assert manager._l2_cache is None
                assert await manager.clear_tenant_cache(tenant) is False
                proxy.resume()
                assert await manager.get_cached_query_result("q", "en", "test", tenant_id=tenant) is None
                assert await manager.clear_tenant_cache(tenant) is True
                assert not await client.exists(key)
                assert manager._l2_cache is not None
            finally:
                await manager.close()
    finally:
        await client.delete(key)
        await client.aclose()


@pytest.mark.asyncio
async def test_real_redis_write_clear_ordering_on_actual_transport(monkeypatch):
    from redis.asyncio import Redis

    monkeypatch.setattr(settings, "enable_redis", True)
    monkeypatch.setattr(settings.redis, "socket_timeout", 5.0)
    client = Redis.from_url(URL)
    tenant = "rr_" + uuid.uuid4().hex
    manager = CacheManager(CacheConfig(semantic_enabled=False))
    manager.query_cache_enabled = True
    key = manager._build_query_cache_key("q", "en", "test", tenant_id=tenant)
    try:
        async with _RedisFaultProxy() as proxy:
            monkeypatch.setattr(settings.redis, "url", proxy.url)
            await manager.initialize()
            proxy.pause()
            writer = asyncio.create_task(
                manager.cache_query_result("q", "en", "test", {"answer": "old"}, tenant_id=tenant)
            )
            clearer = None
            try:
                await asyncio.wait_for(proxy.response_seen.wait(), 5)
                assert await client.exists(key)
                clearer = asyncio.create_task(manager.clear_tenant_cache(tenant))
                await asyncio.sleep(0)
                assert not clearer.done()
                assert await client.exists(key)
            finally:
                proxy.resume()
                await asyncio.wait_for(writer, 5)
                if clearer is not None:
                    assert await asyncio.wait_for(clearer, 5)
                await manager.close()
            assert not await client.exists(key)
    finally:
        await client.delete(key)
        await client.aclose()
