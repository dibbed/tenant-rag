"""
ترکیب جستجوی معنایی و کلیدواژه‌ای
"""

from __future__ import annotations

import asyncio
import contextlib
import math
import time
from collections import Counter
from dataclasses import replace
from typing import TYPE_CHECKING, TypedDict

from ragbot.configs.settings import settings
from ragbot.outputs.logger import logger
from ragbot.outputs.metrics import metrics_manager
from ragbot.rag.embeddings.validation import validate_embedding_batch
from ragbot.rag.exceptions import EmbeddingError, RetrievalError, VectorStoreError
from ragbot.rag.store.base import filter_tenant_candidates
from ragbot.rag.text_normalization import tokenize_for_search
from ragbot.utils.runtime_admission import RuntimeCapacityError

from .fusion import Candidate, fuse

if TYPE_CHECKING:
    from ragbot.rag.embeddings.base import Embedder
    from ragbot.rag.store.base import BaseVectorStore, VectorDocument


class _HybridScores(TypedDict):
    document: VectorDocument
    semantic_score: float
    keyword_score: float


def _build_search_terms(text: str) -> list[str]:
    """Tokenize text into unigrams plus adjacent bigrams with bilingual normalization."""
    words = tokenize_for_search(text, remove_stopwords=True, keep_negations=True)
    bigrams = [f"{words[i]} {words[i + 1]}" for i in range(len(words) - 1)]
    return list(dict.fromkeys(words + bigrams))


def _resolve_doc_id(doc: VectorDocument) -> str:
    """Resolve stable document identifier across metadata and top-level id."""
    explicit_id = getattr(doc, "id", None)
    if explicit_id:
        return str(explicit_id)
    meta = getattr(doc, "metadata", {}) or {}
    return f"{meta.get('source', '')}_{meta.get('chunk_id', '')}"


class KeywordIndexUnavailable(RetrievalError):
    """Only local optional lexical indexing failed; store reads succeeded."""


