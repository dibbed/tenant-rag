"""Real PostgreSQL login-role and HTTP authorization smoke for P7-05-02.

Only the dedicated GitHub Actions authority database is accepted. Synthetic
credentials stay in memory, and only status/boolean/count evidence is written.
The service boundary is instrumented; real vector/retrieval tests are separate.
"""
from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import os
import secrets
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError

from ragbot.api.app import create_app
from ragbot.api.dependencies import get_integration_service_dep, get_rag_service_dep
from ragbot.configs.settings import (
    DatabaseSettings,
    MultiTenantSettings,
    Settings,
    settings,
)
from ragbot.database.engine import DatabaseRuntime
from ragbot.database.tenant_context import set_tenant_context
from ragbot.multi_tenant.models import TenantPlan, TenantTier
from ragbot.multi_tenant.tenant_auth import TenantAuth, UserRole
from ragbot.multi_tenant.tenant_manager import TenantManager

TABLES = {
    "tenants", "tenant_users", "tenant_api_keys", "tenant_quotas",
    "tenant_usage", "tenant_audit_logs", "tenant_sessions",
}
FUNCTIONS = {
    "lookup_api_key_auth", "lookup_session_auth", "list_tenant_ids_admin",
    "deactivate_expired_api_keys_admin", "delete_expired_sessions_admin",
}
ALPHA = "authority-alpha"
BETA = "authority-beta"


async def catalog(runtime: DatabaseRuntime) -> dict:
    async with runtime.engine.begin() as conn:
        current = (await conn.execute(text("SELECT current_user, session_user"))).one()
        assert tuple(current) == ("authority_app", "authority_app")
        version = await conn.scalar(text("SHOW server_version"))
        head = await conn.scalar(text("SELECT version_num FROM alembic_version"))
        assert head == "phase5_0005"
        roles = (await conn.execute(text("""
            SELECT rolname, rolcanlogin, rolsuper, rolcreatedb, rolcreaterole, rolbypassrls
            FROM pg_roles WHERE rolname IN
            ('authority_owner','authority_migrator','authority_app')
        """))).mappings().all()
        assert {r["rolname"] for r in roles} == {
            "authority_owner", "authority_migrator", "authority_app",
        }
        assert all(not any(r[k] for k in ("rolsuper", "rolcreatedb", "rolcreaterole", "rolbypassrls")) for r in roles)
        assert all(r["rolcanlogin"] == (r["rolname"] != "authority_owner") for r in roles)
        assert not await conn.scalar(text("SELECT pg_has_role(current_user,'authority_owner','MEMBER')"))
        assert not await conn.scalar(text("SELECT pg_has_role(current_user,'authority_migrator','MEMBER')"))
        assert not await conn.scalar(text("SELECT has_schema_privilege(current_user,'public','CREATE')"))
        tables = (await conn.execute(text("""
            SELECT c.relname, c.relrowsecurity, c.relforcerowsecurity,
                pg_get_userbyid(c.relowner) AS owner,
                has_table_privilege(current_user,c.oid,'TRUNCATE') AS can_truncate
            FROM pg_class c WHERE c.relnamespace='public'::regnamespace
                AND c.relname IN ('tenants','tenant_users','tenant_api_keys','tenant_quotas',
                                  'tenant_usage','tenant_audit_logs','tenant_sessions')
        """))).mappings().all()
        assert {r["relname"] for r in tables} == TABLES
        assert all(r["relrowsecurity"] and r["relforcerowsecurity"]
                   and r["owner"] == "authority_owner" and not r["can_truncate"] for r in tables)
        policies = (await conn.execute(text("""
            SELECT tablename, qual IS NOT NULL AS has_using,
                with_check IS NOT NULL AS has_check
            FROM pg_policies WHERE schemaname='public' AND policyname='tenant_isolation'
        """))).mappings().all()
        assert {r["tablename"] for r in policies} == TABLES
        assert all(r["has_using"] and r["has_check"] for r in policies)
        functions = (await conn.execute(text("""
            SELECT p.proname, p.prosecdef, pg_get_userbyid(p.proowner) AS owner,
                p.proconfig, has_function_privilege(current_user,p.oid,'EXECUTE') AS app_execute,
                EXISTS (
                    SELECT 1 FROM aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) a
                    WHERE a.grantee=0 AND a.privilege_type='EXECUTE'
                ) AS public_execute
            FROM pg_proc p WHERE p.pronamespace='public'::regnamespace AND p.proname IN
              ('lookup_api_key_auth','lookup_session_auth','list_tenant_ids_admin',
               'deactivate_expired_api_keys_admin','delete_expired_sessions_admin')
        """))).mappings().all()
        assert {r["proname"] for r in functions} == FUNCTIONS
        for row in functions:
            assert row["prosecdef"] and row["owner"] == "authority_owner"
            assert row["app_execute"] and not row["public_execute"]
            assert "search_path=pg_catalog, pg_temp" in row["proconfig"]
            assert "app.is_system_admin=true" in row["proconfig"]
        return {"postgres": version, "schema_revision": head,
                "roles": [dict(r) for r in roles], "forced_rls_tables": len(tables),
                "using_with_check_policies": len(policies), "narrow_definers": len(functions)}


