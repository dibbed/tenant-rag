"""Provider budgets use actual SDKs with in-memory HTTP transports."""
import asyncio
from unittest.mock import AsyncMock, Mock

import httpx
import pytest
from openai import AsyncOpenAI

from ragbot.configs.settings import settings
from ragbot.rag.embeddings.openai_embedder import OpenAIEmbedder
from ragbot.rag.exceptions import EmbeddingError, LLMError
from ragbot.rag.qa import chain as chain_module
from ragbot.rag.qa.chain import QAChain


async def test_sdk_retry_ownership_and_timeout(monkeypatch):
    monkeypatch.setattr(settings.llm, "timeout", .25)
    chain = QAChain(llm_provider="openai", api_key="synthetic-key")
    embedder = OpenAIEmbedder(api_key="synthetic-key", timeout=.25)
    try:
        assert chain.async_client.max_retries == 0
        assert chain.sync_client.max_retries == 0
        assert embedder.async_client.max_retries == 0
        assert embedder.client.max_retries == 0
        assert chain.async_client.timeout == .25
    finally:
        await chain.cleanup()
        await embedder.async_client.close()
        embedder.client.close()


async def test_generation_does_not_retry_ambiguous_failure_or_log_body(monkeypatch):
    calls = 0
    async def respond(_request):
        nonlocal calls
        calls += 1
        return httpx.Response(500, json={"error":{"message":"PRIVATE-CANARY"}})

    chain = QAChain(llm_provider="openai", api_key="synthetic-key")
    await chain.async_client.close()
    chain.async_client = AsyncOpenAI(api_key="synthetic-key", max_retries=0,
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(respond)))
    log = Mock()
    monkeypatch.setattr(chain_module, "logger", log)
    try:
        with pytest.raises(LLMError) as error:
            await chain._generate_answer("PRIVATE-PROMPT")
        assert calls == 1
        assert "PRIVATE-" not in str(error.value)
        assert "PRIVATE-" not in repr(log.mock_calls)
    finally:
        await chain.cleanup()


async def test_generation_total_deadline_cancels_pending_transport(monkeypatch):
    monkeypatch.setattr(settings.llm, "timeout", .05)
    chain = QAChain(llm_provider="openai", api_key="synthetic-key")
    await chain.async_client.close()
    cancelled = asyncio.Event()
    calls = 0
    async def respond(_request):
        nonlocal calls
        calls += 1
        try:
            await asyncio.sleep(10)
        finally:
            cancelled.set()
    chain.async_client = AsyncOpenAI(api_key="synthetic-key", max_retries=0,
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(respond)))
    try:
        async with asyncio.timeout(.6):
            with pytest.raises(LLMError):
                await chain._generate_answer("synthetic")
        assert cancelled.is_set()
        assert calls == 1
    finally:
        await chain.cleanup()


async def test_embedding_retry_budget_includes_backoff():
    embedder = OpenAIEmbedder(api_key="synthetic-key", timeout=.05, max_retries=3)
    await embedder.async_client.close()
    calls = 0
    async def respond(_request):
        nonlocal calls
        calls += 1
        return httpx.Response(429, json={"error":{"message":"rate limit"}})
    embedder.async_client = AsyncOpenAI(api_key="synthetic-key", max_retries=0,
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(respond)))
    try:
        async with asyncio.timeout(.6):
            with pytest.raises(TimeoutError):
                await embedder._make_request_with_retries({"input":["q"], "model":embedder.model_name})
        assert calls == 1
    finally:
        await embedder.async_client.close()
        embedder.client.close()


async def test_embedding_does_not_retry_permanent_400():
    embedder = OpenAIEmbedder(api_key="synthetic-key", timeout=2, max_retries=3)
    await embedder.async_client.close()
    calls = 0
    async def respond(_request):
        nonlocal calls
        calls += 1
        return httpx.Response(400, json={"error":{"message":"connection timeout"}})
    embedder.async_client = AsyncOpenAI(api_key="synthetic-key", max_retries=0,
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(respond)))
    try:
        from openai import BadRequestError
        with pytest.raises(BadRequestError):
            await embedder._make_request_with_retries({"input":["q"], "model":embedder.model_name})
        assert calls == 1
    finally:
        await embedder.async_client.close()
        embedder.client.close()


async def test_embedding_error_does_not_echo_provider_payload(monkeypatch):
    from ragbot.caching import cache_manager
    from ragbot.rag.embeddings import openai_embedder
    monkeypatch.setattr(cache_manager, "get_cached_embedding", AsyncMock(return_value=None))
    log = Mock()
    monkeypatch.setattr(openai_embedder, "logger", log)
    embedder = OpenAIEmbedder(api_key="synthetic-key")
    try:
        monkeypatch.setattr(embedder, "_make_request_with_retries",
            AsyncMock(side_effect=RuntimeError("PRIVATE-PROVIDER-RESPONSE")))
        with pytest.raises(EmbeddingError) as error:
            await embedder.embed_texts(["PRIVATE-QUERY"])
        assert "PRIVATE-" not in str(error.value)
        assert "PRIVATE-" not in repr(log.mock_calls)
    finally:
        await embedder.async_client.close()
        embedder.client.close()


async def test_transient_embedding_retry_then_success(monkeypatch):
    from ragbot.rag.embeddings import openai_embedder
    monkeypatch.setattr(openai_embedder.secrets, "randbelow", lambda _: 0)
    embedder = OpenAIEmbedder(api_key="synthetic-key", timeout=2, max_retries=3)
    await embedder.async_client.close()
    calls = 0

    async def respond(_request):
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(503, json={"error":{"message":"unavailable"}})
        return httpx.Response(200, json={
            "object":"list", "model":embedder.model_name,
            "data":[{"object":"embedding","index":0,"embedding":[1.0,0.0]}],
            "usage":{"prompt_tokens":1,"total_tokens":1},
        })

    embedder.async_client = AsyncOpenAI(api_key="synthetic-key", max_retries=0,
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(respond)))
    try:
        response = await embedder._make_request_with_retries({"input":["q"], "model":embedder.model_name})
        assert calls == 2
        assert response.data[0].embedding == [1.0,0.0]
    finally:
        await embedder.async_client.close()
        embedder.client.close()


async def test_provider_cancellation_is_not_retried(monkeypatch):
    monkeypatch.setattr(settings.llm, "timeout", 5)
    chain = QAChain(llm_provider="openai", api_key="synthetic-key")
    await chain.async_client.close()
    started = asyncio.Event()
    calls = 0

    async def respond(_request):
        nonlocal calls
        calls += 1
        started.set()
        await asyncio.sleep(10)

    chain.async_client = AsyncOpenAI(api_key="synthetic-key", max_retries=0,
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(respond)))
    task = asyncio.create_task(chain._generate_answer("synthetic"))
    try:
        await asyncio.wait_for(started.wait(), 2)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert calls == 1
    finally:
        if not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        await chain.cleanup()