class HybridRetriever:
    """ترکیب جستجوی معنایی و کلیدواژه‌ای"""

    def __init__(
        self,
        vector_store: BaseVectorStore,
        keyword_store: SimpleKeywordStore | None = None,
        embedder: Embedder | None = None,
        alpha: float = 0.7,
        keyword_search_enabled: bool = True,
        tenant_id: str | None = None,
    ) -> None:
        """
        Initialize hybrid retriever

        Args:
            vector_store: ذخیره‌گاه برداری
            keyword_store: ذخیره‌گاه کلیدواژه‌ای (اختیاری)
            embedder: مدل جاسازی
        """
        self.vector_store = vector_store
        self.tenant_id = tenant_id
        self.keyword_store = keyword_store or self._create_keyword_store()
        self.embedder = embedder
        self.alpha = alpha
        self.keyword_search_enabled = keyword_search_enabled
        self._indexed_doc_count: int | None = None

    def invalidate_keyword_store(self) -> None:
        """Clear cached keyword index so subsequent searches re-sync from vector store."""
        self.keyword_store.clear()
        self._indexed_doc_count = None

    async def search(
        self,
        query: str,
        alpha: float | None = None,
        top_k: int = 20,
        min_hybrid_score: float = 0.0,
    ) -> list[VectorDocument]:
        """
        جستجوی ترکیبی با وزن‌دهی

        Args:
            query: پرسش کاربر
            alpha: وزن جستجوی معنایی (0-1) - اگر None باشد از تنظیمات کلاس استفاده می‌شود
            top_k: تعداد نتایج

        Returns:
            لیست اسناد مرتبط
        """
        started = time.monotonic()
        cfg = settings.advanced_retrieval
        if cfg.experimental_fusion != "legacy":
            if min_hybrid_score != 0:
                raise ValueError("Legacy hybrid score threshold is not valid for experimental fusion")
            return await self._experimental_search(query, top_k)

        # استفاده از alpha کلاس اگر پارامتر داده نشده باشد (و پویاسازی بر اساس طول پرسش)
        if alpha is None:
            alpha = getattr(
                getattr(settings, "retrieve", object()),
                "hybrid_default_alpha",
                self.alpha,
            )
        # تنظیم حداقل امتیاز از تنظیمات اگر مشخص نشده
        if not min_hybrid_score:
            with contextlib.suppress(Exception):
                min_hybrid_score = float(
                    getattr(
                        getattr(settings, "retrieve", object()), "min_hybrid_score", 0.0
                    )
                )
        try:
            q_len = len((query or "").split())
            if q_len <= 3:
                alpha = max(0.0, min(1.0, alpha - 0.2))  # وزن بیشتر به keyword
            elif q_len >= 15:
                alpha = max(0.0, min(1.0, alpha + 0.1))  # وزن بیشتر به semantic
        except Exception:
            pass

        # جستجوی معنایی
        semantic_results = filter_tenant_candidates(
            await self._semantic_search(query, top_k), self.tenant_id
        )

        # جستجوی کلیدواژه‌ای (اگر فعال باشد)
        if self.keyword_search_enabled:
            try:
                keyword_results = filter_tenant_candidates(
                    await self._keyword_search(query, top_k), self.tenant_id
                )
            except KeywordIndexUnavailable:
                # A local optional index failure may degrade to actual dense
                # results. Never reinterpret a storage/authority failure as this.
                logger.warning("Keyword index unavailable; using dense results")
                metrics_manager.record_query_processing(
                    "hybrid_search", "partial_success",
                    retrieval_duration=time.monotonic() - started,
                )
                degraded = []
                for doc in semantic_results[:top_k]:
                    metadata = dict(doc.metadata or {})
                    metadata["hybrid_breakdown"] = {
                        "degraded_reason": "keyword_index_unavailable",
                        "final_hybrid_score": doc.score,
                    }
                    degraded.append(replace(doc, metadata=metadata))
                return degraded
        else:
            keyword_results = []

        # ثبت لاگ تشخیصی
        with contextlib.suppress(Exception):
            logger.debug(
                "Hybrid search breakdown",
                alpha=alpha,
                top_k=top_k,
                semantic_count=len(semantic_results),
                keyword_enabled=self.keyword_search_enabled,
                keyword_count=len(keyword_results),
            )

        # ترکیب نتایج
        combined_results = await self._combine_results(
            semantic_results, keyword_results, alpha
        )

        # فیلتر حداقل امتیاز ترکیبی (اختیاری)
        if min_hybrid_score > 0:
            with contextlib.suppress(Exception):
                combined_results = [
                    d
                    for d in combined_results
                    if float(
                        (d.metadata.get("hybrid_breakdown") or {}).get(
                            "final_hybrid_score", 0.0
                        )
                    )
                    >= min_hybrid_score
                ]

        final = combined_results[:top_k]
        # متریک ساده
        with contextlib.suppress(Exception):
            metrics_manager.record_query_processing(
                "hybrid_search",
                "success",
                retrieval_duration=time.monotonic() - started,
            )
        return final

    def _scope_candidates(self, documents: list[VectorDocument]) -> list[VectorDocument]:
        scoped = filter_tenant_candidates(documents, self.tenant_id)
        if self.tenant_id is not None and settings.advanced_retrieval.experimental_fusion != "legacy":
            # The opt-in policy requires explicit ownership, not just partition membership.
            scoped = [d for d in scoped if d.metadata.get("tenant_id") == self.tenant_id]
        return scoped

    async def _experimental_search(self, query: str, top_k: int) -> list[VectorDocument]:
        """Fixed-window rank fusion; no legacy length-based weighting or score threshold."""
        cfg = settings.advanced_retrieval
        window = cfg.experimental_candidate_window
        dense = self._scope_candidates((await self._semantic_search(query, window))[:window])
        sparse = self._scope_candidates((await self._keyword_search(query, window))[:window]) if self.keyword_search_enabled else []
        tenant = self.tenant_id or "__global__"
        documents: dict[str, VectorDocument] = {}
        for d in dense + sparse:
            prior = documents.get(d.id)
            if prior is not None and prior.content != d.content:
                raise ValueError("Conflicting document content for the same candidate ID")
            documents.setdefault(d.id, d)

        ranking = fuse(
            [Candidate(tenant, d.id, float(d.metadata.get("bm25_score", 0.0))) for d in sparse],
            [Candidate(tenant, d.id, float(d.score if d.score is not None else 0.0)) for d in dense],
            tenant=tenant, method=cfg.experimental_fusion,
            sparse_weight=cfg.experimental_sparse_weight, normalization=cfg.experimental_normalization,
            rank_constant=cfg.experimental_rank_constant,
        )
        results = []
        for candidate in ranking[:top_k]:
            source = documents[candidate.passage_id]
            # RRF's native scale is 0..2/(k+1); preserve native score separately.
            score = candidate.score * (cfg.experimental_rank_constant + 1) / 2 if cfg.experimental_fusion == "rrf" else candidate.score
            metadata = dict(source.metadata)
            metadata["hybrid_breakdown"] = {
                "fusion_method": cfg.experimental_fusion,
                "candidate_window": window,
                "raw_fusion_score": candidate.score,
                "final_hybrid_score": score,
            }
            results.append(replace(source, metadata=metadata, score=score))
        return results

    async def _semantic_search(self, query: str, top_k: int) -> list[VectorDocument]:
        """جستجوی معنایی"""
        if not self.embedder:
            raise EmbeddingError("Semantic search embedder unavailable")

        # تولید جاسازی پرسش
        async with asyncio.timeout(60.0):
            query_embedding = await self.embedder.embed_texts([query])
        validate_embedding_batch(query_embedding, 1)

        # جستجو در ذخیره‌گاه برداری (duck-typing امن)
        result = await self.vector_store.search(query_embedding[0], top_k=top_k)
        documents: list[VectorDocument] = result.documents
        return documents

    async def _keyword_search(self, query: str, top_k: int) -> list[VectorDocument]:
        """جستجوی کلیدواژه‌ای با همگام‌سازی خودکار تغییرات مخزن"""
        keywords = self._extract_keywords(query)
        if not keywords:
            return []

        current_count: int | None = None
        count_fn = getattr(self.vector_store, "count", None)
        if callable(count_fn):
            try:
                raw_count = count_fn()
                if hasattr(raw_count, "__await__"):
                    raw_count = await raw_count
                current_count = int(raw_count)
            except NotImplementedError:
                # Count is an optional freshness optimization.
                pass
            except (VectorStoreError, RuntimeCapacityError, TimeoutError):
                raise
            except Exception as error:
                raise RetrievalError("Keyword corpus count failed",
                                     details=type(error).__name__) from None

        if not self.keyword_store.documents or (
            current_count is not None
            and self._indexed_doc_count is not None
            and current_count != self._indexed_doc_count
        ):
            self.invalidate_keyword_store()
            await self._populate_keyword_store(limit=5000)
        try:
            return await self.keyword_store.search(keywords, k=top_k)
        except (VectorStoreError, RuntimeCapacityError, TimeoutError):
            raise
        except Exception as error:
            self.invalidate_keyword_store()
            raise KeywordIndexUnavailable("Local keyword search failed",
                                          details=type(error).__name__) from None

    async def _populate_keyword_store(self, limit: int = 5000) -> None:
        """Read the scoped corpus before touching the optional local index."""
        try:
            if hasattr(self.vector_store, "get_all_documents"):
                documents = await self.vector_store.get_all_documents()
            elif self.embedder:
                async with asyncio.timeout(60.0):
                    query_embedding = await self.embedder.embed_texts(["document text content"])
                validate_embedding_batch(query_embedding, 1)
                search_result = await self.vector_store.search(
                    query_embedding[0], top_k=min(1000, limit)
                )
                documents = search_result.documents
            else:
                raise EmbeddingError("Keyword corpus embedder unavailable")
        except (VectorStoreError, RuntimeCapacityError, TimeoutError, EmbeddingError):
            raise
        except Exception as error:
            raise RetrievalError("Keyword corpus read failed",
                                 details=type(error).__name__) from None
        try:
            await self.keyword_store.add_documents(
                self._scope_candidates(list(documents))[:limit]
            )
            self._indexed_doc_count = len(self.keyword_store.documents)
        except (VectorStoreError, RuntimeCapacityError, TimeoutError):
            self.invalidate_keyword_store()
            raise
        except Exception as error:
            self.invalidate_keyword_store()
            raise KeywordIndexUnavailable("Local keyword index build failed",
                                          details=type(error).__name__) from None

    async def _combine_results(
        self,
        semantic_results: list[VectorDocument],
        keyword_results: list[VectorDocument],
        alpha: float,
    ) -> list[VectorDocument]:
        """ترکیب نتایج جستجو با Reciprocal Rank Fusion و امتیاز پایه نرمال‌سازی‌شده"""
        semantic_results = filter_tenant_candidates(semantic_results, self.tenant_id)
        keyword_results = filter_tenant_candidates(keyword_results, self.tenant_id)
        doc_scores: dict[str, _HybridScores] = {}
        rrf_k = 60.0

        for i, doc in enumerate(semantic_results):
            doc_id = self._get_doc_id(doc)
            rrf_sig = 1.0 / (rrf_k + i + 1)
            raw_sem = max(0.0, min(1.0, float(getattr(doc, "score", 0.0) or 0.0)))
            sem_score = 0.45 * raw_sem + 0.55 * (rrf_sig * (rrf_k + 1))
            doc_scores[doc_id] = {
                "document": doc,
                "semantic_score": sem_score,
                "keyword_score": 0.0,
            }

        kw_raw = [
            float(
                ((getattr(d, "metadata", {}) or {}).get("bm25_score"))
                or (1.0 / (rrf_k + idx + 1)) * (rrf_k + 1)
            )
            for idx, d in enumerate(keyword_results)
        ]
        kw_hi = max(kw_raw) if kw_raw else 1.0
        for i, doc in enumerate(keyword_results):
            doc_id = self._get_doc_id(doc)
            rrf_sig = (1.0 / (rrf_k + i + 1)) * (rrf_k + 1)
            bm25_norm = (kw_raw[i] / kw_hi) if kw_hi > 0 else 0.0
            kw_score = 0.70 * bm25_norm + 0.30 * rrf_sig
            if doc_id in doc_scores:
                doc_scores[doc_id]["keyword_score"] = kw_score
            else:
                doc_scores[doc_id] = {
                    "document": doc,
                    "semantic_score": 0.0,
                    "keyword_score": kw_score,
                }

        final_results: list[tuple[VectorDocument, float]] = []
        for scores in doc_scores.values():
            sem = scores["semantic_score"]
            key = scores["keyword_score"]
            # Give a consensus bonus when both dense & lexical retrievers surface the document
            consensus = 0.12 if (sem > 0.0 and key > 0.0) else 0.0
            final_score = alpha * sem + (1 - alpha) * key + consensus
            doc = scores["document"]
            try:
                md = getattr(doc, "metadata", {}) or {}
                md.setdefault("hybrid_breakdown", {})
                md["hybrid_breakdown"].update(
                    {
                        "alpha_used": alpha,
                        "semantic_score_norm": round(sem, 4),
                        "keyword_score_norm": round(key, 4),
                        "final_hybrid_score": round(final_score, 4),
                    }
                )
                doc.metadata = md
                if hasattr(doc, "score"):
                    doc.score = round(final_score, 6)
            except Exception:
                pass

            final_results.append((doc, final_score))

        final_results.sort(key=lambda x: x[1], reverse=True)
        return [doc for doc, _ in final_results]

    def _extract_keywords(self, query: str) -> list[str]:
        """استخراج کلیدواژه‌ها از پرسش با نرمال‌سازی دوزبانه و bigram"""
        return _build_search_terms(query)

    def _get_doc_id(self, doc: VectorDocument) -> str:
        """دریافت شناسه یکتای سند"""
        return _resolve_doc_id(doc)

    def _create_keyword_store(self) -> SimpleKeywordStore:
        """ایجاد ذخیره‌گاه کلیدواژه‌ای BM25"""
        return SimpleKeywordStore()