async def row_visibility(runtime: DatabaseRuntime) -> dict:
    async with runtime.session_factory.begin() as db:
        assert await db.scalar(text("SELECT count(*) FROM tenants")) == 0
        await db.execute(text("SELECT set_config('app.is_system_admin','true',true)"))
        assert await db.scalar(text("SELECT count(*) FROM tenants")) == 0
        await set_tenant_context(db, ALPHA)
        assert (await db.execute(text("SELECT tenant_id FROM tenants"))).scalars().all() == [ALPHA]
        update = await db.execute(
            text("UPDATE tenants SET name='forbidden' WHERE tenant_id=:t"), {"t": BETA}
        )
        delete = await db.execute(text("DELETE FROM tenants WHERE tenant_id=:t"), {"t": BETA})
        assert update.rowcount == delete.rowcount == 0
    async with runtime.session_factory.begin() as db:
        assert await db.scalar(text("SELECT count(*) FROM tenants")) == 0
        await set_tenant_context(db, BETA)
        assert (await db.execute(text("SELECT tenant_id FROM tenants"))).scalars().all() == [BETA]
    denied = False
    try:
        async with runtime.session_factory.begin() as db:
            await db.execute(text("SET LOCAL ROLE authority_owner"))
    except DBAPIError:
        denied = True
    assert denied, "runtime could become owner"
    denied = False
    try:
        async with runtime.session_factory.begin() as db:
            await set_tenant_context(db, ALPHA)
            await db.execute(text("""
                INSERT INTO tenants(tenant_id,name,status,tier,plan)
                VALUES ('authority-forbidden','Forbidden','active','free','trial')
            """))
    except DBAPIError:
        denied = True
    assert denied, "foreign insert accepted"
    async with runtime.session_factory.begin() as db:
        assert await db.scalar(text("SELECT count(*) FROM tenants")) == 0
    return {"unscoped": 0, "forged_admin": 0, "foreign_update": 0,
            "foreign_delete": 0, "owner_role_denied": True, "foreign_insert_denied": True,
            "pooled_context_after_rollback": "default deny"}


