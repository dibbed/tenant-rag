"""Bound admission and keep ownership until native/managed work is done."""
import asyncio
import threading
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from ragbot.rag.exceptions import LLMError
from ragbot.rag.qa.chain import QAChain
from ragbot.services.rag_service import RAGService
from ragbot.utils.native_inference import NativeInferenceGate


def bare_service():
    service = object.__new__(RAGService)
    service.tenant_manager = None
    service._assert_mutation_access = Mock()
    service._increment_counter = Mock()
    service._trigger_plugin_hooks = AsyncMock()
    service._record_metric = Mock()
    service.performance_monitor = None
    return service


async def test_tenant_admission_preserves_capacity_for_other_tenants():
    service = bare_service()
    release = asyncio.Event()
    entered = asyncio.Event()
    active = 0

    async def execute(*args):
        nonlocal active
        active += 1
        if active == 2:
            entered.set()
        try:
            if args[4] == "beta":
                return SimpleNamespace(_index_revision=1)
            await release.wait()
            return SimpleNamespace(_index_revision=1)
        finally:
            active -= 1

    service._execute_query = execute
    tasks = [asyncio.create_task(service.query_documents("q", tenant_id="alpha")) for _ in range(2)]
    excess = None
    try:
        await asyncio.wait_for(entered.wait(), 2)
        excess = asyncio.create_task(service.query_documents("q", tenant_id="alpha"))
        await asyncio.sleep(0)
        assert excess.done()
        with pytest.raises(RuntimeError, match="capacity"):
            await excess
        result = await asyncio.wait_for(service.query_documents("q", tenant_id="beta"), 1)
        assert result._index_revision == 1
    finally:
        release.set()
        await asyncio.gather(*tasks, *([excess] if excess else []), return_exceptions=True)
    assert active == 0


async def test_shutdown_waits_for_active_query_and_rejects_new_work():
    service = bare_service()
    service.tenant_manager = None
    started, release = asyncio.Event(), asyncio.Event()

    async def execute(*_args):
        started.set()
        await release.wait()
        return SimpleNamespace(_index_revision=1)

    service._execute_query = execute
    query = asyncio.create_task(service.query_documents("q"))
    closing = None
    try:
        await asyncio.wait_for(started.wait(), 2)
        closing = asyncio.create_task(service.shutdown())
        await asyncio.sleep(0)
        assert not closing.done()
        with pytest.raises(RuntimeError, match="shutting down"):
            await service.query_documents("q")
    finally:
        release.set()
        await query
        if closing is not None:
            await closing


async def test_native_close_rejects_queue_and_waits_for_cancelled_worker():
    gate = NativeInferenceGate(max_waiters=1)
    loop = asyncio.get_running_loop()
    started = asyncio.Event()
    release = threading.Event()
    queued_operation = Mock()

    def blocked():
        loop.call_soon_threadsafe(started.set)
        release.wait(5)

    active = asyncio.create_task(gate.run(blocked))
    queued = closing = None
    try:
        await asyncio.wait_for(started.wait(), 2)
        active.cancel()
        with pytest.raises(asyncio.CancelledError):
            await active
        queued = asyncio.create_task(gate.run(queued_operation))
        await asyncio.sleep(0)
        close = getattr(gate, "close", None)
        assert close is not None
        closing = asyncio.create_task(close())
        await asyncio.sleep(0)
        assert not closing.done()
        with pytest.raises(RuntimeError, match="shutting down"):
            await gate.run(Mock())
    finally:
        release.set()
        if queued is not None:
            await asyncio.gather(queued, return_exceptions=True)
        if closing is not None:
            await closing
    queued_operation.assert_not_called()
    assert gate.admitted == 0


async def test_qa_cleanup_closes_clients_once():
    chain = QAChain(llm_provider="hf_local")
    async_client = SimpleNamespace(close=AsyncMock())
    sync_client = SimpleNamespace(close=Mock())
    chain.async_client = async_client
    chain.sync_client = sync_client
    await asyncio.gather(chain.cleanup(), chain.cleanup())
    async_client.close.assert_awaited_once()
    sync_client.close.assert_called_once()


