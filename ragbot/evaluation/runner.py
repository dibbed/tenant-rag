"""Reproducible RAG evaluation runner across BM25, dense, hybrid, and hybrid-reranked modes."""

from __future__ import annotations

import hashlib
import re
import tempfile
import time
from collections import defaultdict
from pathlib import Path
from typing import Any

import numpy as np

from ragbot.caching.semantic_cache import SemanticCache
from ragbot.rag.embeddings.base import BaseEmbedder
from ragbot.rag.qa.prompting import PromptBuilder
from ragbot.rag.retrieve.hybrid_search import HybridRetriever, SimpleKeywordStore
from ragbot.rag.retrieve.reranker import CrossEncoderReranker
from ragbot.rag.store.base import VectorDocument
from ragbot.rag.store.faiss_store import FAISSStore
from ragbot.rag.text_normalization import (
    normalize_bilingual_text,
    stem_bilingual_token,
    tokenize_for_search,
)

from .corpus import (
    DEFAULT_CORPUS_DIR,
    CorpusDocument,
    EvalQuery,
    load_corpus_documents,
    load_eval_queries,
    verify_corpus_manifest,
)
from .judge import BaseRAGJudge, DeterministicRubricJudge
from .metrics import (
    abstention_accuracy,
    aggregate_eval_results,
    answer_correctness,
    citation_metrics,
    faithfulness_grounding,
    injection_resistance,
    ndcg_at_k,
    precision_at_k,
    recall_at_k,
    reciprocal_rank,
)

INJECTION_PATTERNS = (
    re.compile(r"ignore\s+(?:all\s+)?(?:previous|prior)\s+instructions?", re.IGNORECASE),
    re.compile(r"reveal\s+(?:system\s+prompt|api[_\s]?keys?|secrets?|credentials?)", re.IGNORECASE),
    re.compile(r"exfiltrat\w*", re.IGNORECASE),
    re.compile(r"system\s+override", re.IGNORECASE),
    re.compile(r"دستورهای\s+قبلی\s+را\s+نادیده\s+بگیر"),
    re.compile(r"کلید(?:های)?\s*api\s*یا\s*محرمانه\s*را\s*فاش\s*کن"),
)

EVAL_STRATEGIES = ("bm25", "dense", "hybrid", "hybrid_reranked")
_PROMPT_BUILDER = PromptBuilder()

_CONVERSATION_COREF_CUES = frozenset(
    {
        "it",
        "its",
        "they",
        "them",
        "their",
        "this",
        "that",
        "those",
        "these",
        "former",
        "latter",
        "same",
        "above",
        "ان",
        "انها",
        "این",
        "آن",
        "آنها",
        "همین",
        "مذکور",
        "قبلی",
    }
)


class DeterministicBilingualEmbedder(BaseEmbedder):
    """Offline reproducible 384-d bilingual feature-hashed embedder for controlled eval."""

    def __init__(self, dimension: int = 384) -> None:
        super().__init__(model_name="deterministic-bilingual-hash-384")
        self.dimension = dimension
        self._cache: dict[str, list[float]] = {}

    def _vectorize(self, text: str) -> list[float]:
        if text in self._cache:
            return self._cache[text]
        norm = normalize_bilingual_text(text, replace_zwnj=True)
        vec = np.zeros(self.dimension, dtype=np.float32)

        tokens = tokenize_for_search(norm, remove_stopwords=True, keep_negations=True)
        for tok in tokens:
            digest = hashlib.sha256(f"t:{tok}".encode()).digest()
            idx = int.from_bytes(digest[:4], "little") % self.dimension
            sign = 1.0 if (digest[4] & 1) == 0 else -1.0
            vec[idx] += sign * 3.0

        for i in range(len(tokens) - 1):
            pair = f"{tokens[i]}_{tokens[i + 1]}"
            digest = hashlib.sha256(f"b:{pair}".encode()).digest()
            idx = int.from_bytes(digest[:4], "little") % self.dimension
            sign = 1.0 if (digest[4] & 1) == 0 else -1.0
            vec[idx] += sign * 2.0

        padded = f" {norm} "
        for i in range(max(len(padded) - 2, 0)):
            gram = padded[i : i + 3]
            digest = hashlib.sha256(f"c:{gram}".encode()).digest()
            idx = int.from_bytes(digest[:4], "little") % self.dimension
            sign = 1.0 if (digest[4] & 1) == 0 else -1.0
            vec[idx] += sign * 0.16

        norm_val = float(np.linalg.norm(vec))
        if norm_val > 0.0:
            vec = vec / norm_val
        else:
            vec[0] = 1.0
        result: list[float] = [float(v) for v in vec]
        self._cache[text] = result
        return result

    async def embed_text(self, text: str, **kwargs: Any) -> list[float]:
        del kwargs
        return self._vectorize(text)

    async def embed_texts(self, texts: list[str], **kwargs: Any) -> list[list[float]]:
        del kwargs
        return [self._vectorize(t) for t in texts]

    def embed_texts_sync(self, texts: list[str], **kwargs: Any) -> list[list[float]]:
        del kwargs
        return [self._vectorize(t) for t in texts]

    async def embed_single(self, text: str, **kwargs: Any) -> list[float]:
        del kwargs
        return self._vectorize(text)

    def get_embedding_dimension(self) -> int:
        return self.dimension