async def cancellation_and_nested_context(runtime: DatabaseRuntime) -> dict:
    entered = asyncio.Event()
    release = asyncio.Event()

    async def hold():
        async with runtime.session_factory.begin() as db:
            await set_tenant_context(db, ALPHA)
            assert await db.scalar(text("SELECT tenant_id FROM tenants")) == ALPHA
            entered.set()
            await release.wait()

    task = asyncio.create_task(hold())
    try:
        await asyncio.wait_for(entered.wait(), 10)
    finally:
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
    async with runtime.session_factory.begin() as db:
        assert await db.scalar(text("SELECT count(*) FROM tenants")) == 0
        await set_tenant_context(db, ALPHA)
        nested = await db.begin_nested()
        await set_tenant_context(db, BETA)
        assert await db.scalar(text("SELECT tenant_id FROM tenants")) == BETA
        await nested.rollback()
        assert await db.scalar(text("SELECT tenant_id FROM tenants")) == ALPHA
    async with runtime.session_factory.begin() as db:
        assert await db.scalar(text("SELECT count(*) FROM tenants")) == 0
    return {"cancelled_transaction": "default deny", "savepoint_rollback": "restored outer tenant"}


async def http_matrix(manager: TenantManager, auth: TenantAuth) -> dict:
    keys: dict[str, str] = {}
    users = {}
    passwords = {}
    for label, tenant, role in (
        ("admin", ALPHA, UserRole.ADMIN),
        ("manager", ALPHA, UserRole.MANAGER),
        ("other", BETA, UserRole.ADMIN),
        ("system", ALPHA, UserRole.SUPER_ADMIN),
    ):
        password = "Fixture-" + secrets.token_urlsafe(24) + "!9"
        ok, user, _ = await auth.create_user(tenant, label, f"{label}@example.test", password, role)
        assert ok and user is not None, f"fixture user creation failed: {label}"
        users[label], passwords[label] = user, password
        ok, raw, _ = await auth.create_api_key(tenant, user.user_id, name=label)
        assert ok and raw is not None, f"fixture key creation failed: {label}"
        keys[label] = raw
    for label, days in (("expired", -1), ("revoked", 365)):
        ok, raw, _ = await auth.create_api_key(ALPHA, users["admin"].user_id, name=label, expires_days=days)
        assert ok and raw is not None
        keys[label] = raw
    assert await auth.revoke_api_key(ALPHA, keys["revoked"], revoked_by=users["admin"].user_id)
    ok, _, session = await auth.authenticate_user(ALPHA, "admin", passwords["admin"])
    assert ok and session
    assert not (await auth.authenticate_principal(session, tenant_id=BETA))[0]

    async def query(**kwargs):
        tenant = kwargs["tenant_id"]
        return SimpleNamespace(
            answer="Synthetic authorized result", sources=[f"{tenant}.txt"],
            confidence_score=1.0, processing_time=0.01, language="en",
            retrieved_chunks=["Synthetic authorized excerpt"], metadata={"tenant_id": tenant},
        )

    query_mock = AsyncMock(side_effect=query)
    reset_mock = AsyncMock(return_value=True)
    integration = SimpleNamespace(components={}, track_user_action=AsyncMock())
    service = SimpleNamespace(tenant_manager=manager, tenant_auth=auth,
                              query_documents=query_mock, reset_store=reset_mock)
    app = create_app(lifespan_context=None)
    app.dependency_overrides[get_rag_service_dep] = lambda: service
    app.dependency_overrides[get_integration_service_dep] = lambda: integration
    cases = {}
    payload = {"question": "Synthetic question"}
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        async def check(label, method, path, status, credential=None, target=None, bearer=False):
            headers = {}
            if credential:
                headers["Authorization" if bearer else "X-API-Key"] = (
                    f"Bearer {credential}" if bearer else credential
                )
            if target:
                headers["X-Tenant-ID"] = target
            before = (query_mock.await_count, reset_mock.await_count)
            response = await client.request(method, path, headers=headers,
                                            json=payload if path.endswith("/query") else None)
            assert response.status_code == status, f"{label}: expected {status}, received {response.status_code}"
            assert all(secret not in response.text for secret in (*keys.values(), session))
            if status != 200:
                assert before == (query_mock.await_count, reset_mock.await_count)
            cases[label] = status
            return response

        query_path = "/api/v1/query"
        reset_path = "/api/v1/documents/reset"
        await check("missing", "POST", query_path, 401)
        await check("invalid", "POST", query_path, 401, "invalid-fixture-key")
        await check("expired", "POST", query_path, 401, keys["expired"])
        await check("revoked", "POST", query_path, 401, keys["revoked"])
        own = await check("admin_default", "POST", query_path, 200, keys["admin"])
        assert own.json()["metadata"]["tenant_id"] == ALPHA
        assert own.json()["sources"] == [f"{ALPHA}.txt"]
        await check("admin_foreign", "POST", query_path, 403, keys["admin"], BETA)
        await check("admin_unknown", "POST", query_path, 403, keys["admin"], "unknown-tenant")
        await check("session_foreign", "POST", query_path, 403, session, BETA, bearer=True)
        await check("session_own", "POST", query_path, 200, session, ALPHA, bearer=True)
        await check("manager_reset", "POST", reset_path, 403, keys["manager"], ALPHA)
        await check("admin_foreign_reset", "POST", reset_path, 403, keys["admin"], BETA)
        cache = SimpleNamespace(clear_tenant_cache=AsyncMock(return_value=True))
        with patch("ragbot.api.routes.documents.cache_manager", cache):
            await check("admin_own_reset", "POST", reset_path, 200, keys["admin"], ALPHA)
            await check("system_foreign_reset", "POST", reset_path, 200, keys["system"], BETA)
        assert [c.kwargs["tenant_id"] for c in reset_mock.await_args_list] == [ALPHA, BETA]
        assert await auth.update_user_role(ALPHA, users["admin"].user_id, UserRole.MANAGER, "fixture")
        await check("downgraded_reset", "POST", reset_path, 403, keys["admin"], ALPHA)
        await check("downgraded_session", "POST", query_path, 401, session, ALPHA, bearer=True)
        assert await auth.revoke_api_key(ALPHA, keys["admin"], revoked_by=users["admin"].user_id)
        await check("warm_revoked", "POST", query_path, 401, keys["admin"])
        # Requests submitted after committed revocation must all be rejected,
        # even when the auth object was already warmed by prior requests.
        before = query_mock.await_count
        await asyncio.gather(*(
            check(f"concurrent_revoked_{i}", "POST", query_path, 401, keys["admin"])
            for i in range(8)
        ))
        assert query_mock.await_count == before
        # The other tenant remains available concurrently.
        await asyncio.gather(*(
            check(f"concurrent_other_{i}", "POST", query_path, 200, keys["other"], BETA)
            for i in range(4)
        ))
    listing = await auth.list_api_keys(ALPHA)
    assert listing and all(item["hash_scheme"] == "scrypt" for item in listing)
    serialized = json.dumps(listing, default=str)
    assert not any(key in serialized for key in keys.values())
    assert all("key_hash" not in item and "secret" not in item for item in listing)
    return {"http_cases": cases, "authorized_reset_targets": 2, "key_listing_redacted": True}


