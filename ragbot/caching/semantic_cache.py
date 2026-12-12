"""
کش معنایی بر اساس شباهت پرسش‌ها

این ماژول شامل پیاده‌سازی کش معنایی است که بر اساس شباهت پرسش‌ها
پاسخ‌های مشابه را ذخیره و بازیابی می‌کند.
"""

import asyncio
import contextlib
import copy
import hashlib
import json
import math
import time
from collections import defaultdict
from collections.abc import Callable
from dataclasses import asdict, dataclass, field, fields
from typing import Any

import numpy as np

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
        self._tenant_index: dict[str, set[str]] = defaultdict(set)
        self._key_bucket: dict[str, str] = {}
        self._unit_vectors: dict[str, np.ndarray[Any, Any]] = {}

        # Statistics
        self.hit_count = 0
        self.miss_count = 0
        self.eviction_count = 0
        self._total_access_count = 0
        self._last_full_cleanup_ts = 0.0

        # Background tasks
        self._tenant_epochs: dict[str, int] = {}
        self._epoch_counter = 1
        self._epoch_floor = 1
        self._cleanup_task: asyncio.Task[None] | None = None
        self._start_cleanup_task()

    @staticmethod
    def _tenant_bucket_key(tenant_id: str | None) -> str:
        return "__default__" if tenant_id is None else f"t:{tenant_id}"

    @staticmethod
    def _to_unit_vector(vec: list[float]) -> np.ndarray[Any, Any] | None:
        arr = np.asarray(vec, dtype=np.float64)
        if arr.ndim != 1 or arr.size == 0 or not np.isfinite(arr).all():
            return None
        norm = float(np.linalg.norm(arr))
        if norm == 0.0 or not math.isfinite(norm):
            return None
        return arr / norm

    def _index_entry(self, key: str, entry: CacheEntry) -> None:
        if key in self._key_bucket:
            old_bucket = self._key_bucket[key]
            self._tenant_index[old_bucket].discard(key)
        bucket = self._tenant_bucket_key(getattr(entry, "tenant_id", None))
        self._tenant_index[bucket].add(key)
        self._key_bucket[key] = bucket
        unit = self._to_unit_vector(entry.query_embedding)
        if unit is not None:
            self._unit_vectors[key] = unit
        else:
            self._unit_vectors.pop(key, None)

    def _remove_entry(self, key: str) -> CacheEntry | None:
        entry = self.cache.pop(key, None)
        bucket = self._key_bucket.pop(key, None)
        if bucket is not None:
            bucket_keys = self._tenant_index.get(bucket)
            if bucket_keys is not None:
                bucket_keys.discard(key)
                if not bucket_keys:
                    self._tenant_index.pop(bucket, None)
        self._unit_vectors.pop(key, None)
        if entry is not None:
            self._total_access_count = max(0, self._total_access_count - entry.access_count)
        return entry

    def _sync_index_if_needed(self) -> None:
        if len(self._key_bucket) == len(self.cache) and set(self._key_bucket) == set(
            self.cache
        ):
            return
        self._tenant_index.clear()
        self._key_bucket.clear()
        self._unit_vectors.clear()
        total_acc = 0
        for key, entry in self.cache.items():
            self._index_entry(key, entry)
            total_acc += entry.access_count
        self._total_access_count = total_acc

    def get_index_version(self, tenant_id: str | None = None) -> str:
        """Current local epoch; evicted tenant epochs never return to an old value."""
        return f"v{self._tenant_epochs.get(tenant_id, self._epoch_floor) if tenant_id is not None else self._epoch_floor}"

    def bump_index_version(self, tenant_id: str | None = None) -> str:
        self._epoch_counter += 1
        if tenant_id is None:
            self._epoch_floor = self._epoch_counter
            self._tenant_epochs.clear()
        else:
            self._tenant_epochs.pop(tenant_id, None)
            self._tenant_epochs[tenant_id] = self._epoch_counter
            while len(self._tenant_epochs) > max(1, self.max_size):
                self._tenant_epochs.pop(next(iter(self._tenant_epochs)))
                # Advance the fallback for all untracked scopes. An old cached
                # generation cannot become valid by eviction (ABA).
                self._epoch_counter += 1
                self._epoch_floor = self._epoch_counter
        return self.get_index_version(tenant_id)

    async def get_similar_answer(
        self,
        query: str,
        tenant_id: str | None = None,
        *,
        index_version: str | None = None,
        embedding_model: str | None = None,
        prompt_version: str | None = None,
        retrieval_strategy: str | None = None,
        exact_query: bool = False,
    ) -> CacheEntry | None:
        """جستجوی پاسخ مشابه در کش با تفکیک tenant و کنترل اصالت حقایق و نسخه."""
        if self._cleanup_task is None:
            self._start_cleanup_task()

        now = time.time()
        cleanup_interval = min(5.0, max(0.05, self.ttl_seconds * 0.5))
        if now - self._last_full_cleanup_ts >= cleanup_interval:
            await self._cleanup_expired()

        query_embedding = await self._get_query_embedding(query)

        effective_index_version = index_version
        if effective_index_version is None and tenant_id is not None:
            effective_index_version = self.get_index_version(tenant_id)

        best_match = await self._find_best_match(
            query_embedding,
            tenant_id=tenant_id,
            query=query,
            index_version=effective_index_version,
            embedding_model=embedding_model,
            prompt_version=prompt_version,
            retrieval_strategy=retrieval_strategy,
            exact_query=exact_query,
        )

        if best_match:
            # به‌روزرسانی آمار دسترسی
            best_match.access_count += 1
            best_match.last_access = time.time()
            self.hit_count += 1
            self._total_access_count += 1

            # ثبت متریک‌های cache hit
            similarity_score = self._cosine_similarity(
                query_embedding, best_match.query_embedding
            )
            cache_analytics.record_cache_hit(
                query, similarity_score, best_match.confidence_score
            )

            # ثبت متریک‌های Prometheus
            self._record_cache_metrics()

            return copy.deepcopy(best_match)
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
        publication_guard: Callable[[], None] | None = None,
    ) -> bool:
        """ذخیره پاسخ در کش با تفکیک tenant و برچسب نسخه و حقایق."""
        from ragbot.rag.text_normalization import extract_fact_signature

        if self._cleanup_task is None:
            self._start_cleanup_task()

        # Capture the local epoch before the first await. A helper write must
        # never acquire a fresh epoch for an answer produced before invalidation.
        local_epoch = self.get_index_version(tenant_id)
        effective_index_version = (
            index_version if index_version is not None
            else local_epoch if tenant_id is not None else None
        )
        query_embedding = await self._get_query_embedding(query)
        fact_signature = extract_fact_signature(query)

        cache_entry = CacheEntry(
            query=query,
            query_embedding=list(query_embedding),
            answer=answer,
            context=copy.deepcopy(context),
            metadata=copy.deepcopy(metadata),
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

        if publication_guard is not None:
            publication_guard()
        if self.get_index_version(tenant_id) != local_epoch or self.max_size <= 0:
            return False
        if len(self.cache) >= self.max_size:
            await self._evict_least_used()

        # The guard is synchronous and runs after all awaited work, directly
        # before the entry becomes visible to another query.
        if publication_guard is not None:
            publication_guard()
        if self.get_index_version(tenant_id) != local_epoch:
            return False
        if cache_key in self.cache:
            self._remove_entry(cache_key)
        self.cache[cache_key] = cache_entry
        self._index_entry(cache_key, cache_entry)
        self._total_access_count += cache_entry.access_count
        return True

    async def _get_query_embedding(self, query: str) -> list[float]:
        """دریافت جاسازی پرسش.

        Args:
            query: پرسش کاربر

        Returns:
            لیست اعداد float که جاسازی پرسش را نشان می‌دهد
        """
        # بررسی کش جاسازی
        identity = [settings.embedding.provider, settings.embedding.model,
                    type(self.embedder).__qualname__,
                    str(getattr(self.embedder, "model_name", "")),
                    str(getattr(self.embedder, "revision", "")), query]
        query_hash = hashlib.sha256(
            json.dumps(identity, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        if query_hash in self.embedding_cache:
            # LRU within the same bounded answer-cache budget.
            vector = self.embedding_cache.pop(query_hash)
            self.embedding_cache[query_hash] = vector
            return list(vector)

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
                    from sentence_transformers import SentenceTransformer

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
        while len(self.embedding_cache) >= max(1, self.max_size):
            self.embedding_cache.pop(next(iter(self.embedding_cache)))
        self.embedding_cache[query_hash] = list(query_embedding)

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
        exact_query: bool = False,
    ) -> CacheEntry | None:
        """یافتن بهترین تطبیق در کش با بررسی TTL، tenant، نسخه، و امضای حقایق."""
        from ragbot.rag.text_normalization import (
            are_fact_signatures_compatible,
            extract_fact_signature,
        )

        similarity_start_time = time.time()
        current_time = similarity_start_time
        self._sync_index_if_needed()

        query_sig = extract_fact_signature(query) if query is not None else None
        q_unit = self._to_unit_vector(query_embedding)
        bucket = self._tenant_bucket_key(tenant_id)
        candidate_keys = list(self._tenant_index.get(bucket, ()))

        best_match = None
        best_similarity = 0.0

        for key in candidate_keys:
            cache_entry = self.cache.get(key)
            if cache_entry is None:
                continue
            # Recheck ownership even if a stale or externally mutated index
            # points at an entry from another bucket.
            if cache_entry.tenant_id != tenant_id or (exact_query and cache_entry.query != query):
                continue

            if current_time - cache_entry.timestamp > self.ttl_seconds:
                removed = self._remove_entry(key)
                if removed is not None:
                    cache_analytics.record_ttl_expiration(removed.query)
                continue

            if (
                index_version is not None
                and cache_entry.index_version != index_version
            ):
                continue
            if (
                embedding_model is not None
                and cache_entry.embedding_model != embedding_model
            ):
                continue
            if (
                prompt_version is not None
                and cache_entry.prompt_version != prompt_version
            ):
                continue
            if (
                retrieval_strategy is not None
                and cache_entry.retrieval_strategy != retrieval_strategy
            ):
                continue

            if query_sig is not None:
                entry_sig = (
                    cache_entry.fact_signature
                    if cache_entry.fact_signature is not None
                    else extract_fact_signature(cache_entry.query)
                )
                if not are_fact_signatures_compatible(query_sig, entry_sig):
                    continue

            entry_unit = self._unit_vectors.get(key)
            if (
                q_unit is not None
                and entry_unit is not None
                and q_unit.shape == entry_unit.shape
            ):
                similarity = float(np.dot(q_unit, entry_unit))
            else:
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
        unit1 = self._to_unit_vector(vec1)
        unit2 = self._to_unit_vector(vec2)
        if unit1 is None or unit2 is None or unit1.shape != unit2.shape:
            return 0.0
        return float(np.dot(unit1, unit2))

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
        # Canonical structured encoding avoids ambiguous separator placement.
        key_data = json.dumps(
            [tenant_id, index_version, embedding_model, prompt_version,
             retrieval_strategy, query, embedding],
            ensure_ascii=False, separators=(",", ":"), allow_nan=False,
        )
        return hashlib.sha256(key_data.encode("utf-8")).hexdigest()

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
        evicted_entry = self._remove_entry(least_used_key)
        self.eviction_count += 1

        # ثبت متریک‌های eviction
        if evicted_entry is not None:
            cache_analytics.record_cache_eviction(evicted_entry.query, "size_limit")

    async def _cleanup_expired(self) -> None:
        """پاک‌سازی ورودی‌های منقضی شده."""
        current_time = time.time()
        self._last_full_cleanup_ts = current_time
        expired_keys = [
            key
            for key, entry in self.cache.items()
            if current_time - entry.timestamp > self.ttl_seconds
        ]

        for key in expired_keys:
            expired_entry = self._remove_entry(key)
            if expired_entry is not None:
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
            self._sync_index_if_needed()
            bucket = self._tenant_bucket_key(tenant_id)
            keys_to_delete = list(self._tenant_index.get(bucket, ()))
            for k in keys_to_delete:
                self._remove_entry(k)
            self.bump_index_version(tenant_id)
        else:
            self.cache.clear()
            self.embedding_cache.clear()
            self._tenant_index.clear()
            self._key_bucket.clear()
            self._unit_vectors.clear()
            self.bump_index_version(None)
            self.hit_count = 0
            self.miss_count = 0
            self.eviction_count = 0
            self._total_access_count = 0

    clear = clear_cache

    async def close(self) -> None:
        """Stop the owned cleanup task and release local cache entries."""
        task, self._cleanup_task = self._cleanup_task, None
        if task is not None:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
        await self.clear_cache()

    async def export_cache(self) -> dict[str, Any]:
        """صادرات کش.

        Returns:
            دیکشنری شامل داده‌های کش
        """
        return {
            "cache_entries": {key: asdict(entry) for key, entry in self.cache.items()},
            "stats": await self.get_cache_stats(),
        }

    @staticmethod
    def _entry_from_snapshot(entry_data: Any) -> CacheEntry:
        """Build one validated entry from an untrusted snapshot mapping.

        Raises:
            ValueError: the mapping is not a valid cache entry.
        """
        if not isinstance(entry_data, dict):
            raise ValueError("Cache snapshot entry must be a mapping")
        known = {item.name for item in fields(CacheEntry)}
        try:
            entry = CacheEntry(
                **{key: value for key, value in entry_data.items() if key in known}
            )
        except TypeError as exc:
            raise ValueError(f"Cache snapshot entry is incomplete: {exc}") from exc

        if not isinstance(entry.query, str) or not isinstance(entry.answer, str):
            raise ValueError("Cache snapshot entry has a non-text query or answer")
        embedding = entry.query_embedding
        if not isinstance(embedding, list) or not embedding:
            raise ValueError("Cache snapshot entry has no embedding")
        if not all(
            isinstance(value, int | float)
            and not isinstance(value, bool)
            and math.isfinite(float(value))
            for value in embedding
        ):
            raise ValueError("Cache snapshot entry has a non-finite embedding")
        if not isinstance(entry.context, list) or not all(
            isinstance(item, str) for item in entry.context
        ):
            raise ValueError("Cache snapshot entry has an invalid context")
        if not isinstance(entry.metadata, dict):
            raise ValueError("Cache snapshot entry has invalid metadata")
        if entry.tenant_id is not None and not isinstance(entry.tenant_id, str):
            raise ValueError("Cache snapshot entry has an invalid tenant")
        for value in (entry.timestamp, entry.last_access, entry.confidence_score):
            if (
                not isinstance(value, int | float)
                or isinstance(value, bool)
                or not math.isfinite(float(value))
            ):
                raise ValueError("Cache snapshot entry has invalid numeric metadata")
        if (
            type(entry.access_count) is not int
            or entry.access_count < 0
            or entry.timestamp < 0
            or entry.last_access < 0
        ):
            raise ValueError("Cache snapshot entry has invalid access metadata")
        if any(
            value is not None and not isinstance(value, str)
            for value in (
                entry.index_version, entry.embedding_model,
                entry.prompt_version, entry.retrieval_strategy,
            )
        ):
            raise ValueError("Cache snapshot entry has invalid version metadata")
        if not isinstance(entry.fact_signature, dict):
            raise ValueError("Cache snapshot entry has an invalid fact signature")
        return copy.deepcopy(entry)

    async def import_cache(self, cache_data: dict[str, Any]) -> None:
        """واردات کش از یک Snapshot معتبر و محدود.

        Identity هر ورودی از محتوای خود آن ساخته می‌شود؛ کلید ارسالی Caller
        هرگز به‌عنوان هویت ذخیره‌سازی پذیرفته نمی‌شود.

        Args:
            cache_data: داده‌های کش برای وارد کردن

        Raises:
            ValueError: Snapshot نامعتبر یا بزرگ‌تر از ظرفیت پیکربندی‌شده است.
        """
        if not isinstance(cache_data, dict):
            raise ValueError("Cache snapshot must be a mapping")
        entries = cache_data.get("cache_entries", {})
        if not isinstance(entries, dict):
            raise ValueError("Cache snapshot entries must be a mapping")
        if len(entries) > self.max_size:
            raise ValueError(
                "Cache snapshot exceeds the configured cache capacity"
            )

        validated: dict[str, CacheEntry] = {}
        for entry_data in entries.values():
            entry = self._entry_from_snapshot(entry_data)
            key = self._generate_cache_key(
                entry.query,
                entry.query_embedding,
                tenant_id=entry.tenant_id,
                index_version=entry.index_version,
                embedding_model=entry.embedding_model,
                prompt_version=entry.prompt_version,
                retrieval_strategy=entry.retrieval_strategy,
            )
            validated[key] = entry

        if len(self.cache.keys() | validated.keys()) > self.max_size:
            raise ValueError("Combined cache exceeds the configured capacity")

        # Validate all supplied statistics before changing entries or counters.
        stats = cache_data.get("stats")
        counters: dict[str, int] | None = None
        if stats is not None:
            if not isinstance(stats, dict):
                raise ValueError("Cache snapshot stats must be a mapping")
            counters = {}
            for name in ("hit_count", "miss_count", "eviction_count"):
                value = stats.get(name, 0)
                if type(value) is not int or value < 0:
                    raise ValueError("Cache snapshot has invalid counters")
                counters[name] = value

        for key, entry in validated.items():
            if key in self.cache:
                self._remove_entry(key)
            self.cache[key] = entry
            self._index_entry(key, entry)
        self._total_access_count = sum(
            cached.access_count for cached in self.cache.values()
        )

        if counters is not None:
            self.hit_count = counters["hit_count"]
            self.miss_count = counters["miss_count"]
            self.eviction_count = counters["eviction_count"]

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
                "access_frequency": self._total_access_count,
                "embedding_generation_time": 0.0,  # Will be updated by embedding generation
                "similarity_computation_time": 0.0,  # Will be updated by similarity computation
            }

            # Record to Prometheus
            cache_analytics.record_evaluation_metrics(metrics_manager, cache_data)

        except Exception as e:
            logger.warning(f"Failed to record cache metrics: {e}")