async def test_service_rejects_qa_error_as_success():
    service = bare_service()
    service.qa_chain = SimpleNamespace(answer=AsyncMock(return_value={
        "answer": "generic fallback", "error": "PRIVATE-CANARY"
    }))
    with pytest.raises(LLMError) as error:
        await service._generate_answer(["synthetic context"], "q", "en")
    assert "PRIVATE-CANARY" not in str(error.value)


async def test_global_admission_and_cancelled_tenant_release():
    from ragbot.utils.runtime_admission import RuntimeAdmission, RuntimeCapacityError
    gate = RuntimeAdmission(4, 2)
    release = asyncio.Event()
    entered = asyncio.Event()

    async def work(tenant):
        with gate.admit(tenant):
            if gate.active == 4:
                entered.set()
            await release.wait()

    tasks = [asyncio.create_task(work(t)) for t in ("a", "a", "b", "b")]
    try:
        await asyncio.wait_for(entered.wait(), 2)
        with pytest.raises(RuntimeCapacityError), gate.admit("c"):
            pytest.fail("overload admitted")
        tasks[0].cancel()
        with pytest.raises(asyncio.CancelledError):
            await tasks[0]
        with gate.admit("c"):
            assert gate.active == 4
    finally:
        release.set()
        await asyncio.gather(*tasks, return_exceptions=True)
    assert gate.active == 0
    assert gate._tenants == {}


async def test_provider_admission_shared_across_chain_instances(monkeypatch):
    from openai import AsyncOpenAI

    from ragbot.configs.settings import settings
    from ragbot.utils.runtime_admission import RuntimeCapacityError

    monkeypatch.setattr(settings.llm, "timeout", 3)
    release = asyncio.Event()
    entered = asyncio.Event()
    calls = 0

    async def respond(**_kwargs):
        nonlocal calls
        calls += 1
        if calls == 2:
            entered.set()
        await release.wait()
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content="answer"))],
            usage={"total_tokens": 1},
        )

    chains = [QAChain(llm_provider="openai", api_key="synthetic-key") for _ in range(3)]
    tasks = []
    try:
        for chain in chains:
            await chain.async_client.close()
            fake = Mock(spec=AsyncOpenAI)
            fake.chat = SimpleNamespace(completions=SimpleNamespace(create=respond))
            fake.close = AsyncMock()
            chain.async_client = fake
        tasks = [asyncio.create_task(c._generate_answer("q")) for c in chains[:2]]
        await asyncio.wait_for(entered.wait(), 2)
        with pytest.raises(RuntimeCapacityError):
            await chains[2]._generate_answer("q")
        assert calls == 2
        tasks[0].cancel()
        with pytest.raises(asyncio.CancelledError):
            await tasks[0]
        release.set()
        assert await chains[2]._generate_answer("q") == "answer"
    finally:
        release.set()
        await asyncio.gather(*tasks, return_exceptions=True)
        for chain in chains:
            await chain.cleanup()


async def test_lifespan_cancellation_keeps_owner_until_cleanup(monkeypatch):
    from contextlib import contextmanager

    from fastapi import FastAPI

    from ragbot.api import serving_topology
    from ragbot.api.app import lifespan

    held = False
    entered, release, started = asyncio.Event(), asyncio.Event(), asyncio.Event()

    @contextmanager
    def owner(_settings):
        nonlocal held
        held = True
        try:
            yield
        finally:
            held = False

    async def shutdown():
        assert held
        started.set()
        await release.wait()
        assert held

    monkeypatch.setattr(serving_topology, "serving_owner", owner)
    app = FastAPI()
    app.state.integration_service = SimpleNamespace(
        _initialized=True, get_rag_service=lambda: SimpleNamespace(plugin_manager=None),
        shutdown=shutdown,
    )

    async def run():
        async with lifespan(app):
            entered.set()
            await asyncio.sleep(10)

    task = asyncio.create_task(run())
    try:
        await asyncio.wait_for(entered.wait(), 2)
        task.cancel()
        await asyncio.wait_for(started.wait(), 2)
        task.cancel()
        await asyncio.sleep(0)
        assert held
        assert not task.done()
    finally:
        release.set()
        await asyncio.gather(task, return_exceptions=True)
    assert not held
    assert task.cancelled()