async def outage_matrix(manager: TenantManager, stop, restart) -> dict:
    """Only use callbacks bound to the newly created disposable cluster."""
    from ragbot.services.integration_service import IntegrationService

    auth = TenantAuth(manager)
    password = "Fixture-" + secrets.token_urlsafe(24) + "!9"
    ok, user, _ = await auth.create_user(
        ALPHA, "outage", "outage@example.test", password, UserRole.ADMIN
    )
    assert ok and user is not None
    ok, key, _ = await auth.create_api_key(ALPHA, user.user_id, name="outage")
    assert ok and key is not None
    ok, _, session = await auth.authenticate_user(ALPHA, "outage", password)
    assert ok and session
    query_mock = AsyncMock(return_value=SimpleNamespace(
        answer="Synthetic", sources=[f"{ALPHA}.txt"], confidence_score=1.0,
        processing_time=0.01, language="en", retrieved_chunks=[], metadata={"tenant_id": ALPHA},
    ))
    service = SimpleNamespace(tenant_manager=manager, tenant_auth=auth,
                              query_documents=query_mock,
                              health_check=AsyncMock(return_value={"status": "healthy"}))
    integration = object.__new__(IntegrationService)
    integration._initialized = True
    integration.settings = SimpleNamespace(multi_tenant=SimpleNamespace(enabled=True))
    integration.components = {
        name: SimpleNamespace(health_check=AsyncMock(return_value={"status": "healthy"}))
        for name in ("vector_store", "embedder", "qa_chain")
    }
    integration.components["rag_service"] = service
    integration.track_user_action = AsyncMock()
    app = create_app(lifespan_context=None)
    app.dependency_overrides[get_rag_service_dep] = lambda: service
    app.dependency_overrides[get_integration_service_dep] = lambda: integration
    cases = {}
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        async def verify(label, status_code, headers=None, path="/api/v1/query"):
            if path.startswith("/health"):
                response = await client.get(path)
            else:
                response = await client.post(path, headers=headers,
                                             json={"question": "Synthetic"})
            assert response.status_code == status_code, f"{label}: {response.status_code}"
            assert key not in response.text and session not in response.text
            cases[label] = status_code

        api_headers = {"X-API-Key": key}
        session_headers = {"Authorization": f"Bearer {session}"}
        await verify("before_readiness", 200, path="/health")
        await verify("before_key", 200, api_headers)
        await verify("before_session", 200, session_headers)
        before = query_mock.await_count
        await stop()
        try:
            await verify("outage_readiness", 503, path="/health")
            await verify("outage_liveness", 200, path="/health/live")
            await verify("outage_key", 503, api_headers)
            await verify("outage_session", 503, session_headers)
            await verify("outage_missing", 401)
            assert query_mock.await_count == before
        finally:
            await restart()
        await verify("recovered_readiness", 200, path="/health")
        await verify("recovered_key", 200, api_headers)
        await verify("recovered_session", 200, session_headers)
    return {"http_cases": cases, "outage_never_reached_query": True}


