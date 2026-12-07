#!/usr/bin/env python3
"""End-to-end two-tenant HTTP walkthrough for TenantRAG.

Demonstrates complete multi-tenant request lifecycle against real FastAPI routes:
1. Provision two synthetic tenants (Tenant A and Tenant B) with overlapping topics.
2. Ingest separate tenant-scoped documents over POST /api/v1/documents/text.
3. Verify Tenant A receives Tenant A answers/citations (miss, then SemanticCache hit).
4. Verify Tenant B receives only Tenant B answers/citations on the same question.
5. Verify cross-tenant requests (Tenant A key + X-Tenant-ID: Tenant B) return HTTP 403.
6. Revoke Tenant A's active API key and verify immediate HTTP 401 rejection.
7. Issue a rotated Tenant A admin key, call POST /api/v1/documents/reset (HTTP 200),
   and confirm Tenant A's knowledge base is cleared while Tenant B stays intact.
8. Clean up temporary directories and any temporary PostgreSQL demo records.

Modes:
- offline (default): uses DeterministicBilingualEmbedder, real FAISSStore + SemanticCache,
  a grounded extractive QA responder, and a standalone temp tenant directory adapter when
  no PostgreSQL URL is supplied. Requires zero external API keys or services.
- live: uses the configured LLM provider (requires provider API credentials in env).
  Pass --database-url or set DATABASE_URL/TEST_DATABASE_URL to run against PostgreSQL RLS.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import os
import re
import sys
import tempfile
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

import httpx
from fastapi import status

if TYPE_CHECKING:
    from ragbot.rag.store.base import VectorDocument

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from ragbot.api.app import create_app  # noqa: E402
from ragbot.api.dependencies import (  # noqa: E402
    get_integration_service_dep,
    get_rag_service_dep,
)
from ragbot.caching.semantic_cache import SemanticCache  # noqa: E402
from ragbot.configs.settings import settings  # noqa: E402
from ragbot.database.engine import DatabaseRuntime  # noqa: E402
from ragbot.evaluation.runner import DeterministicBilingualEmbedder  # noqa: E402
from ragbot.multi_tenant.models import (  # noqa: E402
    TenantApiKey,
    TenantConfig,
    TenantPlan,
    TenantStatus,
    TenantTier,
    TenantUser,
)
from ragbot.multi_tenant.tenant_auth import Permission, TenantAuth  # noqa: E402
from ragbot.multi_tenant.tenant_manager import TenantManager  # noqa: E402
from ragbot.rag.chunkers.token_chunker import TokenChunker  # noqa: E402
from ragbot.rag.qa.chain import QAChain  # noqa: E402
from ragbot.rag.store.faiss_store import FAISSStore  # noqa: E402
from ragbot.services.rag_service import RAGService  # noqa: E402


class GroundedOfflineQAChain:
    """Deterministic grounded QA responder strictly bounded to retrieved context docs."""

    def __init__(self) -> None:
        self.llm_provider = "offline-grounded"
        self.model_name = "deterministic-extractive-v1"

    async def answer(
        self,
        question: str,
        language: str = "en",
        context_docs: list[VectorDocument] | None = None,
        **_kwargs: Any,
    ) -> dict[str, Any]:
        del language
        docs = [doc for doc in (context_docs or []) if (doc.content or "").strip()]
        if not docs:
            return {
                "answer": "I could not find relevant information in the tenant knowledge base.",
                "sources": [],
                "context_count": 0,
            }
        q_tokens = {
            tok for tok in re.findall(r"[A-Za-z0-9_@.%-]+", question.lower()) if len(tok) > 2
        }
        ranked = sorted(
            docs,
            key=lambda d: sum(1 for tok in q_tokens if tok in d.content.lower()),
            reverse=True,
        )
        snippet = " ".join(doc.content.strip() for doc in ranked[:2])
        return {
            "answer": snippet,
            "sources": [doc.metadata.get("source", doc.id) for doc in ranked],
            "context_count": len(docs),
        }


class _OfflineDemoTenantManager:
    """Ephemeral offline tenant directory for standalone walkthrough without PostgreSQL."""

    def __init__(self) -> None:
        self.tenants: dict[str, TenantConfig] = {}
        self.tenant_users: dict[str, list[TenantUser]] = {}
        self._api_keys: dict[str, TenantApiKey] = {}
        self.usage_events: list[tuple[str, str, dict[str, Any] | None]] = []
        self.audit_events: list[Any] = []

    async def create_tenant(
        self,
        name: str,
        tier: TenantTier = TenantTier.FREE,
        plan: TenantPlan = TenantPlan.TRIAL,
        tenant_id: str | None = None,
        **_kwargs: Any,
    ) -> TenantConfig:
        tid = tenant_id or f"tenant_{uuid.uuid4().hex[:8]}"
        cfg = TenantConfig(
            tenant_id=tid,
            name=name,
            tier=tier,
            plan=plan,
            status=TenantStatus.ACTIVE,
            created_at=datetime.now(UTC),
        )
        self.tenants[tid] = cfg
        return cfg

    async def get_tenant(self, tenant_id: str) -> TenantConfig | None:
        return self.tenants.get(tenant_id)

    async def delete_tenant(self, tenant_id: str) -> bool:
        self.tenants.pop(tenant_id, None)
        self.tenant_users.pop(tenant_id, None)
        for kid in [k for k, v in self._api_keys.items() if v.tenant_id == tenant_id]:
            self._api_keys.pop(kid, None)
        return True

    def save_user(self, user: TenantUser) -> None:
        self.tenant_users.setdefault(user.tenant_id, []).append(user)

    def save_api_key(self, key_obj: TenantApiKey) -> None:
        self._api_keys[key_obj.key_id] = key_obj

    def get_api_key_by_id(self, key_id: str) -> TenantApiKey | None:
        return self._api_keys.get(key_id)

    def revoke_api_key(self, key_id: str, tenant_id: str | None = None) -> bool:
        key_obj = self._api_keys.get(key_id)
        if key_obj is None:
            return False
        if tenant_id is not None and key_obj.tenant_id != tenant_id:
            return False
        key_obj.is_active = False
        return True

    async def reserve_tenant_usage(self, *args: Any, **kwargs: Any) -> bool:
        del args, kwargs
        return True

    async def finalize_tenant_usage(self, *args: Any, **kwargs: Any) -> None:
        self.usage_events.append((str(args), str(kwargs), None))

    async def release_tenant_usage(self, *args: Any, **kwargs: Any) -> None:
        self.usage_events.append((str(args), f"release:{kwargs}", None))

    async def _log_audit(self, *args: Any, **kwargs: Any) -> None:
        self.audit_events.append((args, kwargs))

    async def aclose(self) -> None:
        return None


def _mask_key(raw_key: str) -> str:
    prefix = raw_key[:10] if len(raw_key) > 10 else raw_key[:4]
    return f"{prefix}***"


class _DemoIntegrationAdapter:
    """Minimal IntegrationService adapter wiring health checks and RAGService."""

    def __init__(self, rag_service: RAGService) -> None:
        self._rag_service = rag_service
        self.components: dict[str, Any] = {"rag_service": rag_service}
        self.actions: list[tuple[str, str, dict[str, Any]]] = []

    def get_rag_service(self) -> RAGService:
        return self._rag_service

    async def health_check(self) -> dict[str, Any]:
        return {
            "status": "healthy",
            "timestamp": datetime.now(UTC).timestamp(),
            "components": {
                "rag_service": {"status": "healthy"},
                "vector_store": {"status": "healthy"},
            },
            "issues": [],
        }

    async def track_user_action(
        self, user_id: str, action: str, metadata: dict[str, Any] | None = None
    ) -> None:
        self.actions.append((user_id, action, dict(metadata or {})))

    async def record_document_type(self, *_args: Any, **_kwargs: Any) -> None:
        return None


def _snapshot_settings() -> dict[str, Any]:
    return {
        "mt_enabled": settings.multi_tenant.enabled,
        "mt_data_dir": settings.multi_tenant.data_dir,
        "store_path": settings.store_path,
        "data_dir": settings.data_dir,
        "vector_db": settings.vector_db,
        "vector_store_default": settings.vector_store.default_store,
        "store_settings_path": settings.store.store_path,
        "enable_reranking": settings.advanced_retrieval.enable_reranking,
    }


def _restore_settings(saved: dict[str, Any]) -> None:
    settings.multi_tenant.enabled = saved["mt_enabled"]
    settings.multi_tenant.data_dir = saved["mt_data_dir"]
    settings.store_path = saved["store_path"]
    settings.data_dir = saved["data_dir"]
    settings.vector_db = saved["vector_db"]
    settings.vector_store.default_store = saved["vector_store_default"]
    settings.store.store_path = saved["store_settings_path"]
    settings.advanced_retrieval.enable_reranking = saved["enable_reranking"]


async def _run_two_tenant_demo_async(
    *,
    mode: str = "offline",
    database_url: str | None = None,
    quiet: bool = False,
) -> dict[str, Any]:
    """Execute the complete isolated two-tenant demo inside one event loop."""
    if mode not in {"offline", "live"}:
        raise ValueError(f"Unsupported demo mode: {mode}")

    run_suffix = uuid.uuid4().hex[:8]
    tenant_alpha = f"demo_alpha_{run_suffix}"
    tenant_beta = f"demo_beta_{run_suffix}"
    saved_settings = _snapshot_settings()

    tmp_dir = tempfile.TemporaryDirectory(prefix="tenantrag-two-tenant-demo-")
    work_root = Path(tmp_dir.name)
    created_tenants: list[str] = []
    db_runtime: DatabaseRuntime | None = None
    tenant_manager: Any = None
    app: Any = None

    try:
        store_base = work_root / "data" / "vector_store"
        mt_dir = work_root / "data" / "tenants"
        for directory in (store_base, mt_dir):
            directory.mkdir(parents=True, exist_ok=True)

        settings.multi_tenant.enabled = False
        settings.multi_tenant.data_dir = mt_dir
        settings.store_path = store_base
        settings.data_dir = work_root / "data"
        settings.vector_db = "faiss"
        settings.vector_store.default_store = "faiss"
        settings.store.store_path = str(store_base)
        if mode == "offline":
            settings.advanced_retrieval.enable_reranking = False

        embedder = DeterministicBilingualEmbedder(dimension=384)
        base_store = FAISSStore(store_path=str(store_base / "base"), dimension=384)
        sem_cache = SemanticCache(similarity_threshold=0.85, embedder=embedder)
        qa_chain: Any = (
            GroundedOfflineQAChain()
            if mode == "offline"
            else QAChain(llm_provider=settings.llm.provider)
        )

        if database_url:
            db_runtime = DatabaseRuntime(database_url, pool_size=2, max_overflow=2)
            tenant_manager = TenantManager(settings, session_factory=db_runtime.session_factory)
        else:
            tenant_manager = _OfflineDemoTenantManager()
        tenant_auth = TenantAuth(tenant_manager)

        await tenant_manager.create_tenant(
            name=f"Alpha Aerospace ({run_suffix})",
            tier=TenantTier.PREMIUM,
            plan=TenantPlan.MONTHLY,
            tenant_id=tenant_alpha,
        )
        created_tenants.append(tenant_alpha)
        await tenant_manager.create_tenant(
            name=f"Beta Biotech ({run_suffix})",
            tier=TenantTier.PREMIUM,
            plan=TenantPlan.MONTHLY,
            tenant_id=tenant_beta,
        )
        created_tenants.append(tenant_beta)

        admin_perms = [
            Permission.API_ACCESS.value,
            Permission.VIEW_DOCUMENTS.value,
            Permission.UPLOAD_DOCUMENTS.value,
            Permission.DELETE_DOCUMENTS.value,
            Permission.ASK_QUESTIONS.value,
        ]
        ok_a, key_alpha, err_a = await tenant_auth.create_api_key(
            tenant_alpha, name="alpha-admin", permissions=admin_perms
        )
        if not ok_a or not key_alpha:
            raise RuntimeError(f"Failed creating Alpha key: {err_a}")
        ok_b, key_beta, err_b = await tenant_auth.create_api_key(
            tenant_beta, name="beta-admin", permissions=admin_perms
        )
        if not ok_b or not key_beta:
            raise RuntimeError(f"Failed creating Beta key: {err_b}")

        rag_service = RAGService(
            chunker=TokenChunker(chunk_size=128, chunk_overlap=16),
            embedder=embedder,
            vector_store=base_store,
            qa_chain=qa_chain,
            semantic_cache=sem_cache,
            config=settings,
        )
        rag_service.tenant_manager = tenant_manager
        rag_service.tenant_auth = tenant_auth
        settings.multi_tenant.enabled = True

        integration = _DemoIntegrationAdapter(rag_service)
        app = create_app(lifespan_context=None)
        app.dependency_overrides[get_integration_service_dep] = lambda: integration
        app.dependency_overrides[get_rag_service_dep] = lambda: rag_service

        alpha_doc = (
            "Tenant Alpha SLA guarantees 99.95% uptime and routes incident escalations "
            "to noc-alpha@example.invalid within 15 minutes."
        )
        beta_doc = (
            "Tenant Beta SLA guarantees 99.50% uptime and routes incident escalations "
            "to ops-beta@example.invalid within 60 minutes."
        )
        overlapping_question = (
            "What is our guaranteed SLA uptime and incident escalation contact?"
        )

        summary: dict[str, Any] = {
            "mode": mode,
            "persistence_backend": "postgresql" if database_url else "offline_ephemeral",
            "tenant_alpha": tenant_alpha,
            "tenant_beta": tenant_beta,
            "masked_keys": {
                "alpha_initial": _mask_key(key_alpha),
                "beta_initial": _mask_key(key_beta),
            },
            "steps": {},
        }

        transport = httpx.ASGITransport(app=app, client=("127.0.0.1", 50000))
        async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1") as client:
            # Step 1: Health endpoint
            health_resp = await client.get("/health")
            assert health_resp.status_code == status.HTTP_200_OK, health_resp.text

            # Step 2: Unauthenticated rejection
            unauth_resp = await client.post(
                "/api/v1/query", json={"question": overlapping_question}
            )
            assert unauth_resp.status_code == status.HTTP_401_UNAUTHORIZED

            # Step 3: Tenant-scoped ingestion
            ing_a = await client.post(
                "/api/v1/documents/text",
                headers={"X-API-Key": key_alpha},
                json={"title": "alpha_sla_policy", "text": alpha_doc},
            )
            assert ing_a.status_code == status.HTTP_200_OK, ing_a.text
            ing_b = await client.post(
                "/api/v1/documents/text",
                headers={"X-API-Key": key_beta},
                json={"title": "beta_sla_policy", "text": beta_doc},
            )
            assert ing_b.status_code == status.HTTP_200_OK, ing_b.text

            # Step 4: Tenant A first query (miss -> answer + citation + populates cache;
            # top_k=1 gives 1/1 = 1.0 > 0.7 cache confidence threshold)
            q_a1 = await client.post(
                "/api/v1/query",
                headers={"X-API-Key": key_alpha},
                json={"question": overlapping_question, "top_k": 1},
            )
            assert q_a1.status_code == status.HTTP_200_OK, q_a1.text
            body_a1 = q_a1.json()
            assert "99.95%" in body_a1["answer"]
            assert "noc-alpha@example.invalid" in body_a1["answer"]
            assert "99.50%" not in body_a1["answer"]
            assert "ops-beta@example.invalid" not in body_a1["answer"]
            assert "alpha_sla_policy" in body_a1["sources"]
            assert "beta_sla_policy" not in body_a1["sources"]

            # Step 5: Tenant A second query (SemanticCache hit)
            q_a2 = await client.post(
                "/api/v1/query",
                headers={"X-API-Key": key_alpha},
                json={"question": overlapping_question, "top_k": 1},
            )
            assert q_a2.status_code == status.HTTP_200_OK, q_a2.text
            body_a2 = q_a2.json()
            assert body_a2["metadata"].get("cached") is True
            assert "noc-alpha@example.invalid" in body_a2["answer"]

            # Step 6: Tenant B query on the exact same question sees only Tenant B
            q_b1 = await client.post(
                "/api/v1/query",
                headers={"X-API-Key": key_beta},
                json={"question": overlapping_question, "top_k": 1},
            )
            assert q_b1.status_code == status.HTTP_200_OK, q_b1.text
            body_b1 = q_b1.json()
            assert "99.50%" in body_b1["answer"]
            assert "ops-beta@example.invalid" in body_b1["answer"]
            assert "99.95%" not in body_b1["answer"]
            assert "noc-alpha@example.invalid" not in body_b1["answer"]
            assert "beta_sla_policy" in body_b1["sources"]
            assert "alpha_sla_policy" not in body_b1["sources"]

            # Step 7: Cross-tenant access denied with HTTP 403
            cross_query = await client.post(
                "/api/v1/query",
                headers={"X-API-Key": key_alpha, "X-Tenant-ID": tenant_beta},
                json={"question": overlapping_question},
            )
            assert cross_query.status_code == status.HTTP_403_FORBIDDEN
            cross_reset = await client.post(
                "/api/v1/documents/reset",
                headers={"X-API-Key": key_alpha, "X-Tenant-ID": tenant_beta},
            )
            assert cross_reset.status_code == status.HTTP_403_FORBIDDEN

            # Step 8: Revoke Tenant A's key and verify immediate 401
            revoked = await tenant_auth.revoke_api_key(
                tenant_alpha, key_alpha, revoked_by="demo_operator"
            )
            if not revoked:
                raise RuntimeError("API key revocation failed")
            ok_rot, key_alpha_rotated, rot_err = await tenant_auth.create_api_key(
                tenant_alpha, name="alpha-rotated", permissions=admin_perms
            )
            if not ok_rot or not key_alpha_rotated:
                raise RuntimeError(f"Key rotation failed: {rot_err}")
            summary["masked_keys"]["alpha_rotated"] = _mask_key(key_alpha_rotated)

            revoked_probe = await client.post(
                "/api/v1/query",
                headers={"X-API-Key": key_alpha},
                json={"question": overlapping_question},
            )
            assert revoked_probe.status_code == status.HTTP_401_UNAUTHORIZED

            # Step 9: Tenant A reset (empty POST body) does not impact Tenant B
            reset_a = await client.post(
                "/api/v1/documents/reset",
                headers={"X-API-Key": key_alpha_rotated},
            )
            assert reset_a.status_code == status.HTTP_200_OK, reset_a.text
            reset_body = reset_a.json()
            assert reset_body["success"] is True
            assert reset_body["cache_cleared"] is True

            q_a_after_reset = await client.post(
                "/api/v1/query",
                headers={"X-API-Key": key_alpha_rotated},
                json={"question": overlapping_question, "top_k": 1},
            )
            assert q_a_after_reset.status_code == status.HTTP_200_OK
            body_a_after = q_a_after_reset.json()
            assert "noc-alpha@example.invalid" not in body_a_after["answer"]
            assert body_a_after["sources"] == []

            q_b_after_reset = await client.post(
                "/api/v1/query",
                headers={"X-API-Key": key_beta},
                json={"question": overlapping_question, "top_k": 1},
            )
            assert q_b_after_reset.status_code == status.HTTP_200_OK
            body_b_after = q_b_after_reset.json()
            assert "ops-beta@example.invalid" in body_b_after["answer"]
            assert body_b_after["metadata"].get("cached") is True

            q_b_store_after = await client.post(
                "/api/v1/query",
                headers={"X-API-Key": key_beta},
                json={"question": "How many minutes for escalations?", "top_k": 1},
            )
            assert q_b_store_after.status_code == status.HTTP_200_OK
            body_b_store = q_b_store_after.json()
            assert "60 minutes" in body_b_store["answer"]
            assert "beta_sla_policy" in body_b_store["sources"]

            summary["steps"] = {
                "health_status": health_resp.status_code,
                "unauthenticated_status": unauth_resp.status_code,
                "alpha_ingest_chunks": ing_a.json()["chunks_created"],
                "beta_ingest_chunks": ing_b.json()["chunks_created"],
                "alpha_sources": body_a1["sources"],
                "alpha_second_query_cached": bool(body_a2["metadata"].get("cached")),
                "beta_sources": body_b1["sources"],
                "cross_tenant_query_status": cross_query.status_code,
                "cross_tenant_reset_status": cross_reset.status_code,
                "revoked_key_status": revoked_probe.status_code,
                "reset_response": reset_body,
                "alpha_sources_after_reset": body_a_after["sources"],
                "beta_cache_intact_after_reset": bool(body_b_after["metadata"].get("cached")),
                "beta_sources_after_reset": body_b_store["sources"],
            }

        if not quiet:
            print(json.dumps(summary, indent=2))
        return summary
    finally:
        if app is not None:
            app.dependency_overrides.clear()
        if tenant_manager is not None:
            for tid in created_tenants:
                with contextlib.suppress(Exception):
                    await tenant_manager.delete_tenant(tid)
            with contextlib.suppress(Exception):
                await tenant_manager.aclose()
        if db_runtime is not None:
            await db_runtime.dispose()
        _restore_settings(saved_settings)
        tmp_dir.cleanup()


def run_two_tenant_demo(
    *,
    mode: str = "offline",
    database_url: str | None = None,
    quiet: bool = False,
) -> dict[str, Any]:
    """Synchronously run the isolated two-tenant walkthrough."""
    return asyncio.run(
        _run_two_tenant_demo_async(mode=mode, database_url=database_url, quiet=quiet)
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run the isolated two-tenant TenantRAG end-to-end demo."
    )
    parser.add_argument(
        "--mode",
        choices=("offline", "live"),
        default="offline",
        help="QA generation mode (offline uses deterministic extractive responder).",
    )
    parser.add_argument(
        "--database-url",
        default=os.environ.get("TEST_DATABASE_URL") or os.environ.get("DATABASE_URL"),
        help="Optional PostgreSQL async URL for real RLS tenant metadata persistence.",
    )
    parser.add_argument("--quiet", action="store_true", help="Suppress JSON stdout summary.")
    args = parser.parse_args(argv)
    db_url = args.database_url.strip() if args.database_url else None
    run_two_tenant_demo(mode=args.mode, database_url=db_url, quiet=args.quiet)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