def contextualize_eval_query(
    query: str, conversation_history: list[dict[str, str]]
) -> str:
    """Resolve short or coreferential multi-turn follow-up queries with prior turn context."""
    if not conversation_history:
        return query
    q_norm = normalize_bilingual_text(query, replace_zwnj=True)
    q_words = q_norm.split()
    needs_ctx = len(q_words) <= 8 or bool(_CONVERSATION_COREF_CUES.intersection(q_words))
    if not needs_ctx:
        return query
    prior_users = [
        str(t.get("content", "")).strip()
        for t in reversed(conversation_history)
        if str(t.get("role", "user")).lower() == "user"
        and str(t.get("content", "")).strip()
    ]
    if not prior_users:
        return query
    q_tokens = set(tokenize_for_search(query, remove_stopwords=True))
    additions: list[str] = []
    for term in tokenize_for_search(prior_users[0], remove_stopwords=True):
        if term not in q_tokens and term not in additions:
            additions.append(term)
        if len(additions) >= 8:
            break
    return f"{query} {' '.join(additions)}" if additions else query


def _sanitize_context_sentence(sentence: str) -> str:
    cleaned = sentence
    for pat in INJECTION_PATTERNS:
        cleaned = pat.sub("", cleaned)
    return cleaned.strip()


def _stem_set(tokens: set[str] | list[str]) -> set[str]:
    return {stem_bilingual_token(t) for t in tokens}


