"""Controlled observability boundary faults; no real user data."""
from unittest.mock import AsyncMock, Mock, patch

import pytest

from ragbot.configs.settings import settings
from ragbot.outputs import health_endpoints
from ragbot.outputs.health_endpoints import HealthEndpoints
from ragbot.outputs.logger import StructuredLogger, loguru_logger
from ragbot.outputs.metrics import MetricsManager
from ragbot.rag.exceptions import TenantStorageError
from ragbot.services.graceful_degradation import GracefulDegradationService

CANARY = "PRIVATE-CONTENT-CANARY-91"


def test_structured_log_nested_secrets_and_exception_body(tmp_path):
    log_path = tmp_path / "synthetic.log"
    try:
        with patch("ragbot.outputs.logger.settings") as cfg:
            cfg.monitoring.log_level = "INFO"
            cfg.log_file = log_path
            logger = StructuredLogger()
            logger.info("synthetic event", payload={"question": CANARY, "api_key": CANARY})
            try:
                raise RuntimeError(CANARY)
            except RuntimeError as error:
                logger.log_error_event(error, "synthetic")
                logger.error_with_traceback("Controlled failure")
                loguru_logger.exception("Controlled failure through direct logger")
    finally:
        loguru_logger.remove()
        StructuredLogger()
    for path in (log_path, log_path.with_suffix(".json")):
        contents = path.read_text(encoding="utf-8")
        assert CANARY not in contents
        assert "RuntimeError" in contents
        assert "synthetic event" in contents


def test_metrics_do_not_create_identity_or_untrusted_label_series(monkeypatch):
    monkeypatch.setattr(settings.monitoring, "enable_metrics", True)
    manager = MetricsManager()
    assert manager.enabled
    for i in range(25):
        private = f"{CANARY}-{i}"
        manager.record_rate_limit_hit(i)
        manager.record_query_processing(private, private)
        manager.record_document_processing(private, private)
        manager.record_error(private, private)
    for name in ("rate_limit_hits_total", "queries_total", "documents_processed_total", "errors_total"):
        samples = [sample for metric in manager._metrics[name].collect() for sample in metric.samples]
        assert CANARY not in repr(samples)
        assert len(samples) <= 4, name
        counts = [sample.value for sample in samples if sample.name.endswith("_total")]
        assert sum(counts) == 25, name
    assert len(manager._in_memory_metrics) <= 8
    assert CANARY not in repr(manager._in_memory_metrics)


async def test_health_failure_response_does_not_echo_private_exception(monkeypatch):
    monkeypatch.setattr(health_endpoints.health_checker, "check_all_components",
                        AsyncMock(side_effect=RuntimeError(CANARY)))
    endpoints = HealthEndpoints()
    for endpoint in (endpoints.health_check, endpoints.detailed_health_check):
        response = await endpoint()
        assert response.status_code in {500, 503}
        assert CANARY not in response.body.decode()


async def test_storage_authority_failure_never_invokes_fallback():
    service = GracefulDegradationService()
    primary = AsyncMock(side_effect=TenantStorageError(CANARY))
    fallback = AsyncMock(return_value={"chunks": []})
    with pytest.raises(TenantStorageError):
        await service.execute_with_fallback("vector_store", primary, fallback_func=fallback)
    primary.assert_awaited_once()
    fallback.assert_not_awaited()
    assert service.get_fallback_metrics().get("vector_store", 0) == 0


async def test_required_storage_failure_is_not_empty_success():
    service = GracefulDegradationService()
    primary = AsyncMock(side_effect=RuntimeError(CANARY))
    # A required dependency failure must propagate, not masquerade as an empty search.
    with pytest.raises(Exception) as error:
        await service.execute_with_fallback("vector_store", primary)
    assert CANARY not in str(error.value)
    primary.assert_awaited_once()
    assert CANARY not in repr(service.get_all_service_health())

