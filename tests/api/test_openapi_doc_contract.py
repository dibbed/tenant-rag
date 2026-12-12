"""Contract tests verifying docs/API.md matches live FastAPI OpenAPI schemas and reset roles (DOC-02)."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

from fastapi.testclient import TestClient

from ragbot.api.app import create_app
from ragbot.api.dependencies import (
    get_current_principal,
    get_integration_service_dep,
    get_rag_service_dep,
)
from ragbot.multi_tenant.models import TenantStatus

ROOT = Path(__file__).resolve().parents[2]


def _openapi_schema() -> dict:
    return create_app().openapi()


def test_openapi_routes_and_schemas_match_api_docs() -> None:
    """Live FastAPI OpenAPI schema and documented field names in docs/API.md stay aligned."""
    schema = _openapi_schema()
    paths = schema["paths"]
    components = schema["components"]["schemas"]

    expected_paths = {
        "/health",
        "/api/v1/health",
        "/api/v1/query",
        "/api/v1/documents/upload",
        "/api/v1/documents/text",
        "/api/v1/documents/url",
        "/api/v1/documents/reset",
    }
    assert expected_paths.issubset(paths.keys())

    # Reset takes no JSON request body and returns ResetResponse(success, message, cache_cleared)
    reset_op = paths["/api/v1/documents/reset"]["post"]
    assert "requestBody" not in reset_op
    assert set(components["ResetResponse"]["properties"].keys()) == {
        "success",
        "message",
        "cache_cleared",
    }

    # QueryRequest.top_k maximum is 20 (nullable int schema in Pydantic v2) and URLIngestRequest only accepts url + metadata
    query_props = components["QueryRequest"]["properties"]
    top_k_branches = query_props["top_k"].get("anyOf") or [query_props["top_k"]]
    assert any(branch.get("maximum") == 20 for branch in top_k_branches)
    assert set(components["URLIngestRequest"]["properties"].keys()) == {"url", "metadata"}
    assert set(components["IngestResponse"]["properties"].keys()) == {
        "success",
        "document_id",
        "chunks_created",
        "processing_time",
        "error_message",
        "metadata",
    }

    api_doc = (ROOT / "docs" / "API.md").read_text(encoding="utf-8")
    assert "cache_cleared" in api_doc
    assert "`1` to `20`" in api_doc or "1 to 20" in api_doc
    assert '"timestamp": 1726816000' not in api_doc
    assert "delete_documents" in api_doc
    assert "manage_tenant" in api_doc
    assert "super_admin" in api_doc


def test_reset_endpoint_enforces_exact_role_matrix_at_runtime() -> None:
    """Runtime /api/v1/documents/reset honors super_admin, tenant_admin, delete_documents, and denies others."""
    from ragbot.configs.settings import settings

    orig_mt = settings.multi_tenant.enabled
    # This HTTP role matrix injects synthetic service dependencies. Managed
    # startup/owner enforcement is tested separately; never open a real provider.
    app = create_app(lifespan_context=None)

    mock_rag = AsyncMock()
    mock_rag.reset_store = AsyncMock(return_value=True)
    mock_rag.tenant_manager = AsyncMock()
    mock_rag.tenant_manager.get_tenant = AsyncMock(
        return_value=SimpleNamespace(status=TenantStatus.ACTIVE)
    )
    mock_integration = AsyncMock()
    mock_integration.components = {}

    current: dict[str, object] = {"principal": None}

    async def _principal_override():
        return current["principal"]

    app.dependency_overrides[get_rag_service_dep] = lambda: mock_rag
    app.dependency_overrides[get_integration_service_dep] = lambda: mock_integration
    app.dependency_overrides[get_current_principal] = _principal_override

    try:
        settings.multi_tenant.enabled = True
        with TestClient(app) as client:
            # 1. Missing credentials -> 401
            assert client.post("/api/v1/documents/reset").status_code == 401

            # 2. Ordinary manager with manage_tenant permission -> 403
            current["principal"] = SimpleNamespace(
                principal_id="u_mgr",
                tenant_id="tenant_a",
                role="manager",
                is_super_admin=False,
                permissions=["manage_tenant", "read"],
            )
            assert client.post("/api/v1/documents/reset", headers={"X-Tenant-ID": "tenant_a"}).status_code == 403

            # 3. Tenant admin -> 200 own tenant, 403 other tenant
            current["principal"] = SimpleNamespace(
                principal_id="u_adm",
                tenant_id="tenant_a",
                role="admin",
                is_super_admin=False,
                permissions=[],
            )
            r_own = client.post("/api/v1/documents/reset", headers={"X-Tenant-ID": "tenant_a"})
            assert r_own.status_code == 200
            assert set(r_own.json().keys()) == {"success", "message", "cache_cleared"}
            assert client.post("/api/v1/documents/reset", headers={"X-Tenant-ID": "tenant_b"}).status_code == 403

            # 4. Regular user with explicit delete_documents permission -> 200 own tenant only
            current["principal"] = SimpleNamespace(
                principal_id="u_del",
                tenant_id="tenant_a",
                role="user",
                is_super_admin=False,
                permissions=["delete_documents"],
            )
            assert client.post("/api/v1/documents/reset", headers={"X-Tenant-ID": "tenant_a"}).status_code == 200
            assert client.post("/api/v1/documents/reset", headers={"X-Tenant-ID": "tenant_b"}).status_code == 403

            # 5. Super admin -> 200 across tenants
            current["principal"] = SimpleNamespace(
                principal_id="u_sys",
                tenant_id="tenant_sys",
                role="super_admin",
                is_super_admin=True,
                permissions=[],
            )
            assert client.post("/api/v1/documents/reset", headers={"X-Tenant-ID": "tenant_b"}).status_code == 200
    finally:
        settings.multi_tenant.enabled = orig_mt
        app.dependency_overrides.clear()


def test_documented_query_example_matches_response_schema() -> None:
    """The public JSON example is a valid response, not a chunk count."""
    import json
    import re

    from ragbot.api.schemas.query import QueryResponse

    doc = (ROOT / "docs" / "API.md").read_text(encoding="utf-8")
    match = re.search(r"\*\*Response Schema \(`QueryResponse`\):\*\*\s*```json\s*(.*?)\s*```", doc, re.S)
    assert match is not None
    response = QueryResponse.model_validate(json.loads(match.group(1)))
    assert response.retrieved_chunks is None or all(
        isinstance(chunk, str) for chunk in response.retrieved_chunks
    )


def test_documented_health_liveness_and_runtime_status_contract() -> None:
    doc = (ROOT / "docs" / "API.md").read_text(encoding="utf-8")
    assert set(_openapi_schema()["paths"]) == {
        "/health", "/health/live", "/api/v1/health", "/api/v1/query",
        "/api/v1/documents/upload", "/api/v1/documents/text",
        "/api/v1/documents/url", "/api/v1/documents/reset",
    }
    assert "`GET /health/live`" in doc
    assert "`504 Gateway Timeout`" in doc
    assert "`X-Request-ID`" in doc
    assert "`Retry-After: 1`" in doc
    assert "RFC 7807" not in doc

def test_query_response_contract_with_unicode_and_missing_context() -> None:
    """Exercise HTTP serialization, with synthetic dependencies and no service startup."""
    from ragbot.api.dependencies import get_tenant_context
    from ragbot.api.schemas.query import QueryResponse

    app = create_app(lifespan_context=None)
    query = AsyncMock(side_effect=[
        SimpleNamespace(
            answer="Synthetic answer", sources=["source-a"], confidence_score=0.8,
            processing_time=0.1, language="en", retrieved_chunks=["Synthetic excerpt"],
            metadata={"cache_hit": False},
        ),
        SimpleNamespace(
            answer="Synthetic answer", sources=["source-a"], confidence_score=0.8,
            processing_time=0.1, language="en", retrieved_chunks=["Synthetic excerpt"],
            metadata={"cache_hit": True},
        ),
        SimpleNamespace(
            answer="Insufficient context", sources=[], confidence_score=0.0,
            processing_time=0.1, language="fa", retrieved_chunks=None, metadata={},
        ),
    ])
    app.dependency_overrides[get_rag_service_dep] = lambda: SimpleNamespace(query_documents=query)
    app.dependency_overrides[get_integration_service_dep] = lambda: SimpleNamespace(
        track_user_action=AsyncMock()
    )
    app.dependency_overrides[get_tenant_context] = lambda: "synthetic-tenant"
    with TestClient(app) as client:
        for index in range(2):
            response = client.post("/api/v1/query", json={"question": "Synthetic question", "language": "en"})
            assert response.status_code == 200
            parsed = QueryResponse.model_validate(response.json())
            assert parsed.sources == ["source-a"]
            assert parsed.retrieved_chunks == ["Synthetic excerpt"]
            assert parsed.metadata == {"cache_hit": bool(index)}
        response = client.post("/api/v1/query", json={"question": "سوال آزمایشی", "language": "fa"})
        assert response.status_code == 200
        parsed = QueryResponse.model_validate(response.json())
        assert parsed.sources == []
        assert parsed.retrieved_chunks is None
        assert parsed.language == "fa"
        assert query.call_args.kwargs["question"] == "سوال آزمایشی"
        assert query.call_args.kwargs["tenant_id"] == "synthetic-tenant"
        assert client.post("/api/v1/query", json={"question": ""}).status_code == 422
        assert client.post("/api/v1/query", json={"question": "x", "top_k": 21}).status_code == 422
        assert query.await_count == 3


def test_liveness_and_readiness_are_distinct_http_contracts() -> None:
    app = create_app(lifespan_context=None)
    health = AsyncMock(return_value={"status": "unknown", "timestamp": 1.0})
    app.dependency_overrides[get_integration_service_dep] = lambda: SimpleNamespace(
        health_check=health
    )
    with TestClient(app) as client:
        live = client.get("/health/live", headers={"X-Request-ID": "untrusted"})
        assert live.status_code == 200
        assert live.json() == {"status": "alive"}
        assert live.headers["X-Request-ID"] != "untrusted"
        health.assert_not_awaited()
        for path in ("/health", "/api/v1/health"):
            response = client.get(path)
            assert response.status_code == 503
            assert response.json()["status"] == "unknown"
        assert health.await_count == 2