class SimpleKeywordStore:
    """ذخیره‌گاه کلیدواژه‌ای مبتنی بر BM25 با پشتیبانی از فارسی و انگلیسی"""

    def __init__(self, k1: float = 1.5, b: float = 0.75) -> None:
        self.k1 = k1
        self.b = b
        self.keyword_index: dict[str, list[str]] = {}
        self.documents: dict[str, VectorDocument] = {}
        self._doc_term_freqs: dict[str, Counter[str]] = {}
        self._doc_lengths: dict[str, int] = {}

    def clear(self) -> None:
        """Reset all indexed keyword state."""
        self.keyword_index.clear()
        self.documents.clear()
        self._doc_term_freqs.clear()
        self._doc_lengths.clear()

    async def add_documents(self, documents: list[VectorDocument]) -> None:
        """اضافه کردن اسناد به فهرست کلیدواژه‌ای BM25"""
        for doc in documents:
            doc_id = self._get_doc_id(doc)
            self.documents[doc_id] = doc

            words = tokenize_for_search(doc.content, remove_stopwords=True, keep_negations=True)
            bigrams = [f"{words[i]} {words[i + 1]}" for i in range(len(words) - 1)]
            terms = words + bigrams

            tf = Counter(terms)
            self._doc_term_freqs[doc_id] = tf
            self._doc_lengths[doc_id] = max(len(words), 1)

            for keyword in tf:
                if keyword not in self.keyword_index:
                    self.keyword_index[keyword] = []
                if doc_id not in self.keyword_index[keyword]:
                    self.keyword_index[keyword].append(doc_id)

    async def search(self, keywords: list[str], k: int = 10) -> list[VectorDocument]:
        """جستجو و رتبه‌بندی با BM25"""
        num_docs = len(self.documents)
        if num_docs == 0 or not keywords:
            return []

        avg_dl = sum(self._doc_lengths.values()) / max(num_docs, 1)
        doc_scores: dict[str, float] = {}

        for keyword in dict.fromkeys(keywords):
            postings = self.keyword_index.get(keyword)
            if not postings:
                continue
            df = len(postings)
            idf = math.log(1.0 + (num_docs - df + 0.5) / (df + 0.5))
            # Boost exact bigram phrase matches subtly over single tokens
            weight = 1.35 if " " in keyword else 1.0

            for doc_id in postings:
                tf = self._doc_term_freqs[doc_id].get(keyword, 0)
                if tf <= 0:
                    continue
                dl = self._doc_lengths.get(doc_id, 1)
                denom = tf + self.k1 * (1.0 - self.b + self.b * (dl / max(avg_dl, 1.0)))
                bm25 = weight * idf * (tf * (self.k1 + 1.0)) / max(denom, 1e-9)
                doc_scores[doc_id] = doc_scores.get(doc_id, 0.0) + bm25

        sorted_docs = sorted(doc_scores.items(), key=lambda x: x[1], reverse=True)

        results: list[VectorDocument] = []
        for doc_id, score in sorted_docs[:k]:
            doc = self.documents.get(doc_id)
            if doc is not None:
                with contextlib.suppress(Exception):
                    md = getattr(doc, "metadata", {}) or {}
                    md["bm25_score"] = round(float(score), 6)
                    doc.metadata = md
                results.append(doc)

        return results

    def _extract_keywords(self, text: str) -> list[str]:
        """استخراج کلیدواژه‌ها از متن با نرمال‌سازی یونیکد/فارسی"""
        return _build_search_terms(text)

    def _get_doc_id(self, doc: VectorDocument) -> str:
        """دریافت شناسه یکتای سند"""
        return _resolve_doc_id(doc)
