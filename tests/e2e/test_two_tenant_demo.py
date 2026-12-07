"""End-to-end regression test for the two-tenant demonstration workflow (PROD-01)."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    from pathlib import Path

from examples.two_tenant_demo import run_two_tenant_demo
from ragbot.rag.store.base import VectorDocument
from ragbot.rag.store.factory import AwaitableStoreProxy
from ragbot.rag.store.faiss_store import FAISSStore


def test_two_tenant_demo_offline_enforces_isolation_revocation_and_reset() -> None:
    """The standalone two-tenant demo passes every isolation, revocation, and reset check."""
    summary = run_two_tenant_demo(mode="offline", database_url=None, quiet=True)
    steps = summary["steps"]

    assert steps["health_status"] == 200
    assert steps["unauthenticated_status"] == 401
    assert steps["alpha_sources"] == ["alpha_sla_policy"]
    assert steps["alpha_second_query_cached"] is True
    assert steps["beta_sources"] == ["beta_sla_policy"]
    assert steps["cross_tenant_query_status"] == 403
    assert steps["cross_tenant_reset_status"] == 403
    assert steps["revoked_key_status"] == 401
    assert steps["reset_response"] == {
        "success": True,
        "message": "Vector store and cache successfully reset",
        "cache_cleared": True,
    }
    assert steps["alpha_sources_after_reset"] == []
    assert steps["beta_cache_intact_after_reset"] is True
    assert steps["beta_sources_after_reset"] == ["beta_sla_policy"]


@pytest.mark.asyncio
async def test_awaitable_store_proxy_delegates_clear_and_health(tmp_path: Path) -> None:
    """AwaitableStoreProxy must delegate clear() and health_check() to wrapped store."""
    store = FAISSStore(store_path=str(tmp_path / "proxy_faiss"), dimension=4)
    proxy = AwaitableStoreProxy(store)
    await proxy.add_documents(
        [VectorDocument(id="d1", content="hello", embedding=[1.0, 0.0, 0.0, 0.0], metadata={})]
    )
    assert proxy.get_document_count() == 1
    health = await proxy.health_check()
    assert health["status"] == "healthy"
    await proxy.clear()
    assert proxy.get_document_count() == 0
