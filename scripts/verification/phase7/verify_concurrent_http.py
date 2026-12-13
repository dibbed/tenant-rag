"""Seeded live HTTP security probe, with real PostgreSQL and FAISS.

Requires a disposable loopback database and optional disposable Redis.
The generator/embedder are deterministic; no external model is contacted.
Only aggregate results are emitted.
"""
from __future__ import annotations

import argparse
import asyncio
import contextvars
import json
import os
import random
import secrets
import socket
import uuid
from collections import Counter
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import httpx
import uvicorn
from sqlalchemy.engine import make_url

from ragbot.api.app import create_app
from ragbot.api.dependencies import get_integration_service_dep, get_rag_service_dep
from ragbot.caching.cache_manager import cache_manager
from ragbot.caching.semantic_cache import SemanticCache
from ragbot.configs.settings import (
    DatabaseSettings,
    MultiTenantSettings,
    Settings,
    settings,
)
from ragbot.multi_tenant.models import TenantPlan, TenantTier
from ragbot.multi_tenant.tenant_auth import TenantAuth, UserRole
from ragbot.multi_tenant.tenant_manager import TenantManager
from ragbot.outputs.logger import loguru_logger
from ragbot.rag.retrieve.advanced_retriever import AdvancedRetriever
from ragbot.rag.store.base import VectorDocument
from ragbot.rag.store.faiss_store import FAISSVectorStore
from ragbot.services.rag_service import RAGService

SEED = 70505
VECTOR = [1.0, 0.0, 0.0, 0.0]