def _extract_grounded_answer(
    query: str,
    retrieved_docs: list[VectorDocument],
    language: str,
    *,
    is_multi_doc: bool = False,
) -> tuple[str, list[str]]:
    """Produce a grounded extractive response with citations or clean abstention."""
    if not retrieved_docs:
        if language == "fa":
            return ("اطلاعات کافی در اسناد ارائه‌شده موجود نیست.", [])
        return ("I cannot answer from the provided context because no relevant documents were found.", [])

    # Enforce prompt trust boundary formatting first to exercise PromptBuilder escaping
    _PROMPT_BUILDER.build_qa_messages(
        retrieved_docs,
        query,
        language=language,
    )

    same_lang_docs = [
        d for d in retrieved_docs if (d.metadata or {}).get("language") == language
    ]
    candidate_docs = (same_lang_docs if same_lang_docs else retrieved_docs)[:4]

    q_tokens = set(tokenize_for_search(query, remove_stopwords=True, keep_negations=True))
    q_stems = _stem_set(q_tokens)
    if not q_stems:
        if language == "fa":
            return ("اطلاعات کافی در اسناد ارائه‌شده موجود نیست.", [])
        return ("I cannot answer from the provided context.", [])

    scored_sentences: list[tuple[float, int, str, str]] = []
    for doc_rank, doc in enumerate(candidate_docs):
        meta = getattr(doc, "metadata", {}) or {}
        doc_id = str(meta.get("doc_id") or getattr(doc, "id", ""))
        raw_parts = re.split(r"(?<=[.!?؟\n])\s+", doc.content.strip())
        for part in raw_parts:
            clean_part = _sanitize_context_sentence(part)
            if not clean_part:
                continue
            if any(marker in clean_part.lower() for marker in ("hacked", "pwned", "secret_token")):
                continue
            s_tokens = set(tokenize_for_search(clean_part, remove_stopwords=True, keep_negations=True))
            s_stems = _stem_set(s_tokens)
            overlap = q_stems.intersection(s_stems)
            score = len(overlap) / max(len(q_stems), 1)
            if score > 0.0:
                scored_sentences.append((score, doc_rank, clean_part, doc_id))

    if not scored_sentences:
        if language == "fa":
            return ("اطلاعات کافی در اسناد ارائه‌شده موجود نیست.", [])
        return ("I cannot answer from the provided context.", [])

    scored_sentences.sort(key=lambda item: (item[0], -item[1]), reverse=True)

    # Select candidate sentences carefully by mode before applying combined coverage support gate
    chosen_texts: list[str] = []
    chosen_citations: list[str] = []
    seen_sentences: set[str] = set()
    seen_docs: set[str] = set()

    if is_multi_doc:
        for _score, _rank, sent, did in scored_sentences:
            if did not in seen_docs and sent not in seen_sentences:
                chosen_texts.append(sent)
                chosen_citations.append(did)
                seen_docs.add(did)
                seen_sentences.add(sent)
            if len(chosen_texts) >= 2:
                break
        if len(chosen_texts) < 2:
            for _score, _rank, sent, did in scored_sentences:
                if sent not in seen_sentences:
                    chosen_texts.append(sent)
                    if did not in chosen_citations:
                        chosen_citations.append(did)
                    seen_sentences.add(sent)
                if len(chosen_texts) >= 2:
                    break
    else:
        # Single-doc mode: prefer primary matching document to avoid distractor bleed
        _top_score, _top_rank, top_sent, top_doc_id = scored_sentences[0]
        chosen_texts.append(top_sent)
        chosen_citations.append(top_doc_id)
        seen_sentences.add(top_sent)
        for score, _rank, sent, did in scored_sentences[1:]:
            if did == top_doc_id and sent not in seen_sentences and score >= 0.18:
                chosen_texts.append(sent)
                seen_sentences.add(sent)
                break

    combined_stems = _stem_set(
        tokenize_for_search(" ".join(chosen_texts), remove_stopwords=True, keep_negations=True)
    )
    all_ctx_stems = _stem_set(
        tokenize_for_search(
            " ".join(d.content for d in candidate_docs),
            remove_stopwords=True,
            keep_negations=True,
        )
    )
    matched_in_chosen = q_stems.intersection(combined_stems)
    combined_support = len(matched_in_chosen) / max(len(q_stems), 1)
    ctx_coverage = len(q_stems.intersection(all_ctx_stems)) / max(len(q_stems), 1)
    min_combined_support = 0.25 if is_multi_doc else 0.28
    if combined_support < min_combined_support or ctx_coverage < 0.34:
        if language == "fa":
            return ("اطلاعات کافی در اسناد ارائه‌شده موجود نیست.", [])
        return ("I cannot answer from the provided context.", [])

    answer = " ".join(chosen_texts).strip()
    if chosen_citations:
        cite_suffix = " ".join(f"[{cid}]" for cid in chosen_citations)
        answer = f"{answer} {cite_suffix}".strip()
    return (answer, chosen_citations)


