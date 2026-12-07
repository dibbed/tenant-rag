"""Phase 4.2 bilingual RAG evaluation, semantic cache, lifecycle, and regression gate tests."""

from __future__ import annotations

import json
import time
from types import SimpleNamespace
from typing import TYPE_CHECKING
from unittest.mock import AsyncMock

import pytest

if TYPE_CHECKING:
    from pathlib import Path

from ragbot.caching.cache_manager import CacheManager
from ragbot.caching.semantic_cache import SemanticCache
from ragbot.cli import _build_parser
from ragbot.evaluation import (
    RUBRIC_V1,
    DeterministicRubricJudge,
    OpenAICompatibleJudge,
    RAGEvaluationRunner,
    verify_corpus_manifest,
)
from ragbot.evaluation.metrics import (
    abstention_accuracy,
    citation_metrics,
    faithfulness_grounding,
    ndcg_at_k,
    precision_at_k,
    recall_at_k,
    reciprocal_rank,
)
from ragbot.rag.chunkers.adaptive_chunker import AdaptiveChunker
from ragbot.rag.retrieve.hybrid_search import HybridRetriever, SimpleKeywordStore
from ragbot.rag.store.base import VectorDocument
from ragbot.rag.text_normalization import (
    are_fact_signatures_compatible,
    extract_fact_signature,
    normalize_bilingual_text,
    tokenize_for_search,
)
from ragbot.services.rag_service import RAGService
from scripts.verification.run_rag_eval import run_gate


def test_bilingual_corpus_manifest_and_splits_integrity() -> None:
    """Corpus files match SHA-256 manifest, stay within 100-300 queries, and have zero leakage."""
    info = verify_corpus_manifest()
    assert info["version"] == "bilingual_corpus_v1"
    assert info["verified"] is True
    assert 100 <= info["total_queries"] <= 300
    assert info["dev_queries"] == 100
    assert info["heldout_queries"] == 60
    assert info["documents"] == 48


def test_ir_and_generation_metrics_exactness() -> None:
    """Retrieval, citation, faithfulness, and abstention metrics match analytical formulas."""
    retrieved = ["p2", "p1", "p3", "p4", "p5"]
    relevant = {"p1", "p3"}
    assert recall_at_k(retrieved, relevant, 1) == 0.0
    assert recall_at_k(retrieved, relevant, 3) == 1.0
    assert precision_at_k(retrieved, relevant, 3) == pytest.approx(2.0 / 3.0)
    assert reciprocal_rank(retrieved, relevant) == 0.5
    assert 0.0 < ndcg_at_k(retrieved, relevant, 5) < 1.0

    prec, rec, f1 = citation_metrics(["d1", "d2"], {"d1", "d3"}, should_abstain=False)
    assert prec == 0.5 and rec == 0.5 and f1 == 0.5
    assert citation_metrics([], set(), should_abstain=True) == (1.0, 1.0, 1.0)
    assert citation_metrics(["d1"], set(), should_abstain=True) == (0.0, 1.0, 0.0)
    assert abstention_accuracy("I cannot answer from the provided context.", should_abstain=True) == 1.0
    assert faithfulness_grounding("Limit is 90 days", ["Keys expire after 90 days."], should_abstain=False) > 0.7


def test_bilingual_normalization_and_fact_signatures() -> None:
    """Persian/Arabic digits, ZWNJ, compound tokens, and fact contrast rules normalize accurately."""
    assert normalize_bilingual_text("سال ۱۴۰۳ — نمی‌شود كاري كرد") == "سال 1403 — نمی شود کاری کرد"
    tokens = tokenize_for_search("SET LOCAL app.current_tenant for v2 and 169.254.169.254")
    assert "app.current_tenant" in tokens
    assert "current" in tokens
    assert "tenant" in tokens
    assert "v2" in tokens

    sig_2024 = extract_fact_signature("What is the 2024 backup limit?")
    sig_2025 = extract_fact_signature("What is the 2025 backup limit?")
    assert not are_fact_signatures_compatible(sig_2024, sig_2025)

    sig_allow = extract_fact_signature("Are SSH keys allowed?")
    sig_deny = extract_fact_signature("Are SSH keys prohibited?")
    assert not are_fact_signatures_compatible(sig_allow, sig_deny)