@pytest.mark.parametrize("error,status_code", [
    ("overload",503), ("timeout",504), ("provider",503), ("retrieval",503),
])
async def test_query_fault_status_and_canary_sanitization(error, status_code):
    import httpx
    from fastapi import FastAPI

    from ragbot.api.dependencies import (
        get_integration_service_dep,
        get_rag_service_dep,
        get_tenant_context,
    )
    from ragbot.api.routes.query import router
    from ragbot.rag.exceptions import RetrievalError
    from ragbot.utils.runtime_admission import RuntimeCapacityError

    errors = {
        "overload": RuntimeCapacityError("PRIVATE-CANARY"),
        "timeout": TimeoutError("PRIVATE-CANARY"),
        "provider": LLMError("PRIVATE-CANARY"),
        "retrieval": RetrievalError("PRIVATE-CANARY"),
    }
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_rag_service_dep] = lambda: SimpleNamespace(
        query_documents=AsyncMock(side_effect=errors[error]))
    app.dependency_overrides[get_integration_service_dep] = lambda: SimpleNamespace()
    app.dependency_overrides[get_tenant_context] = lambda: "alpha"
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post("/api/v1/query", json={"question": "synthetic"})
    assert response.status_code == status_code
    assert "PRIVATE-CANARY" not in response.text
    if error == "overload":
        assert response.headers["Retry-After"] == "1"


async def test_all_primary_retrieval_failures_are_not_empty_success():
    from ragbot.rag.exceptions import RetrievalError
    from ragbot.rag.retrieve.advanced_retriever import AdvancedRetriever

    retriever = AdvancedRetriever(
        Mock(), enable_reranking=False, enable_hybrid=False, enable_expansion=False,
    )
    retriever._basic_search = AsyncMock(side_effect=RuntimeError("PRIVATE-CANARY"))
    with pytest.raises(RetrievalError):
        await retriever.retrieve("q")


async def test_qa_failed_health_probe_is_unhealthy(monkeypatch):
    chain = QAChain(llm_provider="hf_local")
    monkeypatch.setattr(chain, "answer", AsyncMock(return_value={
        "answer":"fallback", "error":"PRIVATE-CANARY"
    }))
    result = await chain.health_check()
    assert result["status"] == "unhealthy"
    assert result["test_successful"] is False
    assert "PRIVATE-CANARY" not in repr(result)


async def test_required_probe_failure_is_not_healthy_or_secret_bearing():
    from ragbot.services.integration_service import IntegrationService

    service = object.__new__(IntegrationService)
    service._initialized = True
    service.components = {
        name: SimpleNamespace(health_check=AsyncMock(return_value={"status":"healthy"}))
        for name in ("rag_service","vector_store","embedder","qa_chain")
    }
    assert (await service.health_check())["status"] == "healthy"
    service.components["qa_chain"].health_check.return_value = {
        "status":"healthy", "test_successful":False, "error":"PRIVATE-CANARY"
    }
    report = await service.health_check()
    assert report["status"] == "unhealthy"
    assert report["components"]["qa_chain"] == {"status":"unhealthy"}
    assert "PRIVATE-CANARY" not in repr(report)
    del service.components["embedder"]
    assert (await service.health_check())["components"]["embedder"]["status"] == "missing"


async def test_readiness_concurrent_probe_does_not_queue():
    from ragbot.services.integration_service import IntegrationService
    service = object.__new__(IntegrationService)
    service._initialized = True
    entered, release = asyncio.Event(), asyncio.Event()

    async def probe():
        entered.set()
        await release.wait()
        return {"status":"healthy"}

    service.components = {"rag_service": SimpleNamespace(health_check=probe)}
    task = asyncio.create_task(service.health_check())
    try:
        await asyncio.wait_for(entered.wait(), 2)
        report = await service.health_check()
        assert report["status"] == "unhealthy"
        assert report["issues"] == ["Readiness probe busy"]
    finally:
        release.set()
        await task


async def test_lazy_optional_models_load_on_native_worker(monkeypatch):
    from ragbot.rag.retrieve import query_expansion, reranker

    main_thread = threading.get_ident()
    calls = []

    def make_cross(_name):
        calls.append(threading.get_ident())
        return SimpleNamespace()

    def make_expander(_name, **_kwargs):
        calls.append(threading.get_ident())
        return SimpleNamespace()

    monkeypatch.setattr(reranker, "CROSS_ENCODER_AVAILABLE", True)
    monkeypatch.setattr(reranker, "CrossEncoder", make_cross)
    monkeypatch.setattr(query_expansion, "SENTENCE_TRANSFORMERS_AVAILABLE", True)
    monkeypatch.setattr(query_expansion, "SentenceTransformer", make_expander)
    rr = reranker.CrossEncoderReranker(lazy_model_load=True)
    exp = query_expansion.QueryExpander(enable_ai_expansion=True, lazy_model_load=True)
    assert calls == []
    await rr._ensure_model()
    await exp._generate_synonyms_ai("synthetic query")
    assert len(calls) == 2 and all(thread != main_thread for thread in calls)


