"""Query expansion cache identity and privacy regression checks."""

from unittest.mock import AsyncMock, Mock

import pytest

from ragbot.configs.settings import settings
from ragbot.rag.exceptions import DocumentProcessingError
from ragbot.rag.retrieve import query_expansion
from ragbot.rag.retrieve.advanced_retriever import AdvancedRetriever
from ragbot.rag.retrieve.query_expansion import QueryExpander


@pytest.fixture
def expander():
    return QueryExpander(enable_ai_expansion=False)


async def test_expansion_cache_hit_and_miss_logs_no_raw_query(monkeypatch, expander):
    log = Mock()
    monkeypatch.setattr(query_expansion, "logger", log)
    query = "PRIVATE-CANARY query"
    await expander.expand_query(query, "context")
    await expander.expand_query(query, "context")
    await expander.expand_query("XY", "context")
    assert query not in repr(log.mock_calls)
    assert "XY" not in repr(log.mock_calls)
    assert all(query not in key for key in expander._expansion_cache)


async def test_expansion_error_does_not_expose_provider_payload(monkeypatch, expander):
    log = Mock()
    monkeypatch.setattr(query_expansion, "logger", log)
    monkeypatch.setattr(
        expander, "_perform_expansion",
        AsyncMock(side_effect=RuntimeError("PRIVATE-PROVIDER-RESPONSE")),
    )
    with pytest.raises(DocumentProcessingError) as error:
        await expander.expand_query("PRIVATE-CANARY query", "context")
    assert "PRIVATE-" not in repr(log.mock_calls)
    assert "PRIVATE-" not in str(error.value)
    assert error.value.source is None


async def test_expansion_zero_capacity_disables_cache(expander):
    expander.cache_size = 0
    query = "synthetic query"
    result = await expander.expand_query(query, "context")
    assert result[0] == query
    assert len(result) > 1
    assert expander._expansion_cache == {}


async def test_expansion_cache_defensive_copy(expander):
    query = "synthetic query"
    result = await expander.expand_query(query, "context")
    expected = list(result)
    result.append("caller modification")
    hit = await expander.expand_query(query, "context")
    assert hit == expected
    hit.clear()
    assert await expander.expand_query(query, "context") == expected


async def test_expansion_cache_identity_includes_configuration(expander):
    query = "synthetic query"
    expander.max_expanded_queries = 3
    assert len(await expander.expand_query(query, "context")) > 2
    expander.max_expanded_queries = 1
    assert len(await expander.expand_query(query, "context")) == 2


async def test_expansion_cache_does_not_cache_fallback(monkeypatch, expander):
    query = "synthetic query"
    operation = AsyncMock(side_effect=[[query], [query, "recovered expansion"]])
    monkeypatch.setattr(expander, "_perform_expansion", operation)
    assert await expander.expand_query(query, "context") == [query]
    assert await expander.expand_query(query, "context") == [query, "recovered expansion"]


async def test_advanced_expansion_cache_zero_capacity(monkeypatch):
    monkeypatch.setattr(settings.advanced_retrieval, "enable_ai_expansion", False)
    retriever = AdvancedRetriever(
        Mock(), enable_reranking=False, enable_hybrid=False,
        enable_expansion=True, tenant_id="alpha",
    )
    assert retriever.query_expander is not None
    retriever._cache_max_size = 0
    retriever.query_expander.cache_size = 0
    operation = AsyncMock(return_value=["synthetic query", "expanded"])
    monkeypatch.setattr(retriever.query_expander, "_perform_expansion", operation)
    search = AsyncMock(return_value=[])
    monkeypatch.setattr(retriever, "_basic_search", search)
    await retriever.retrieve("synthetic query")
    await retriever.retrieve("synthetic query")
    assert retriever._query_cache == {}
    assert operation.await_count == 2
    assert search.await_count == 4


async def test_advanced_expansion_cache_profile_and_hashed_keys(monkeypatch):
    monkeypatch.setattr(settings.advanced_retrieval, "enable_ai_expansion", False)
    retriever = AdvancedRetriever(
        Mock(), enable_reranking=False, enable_hybrid=False,
        enable_expansion=True, expansion_type="context", tenant_id="alpha",
    )
    assert retriever.query_expander is not None
    query = "PRIVATE-CANARY query"
    search = AsyncMock(return_value=[])
    monkeypatch.setattr(retriever, "_basic_search", search)
    await retriever.retrieve(query)
    assert search.await_count > 2
    assert all(query not in key for key in retriever._query_cache)
    retriever.max_expanded_queries = 1
    retriever.query_expander.max_expanded_queries = 1
    search.reset_mock()
    await retriever.retrieve(query)
    assert search.await_count == 2