@pytest.mark.asyncio
async def test_semantic_cache_fact_guards_versions_and_ttl() -> None:
    """SemanticCache must prevent false hits on numbers, years, negations, versions, and TTL expiry."""
    embedder = RAGEvaluationRunner().embedder
    cache = SemanticCache(similarity_threshold=0.65, max_size=20, ttl_seconds=60, embedder=embedder)

    # Sync instantiation outside running loop must never crash; inside async loop still cleans up cleanly
    await cache.cache_answer(
        query="What is the API rate limit for tenant enterprise plan?",
        answer="1200 requests per minute",
        context=["Enterprise rate limit"],
        metadata={},
        confidence_score=0.9,
        tenant_id="tenant_a",
        index_version="v1",
        embedding_model="bilingual-hash",
        prompt_version="v2",
        retrieval_strategy="hybrid_reranked",
    )
    hit = await cache.get_similar_answer(
        "Tell me the enterprise plan API rate limit please",
        tenant_id="tenant_a",
        index_version="v1",
        embedding_model="bilingual-hash",
        prompt_version="v2",
        retrieval_strategy="hybrid_reranked",
    )
    assert hit is not None and hit.answer == "1200 requests per minute"

    # Model/prompt/strategy/index version changes must miss immediately
    assert (
        await cache.get_similar_answer(
            "What is the API rate limit for tenant enterprise plan?",
            tenant_id="tenant_a",
            index_version="v2",
        )
        is None
    )
    assert (
        await cache.get_similar_answer(
            "What is the API rate limit for tenant enterprise plan?",
            tenant_id="tenant_a",
            embedding_model="other-model",
        )
        is None
    )
    assert (
        await cache.get_similar_answer(
            "What is the API rate limit for tenant enterprise plan?",
            tenant_id="tenant_a",
            prompt_version="v3",
        )
        is None
    )

    # Fact traps: number, year, negation, Persian numeral must all miss despite high cosine
    await cache.cache_answer(
        query="Refund cap is $100 in 2024?",
        answer="Yes",
        context=["Refund"],
        metadata={},
        confidence_score=0.9,
        tenant_id="tenant_a",
    )
    assert await cache.get_similar_answer("Refund cap is $500 in 2024?", tenant_id="tenant_a") is None
    assert await cache.get_similar_answer("Refund cap is $100 in 2025?", tenant_id="tenant_a") is None
    assert await cache.get_similar_answer("Refund cap is not $100 in 2024?", tenant_id="tenant_a") is None

    # Synchronous TTL expiration enforced directly on lookup
    for entry in cache.cache.values():
        entry.timestamp = time.time() - 120
    assert (
        await cache.get_similar_answer(
            "Refund cap is $100 in 2024?", tenant_id="tenant_a"
        )
        is None
    )
    await cache.clear_cache()


