"""
ترکیب تمام قابلیت‌های جستجوی پیشرفته
"""

import asyncio
import hashlib
import json
import time
from collections.abc import Callable
from typing import Any

import numpy as np

from ragbot.configs.settings import settings
from ragbot.outputs.logger import logger
from ragbot.outputs.metrics import metrics_manager
from ragbot.rag.embeddings.base import BaseEmbedder
from ragbot.rag.embeddings.validation import validate_embedding_batch
from ragbot.rag.exceptions import (
    EmbeddingError,
    RetrievalError,
    TenantStorageError,
    VectorStoreError,
)
from ragbot.rag.store.base import (
    BaseVectorStore,
    VectorDocument,
    filter_tenant_candidates,
)
from ragbot.utils.runtime_admission import RuntimeCapacityError

from .hybrid_search import HybridRetriever
from .query_expansion import QueryExpander
from .reranker import CrossEncoderReranker


class AdvancedRetriever:
    """ترکیب تمام قابلیت‌های جستجوی پیشرفته"""

    def __init__(
        self,
        vector_store: BaseVectorStore,
        embedder: BaseEmbedder | None = None,
        enable_reranking: bool | None = None,
        enable_hybrid: bool | None = None,
        enable_expansion: bool | None = None,
        reranker_model: str | None = None,
        reranker_threshold: float | None = None,
        expansion_type: str | None = None,
        hybrid_alpha: float | None = None,
        keyword_search_enabled: bool | None = None,
        confidence_threshold: float | None = None,
        max_expanded_queries: int | None = None,
        initial_search_multiplier: int | None = None,
        tenant_id: str | None = None,
        **kwargs: Any,
    ) -> None:
        """
        Initialize advanced retriever with settings integration

        Args:
            vector_store: ذخیره‌گاه برداری
            embedder: مدل جاسازی
            enable_reranking: فعال‌سازی رتبه‌بندی مجدد (از settings خوانده می‌شود)
            enable_hybrid: فعال‌سازی جستجوی ترکیبی (از settings خوانده می‌شود)
            enable_expansion: فعال‌سازی گسترش پرسش (از settings خوانده می‌شود)
            **kwargs: سایر تنظیمات
        """
        self.vector_store = vector_store
        self.tenant_id = tenant_id
        self.embedder = embedder

        # خواندن تنظیمات از settings با fallback به مقادیر پیش‌فرض
        adv_settings = getattr(settings, "advanced_retrieval", object())

        self.enable_reranking = (
            enable_reranking
            if enable_reranking is not None
            else getattr(adv_settings, "enable_reranking", True)
        )
        self.enable_hybrid = (
            enable_hybrid
            if enable_hybrid is not None
            else getattr(adv_settings, "enable_hybrid", True)
        )
        self.enable_expansion = (
            enable_expansion
            if enable_expansion is not None
            else getattr(adv_settings, "enable_expansion", True)
        )

        self.reranker_model = reranker_model or getattr(
            adv_settings, "reranker_model", "cross-encoder/ms-marco-MiniLM-L-6-v2"
        )
        self.reranker_threshold = (
            reranker_threshold
            if reranker_threshold is not None
            else getattr(adv_settings, "reranker_threshold", 0.7)
        )
        self.expansion_type: str = str(
            expansion_type or getattr(adv_settings, "expansion_type", "synonym")
        )
        self.hybrid_alpha = (
            hybrid_alpha
            if hybrid_alpha is not None
            else getattr(adv_settings, "hybrid_alpha", 0.7)
        )
        self.keyword_search_enabled = (
            keyword_search_enabled
            if keyword_search_enabled is not None
            else getattr(adv_settings, "keyword_search_enabled", True)
        )
        self.confidence_threshold = (
            confidence_threshold
            if confidence_threshold is not None
            else getattr(adv_settings, "confidence_threshold", 0.5)
        )
        self.max_expanded_queries = (
            max_expanded_queries
            if max_expanded_queries is not None
            else getattr(adv_settings, "max_expanded_queries", 3)
        )
        self.initial_search_multiplier = (
            initial_search_multiplier
            if initial_search_multiplier is not None
            else getattr(adv_settings, "initial_search_multiplier", 2)
        )

        # تنظیمات اضافی
        self.rerank_timeout = getattr(adv_settings, "rerank_timeout", 30.0)
        self.expansion_timeout = getattr(adv_settings, "expansion_timeout", 10.0)
        self.min_hybrid_score = getattr(adv_settings, "min_hybrid_score", 0.0)
        self.enable_content_dedup = getattr(adv_settings, "enable_content_dedup", True)
        self.content_dedup_threshold = getattr(
            adv_settings, "content_dedup_threshold", 0.95
        )

        # Initialize components
        self.reranker = (
            CrossEncoderReranker(
                model_name=self.reranker_model,
                threshold=self.reranker_threshold,
                lazy_model_load=True,
                enable_metadata_scoring=getattr(
                    adv_settings, "enable_metadata_scoring", True
                ),
            )
            if self.enable_reranking
            else None
        )
        self.hybrid_retriever = (
            HybridRetriever(
                vector_store,
                embedder=embedder,
                alpha=self.hybrid_alpha,
                keyword_search_enabled=self.keyword_search_enabled,
                tenant_id=self.tenant_id,
            )
            if self.enable_hybrid
            else None
        )
        self.query_expander = (
            QueryExpander(max_expanded_queries=self.max_expanded_queries, lazy_model_load=True)
            if self.enable_expansion
            else None
        )

        # Cache برای expanded queries
        self._query_cache: dict[str, list[str]] = {}
        self._cache_max_size = getattr(adv_settings, "query_cache_size", 100)

        logger.info(
            "Advanced retriever initialized",
            enable_reranking=self.enable_reranking,
            enable_hybrid=self.enable_hybrid,
            enable_expansion=self.enable_expansion,
            reranker_model=self.reranker_model,
            hybrid_alpha=self.hybrid_alpha,
        )

    def _expansion_cache_key(self, query: str) -> str:
        """Scope the retriever's local expansion cache to its actual profile."""
        assert self.query_expander is not None
        identity = [
            self.tenant_id, self.max_expanded_queries,
            self.query_expander.cache_identity(query, self.expansion_type),
        ]
        return hashlib.sha256(
            json.dumps(identity, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        ).hexdigest()

    async def retrieve(
        self,
        query: str,
        top_k: int = 4,
        use_reranking: bool | None = None,
        use_hybrid: bool | None = None,
        use_expansion: bool | None = None,
        *,
        revision_guard: Callable[[], None] | None = None,
        **kwargs: Any,
    ) -> list[VectorDocument]:
        """
        جستجوی پیشرفته با تمام قابلیت‌ها و مدیریت خطای بهبود یافته

        Args:
            query: پرسش کاربر
            top_k: تعداد نتایج نهایی
            use_reranking: استفاده از رتبه‌بندی مجدد (از تنظیمات خوانده می‌شود)
            use_hybrid: استفاده از جستجوی ترکیبی (از تنظیمات خوانده می‌شود)
            use_expansion: استفاده از گسترش پرسش (از تنظیمات خوانده می‌شود)
            **kwargs: سایر تنظیمات

        Returns:
            لیست اسناد مرتبط

        Raises:
            RetrievalError: اگر جستجو با خطا مواجه شود
        """
        if not isinstance(query, str) or not query.strip():
            raise ValueError("Query is empty")

        start_time = time.time()
        retrieval_metadata: dict[str, Any] = {
            "query": query,
            "top_k": top_k,
            "stages": {},
            "errors": [],
            "performance": {},
        }

        try:
            # استفاده از تنظیمات کلاس اگر پارامتر داده نشده باشد
            use_reranking = (
                use_reranking if use_reranking is not None else self.enable_reranking
            )
            use_hybrid = use_hybrid if use_hybrid is not None else self.enable_hybrid
            use_expansion = (
                use_expansion if use_expansion is not None else self.enable_expansion
            )

            # مرحله 1: گسترش پرسش (اختیاری) با timeout و cache
            expanded_queries = [query]
            expansion_start = time.time()

            if use_expansion and self.query_expander:
                try:
                    cache_key = self._expansion_cache_key(query)
                    while len(self._query_cache) > max(0, self._cache_max_size):
                        self._query_cache.pop(next(iter(self._query_cache)))
                    if self._cache_max_size > 0 and cache_key in self._query_cache:
                        expanded_queries = list(self._query_cache[cache_key])
                        retrieval_metadata["stages"]["expansion"] = "cached"
                    else:
                        # Timeout برای expansion
                        expanded = await asyncio.wait_for(
                            self.query_expander.expand_query(
                                query, expansion_type=self.expansion_type
                            ),
                            timeout=self.expansion_timeout,
                        )

                        if expanded:
                            expanded_queries = list(dict.fromkeys([query, *expanded]))[
                                : self.max_expanded_queries + 1
                            ]
                            # An unexpanded fallback is not a cacheable success.
                            if (
                                self._cache_max_size > 0
                                and len(expanded_queries) > 1
                                and cache_key == self._expansion_cache_key(query)
                            ):
                                while len(self._query_cache) >= self._cache_max_size:
                                    self._query_cache.pop(next(iter(self._query_cache)))
                                self._query_cache[cache_key] = list(expanded_queries)

                        retrieval_metadata["stages"]["expansion"] = "success"
                        retrieval_metadata["performance"]["expansion_duration"] = (
                            time.time() - expansion_start
                        )

                except TimeoutError:
                    logger.warning(
                        f"Query expansion timeout after {self.expansion_timeout}s"
                    )
                    retrieval_metadata["errors"].append("expansion_timeout")
                    retrieval_metadata["stages"]["expansion"] = "timeout"
                except Exception as e:
                    logger.warning("Query expansion failed", error_type=type(e).__name__)
                    retrieval_metadata["errors"].append(f"expansion_error: {type(e).__name__}")
                    retrieval_metadata["stages"]["expansion"] = "failed"
            else:
                retrieval_metadata["stages"]["expansion"] = "disabled"

            # مرحله 2: جستجوی اولیه (برای همه پرسش‌های گسترش‌یافته) و ادغام
            search_start = time.time()
            merged: list[VectorDocument] = []
            seen_ids: set[str] = set()
            seen_contents: set[str] | None = (
                set() if self.enable_content_dedup else None
            )

            successful_searches = 0
            for q in expanded_queries:
                if revision_guard is not None:
                    revision_guard()
                try:
                    if use_hybrid and self.hybrid_retriever:
                        results = await self.hybrid_retriever.search(
                            q,
                            top_k=top_k * self.initial_search_multiplier,
                            min_hybrid_score=self.min_hybrid_score,
                        )
                    else:
                        results = await self._basic_search(
                            q, top_k * self.initial_search_multiplier
                        )

                    successful_searches += 1
                    for doc in filter_tenant_candidates(results or [], self.tenant_id):
                        if (
                            ((doc.metadata or {}).get("hybrid_breakdown") or {}).get("degraded_reason")
                            and "keyword_index_unavailable" not in retrieval_metadata["errors"]
                        ):
                            retrieval_metadata["errors"].append("keyword_index_unavailable")
                        doc_id = getattr(doc, "id", None)

                        # Deduplication بر اساس ID
                        if doc_id and doc_id in seen_ids:
                            continue

                        # Deduplication بر اساس محتوا (اختیاری)
                        if seen_contents is not None:
                            if doc.content in seen_contents:
                                continue
                            seen_contents.add(doc.content)

                        if doc_id:
                            seen_ids.add(doc_id)
                        merged.append(doc)

                except (VectorStoreError, RuntimeCapacityError, EmbeddingError, TimeoutError):
                    raise
                except Exception as e:
                    logger.warning("Search failed", error_type=type(e).__name__, query_length=len(q))
                    retrieval_metadata["errors"].append(f"search_error: {type(e).__name__}")

            if revision_guard is not None:
                revision_guard()
            if successful_searches == 0:
                raise RetrievalError("All retrieval attempts failed")
            initial_results = merged
            retrieval_metadata["stages"]["search"] = (
                "success" if successful_searches == len(expanded_queries) else "partial"
            )
            retrieval_metadata["performance"]["search_duration"] = (
                time.time() - search_start
            )
            retrieval_metadata["performance"]["initial_results_count"] = len(
                initial_results
            )

            # مرحله 3: رتبه‌بندی مجدد (اختیاری) با timeout
            if use_reranking and self.reranker and initial_results:
                rerank_start = time.time()
                try:
                    # Timeout برای reranking
                    async with asyncio.timeout(self.rerank_timeout):
                        if revision_guard is not None:
                            revision_guard()
                        final_results = await self.reranker.rerank_with_metadata(
                            query, initial_results, metadata_weight=0.25
                        )
                    if top_k:
                        final_results = final_results[:top_k]
                    retrieval_metadata["stages"]["reranking"] = "success_with_metadata"

                except TimeoutError:
                    logger.warning(f"Reranking timeout after {self.rerank_timeout}s")
                    retrieval_metadata["errors"].append("rerank_timeout")
                    retrieval_metadata["stages"]["reranking"] = "timeout"
                    final_results = initial_results[:top_k]

                except TenantStorageError:
                    raise
                except Exception as e:
                    logger.warning(
                        "Rerank with metadata failed, trying basic rerank", error_type=type(e).__name__
                    )
                    try:
                        async with asyncio.timeout(self.rerank_timeout):
                            if revision_guard is not None:
                                revision_guard()
                            final_results = await self.reranker.rerank(query, initial_results, top_k)
                        retrieval_metadata["stages"]["reranking"] = "success_basic"
                    except TenantStorageError:
                        raise
                    except Exception as e2:
                        logger.warning("Basic rerank also failed", error_type=type(e2).__name__)
                        retrieval_metadata["errors"].append(f"rerank_error: {type(e2).__name__}")
                        retrieval_metadata["stages"]["reranking"] = "failed"
                        final_results = initial_results[:top_k]

                retrieval_metadata["performance"]["rerank_duration"] = (
                    time.time() - rerank_start
                )
            else:
                final_results = initial_results[:top_k]
                retrieval_metadata["stages"]["reranking"] = "disabled"

            # محاسبه زمان کل
            total_duration = time.time() - start_time
            retrieval_metadata["performance"]["total_duration"] = total_duration

            # لاگ تشخیصی نتایج
            logger.info(
                "Advanced retrieval completed",
                query_length=len(query),
                expanded_queries_count=len(expanded_queries),
                initial_results_count=len(initial_results),
                final_results_count=len(final_results),
                total_duration=total_duration,
                stages=retrieval_metadata["stages"],
                errors_count=len(retrieval_metadata["errors"]),
            )

            # ثبت متریک
            try:
                metrics_manager.record_query_processing(
                    "advanced_retrieval",
                    "success"
                    if not retrieval_metadata["errors"]
                    else "partial_success",
                    retrieval_duration=total_duration,
                )

                # ثبت متریک‌های پیشرفته بازیابی
                self._record_advanced_metrics(
                    query,
                    expanded_queries,
                    initial_results,
                    final_results,
                    retrieval_metadata,
                    total_duration,
                )

            except Exception as e:
                logger.warning(f"Failed to record metrics: {e}")

            # افزودن متادیتای تصمیم‌گیری به هر سند
            for doc in final_results:
                if isinstance(doc, VectorDocument):
                    md = getattr(doc, "metadata", {}) or {}
                    md.setdefault("advanced_retrieval", {})
                    md["advanced_retrieval"].update(
                        {
                            "query_expanded": len(expanded_queries) > 1,
                            "expansion_type": self.expansion_type
                            if use_expansion
                            else None,
                            "hybrid_search_used": use_hybrid,
                            "reranking_used": use_reranking,
                            "reranking_stage": retrieval_metadata["stages"].get(
                                "reranking"
                            ),
                            "total_duration": total_duration,
                        }
                    )
                    doc.metadata = md

            return final_results

        except (VectorStoreError, RuntimeCapacityError, EmbeddingError, RetrievalError, TimeoutError):
            raise
        except Exception as e:
            metrics_manager.record_error("advanced_retrieval", "retriever")
            logger.error("Advanced retrieval failed", error_type=type(e).__name__, query_length=len(query))
            raise RetrievalError(
                "Failed to retrieve documents", details=type(e).__name__
            ) from e

    async def _basic_search(self, query: str, top_k: int) -> list[VectorDocument]:
        """جستجوی پایه"""
        if not self.embedder:
            raise EmbeddingError("Retrieval embedder unavailable")

        # تولید جاسازی پرسش
        async with asyncio.timeout(60.0):
            query_embedding = await self.embedder.embed_texts([query])
        validate_embedding_batch(query_embedding, 1)

        # جستجو در ذخیره‌گاه برداری
        search_result = await self.vector_store.search(query_embedding[0], top_k=top_k)
        results = search_result.documents if hasattr(search_result, "documents") else []

        return results

    async def retrieve_with_confidence(
        self, query: str, top_k: int = 4, **kwargs: Any
    ) -> dict[str, Any]:
        """
        جستجو با امتیاز اطمینان بهبود یافته

        Args:
            query: پرسش کاربر
            top_k: تعداد نتایج
            **kwargs: سایر تنظیمات

        Returns:
            نتایج با امتیاز اطمینان و متادیتای کامل
        """
        start_time = time.time()

        # جستجوی پیشرفته
        results = await self.retrieve(query, top_k, **kwargs)

        # محاسبه امتیاز اطمینان با batch processing
        confidence_scores = await self._calculate_confidence_scores_batch(
            query, results
        )

        # فیلتر بر اساس threshold
        filtered_results = []
        filtered_scores = []
        for result, score in zip(results, confidence_scores, strict=False):
            if score >= self.confidence_threshold:
                filtered_results.append(result)
                filtered_scores.append(score)
                # افزودن confidence score به متادیتا
                if isinstance(result, VectorDocument):
                    md = getattr(result, "metadata", {}) or {}
                    md.setdefault("confidence", {})
                    md["confidence"].update(
                        {
                            "score": score,
                            "threshold": self.confidence_threshold,
                            "passed": score >= self.confidence_threshold,
                        }
                    )
                    result.metadata = md

        total_duration = time.time() - start_time

        logger.info(
            "Confidence-based retrieval completed",
            query_length=len(query),
            total_results=len(results),
            filtered_results=len(filtered_results),
            average_confidence=sum(confidence_scores) / len(confidence_scores)
            if confidence_scores
            else 0,
            threshold=self.confidence_threshold,
            duration=total_duration,
        )

        return {
            "results": filtered_results,
            "confidence_scores": filtered_scores,
            "average_confidence": sum(filtered_scores) / len(filtered_scores)
            if filtered_scores
            else 0,
            "total_results": len(results),
            "filtered_count": len(filtered_results),
            "threshold": self.confidence_threshold,
            "duration": total_duration,
        }

    async def _calculate_confidence_scores_batch(
        self, query: str, results: list[VectorDocument]
    ) -> list[float]:
        """Return observed cosine scores, never fabricated fallback values."""
        if not results:
            return []
        if not self.embedder:
            raise EmbeddingError("Confidence embedder unavailable")
        try:
            async with asyncio.timeout(60.0):
                query_embedding = await self.embedder.embed_texts([query])
                validate_embedding_batch(query_embedding, 1)
                doc_embeddings = await self.embedder.embed_texts([doc.content for doc in results])
                validate_embedding_batch(doc_embeddings, len(results))
            if len(doc_embeddings[0]) != len(query_embedding[0]):
                raise EmbeddingError("Confidence embedding dimension mismatch")
            return [self._cosine_similarity(query_embedding[0], vector) for vector in doc_embeddings]
        except (EmbeddingError, RuntimeCapacityError, TimeoutError):
            raise
        except Exception as error:
            raise EmbeddingError("Confidence embedding failed", details=type(error).__name__) from None

    async def _calculate_confidence_scores_fallback(
        self, query: str, results: list[VectorDocument]
    ) -> list[float]:
        """Compatibility entry point; no fabricated scores or blind retries."""
        return await self._calculate_confidence_scores_batch(query, results)

    def _cosine_similarity(self, vec1: list[float], vec2: list[float]) -> float:
        """محاسبه شباهت کسینوسی با numpy"""
        try:
            arr1 = np.asarray(vec1, dtype=float)
            arr2 = np.asarray(vec2, dtype=float)

            dot_product = np.dot(arr1, arr2)
            norm1 = np.linalg.norm(arr1)
            norm2 = np.linalg.norm(arr2)

            if norm1 == 0 or norm2 == 0:
                return 0.0

            return float(dot_product / (norm1 * norm2))
        except Exception:
            return 0.0

    def get_retriever_info(self) -> dict[str, Any]:
        """دریافت اطلاعات تنظیمات retriever"""
        return {
            "enable_reranking": self.enable_reranking,
            "enable_hybrid": self.enable_hybrid,
            "enable_expansion": self.enable_expansion,
            "reranker_model": self.reranker_model,
            "reranker_threshold": self.reranker_threshold,
            "expansion_type": self.expansion_type,
            "hybrid_alpha": self.hybrid_alpha,
            "confidence_threshold": self.confidence_threshold,
            "max_expanded_queries": self.max_expanded_queries,
            "initial_search_multiplier": self.initial_search_multiplier,
            "rerank_timeout": self.rerank_timeout,
            "expansion_timeout": self.expansion_timeout,
            "min_hybrid_score": self.min_hybrid_score,
            "enable_content_dedup": self.enable_content_dedup,
            "cache_size": len(self._query_cache),
            "cache_max_size": self._cache_max_size,
        }

    async def health_check(self) -> dict[str, Any]:
        """بررسی سلامت retriever"""
        try:
            # تست جستجوی ساده
            test_docs = await self.retrieve("test query", top_k=1)

            # تست confidence calculation
            confidence_result = await self.retrieve_with_confidence(
                "test query", top_k=1
            )

            return {
                "status": "healthy",
                "retriever_type": "AdvancedRetriever",
                "vector_store_status": "connected",
                "embedder_status": "connected" if self.embedder else "not_configured",
                "reranker_status": "available" if self.reranker else "disabled",
                "hybrid_retriever_status": "available"
                if self.hybrid_retriever
                else "disabled",
                "query_expander_status": "available"
                if self.query_expander
                else "disabled",
                "test_successful": True,
                "test_results": len(test_docs),
                "confidence_test_successful": len(confidence_result["results"]) >= 0,
            }

        except Exception as e:
            return {
                "status": "unhealthy",
                "retriever_type": "AdvancedRetriever",
                "error": str(e),
                "test_successful": False,
            }

    def _record_advanced_metrics(
        self,
        query: str,
        expanded_queries: list[str],
        initial_results: list[VectorDocument],
        final_results: list[VectorDocument],
        retrieval_metadata: dict[str, Any],
        total_duration: float,
    ) -> None:
        """Record observed runtime events, not unjudged relevance estimates."""
        del query
        try:
            if metrics_manager.enabled:
                stage = retrieval_metadata["stages"].get("expansion")
                if stage == "timeout":
                    metrics_manager._metrics["query_expansion_timeout_rate"].inc()
                elif stage == "failed":
                    metrics_manager._metrics["query_expansion_fallback_rate"].inc()
            logger.debug(
                "Advanced retrieval runtime metrics",
                expansion_count=len(expanded_queries),
                initial_count=len(initial_results),
                final_count=len(final_results),
                duration=total_duration,
            )
        except Exception as e:
            logger.warning("Failed to record advanced metrics", error_type=type(e).__name__)