async def test_st_embedding_cache_capacity_and_defensive_copy(monkeypatch):
    import numpy as np

    from ragbot.rag.embeddings.st_embedder import STEmbedder

    embedder = STEmbedder()
    embedder._cache_max_size = 2
    monkeypatch.setattr(embedder, "_load", lambda: None)
    embedder._model = SimpleNamespace(encode=lambda texts, **_kwargs: np.ones((len(texts),2)))
    first = await embedder.embed_texts(["a"])
    first[0][0] = 999
    assert await embedder.embed_texts(["a"]) == [[1.0,1.0]]
    await embedder.embed_texts(["b","c","d"])
    assert len(embedder._cache) == 2

async def test_readiness_does_not_run_on_closing_service():
    from ragbot.services.integration_service import IntegrationService
    service = object.__new__(IntegrationService)
    service._initialized = True
    service._closing = True
    probe = AsyncMock(return_value={"status":"healthy"})
    service.components = {name:SimpleNamespace(health_check=probe)
        for name in ("rag_service","vector_store","embedder","qa_chain")}
    report = await service.health_check()
    assert report["status"] == "unhealthy"
    probe.assert_not_awaited()


async def test_shutdown_drains_existing_health_probe_before_dependencies():
    from ragbot.services.integration_service import IntegrationService
    service = object.__new__(IntegrationService)
    service._initialized = True
    service.optimization_engine = None
    service.analytics_dashboard = None
    service.performance_dashboard = None
    entered, release = asyncio.Event(), asyncio.Event()

    async def probe():
        entered.set()
        await release.wait()
        return {"status":"healthy"}

    close = AsyncMock()
    service.components = {
        "vector_store":SimpleNamespace(health_check=probe, close=close),
        "embedder":SimpleNamespace(health_check=AsyncMock(return_value={"status":"healthy"})),
        "qa_chain":SimpleNamespace(health_check=AsyncMock(return_value={"status":"healthy"})),
    }
    active = asyncio.create_task(service.health_check())
    stopping = None
    try:
        await asyncio.wait_for(entered.wait(), 2)
        stopping = asyncio.create_task(service.shutdown())
        await asyncio.sleep(0)
        assert not stopping.done()
        close.assert_not_awaited()
    finally:
        release.set()
        await active
        if stopping is not None:
            await stopping
    close.assert_awaited_once()


async def test_embedding_capacity_error_survives_service_boundary():
    from ragbot.utils.runtime_admission import RuntimeCapacityError
    service = bare_service()
    service.embedder = SimpleNamespace(embed_texts=AsyncMock(side_effect=RuntimeCapacityError("busy")))
    with pytest.raises(RuntimeCapacityError):
        await service._generate_embeddings(["text"])

async def test_ingest_provider_failure_is_not_validation_failure():
    from ragbot.rag.exceptions import EmbeddingError
    service = bare_service()
    service.document_service = SimpleNamespace(
        validate_document=AsyncMock(return_value=SimpleNamespace(is_valid=True)))
    service._begin_tenant_mutation = Mock(return_value=None)
    service._leave_tenant_mutation = Mock()
    service._load_document = AsyncMock(return_value=SimpleNamespace(text="synthetic"))
    service._chunk_document = AsyncMock(return_value=[SimpleNamespace(text="synthetic")])
    service._generate_embeddings = AsyncMock(side_effect=EmbeddingError("PRIVATE-CANARY"))
    service.component_error_counts = {"loader":0,"chunker":0,"embedder":0,"vector_store":0}
    with pytest.raises(EmbeddingError):
        await service.ingest_document("synthetic", "text")
    assert service._active_mutations == 0


