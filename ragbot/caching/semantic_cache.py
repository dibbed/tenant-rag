"""
کش معنایی بر اساس شباهت پرسش‌ها

این ماژول شامل پیاده‌سازی کش معنایی است که بر اساس شباهت پرسش‌ها
پاسخ‌های مشابه را ذخیره و بازیابی می‌کند.
"""

import asyncio
import hashlib
import json
import time
from dataclasses import asdict, dataclass, field
from typing import Any

import numpy as np
from sentence_transformers import SentenceTransformer

from ragbot.configs.settings import settings
from ragbot.outputs.logger import logger
from ragbot.outputs.metrics import cache_analytics, metrics_manager
from ragbot.rag.embeddings.base import Embedder


@dataclass
class CacheEntry:
    """ورودی کش معنایی.

    Attributes:
        query: پرسش اصلی کاربر
        query_embedding: جاسازی پرسش
        answer: پاسخ تولید شده
        context: زمینه استفاده شده برای تولید پاسخ
        metadata: متادیتای اضافی
        timestamp: زمان ایجاد ورودی
        access_count: تعداد دسترسی‌ها
        last_access: زمان آخرین دسترسی
        confidence_score: امتیاز اطمینان پاسخ
    """

    query: str
    query_embedding: list[float]
    answer: str
    context: list[str]
    metadata: dict[str, Any]
    timestamp: float
    access_count: int
    last_access: float
    confidence_score: float
    tenant_id: str | None = None
    index_version: str | None = None
    embedding_model: str | None = None
    prompt_version: str | None = None
    retrieval_strategy: str | None = None
    fact_signature: dict[str, Any] = field(default_factory=dict)