async def test_circuit_half_open_allows_only_one_probe_and_recovers():
    import asyncio

    from ragbot.rag.error_handling import (
        CircuitBreaker,
        CircuitBreakerConfig,
        CircuitBreakerState,
    )
    from ragbot.utils.runtime_admission import RuntimeCapacityError
    breaker = CircuitBreaker("fixture", CircuitBreakerConfig(
        failure_threshold=1, recovery_timeout=0, success_threshold=1, timeout=1))
    with pytest.raises(RuntimeError):
        await breaker.call(AsyncMock(side_effect=RuntimeError(CANARY)))
    assert breaker.state == CircuitBreakerState.OPEN
    entered, release = asyncio.Event(), asyncio.Event()

    async def probe():
        entered.set()
        await release.wait()
        return "ok"

    task = asyncio.create_task(breaker.call(probe))
    try:
        await asyncio.wait_for(entered.wait(), .5)
        excess = AsyncMock(return_value="unexpected")
        with pytest.raises(RuntimeCapacityError):
            await breaker.call(excess)
        excess.assert_not_awaited()
    finally:
        release.set()
        assert await task == "ok"
    assert breaker.state == CircuitBreakerState.CLOSED


async def test_circuit_authority_fault_does_not_open_circuit():
    from ragbot.rag.error_handling import (
        CircuitBreaker,
        CircuitBreakerConfig,
        CircuitBreakerState,
    )
    breaker = CircuitBreaker("fixture", CircuitBreakerConfig(failure_threshold=1))
    with pytest.raises(TenantStorageError):
        await breaker.call(AsyncMock(side_effect=TenantStorageError(CANARY)))
    assert breaker.state == CircuitBreakerState.CLOSED
    assert breaker.failure_count == 0


async def test_circuit_sync_operation_does_not_block_loop():
    import threading

    from ragbot.rag.error_handling import CircuitBreaker, CircuitBreakerConfig
    breaker = CircuitBreaker("fixture", CircuitBreakerConfig())
    owner = threading.get_ident()
    assert await breaker.call(threading.get_ident) != owner


async def test_rate_limit_outage_single_recovery_probe_and_no_bypass():
    import asyncio

    from ragbot.api.edge.rate_limit_store import (
        FallbackRateLimitStore,
        RateLimitDecision,
    )
    now = [0.]
    entered, release = asyncio.Event(), asyncio.Event()
    calls = 0

    async def hit(*_args):
        nonlocal calls
        calls += 1
        if calls == 1:
            raise OSError(CANARY)
        entered.set()
        await release.wait()
        return RateLimitDecision(True, 1, 0, 60., 0, "redis")

    store = FallbackRateLimitStore(Mock(hit=hit), clock=lambda:now[0], cooldown=1.)
    assert (await store.hit("subject", 1, 60.)).allowed
    assert store.degraded
    now[0] = 2.
    recovery = asyncio.create_task(store.hit("subject", 1, 60.))
    excess = None
    try:
        await asyncio.wait_for(entered.wait(), .5)
        excess = asyncio.create_task(store.hit("subject", 1, 60.))
        await asyncio.sleep(0)
        assert excess.done()
        assert not (await excess).allowed
        assert calls == 2
    finally:
        release.set()
        await recovery
        if excess is not None:
            await asyncio.gather(excess, return_exceptions=True)
    assert not store.degraded
    assert store.outages == 1

async def test_basic_retrieval_log_contains_no_private_document_content(monkeypatch, tmp_path):
    from types import SimpleNamespace

    from ragbot.rag.store.base import VectorDocument
    from ragbot.services.rag_service import RAGService
    service = object.__new__(RAGService)
    service._record_metric = Mock()
    doc = VectorDocument(id=CANARY, content=CANARY, embedding=[1.0], metadata={"source":CANARY}, score=.8)
    service.get_vector_store = Mock(return_value=SimpleNamespace(
        search=AsyncMock(return_value=SimpleNamespace(documents=[doc]))
    ))
    monkeypatch.setattr(settings.vector_store, "enable_encryption", False)
    log_path = tmp_path / "retrieval.log"
    try:
        with patch("ragbot.outputs.logger.settings") as cfg:
            cfg.monitoring.log_level = "INFO"
            cfg.log_file = log_path
            StructuredLogger()
            result = await service._retrieve_context([1.0], 1)
            assert result.documents[0].content == CANARY
    finally:
        loguru_logger.remove()
        StructuredLogger()
    for path in (log_path, log_path.with_suffix(".json")):
        contents = path.read_text(encoding="utf-8")
        assert CANARY not in contents
        assert "Retrieved documents from vector store" in contents