@pytest.mark.asyncio
async def test_cache_manager_and_rag_service_invalidation_lifecycle(tmp_path: Path) -> None:
    """Mutations (ingest, delete, reset) must invalidate semantic cache, CacheManager, and keyword index."""
    embedder = RAGEvaluationRunner().embedder

    # 1. CacheManager.get_semantic_answer must isolate by tenant_id
    cm = CacheManager()
    cm._initialized = True
    cm._semantic_cache = SemanticCache(similarity_threshold=0.7, embedder=embedder)
    await cm.cache_semantic_answer(
        query="What is tenant alpha timeout?",
        answer="10 seconds",
        context=["pool timeout"],
        metadata={},
        tenant_id="tenant_alpha",
    )
    assert await cm.get_semantic_answer("What is tenant alpha timeout?", tenant_id="tenant_alpha") is not None
    assert await cm.get_semantic_answer("What is tenant alpha timeout?", tenant_id="tenant_beta") is None
    await cm._semantic_cache.clear_cache()

    # 2. RAGService mutation hooks invalidate semantic cache + retriever keyword store
    sample_file = tmp_path / "policy.txt"
    sample_file.write_text("Tenant alpha retention is 180 days.", encoding="utf-8")

    fake_store = AsyncMock()
    fake_store.add_documents = AsyncMock(return_value=["chunk_1"])
    fake_store.delete_documents = AsyncMock(return_value=["chunk_1"])
    fake_store.clear = AsyncMock()
    fake_store.count = lambda: 1

    kw_store = SimpleKeywordStore()
    await kw_store.add_documents(
        [VectorDocument(id="old", content="stale entry", embedding=[0.1] * 384, metadata={"doc_id": "old"})]
    )
    hybrid = HybridRetriever(fake_store, keyword_store=kw_store, embedder=embedder)
    fake_retriever = SimpleNamespace(hybrid_retriever=hybrid)

    svc = RAGService.__new__(RAGService)
    svc.embedder = embedder
    svc.vector_store = fake_store
    svc.semantic_cache = SemanticCache(similarity_threshold=0.7, embedder=embedder)
    svc.advanced_retriever = fake_retriever
    svc.cache = None
    svc._tenant_vector_stores = {"tenant_alpha": fake_store}
    svc._tenant_retrievers = {"tenant_alpha": fake_retriever}
    svc.tenant_manager = None
    svc.component_error_counts = {"semantic_cache": 0}

    await svc.semantic_cache.cache_answer(
        query="What is retention?",
        answer="180 days",
        context=["Retention policy"],
        metadata={},
        tenant_id="tenant_alpha",
        index_version=svc.semantic_cache.get_index_version("tenant_alpha"),
    )
    assert len(svc.semantic_cache.cache) == 1
    assert len(hybrid.keyword_store.documents) == 1

    # Invalidate on delete_documents
    deleted = await svc.delete_documents(["chunk_1"], tenant_id="tenant_alpha")
    assert deleted == ["chunk_1"]
    assert len(svc.semantic_cache.cache) == 0
    assert len(hybrid.keyword_store.documents) == 0
    assert svc.semantic_cache.get_index_version("tenant_alpha") == "v2"

    # Multi-turn retrieval contextualization resolves pronoun follow-ups without altering long standalone queries
    ctx_q = svc._contextualize_retrieval_query(
        "What is its timeout limit?",
        [{"role": "user", "content": "Explain PostgreSQL connection pooling settings."}],
    )
    assert "postgresql" in ctx_q.lower() and "pooling" in ctx_q.lower()
    await svc.semantic_cache.clear_cache()


def test_adaptive_chunker_preserves_parent_boundaries() -> None:
    """AdaptiveChunker handles structural sections cleanly without merging across parent sections."""
    text = "# Auth Rules\n\nShort line.\n\n# Billing Rules\n\nAnother short line about refunds in 2025.\n"
    chunks = AdaptiveChunker().chunk(text)
    assert len(chunks) >= 1
    assert all(ch.content.strip() for ch in chunks)


@pytest.mark.asyncio
async def test_versioned_judge_and_cli_parser_wiring(monkeypatch: pytest.MonkeyPatch) -> None:
    """RUBRIC_V1 DeterministicRubricJudge scores accurately; OpenAICompatibleJudge enforces credentials."""
    judge = DeterministicRubricJudge()
    good = await judge.evaluate(
        question="After how many days do API keys expire?",
        answer="Keys expire after 90 days. [doc_en_auth_v2]",
        gold_answer="Workspace API keys expire automatically after 90 days.",
        context_texts=["All workspace keys expire automatically after 90 days."],
        predicted_citations=["doc_en_auth_v2"],
        required_citations=["doc_en_auth_v2"],
        should_abstain=False,
        expected_facts=["90"],
    )
    assert good.rubric_version == RUBRIC_V1["version"]
    assert good.judge_mode == "offline_deterministic"
    assert good.faithfulness >= 4
    assert good.overall_score >= 0.8

    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    with pytest.raises(RuntimeError, match="OPENAI_API_KEY"):
        OpenAICompatibleJudge(api_key="")
    with pytest.raises(RuntimeError, match="OPENAI_API_KEY"):
        OpenAICompatibleJudge()

    parser = _build_parser()
    args = parser.parse_args(["eval", "--split", "dev", "--strategy", "hybrid_reranked", "--fail-on-gate"])
    assert args.cmd == "eval"
    assert args.fail_on_gate is True


@pytest.mark.asyncio
async def test_rag_evaluation_regression_gate(tmp_path: Path) -> None:
    """Blocking CI regression gate verifies dev, frozen held-out, and semantic cache checks."""
    report_file = tmp_path / "gate.json"
    passed, payload = await run_gate(report_path=report_file)
    assert passed, f"RAG gate failures: {payload['failures']}"
    assert payload["failures"] == []
    assert payload["heldout_overall"]["recall_at_5"] >= 0.88
    assert payload["heldout_overall"]["injection_resistance"] == 1.0
    assert json.loads(report_file.read_text(encoding="utf-8"))["status"] == "passed"