class SemanticCache:
    """کش بر اساس شباهت معنایی.

    این کلاس کش معنایی را پیاده‌سازی می‌کند که بر اساس شباهت
    پرسش‌ها پاسخ‌های مشابه را ذخیره و بازیابی می‌کند.
    """

    def __init__(
        self,
        similarity_threshold: float = 0.8,
        max_size: int = 1000,
        ttl_seconds: int = 3600,
        embedder: Embedder | None = None,
    ) -> None:
        """مقداردهی اولیه کش معنایی.

        Args:
            similarity_threshold: آستانه شباهت برای تطبیق (0.0 تا 1.0)
            max_size: حداکثر تعداد ورودی‌های کش
            ttl_seconds: زمان انقضای ورودی‌ها به ثانیه
            embedder: مدل جاسازی برای تولید embedding
        """
        self.similarity_threshold = similarity_threshold
        self.max_size = max_size
        self.ttl_seconds = ttl_seconds
        self.embedder = embedder

        # Cache storage
        self.cache: dict[str, CacheEntry] = {}
        self.embedding_cache: dict[str, list[float]] = {}

        # Statistics
        self.hit_count = 0
        self.miss_count = 0
        self.eviction_count = 0

        # Background tasks
        self._tenant_epochs: dict[str, int] = {}
        self._cleanup_task: asyncio.Task[None] | None = None
        self._start_cleanup_task()

    def get_index_version(self, tenant_id: str | None = None) -> str:
        """Return current corpus cache epoch version string for a tenant."""
        scope = tenant_id or "__default__"
        return f"v{self._tenant_epochs.get(scope, 1)}"

    def bump_index_version(self, tenant_id: str | None = None) -> str:
        """Bump corpus epoch version string and invalidate stale entries."""
        if tenant_id is None:
            for scope in list(self._tenant_epochs):
                self._tenant_epochs[scope] += 1
            self._tenant_epochs["__default__"] = self._tenant_epochs.get("__default__", 1) + 1
            return f"v{self._tenant_epochs['__default__']}"
        new_epoch = self._tenant_epochs.get(tenant_id, 1) + 1
        self._tenant_epochs[tenant_id] = new_epoch
        return f"v{new_epoch}"

    async def get_similar_answer(
        self,
        query: str,
        tenant_id: str | None = None,
        *,
        index_version: str | None = None,
        embedding_model: str | None = None,
        prompt_version: str | None = None,
        retrieval_strategy: str | None = None,
    ) -> CacheEntry | None:
        """جستجوی پاسخ مشابه در کش با تفکیک tenant و کنترل اصالت حقایق و نسخه."""
        if self._cleanup_task is None:
            self._start_cleanup_task()
        await self._cleanup_expired()

        query_embedding = await self._get_query_embedding(query)

        effective_index_version = index_version
        if (
            effective_index_version is None
            and tenant_id is not None
            and tenant_id in self._tenant_epochs
        ):
            effective_index_version = self.get_index_version(tenant_id)

        best_match = await self._find_best_match(
            query_embedding,
            tenant_id=tenant_id,
            query=query,
            index_version=effective_index_version,
            embedding_model=embedding_model,
            prompt_version=prompt_version,
            retrieval_strategy=retrieval_strategy,
        )

        if best_match:
            # به‌روزرسانی آمار دسترسی
            best_match.access_count += 1
            best_match.last_access = time.time()
            self.hit_count += 1

            # ثبت متریک‌های cache hit
            similarity_score = self._cosine_similarity(
                query_embedding, best_match.query_embedding
            )
            cache_analytics.record_cache_hit(
                query, similarity_score, best_match.confidence_score
            )

            # ثبت متریک‌های Prometheus
            self._record_cache_metrics()

            return best_match
        else:
            self.miss_count += 1

            # ثبت متریک‌های cache miss
            cache_analytics.record_cache_miss(query)

            # ثبت متریک‌های Prometheus
            self._record_cache_metrics()

            return None

    async def cache_answer(
        self,
        query: str,
        answer: str,
        context: list[str],
        metadata: dict[str, Any],
        confidence_score: float = 1.0,
        tenant_id: str | None = None,
        *,
        index_version: str | None = None,
        embedding_model: str | None = None,
        prompt_version: str | None = None,
        retrieval_strategy: str | None = None,
    ) -> None:
        """ذخیره پاسخ در کش با تفکیک tenant و برچسب نسخه و حقایق."""
        from ragbot.rag.text_normalization import extract_fact_signature

        if self._cleanup_task is None:
            self._start_cleanup_task()

        query_embedding = await self._get_query_embedding(query)
        effective_index_version = (
            index_version
            if index_version is not None
            else (
                self.get_index_version(tenant_id)
                if tenant_id is not None
                else None
            )
        )
        fact_signature = extract_fact_signature(query)

        cache_entry = CacheEntry(
            query=query,
            query_embedding=query_embedding,
            answer=answer,
            context=context,
            metadata=metadata,
            timestamp=time.time(),
            access_count=0,
            last_access=time.time(),
            confidence_score=confidence_score,
            tenant_id=tenant_id,
            index_version=effective_index_version,
            embedding_model=embedding_model,
            prompt_version=prompt_version,
            retrieval_strategy=retrieval_strategy,
            fact_signature=fact_signature,
        )

        cache_key = self._generate_cache_key(
            query,
            query_embedding,
            tenant_id=tenant_id,
            index_version=effective_index_version,
            embedding_model=embedding_model,
            prompt_version=prompt_version,
            retrieval_strategy=retrieval_strategy,
        )

        if len(self.cache) >= self.max_size:
            await self._evict_least_used()

        self.cache[cache_key] = cache_entry

    async def _get_query_embedding(self, query: str) -> list[float]:
        """دریافت جاسازی پرسش.

        Args:
            query: پرسش کاربر

        Returns:
            لیست اعداد float که جاسازی پرسش را نشان می‌دهد
        """
        # بررسی کش جاسازی
        query_hash = hashlib.md5(query.encode(), usedforsecurity=False).hexdigest()
        if query_hash in self.embedding_cache:
            return self.embedding_cache[query_hash]

        # تولید جاسازی جدید
        embedding_start_time = time.time()

        if self.embedder:
            embedding = await self.embedder.embed_texts([query])
            query_embedding = embedding[0]
        else:
            # استفاده از امبدری که در settings تعیین شده است
            provider = getattr(
                getattr(settings, "embedding", object()),
                "provider",
                "sentence_transformers",
            )
            try:
                if provider in ("sentence_transformers", "huggingface"):
                    # مسیر محلی: STEmbedder (cache_folder در خود embedder رعایت می‌شود)
                    from ragbot.rag.embeddings.st_embedder import (
                        STEmbedder,  # lazy import
                    )

                    model_name = getattr(
                        getattr(settings, "embedding", object()),
                        "model",
                        "sentence-transformers/all-MiniLM-L6-v2",
                    )
                    device = getattr(
                        getattr(settings, "llm", object()), "hf_device", None
                    )
                    st_embedder = STEmbedder(model_name=model_name, device=device)
                    _vecs = await st_embedder.embed_texts([query])
                    query_embedding = _vecs[0]
                elif provider == "openai" and getattr(settings, "openai_api_key", None):
                    # مسیر آنلاین: OpenAIEmbedder
                    from ragbot.rag.embeddings.openai_embedder import (
                        OpenAIEmbedder,  # lazy import
                    )

                    openai_embedder = OpenAIEmbedder(api_key=settings.openai_api_key)
                    _vecs = await openai_embedder.embed_texts([query])
                    query_embedding = _vecs[0]
                else:
                    # تلاش برای SentenceTransformer با مدل پیکربندی‌شده (fallback محلی)
                    cache_dir = getattr(
                        getattr(settings, "embedding", object()),
                        "cache_folder",
                        "./cache/sentence_transformers",
                    )
                    model_name = getattr(
                        getattr(settings, "embedding", object()),
                        "model",
                        "all-MiniLM-L6-v2",
                    )
                    _model = SentenceTransformer(model_name, cache_folder=cache_dir)
                    query_embedding = _model.encode([query])[0].tolist()
            except Exception:
                # Deterministic lexical + char-ngram projection fallback when offline
                from ragbot.rag.text_normalization import normalize_bilingual_text

                norm = normalize_bilingual_text(query, replace_zwnj=True)
                vec = np.zeros(384, dtype=float)
                for tok in norm.split():
                    h_w = hashlib.sha256(f"w:{tok}".encode()).digest()
                    vec[int.from_bytes(h_w[:4], "little") % 384] += 2.0
                padded = f" {norm} "
                for idx in range(max(len(padded) - 2, 0)):
                    tri = padded[idx : idx + 3]
                    h_c = hashlib.sha256(f"c:{tri}".encode()).digest()
                    vec[int.from_bytes(h_c[:4], "little") % 384] += 1.0
                norm_val = float(np.linalg.norm(vec))
                if norm_val > 0.0:
                    vec = vec / norm_val
                else:
                    vec[0] = 1.0
                query_embedding = vec.tolist()

        # ذخیره در کش جاسازی
        self.embedding_cache[query_hash] = query_embedding

        # ثبت زمان تولید embedding
        embedding_duration = time.time() - embedding_start_time
        cache_analytics.record_embedding_generation_time(embedding_duration)

        return query_embedding

    async def _find_best_match(
        self,
        query_embedding: list[float],
        tenant_id: str | None = None,
        *,
        query: str | None = None,
        index_version: str | None = None,
        embedding_model: str | None = None,
        prompt_version: str | None = None,
        retrieval_strategy: str | None = None,
    ) -> CacheEntry | None:
        """یافتن بهترین تطبیق در کش با بررسی TTL، tenant، نسخه، و امضای حقایق."""
        from ragbot.rag.text_normalization import (
            are_fact_signatures_compatible,
            extract_fact_signature,
        )

        similarity_start_time = time.time()
        current_time = similarity_start_time
        query_sig = extract_fact_signature(query) if query is not None else None

        best_match = None
        best_similarity = 0.0

        for cache_entry in self.cache.values():
            if getattr(cache_entry, "tenant_id", None) != tenant_id:
                continue

            if current_time - cache_entry.timestamp > self.ttl_seconds:
                continue

            if (
                index_version is not None
                and cache_entry.index_version is not None
                and cache_entry.index_version != index_version
            ):
                continue
            if (
                embedding_model is not None
                and cache_entry.embedding_model is not None
                and cache_entry.embedding_model != embedding_model
            ):
                continue
            if (
                prompt_version is not None
                and cache_entry.prompt_version is not None
                and cache_entry.prompt_version != prompt_version
            ):
                continue
            if (
                retrieval_strategy is not None
                and cache_entry.retrieval_strategy is not None
                and cache_entry.retrieval_strategy != retrieval_strategy
            ):
                continue

            if query_sig is not None:
                entry_sig = cache_entry.fact_signature or extract_fact_signature(
                    cache_entry.query
                )
                if not are_fact_signatures_compatible(query_sig, entry_sig):
                    continue

            similarity = self._cosine_similarity(
                query_embedding, cache_entry.query_embedding
            )

            if similarity >= self.similarity_threshold and similarity > best_similarity:
                best_match = cache_entry
                best_similarity = similarity

        similarity_duration = time.time() - similarity_start_time
        cache_analytics.record_similarity_computation_time(similarity_duration)

        return best_match

    def _cosine_similarity(self, vec1: list[float], vec2: list[float]) -> float:
        """محاسبه شباهت کسینوسی بین دو بردار.

        Args:
            vec1: بردار اول
            vec2: بردار دوم

        Returns:
            مقدار شباهت کسینوسی (0.0 تا 1.0)
        """
        arr1 = np.asarray(vec1, dtype=float)
        arr2 = np.asarray(vec2, dtype=float)

        dot_product = np.dot(arr1, arr2)
        norm1 = np.linalg.norm(arr1)
        norm2 = np.linalg.norm(arr2)

        if norm1 == 0 or norm2 == 0:
            return 0.0

        return float(dot_product / (norm1 * norm2))

    def _generate_cache_key(
        self,
        query: str,
        embedding: list[float],
        tenant_id: str | None = None,
        *,
        index_version: str | None = None,
        embedding_model: str | None = None,
        prompt_version: str | None = None,
        retrieval_strategy: str | None = None,
    ) -> str:
        """تولید کلید یکتای کش با تفکیک tenant و نسخه."""
        embedding_str = json.dumps(embedding, sort_keys=True)
        ns = "|".join(
            str(part or "")
            for part in (
                tenant_id,
                index_version,
                embedding_model,
                prompt_version,
                retrieval_strategy,
            )
        )
        key_data = f"{ns}:{query}_{embedding_str}"
        return hashlib.sha256(key_data.encode()).hexdigest()[:16]

    async def _evict_least_used(self) -> None:
        """حذف کم‌استفاده‌ترین ورودی‌ها."""
        if not self.cache:
            return

        # محاسبه امتیاز استفاده
        usage_scores = {}
        current_time = time.time()

        for key, entry in self.cache.items():
            # امتیاز بر اساس تعداد دسترسی و زمان آخرین دسترسی
            time_factor = 1.0 / (current_time - entry.last_access + 1)
            usage_score = entry.access_count * time_factor
            usage_scores[key] = usage_score

        # حذف کم‌امتیازترین ورودی
        least_used_key = min(usage_scores.keys(), key=lambda k: usage_scores[k])
        evicted_entry = self.cache[least_used_key]
        del self.cache[least_used_key]
        self.eviction_count += 1

        # ثبت متریک‌های eviction
        cache_analytics.record_cache_eviction(evicted_entry.query, "size_limit")

    async def _cleanup_expired(self) -> None:
        """پاک‌سازی ورودی‌های منقضی شده."""
        current_time = time.time()
        expired_keys = []

        for key, entry in self.cache.items():
            if current_time - entry.timestamp > self.ttl_seconds:
                expired_keys.append(key)

        for key in expired_keys:
            expired_entry = self.cache[key]
            del self.cache[key]

            # ثبت متریک‌های TTL expiration
            cache_analytics.record_ttl_expiration(expired_entry.query)

    def _start_cleanup_task(self) -> None:
        """شروع کار پاک‌سازی پس‌زمینه در صورت فعال بودن حلقه رویداد."""
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return

        async def cleanup_loop() -> None:
            while True:
                await asyncio.sleep(300)  # هر 5 دقیقه
                await self._cleanup_expired()

        self._cleanup_task = asyncio.create_task(cleanup_loop())

    async def get_cache_stats(self) -> dict[str, Any]:
        """دریافت آمار کش.

        Returns:
            دیکشنری شامل آمار کش
        """
        total_requests = self.hit_count + self.miss_count
        hit_rate = self.hit_count / total_requests if total_requests > 0 else 0

        return {
            "cache_size": len(self.cache),
            "max_size": self.max_size,
            "hit_count": self.hit_count,
            "miss_count": self.miss_count,
            "hit_rate": hit_rate,
            "eviction_count": self.eviction_count,
            "similarity_threshold": self.similarity_threshold,
            "ttl_seconds": self.ttl_seconds,
        }

    async def clear_cache(self, tenant_id: str | None = None) -> None:
        """پاک‌سازی کامل کش یا پاک‌سازی ورودی‌های یک tenant مشخص همراه با ارتقای نسخه."""
        if tenant_id is not None:
            keys_to_delete = [
                k
                for k, v in self.cache.items()
                if getattr(v, "tenant_id", None) == tenant_id
            ]
            for k in keys_to_delete:
                del self.cache[k]
            self.bump_index_version(tenant_id)
        else:
            self.cache.clear()
            self.embedding_cache.clear()
            self.bump_index_version(None)
            self.hit_count = 0
            self.miss_count = 0
            self.eviction_count = 0

    clear = clear_cache

    async def export_cache(self) -> dict[str, Any]:
        """صادرات کش.

        Returns:
            دیکشنری شامل داده‌های کش
        """
        return {
            "cache_entries": {key: asdict(entry) for key, entry in self.cache.items()},
            "stats": await self.get_cache_stats(),
        }

    async def import_cache(self, cache_data: dict[str, Any]) -> None:
        """واردات کش.

        Args:
            cache_data: داده‌های کش برای وارد کردن
        """
        if "cache_entries" in cache_data:
            for key, entry_data in cache_data["cache_entries"].items():
                self.cache[key] = CacheEntry(**entry_data)

        if "stats" in cache_data:
            stats = cache_data["stats"]
            self.hit_count = stats.get("hit_count", 0)
            self.miss_count = stats.get("miss_count", 0)
            self.eviction_count = stats.get("eviction_count", 0)

    def _record_cache_metrics(self) -> None:
        """Record cache metrics to Prometheus."""
        try:
            # Calculate memory usage (approximate)
            memory_usage = len(self.cache) * 1024  # Rough estimate: 1KB per entry

            # Record cache size
            cache_analytics.record_cache_size(len(self.cache))

            # Prepare cache data for metrics
            cache_data = {
                "size": len(self.cache),
                "memory_usage": memory_usage,
                "similarity_threshold": self.similarity_threshold,
                "hit_rate": self.hit_count / (self.hit_count + self.miss_count)
                if (self.hit_count + self.miss_count) > 0
                else 0.0,
                "miss_rate": self.miss_count / (self.hit_count + self.miss_count)
                if (self.hit_count + self.miss_count) > 0
                else 0.0,
                "eviction_rate": self.eviction_count
                / (self.hit_count + self.miss_count)
                if (self.hit_count + self.miss_count) > 0
                else 0.0,
                "ttl_expired": 0,  # Will be updated by cleanup task
                "access_frequency": sum(
                    entry.access_count for entry in self.cache.values()
                )
                if self.cache
                else 0,
                "embedding_generation_time": 0.0,  # Will be updated by embedding generation
                "similarity_computation_time": 0.0,  # Will be updated by similarity computation
            }

            # Record to Prometheus
            cache_analytics.record_evaluation_metrics(metrics_manager, cache_data)

        except Exception as e:
            logger.warning(f"Failed to record cache metrics: {e}")