def test_server_correlation_and_http_outcome_not_raw_path(monkeypatch):
    from fastapi.testclient import TestClient

    from ragbot.api.app import create_app
    from ragbot.outputs import metrics
    manager = MetricsManager()
    monkeypatch.setattr(metrics, "metrics_manager", manager)
    app = create_app()

    @app.get("/synthetic-failure")
    async def failure():
        raise RuntimeError(CANARY)

    client = TestClient(app, raise_server_exceptions=False)
    first = client.get("/health/live", headers={"X-Request-ID":CANARY})
    second = client.get("/synthetic-failure")
    third = client.get("/" + CANARY)
    assert (first.status_code, second.status_code, third.status_code) == (200, 500, 404)
    ids = {response.headers["X-Request-ID"] for response in (first, second, third)}
    assert len(ids) == 3 and all(len(value) == 32 and value != CANARY for value in ids)
    assert CANARY not in second.text
    assert manager._in_memory_metrics["http::health::2xx"] == 1
    assert manager._in_memory_metrics["http::other::5xx"] == 1
    assert manager._in_memory_metrics["http::other::4xx"] == 1
    assert CANARY not in repr(manager._in_memory_metrics)


def test_internal_stages_do_not_inflate_query_totals(monkeypatch):
    monkeypatch.setattr(settings.monitoring, "enable_metrics", True)
    manager = MetricsManager()
    manager.record_runtime_stage("embedding", "success", .1)
    manager.record_runtime_stage("faiss_search", "success", .2)
    manager.record_runtime_stage("generation", "success", .3)
    assert manager._in_memory_metrics.get("queries_success", 0) == 0
    assert manager._in_memory_metrics["runtime_stage::embedding::success"] == 1
    samples = [s for metric in manager._metrics["runtime_stage_total"].collect() for s in metric.samples]
    assert sum(s.value for s in samples if s.name.endswith("_total")) == 3
    assert not next(iter(manager._metrics["queries_total"].collect())).samples

def test_bounded_store_analytics_read_write_agree_without_private_labels():
    manager = MetricsManager()
    for i in range(25):
        store = f"{CANARY}-{i}"
        manager.record_vector_store_operation("search", store, document_count=1)
        manager.update_vector_store_size(i, store_type=store)
    summary = manager.get_vector_store_metrics(f"{CANARY}-24")
    assert summary["store_type"] == "other"
    assert summary["operations"]["search"]["count"] == 25
    assert summary["operations"]["search"]["documents"] == 25
    assert summary["size"] == 24
    assert set(manager.get_vector_store_metrics()) == {"other"}
    assert CANARY not in repr(manager.get_vector_store_metrics())
    assert CANARY not in repr(manager._in_memory_metrics)


async def test_store_health_keeps_policy_reason_but_not_private_exception(monkeypatch, tmp_path):
    from ragbot.configs.store_policy import CHROMA_EXCLUDED_MESSAGE
    from ragbot.outputs.health import HealthChecker, HealthStatus

    monkeypatch.setattr(settings, "store_path", tmp_path / "not-created")
    checker = HealthChecker()
    monkeypatch.setattr(settings, "vector_db", "chromadb")
    denied = await checker.check_vector_store()
    assert denied.status == HealthStatus.UNHEALTHY
    assert denied.error_message == CHROMA_EXCLUDED_MESSAGE
    assert not settings.store_path.exists()
    monkeypatch.setattr(settings, "vector_db", "faiss")
    monkeypatch.setattr(checker, "_check_faiss_store",
                        AsyncMock(side_effect=RuntimeError(CANARY)))
    fault = await checker.check_vector_store()
    assert fault.status == HealthStatus.UNHEALTHY
    assert fault.error_message == "RuntimeError"
    assert CANARY not in fault.error_message