async def run(output: Path, *, local_disposable: bool = False) -> None:
    assert os.environ.get("GITHUB_ACTIONS") == "true" or local_disposable
    url = os.environ["DATABASE_URL"]
    parsed = make_url(url)
    assert parsed.host in {"localhost", "127.0.0.1"}
    assert parsed.database == "phase7_authority" and parsed.username == "authority_app"
    if local_disposable:
        assert parsed.port is not None and parsed.port >= 49152, "Use a dedicated high-port test cluster"
    settings.multi_tenant.enabled = True
    cfg = Settings(database=DatabaseSettings(url=url),
                   multi_tenant=MultiTenantSettings(enabled=True, default_tier="enterprise"))
    manager = TenantManager(cfg)
    runtime = DatabaseRuntime(url, pool_size=1, max_overflow=0)
    try:
        evidence = await catalog(runtime)
        for tenant in (ALPHA, BETA):
            created = await manager.create_tenant(name=tenant, tenant_id=tenant,
                                                   tier=TenantTier.ENTERPRISE, plan=TenantPlan.TRIAL)
            assert created.tenant_id == tenant
        evidence["row_visibility"] = await row_visibility(runtime)
        evidence["transaction_context"] = await cancellation_and_nested_context(runtime)
        evidence.update(await http_matrix(manager, TenantAuth(manager)))
        evidence.update(status="pass", source_sha=os.environ["TENANTRAG_LOCAL_SOURCE"] if local_disposable else os.environ["GITHUB_SHA"],
                        scope="actual PostgreSQL app login and RLS; real auth; instrumented HTTP service boundary")
        output.write_text(json.dumps(evidence, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    finally:
        await runtime.dispose()
        if manager._database_runtime is not None:
            await manager._database_runtime.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--local-disposable", action="store_true")
    args = parser.parse_args()
    asyncio.run(run(args.output, local_disposable=args.local_disposable))