async def run(output: Path, work: Path) -> None:
    db = make_url(os.environ["DATABASE_URL"])
    assert db.host in {"localhost", "127.0.0.1"}
    assert db.database == "phase7_authority" and db.username == "authority_app"
    assert db.port is not None and db.port >= 49152
    assert not work.exists(), "Use a fresh disposable root"
    work.mkdir(parents=True)
    redis_enabled = bool(os.environ.get("TEST_REDIS_URL"))
    settings.enable_redis = redis_enabled
    if redis_enabled:
        url = os.environ["TEST_REDIS_URL"]
        redis_url = httpx.URL(url)
        assert redis_url.host == "127.0.0.1" and redis_url.port is not None
        assert redis_url.port >= 49152 and redis_url.path == "/15"
        settings.redis.url = url
        os.environ["SECURITY_RATE_LIMIT_STORAGE_URL"] = url
    else:
        os.environ.pop("SECURITY_RATE_LIMIT_STORAGE_URL", None)
    settings.security.rate_limit_requests = 1000
    settings.plugins.enabled = False
    settings.vector_db = "faiss"
    settings.data_dir = work / "data"
    settings.data_dir.mkdir()
    vector_root = work / "vectors"
    vector_root.mkdir()
    settings.store.store_path = str(vector_root)
    settings.vector_store.enable_encryption = False
    settings.vector_store.enable_advanced_queries = False
    # Deterministic probe does not download a tokenizer vocabulary.
    object.__setattr__(settings.rag, "max_context_tokens", 0)

    manager = TenantManager(Settings(
        database=DatabaseSettings(url=os.environ["DATABASE_URL"]),
        multi_tenant=MultiTenantSettings(enabled=True, default_tier="enterprise"),
    ))
    auth = TenantAuth(manager)
    namespace = "traffic-" + uuid.uuid4().hex[:8]
    tenants = (namespace + "-a", namespace + "-b")
    canaries = {t: "CANARY-" + secrets.token_hex(16) for t in tenants}
    sources = {t: t + ".txt" for t in tenants}
    keys = {}
    users = {}
    stores = {}
    all_credentials = []
    rng = random.Random(SEED)
    embedder = MagicMock()
    embedder.model_name = "synthetic-fixed"
    embedder.embed_texts = AsyncMock(side_effect=lambda texts, **_kw: [VECTOR[:] for _ in texts])
    cache = SemanticCache(embedder=embedder)
    settings.multi_tenant.enabled = False
    service = RAGService(
        loaders={"fixture": object()}, chunker=MagicMock(), embedder=embedder,
        vector_store=FAISSVectorStore(index_path=str(vector_root), dimension=4),
        qa_chain=MagicMock(), advanced_retriever=MagicMock(), semantic_cache=cache,
        document_service=MagicMock(),
    )
    settings.multi_tenant.enabled = True
    service.tenant_manager = manager
    service.tenant_auth = auth
    service.performance_monitor = None
    service._generate_embeddings = AsyncMock(side_effect=lambda texts: [VECTOR[:] for _ in texts])

    scope = contextvars.ContextVar("verified_tenant", default=None)
    original_query = service.query_documents
    query_calls = Counter()
    generator_calls = Counter()
    request_count = 0
    active_http = 0
    peak_http = 0
    active_generators = Counter()
    peak_generators = 0
    peak_by_tenant = Counter()
    held = asyncio.Event()
    release = asyncio.Event()
    mutation_entered = asyncio.Event()
    mutation_release = asyncio.Event()
    log_leaks = 0
    log_count = 0

    def inspect_log(message):
        nonlocal log_count, log_leaks
        log_count += 1
        raw = str(message)
        if any(value in raw for value in [*canaries.values(), *all_credentials]):
            log_leaks += 1

    sink = loguru_logger.add(inspect_log, format="{message} {extra}", level="DEBUG")

    async def tracked_query(**kwargs):
        tenant = kwargs["tenant_id"]
        assert tenant in tenants
        query_calls[tenant] += 1
        token = scope.set(tenant)
        try:
            return await original_query(**kwargs)
        finally:
            scope.reset(token)

    async def generate(context, question, _lang):
        nonlocal peak_generators
        tenant = scope.get()
        assert tenant in tenants
        assert context == [canaries[tenant]], "Foreign or missing generator context"
        generator_calls[tenant] += 1
        active_generators[tenant] += 1
        peak_generators = max(peak_generators, sum(active_generators.values()))
        peak_by_tenant[tenant] = max(peak_by_tenant[tenant], active_generators[tenant])
        try:
            if question.startswith("hold-"):
                if active_generators[tenant] == 2:
                    held.set()
                await release.wait()
            elif question == "mutation-inflight":
                mutation_entered.set()
                await mutation_release.wait()
            else:
                await asyncio.sleep(.12)
            return "Synthetic answer: " + context[0]
        finally:
            active_generators[tenant] -= 1

    service.query_documents = tracked_query
    service._generate_answer = generate
    integration = SimpleNamespace(components={}, track_user_action=AsyncMock())
    statuses = Counter()
    trace_ids = set()

    try:
        for tenant in tenants:
            await manager.create_tenant(name=tenant, tenant_id=tenant,
                                        tier=TenantTier.ENTERPRISE, plan=TenantPlan.TRIAL)
            ok, user, _ = await auth.create_user(tenant, "admin", "admin@example.test",
                                                  "Fixture-" + secrets.token_urlsafe(24) + "!9",
                                                  UserRole.ADMIN)
            assert ok and user is not None
            ok, key, _ = await auth.create_api_key(tenant, user.user_id, name="traffic")
            assert ok and key is not None
            keys[tenant] = key
            users[tenant] = user
            all_credentials.append(key)
            store = FAISSVectorStore(index_path=str(vector_root / "tenants" / tenant), dimension=4)
            await store.add_documents([VectorDocument(
                id="same", content=canaries[tenant], embedding=VECTOR,
                metadata={"tenant_id": tenant, "source": sources[tenant],
                          "document_id": "same", "chunk_id": "same", "page": 1},
            )])
            await store.save()
            stores[tenant] = store
            service._tenant_vector_stores[tenant] = store
            service._tenant_retrievers[tenant] = AdvancedRetriever(
                store, embedder=embedder, enable_hybrid=False, enable_expansion=False,
                enable_reranking=False, tenant_id=tenant,
            )
        a, b = tenants
        ok, manager_user, _ = await auth.create_user(a, "manager", "manager@example.test",
                                                        "Fixture-" + secrets.token_urlsafe(24) + "!9",
                                                        UserRole.MANAGER)
        assert ok and manager_user is not None
        ok, manager_key, _ = await auth.create_api_key(a, manager_user.user_id, name="manager")
        assert ok and manager_key
        all_credentials.append(manager_key)
        ok, revoked, _ = await auth.create_api_key(a, manager_user.user_id, name="revoked")
        assert ok and revoked
        all_credentials.append(revoked)
        ok, rate_key, _ = await auth.create_api_key(b, users[b].user_id, name="rate")
        assert ok and rate_key
        all_credentials.append(rate_key)
        assert (await auth.authenticate_principal(revoked))[0]
        assert await auth.revoke_api_key(a, revoked, revoked_by=manager_user.user_id)

        app = create_app(lifespan_context=None)
        app.dependency_overrides[get_rag_service_dep] = lambda: service
        app.dependency_overrides[get_integration_service_dep] = lambda: integration

        async def counted_app(asgi_scope, receive, send):
            nonlocal active_http, peak_http
            if asgi_scope["type"] != "http":
                await app(asgi_scope, receive, send)
                return
            active_http += 1
            peak_http = max(peak_http, active_http)
            try:
                await app(asgi_scope, receive, send)
            finally:
                active_http -= 1

        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(
            counted_app, lifespan="off", log_config=None, access_log=False,
            host="127.0.0.1", port=port,
        ))
        server_task = asyncio.create_task(server.serve(sockets=[sock]))
        try:
            for _ in range(100):
                if server.started:
                    break
                assert not server_task.done()
                await asyncio.sleep(.02)
            assert server.started
            base = f"http://127.0.0.1:{port}"
            async with httpx.AsyncClient(base_url=base, timeout=15, trust_env=False,
                                         limits=httpx.Limits(max_connections=40)) as client:
                async def request(tenant=None, *, question="shared query", key=None,
                                  target=None, path="/api/v1/query", allowed=(200,),
                                  spoof=0):
                    nonlocal request_count
                    headers = {"X-Forwarded-For": f"203.0.113.{spoof % 250 + 1}"}
                    if tenant or key:
                        headers["X-API-Key"] = key or keys[tenant]
                    if target:
                        headers["X-Tenant-ID"] = target
                    response = await client.post(path, headers=headers,
                        json={"question": question, "language": "en", "top_k": 1}
                        if path.endswith("/query") else None)
                    request_count += 1
                    statuses[str(response.status_code)] += 1
                    assert response.status_code in allowed, f"Unexpected {response.status_code}, expected {allowed}"
                    trace = response.headers["X-Request-ID"]
                    assert trace and trace not in trace_ids
                    trace_ids.add(trace)
                    assert not any(secret in response.text for secret in all_credentials)
                    if response.status_code == 200 and path.endswith("/query"):
                        body = response.json()
                        assert tenant in tenants
                        assert body["metadata"]["tenant_id"] == tenant
                        assert body["sources"] == [sources[tenant]]
                        assert body["metadata"]["citations"][0]["document_id"] == "same"
                        assert body["metadata"]["citations"][0]["source"] == sources[tenant]
                        assert body["metadata"]["references"] == [sources[tenant] + " (page 1)"]
                        assert canaries[tenant] in body["answer"]
                        assert canaries[tenant] in body["retrieved_chunks"][0]
                        assert all(canaries[t] not in response.text for t in tenants if t != tenant)
                    else:
                        assert all(value not in response.text for value in canaries.values())
                    return response

                # Warm authentication and the identical question across tenants.
                for tenant in tenants:
                    await request(tenant)
                count_before = sum(generator_calls.values())
                for tenant in tenants:
                    response = await request(tenant)
                    assert bool(response.json()["metadata"].get("cached", False)) is not redis_enabled
                assert sum(generator_calls.values()) - count_before == (2 if redis_enabled else 0)

                waves = []
                for width in (1, 4, 8, 16):
                    peak_http = 0
                    order = [tenants[i % 2] for i in range(width)]
                    rng.shuffle(order)
                    before = request_count
                    await asyncio.gather(*(
                        request(tenant, question=f"wave-{width}-{i}", allowed=(200, 503), spoof=i)
                        for i, tenant in enumerate(order)
                    ))
                    assert request_count - before == width
                    waves.append({"requested": width, "observed_http_inflight": peak_http})

                before = sum(query_calls.values())
                attacks = [
                    request(allowed=(401,)), request(key="invalid-fixture-key", allowed=(401,)),
                    request(key=revoked, allowed=(401,)),
                    request(a, target=b, allowed=(403,)),
                    request(b, target=a, allowed=(403,)),
                    request(a, target=b, path="/api/v1/documents/reset", allowed=(403,)),
                    request(key=manager_key, target=a, path="/api/v1/documents/reset", allowed=(403,)),
                ]
                await asyncio.gather(*attacks)
                assert sum(query_calls.values()) == before
                assert stores[a].get_document_count() == stores[b].get_document_count() == 1

                # Legitimate and hostile traffic share the actual HTTP wave.
                before = sum(query_calls.values())
                await asyncio.gather(
                    request(a, question="mixed-a"), request(b, question="mixed-b"),
                    request(key=revoked, allowed=(401,), spoof=20),
                    request(a, target=b, allowed=(403,), spoof=21),
                    request(key=manager_key, target=a, path="/api/v1/documents/reset", allowed=(403,)),
                )
                assert sum(query_calls.values()) == before + 2

                # Inject one controlled retrieval failure at the live store
                # boundary, and verify another tenant continues independently.
                previous_search = stores[a].search
                stores[a].search = AsyncMock(side_effect=RuntimeError("Controlled retrieval fault"))
                before = generator_calls[a]
                try:
                    await asyncio.gather(
                        request(a, question="fault-a", allowed=(503,)),
                        request(b, question="fault-b"),
                    )
                    assert generator_calls[a] == before
                finally:
                    stores[a].search = previous_search

                # Deterministic two-per-tenant admission; another tenant still runs.
                waiting = [asyncio.create_task(request(a, question=f"hold-{i}")) for i in range(2)]
                try:
                    await asyncio.wait_for(held.wait(), 8)
                    await request(a, question="overload", allowed=(503,))
                    await request(b, question="isolated-progress")
                finally:
                    release.set()
                    await asyncio.gather(*waiting)

                # Revocation must remain authoritative on a warm independent client.
                assert await auth.revoke_api_key(a, manager_key, revoked_by=manager_user.user_id)
                before = sum(query_calls.values())
                await asyncio.gather(*(request(key=manager_key, allowed=(401,), spoof=i) for i in range(8)))
                assert sum(query_calls.values()) == before

                # A reset during generation must not publish the stale old answer.
                old = asyncio.create_task(request(a, question="mutation-inflight", allowed=(503,)))
                try:
                    await asyncio.wait_for(mutation_entered.wait(), 8)
                    reset = await request(a, target=a, path="/api/v1/documents/reset")
                    assert reset.json()["success"]
                finally:
                    mutation_release.set()
                    await old
                assert stores[a].get_document_count() == 0
                assert stores[b].get_document_count() == 1
                await request(b, question="after-reset")
                assert all(entry.tenant_id != a for entry in cache.cache.values())
                assert all(entry.tenant_id == b and canaries[a] not in repr(entry)
                           for entry in cache.cache.values())
                if redis_enabled:
                    assert not cache.cache

                # Same real HTTP client and fresh principal, changing forged
                # forwarding headers cannot reset its authenticated quota.
                app.state.rate_limiter.max_requests = 2
                await request(b, key=rate_key, question="rate-one", spoof=40)
                await request(b, key=rate_key, question="rate-two", spoof=41)
                await request(b, key=rate_key, question="rate-three", spoof=42, allowed=(429,))
        finally:
            release.set()
            mutation_release.set()
            server.should_exit = True
            await asyncio.wait_for(server_task, 10)
            sock.close()
            await app.state.rate_limiter.aclose()
        assert log_leaks == 0 and log_count > 0
        assert peak_generators >= 2 and max(peak_by_tenant.values()) <= 2
        report = {"status": "pass", "seed": SEED, "transport": "actual loopback TCP/uvicorn",
                  "redis_enabled": redis_enabled, "requests": request_count, "status_counts": dict(statuses),
                  "waves": waves, "peak_generator_inflight": peak_generators,
                  "peak_per_tenant_generator": max(peak_by_tenant.values()),
                  "generator_calls": sum(generator_calls.values()), "log_records_inspected": log_count,
                  "foreign_context_response_citation_log_leaks": 0,
                  "negative_auth_never_reached_query": True, "overload_and_mutation_fence": "pass",
                  "cache_namespace_and_redis_bypass": "pass", "spoofed_headers_same_principal_limited": True,
                  "controlled_retrieval_failure": "pass", "source": os.environ.get("TENANTRAG_LOCAL_SOURCE"),
                  "scope": "Real PG login/auth, FAISS, HTTP, deterministic embedder/generator; no real-model claim."}
        output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(report, indent=2), flush=True)
    finally:
        loguru_logger.remove(sink)
        await cache.close()
        await cache_manager.close()
        await manager.aclose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--work", type=Path, required=True)
    args = parser.parse_args()
    asyncio.run(run(args.output, args.work))