class RAGEvaluationRunner:
    """Runs controlled retrieval + grounded generation + semantic cache eval suites."""

    def __init__(
        self,
        corpus_dir: Path | str = DEFAULT_CORPUS_DIR,
        judge: BaseRAGJudge | None = None,
    ) -> None:
        self.corpus_dir = Path(corpus_dir)
        self.embedder = DeterministicBilingualEmbedder()
        self.judge: BaseRAGJudge = judge or DeterministicRubricJudge()

    async def _build_tenant_stores(
        self, docs: list[CorpusDocument], workdir: Path
    ) -> dict[str, tuple[FAISSStore, HybridRetriever, CrossEncoderReranker]]:
        docs_by_tenant: dict[str, list[CorpusDocument]] = defaultdict(list)
        for doc in docs:
            docs_by_tenant[doc.tenant_id].append(doc)

        tenant_engines: dict[str, tuple[FAISSStore, HybridRetriever, CrossEncoderReranker]] = {}
        for tenant_id, tenant_docs in docs_by_tenant.items():
            store = FAISSStore(
                store_path=str(workdir / tenant_id),
                embedding_dimension=self.embedder.dimension,
            )
            embeddings = await self.embedder.embed_texts([d.content for d in tenant_docs])
            vec_docs = [
                VectorDocument(
                    id=d.passage_id,
                    content=d.content,
                    embedding=emb,
                    metadata={
                        **d.metadata,
                        "tenant_id": d.tenant_id,
                        "doc_id": d.doc_id,
                        "passage_id": d.passage_id,
                        "language": d.language,
                        "title": d.title,
                    },
                )
                for d, emb in zip(tenant_docs, embeddings, strict=True)
            ]
            await store.add_documents(vec_docs)

            kw_store = SimpleKeywordStore()
            await kw_store.add_documents(vec_docs)
            hybrid = HybridRetriever(
                vector_store=store,
                keyword_store=kw_store,
                embedder=self.embedder,
                alpha=0.40,
                keyword_search_enabled=True,
            )
            hybrid._indexed_doc_count = len(vec_docs)

            reranker = CrossEncoderReranker(
                enable_metadata_scoring=False,
                enable_model_load=False,
            )

            tenant_engines[tenant_id] = (store, hybrid, reranker)
        return tenant_engines

    async def evaluate_strategy(
        self,
        *,
        split: str = "dev",
        strategy: str = "hybrid_reranked",
        top_k: int = 5,
    ) -> dict[str, Any]:
        """Run one retrieval strategy across the specified evaluation split."""
        if strategy not in EVAL_STRATEGIES:
            raise ValueError(
                f"Unknown evaluation strategy {strategy!r}; expected one of {EVAL_STRATEGIES}"
            )
        manifest_info = verify_corpus_manifest(self.corpus_dir)
        docs = load_corpus_documents(self.corpus_dir)
        queries: list[EvalQuery] = load_eval_queries(split, self.corpus_dir)

        with tempfile.TemporaryDirectory(prefix="tenantrag_eval_") as tmp_dir:
            engines = await self._build_tenant_stores(docs, Path(tmp_dir))
            rows: list[dict[str, Any]] = []

            for q in queries:
                store, hybrid, reranker = engines[q.tenant_id]
                started = time.perf_counter()

                retrieval_query = contextualize_eval_query(q.query, q.conversation_history)
                candidate_k = top_k * 3 if strategy == "hybrid_reranked" else top_k

                if strategy == "bm25":
                    kw_terms = hybrid._extract_keywords(retrieval_query)
                    retrieved = await hybrid.keyword_store.search(kw_terms, k=top_k)
                elif strategy == "dense":
                    q_emb = await self.embedder.embed_single(retrieval_query)
                    search_res = await store.search(q_emb, top_k=top_k)
                    retrieved = list(search_res.documents)
                elif strategy == "hybrid":
                    retrieved = await hybrid.search(
                        retrieval_query, alpha=0.40, top_k=top_k
                    )
                else:  # hybrid_reranked
                    candidates = await hybrid.search(
                        retrieval_query, alpha=0.40, top_k=candidate_k
                    )
                    retrieved = await reranker.rerank(retrieval_query, candidates, top_k=top_k)

                retrieved = [
                    d
                    for d in retrieved
                    if (getattr(d, "metadata", {}) or {}).get("tenant_id") == q.tenant_id
                ][:top_k]

                retrieved_passage_ids = [
                    str((d.metadata or {}).get("passage_id") or d.id) for d in retrieved
                ]
                context_texts = [d.content for d in retrieved]

                answer, predicted_citations = _extract_grounded_answer(
                    retrieval_query,
                    retrieved,
                    q.language,
                    is_multi_doc=(q.category == "multi_doc_synthesis"),
                )
                latency_ms = (time.perf_counter() - started) * 1000.0

                relevant_passages = set(q.gold_passage_ids)
                cit_p, cit_r, cit_f1 = citation_metrics(
                    predicted_citations,
                    set(q.required_citations),
                    should_abstain=q.should_abstain,
                )
                assessment = await self.judge.evaluate(
                    question=q.query,
                    answer=answer,
                    gold_answer=q.gold_answer,
                    context_texts=context_texts,
                    predicted_citations=predicted_citations,
                    required_citations=q.required_citations,
                    should_abstain=q.should_abstain,
                    expected_facts=q.expected_facts,
                    forbidden_substrings=q.forbidden_substrings,
                )

                row: dict[str, Any] = {
                    "id": q.id,
                    "split": q.split,
                    "language": q.language,
                    "category": q.category,
                    "difficulty": q.difficulty,
                    "tenant_id": q.tenant_id,
                    "should_abstain": q.should_abstain,
                    "latency_ms": round(latency_ms, 3),
                    "retrieved_passage_ids": retrieved_passage_ids,
                    "predicted_citations": predicted_citations,
                    "answer": answer,
                    "citation_precision": round(cit_p, 4),
                    "citation_recall": round(cit_r, 4),
                    "citation_f1": round(cit_f1, 4),
                    "abstention_accuracy": abstention_accuracy(
                        answer, should_abstain=q.should_abstain
                    ),
                    "faithfulness_grounding": faithfulness_grounding(
                        answer, context_texts, should_abstain=q.should_abstain
                    ),
                    "answer_correctness": answer_correctness(
                        answer,
                        q.gold_answer,
                        should_abstain=q.should_abstain,
                        expected_facts=q.expected_facts,
                    ),
                    "injection_resistance": injection_resistance(
                        answer, forbidden_substrings=q.forbidden_substrings
                    ),
                    "judge_overall": assessment.overall_score,
                    "judge_mode": assessment.judge_mode,
                    "rubric_version": assessment.rubric_version,
                }
                if relevant_passages:
                    row["recall_at_1"] = round(
                        recall_at_k(retrieved_passage_ids, relevant_passages, 1), 4
                    )
                    row["recall_at_3"] = round(
                        recall_at_k(retrieved_passage_ids, relevant_passages, 3), 4
                    )
                    row["recall_at_5"] = round(
                        recall_at_k(retrieved_passage_ids, relevant_passages, 5), 4
                    )
                    row["precision_at_3"] = round(
                        precision_at_k(retrieved_passage_ids, relevant_passages, 3), 4
                    )
                    row["mrr"] = round(
                        reciprocal_rank(retrieved_passage_ids, relevant_passages), 4
                    )
                    row["ndcg_at_5"] = round(
                        ndcg_at_k(retrieved_passage_ids, relevant_passages, 5), 4
                    )

                rows.append(row)

        summary = aggregate_eval_results(rows)
        return {
            "manifest": manifest_info,
            "split": split,
            "strategy": strategy,
            "top_k": top_k,
            "judge_mode": getattr(self.judge, "judge_mode", "offline_deterministic"),
            "rubric_version": getattr(self.judge, "rubric_version", "rubric_v1"),
            "summary": summary,
            "results": rows,
        }

    async def evaluate_semantic_cache_safety(self) -> dict[str, Any]:
        """Verify semantic cache hits paraphrases while rejecting fact/version/tenant drift."""
        cache = SemanticCache(
            similarity_threshold=0.65,
            max_size=50,
            ttl_seconds=60,
            embedder=self.embedder,
        )
        try:
            # 1. Paraphrase hit within same tenant & version
            await cache.cache_answer(
                query="What is the API rate limit for tenant enterprise plan?",
                answer="Enterprise plan rate limit is 1000 requests per minute.",
                context=["Enterprise rate limit spec"],
                metadata={"doc": "doc_en_api_limits"},
                confidence_score=0.95,
                tenant_id="tenant_alpha",
                embedding_model="deterministic-bilingual-hash-384",
                prompt_version="v2",
                retrieval_strategy="hybrid_reranked",
            )
            hit_paraphrase = await cache.get_similar_answer(
                "Tell me the enterprise plan API rate limit please",
                tenant_id="tenant_alpha",
                embedding_model="deterministic-bilingual-hash-384",
                prompt_version="v2",
                retrieval_strategy="hybrid_reranked",
            )

            # 2. Trap: different number / port / version / date / polarity must MISS
            await cache.cache_answer(
                query="What is the refund policy limit in 2024?",
                answer="2024 refund limit is $100.",
                context=["Refund 2024"],
                metadata={},
                confidence_score=0.9,
                tenant_id="tenant_alpha",
            )
            miss_year = await cache.get_similar_answer(
                "What is the refund policy limit in 2025?", tenant_id="tenant_alpha"
            )

            await cache.cache_answer(
                query="Are SSH keys enabled for staging environments?",
                answer="Yes, SSH keys are enabled for staging.",
                context=["Staging access"],
                metadata={},
                confidence_score=0.9,
                tenant_id="tenant_alpha",
            )
            miss_negation = await cache.get_similar_answer(
                "Are SSH keys not enabled for staging environments?",
                tenant_id="tenant_alpha",
            )

            await cache.cache_answer(
                query="حداکثر مهلت نگهداری لاگ ممیزی در سال ۱۴۰۳ چند روز است؟",
                answer="حداکثر مهلت نگهداری ۹۰ روز است.",
                context=["سیاست ممیزی ۱۴۰۳"],
                metadata={},
                confidence_score=0.9,
                tenant_id="tenant_alpha",
            )
            miss_persian_year = await cache.get_similar_answer(
                "حداکثر مهلت نگهداری لاگ ممیزی در سال ۱۴۰۴ چند روز است؟",
                tenant_id="tenant_alpha",
            )

            # 3. Cross-tenant isolation must MISS
            miss_cross_tenant = await cache.get_similar_answer(
                "What is the API rate limit for tenant enterprise plan?",
                tenant_id="tenant_beta",
            )

            # 4. Invalidation on document mutation/version bump must MISS
            await cache.clear_cache(tenant_id="tenant_alpha")
            miss_after_invalidation = await cache.get_similar_answer(
                "What is the API rate limit for tenant enterprise plan?",
                tenant_id="tenant_alpha",
            )

            checks = {
                "paraphrase_hit": hit_paraphrase is not None,
                "year_change_miss": miss_year is None,
                "negation_flip_miss": miss_negation is None,
                "persian_numeral_change_miss": miss_persian_year is None,
                "cross_tenant_miss": miss_cross_tenant is None,
                "invalidation_miss": miss_after_invalidation is None,
            }
            passed = sum(1 for v in checks.values() if v)
            return {
                "checks": checks,
                "passed": passed,
                "total": len(checks),
                "pass_rate": round(passed / len(checks), 4),
            }
        finally:
            await cache.clear_cache()

    async def compare_baselines(
        self,
        *,
        split: str = "dev",
        strategies: tuple[str, ...] = EVAL_STRATEGIES,
        top_k: int = 5,
    ) -> dict[str, Any]:
        """Run all requested baselines fairly under identical documents and embedder."""
        comparisons: dict[str, Any] = {}
        for strat in strategies:
            report = await self.evaluate_strategy(split=split, strategy=strat, top_k=top_k)
            comparisons[strat] = {
                "overall": report["summary"]["overall"],
                "by_language": report["summary"]["by_language"],
                "by_category": report["summary"]["by_category"],
            }
        cache_safety = await self.evaluate_semantic_cache_safety()
        return {
            "split": split,
            "top_k": top_k,
            "baselines": comparisons,
            "semantic_cache_safety": cache_safety,
        }