async def test_local_store_error_is_not_blindly_retried(monkeypatch):
    from ragbot.rag.exceptions import TenantStorageError
    service = bare_service()
    store = SimpleNamespace(search=AsyncMock(side_effect=TenantStorageError("PRIVATE-CANARY")))
    service.get_vector_store = Mock(return_value=store)
    monkeypatch.setattr("ragbot.services.rag_service.asyncio.sleep", AsyncMock())
    with pytest.raises(TenantStorageError):
        await service._retrieve_context([1.0], 1, tenant_id="alpha")
    store.search.assert_awaited_once()


@pytest.mark.parametrize("vectors", [[], [[float("nan")]], [[1.0],[1.0]], [[0.0]], [[True]]])
async def test_invalid_embedding_output_rejected_before_use(vectors):
    from ragbot.rag.exceptions import EmbeddingError
    service = bare_service()
    service.embedder = SimpleNamespace(embed_texts=AsyncMock(return_value=vectors))
    with pytest.raises(EmbeddingError):
        await service._generate_embeddings(["text"])


async def test_executor_queue_is_bounded_after_caller_cancel():
    from ragbot.utils.async_processor import AsyncProcessor
    from ragbot.utils.runtime_admission import RuntimeCapacityError
    processor = AsyncProcessor(max_workers=1)
    loop = asyncio.get_running_loop()
    started = asyncio.Event()
    release = threading.Event()

    def blocked():
        loop.call_soon_threadsafe(started.set)
        release.wait(5)

    active = asyncio.ensure_future(processor.run_in_thread(blocked))
    queued = None
    try:
        await asyncio.wait_for(started.wait(), 2)
        active.cancel()
        with pytest.raises(asyncio.CancelledError):
            await active
        queued = asyncio.ensure_future(processor.run_in_thread(lambda: 1))
        await asyncio.sleep(0)
        with pytest.raises(RuntimeCapacityError):
            await asyncio.wait_for(processor.run_in_thread(lambda: 2), 0.1)
    finally:
        release.set()
        if queued is not None:
            await asyncio.gather(queued, return_exceptions=True)
        await processor.shutdown()

@pytest.mark.asyncio
async def test_multitenant_readiness_requires_database_authority():
    """A healthy model and vector store do not make a disconnected DB ready."""
    from ragbot.services.integration_service import IntegrationService

    service = object.__new__(IntegrationService)
    service._initialized = True
    service.settings = SimpleNamespace(multi_tenant=SimpleNamespace(enabled=True))
    service.components = {
        name: SimpleNamespace(health_check=AsyncMock(return_value={"status": "healthy"}))
        for name in ("rag_service", "vector_store", "embedder", "qa_chain")
    }
    authority = SimpleNamespace(
        health_check=AsyncMock(return_value={"status": "unhealthy", "error": "PRIVATE-DB-CANARY"})
    )
    service.components["rag_service"].tenant_manager = authority
    result = await service.health_check()
    assert result["status"] == "unhealthy"
    assert result["components"]["postgresql"] == {"status": "unhealthy"}
    assert "PRIVATE-DB-CANARY" not in repr(result)
    authority.health_check.assert_awaited_once()

    authority.health_check.return_value = {"status": "healthy"}
    assert (await service.health_check())["status"] == "healthy"
    service.components["rag_service"].tenant_manager = None
    assert (await service.health_check())["status"] == "unhealthy"

@pytest.mark.asyncio
async def test_authentication_authority_failure_returns_503(monkeypatch):
    import httpx

    from ragbot.api.app import create_app
    from ragbot.api.dependencies import get_integration_service_dep, get_rag_service_dep
    from ragbot.configs.settings import settings

    monkeypatch.setattr(settings.multi_tenant, "enabled", True)
    auth = SimpleNamespace(
        authenticate_principal=AsyncMock(return_value=(False, None, "Authentication service error"))
    )
    service = SimpleNamespace(tenant_auth=auth, query_documents=AsyncMock())
    app = create_app(lifespan_context=None)
    app.dependency_overrides[get_rag_service_dep] = lambda: service
    app.dependency_overrides[get_integration_service_dep] = lambda: SimpleNamespace()
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post(
            "/api/v1/query", json={"question": "Synthetic question"},
            headers={"Authorization": "Bearer synthetic-session"},
        )
    assert response.status_code == 503
    assert response.json() == {"detail": "Authentication service temporarily unavailable"}
    service.query_documents.assert_not_awaited()
