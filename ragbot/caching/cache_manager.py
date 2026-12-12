"""Utilities for orchestrating multi-level caching in the RAG Telegram bot."""

from __future__ import annotations

import asyncio
import hashlib
import json
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from ragbot.caching.base import CacheKey
from ragbot.caching.cache_metrics import CacheMetricsCollector
from ragbot.caching.memory_cache import MemoryCache
from ragbot.caching.redis_cache import RedisCache
from ragbot.configs.settings import settings
from ragbot.outputs.logger import logger

if TYPE_CHECKING:
    from ragbot.caching.semantic_cache import SemanticCache


@dataclass
class CacheConfig:
    """Configuration schema for cache layers."""

    l1_enabled: bool = True  # Memory cache (L1)
    l2_enabled: bool = True  # Redis cache (L2)
    semantic_enabled: bool = True  # Semantic cache (L3)
    l1_ttl: int = 300  # L1 TTL (5 minutes)
    l2_ttl: int = 3600  # L2 TTL (1 hour)
    l1_max_size: int = 1000  # L1 max entries
    embedding_ttl: int = 86400  # Embedding cache TTL (24 hours)
    query_ttl: int = 1800  # Query result TTL (30 minutes)


class CacheManager:
    """Multi-level cache manager with intelligent caching strategies.

    The manager controls the following tiers:

    * L1: Fast in-memory cache for frequently accessed data.
    * L2: Redis cache for persistent and shared caching.
    * L3: Semantic cache for similarity-based reuse of responses.

    It also offers dedicated caching flows for embeddings and generated
    answers, plus bookkeeping utilities for trimming and statistics.
    """

    _instance_created: ClassVar[bool] = False

    def __init__(self, config: CacheConfig | None = None) -> None:
        """Initialise the cache manager.

        Args:
            config: Optional cache configuration; defaults are used when ``None``.
        """
        self.config = config or CacheConfig()
        self._l1_cache: MemoryCache | None = None
        self._l2_cache: RedisCache | None = None
        self._semantic_cache: SemanticCache | None = None
        self._cache_metrics: CacheMetricsCollector | None = None
        self._initialized = False
        cache_settings = settings.semantic_cache
        self.query_cache_enabled = cache_settings.enable_query_cache
        self.query_cache_ttl = cache_settings.ttl_seconds
        self.query_cache_max_size = cache_settings.max_size
        self._query_cache_prefix = "qc::"
        self._query_cache_index: list[str] = []
        self._query_cache_lock: asyncio.Lock = asyncio.Lock()
        self._failed_tenant_invalidations: set[str] = set()
        # If failure tracking saturates or a full clear fails, block all exact
        # helpers until a successful full clear. Never evict a failure fence.
        self._query_cache_blocked = False
        self._initialize_lock = asyncio.Lock()

        # Only log initialization if this is the first instance.
        if not CacheManager._instance_created:
            logger.info("CacheManager initialized")
            CacheManager._instance_created = True

    async def initialize(self) -> None:
        """Initialize cache backends once, including concurrent startup."""
        if self._initialized:
            return
        async with self._initialize_lock:
            await self._initialize_backends()

    async def _initialize_backends(self) -> None:
        if self._initialized:
            return

        try:
            # Initialize L1 cache (memory)
            if self.config.l1_enabled:
                self._l1_cache = MemoryCache(
                    default_ttl=self.config.l1_ttl, max_size=self.config.l1_max_size
                )
                logger.info("L1 cache (memory) initialized")

            # Initialize L2 cache (Redis)
            if self.config.l2_enabled and settings.enable_redis:
                candidate = None
                try:
                    candidate = RedisCache(default_ttl=self.config.l2_ttl)
                    if await candidate.ping():
                        self._l2_cache = candidate
                        logger.info("L2 cache (Redis) initialized")
                    else:
                        logger.warning("Redis connection failed, disabling L2 cache")
                except Exception as e:
                    logger.warning("Failed to initialize Redis cache", error_type=type(e).__name__)
                finally:
                    if candidate is not None and candidate is not self._l2_cache:
                        await candidate.close()

            # Initialize L3 cache (Semantic)
            if (
                self.config.semantic_enabled
                and settings.semantic_cache.enable_semantic_cache
            ):
                try:
                    from ragbot.caching.adaptive_cache import AdaptiveCache

                    self._semantic_cache = AdaptiveCache(
                        similarity_threshold=settings.semantic_cache.similarity_threshold,
                        max_size=settings.semantic_cache.max_size,
                        ttl_seconds=settings.semantic_cache.ttl_seconds,
                        eviction_strategy=settings.semantic_cache.eviction_strategy,
                    )
                    logger.info("L3 cache (semantic) initialized")
                except Exception as e:
                    logger.warning(f"Failed to initialize semantic cache: {e!s}")
                    self._semantic_cache = None

            # Initialize cache metrics
            if settings.semantic_cache.enable_cache_metrics:
                self._cache_metrics = CacheMetricsCollector()
                logger.info("Cache metrics collector initialized")

            self._initialized = True
            logger.info("CacheManager initialization completed")

        except BaseException as e:
            # Cancelled startup must not orphan the L1 task or an owned pool.
            await self._close_backends()
            logger.warning("CacheManager startup interrupted", error_type=type(e).__name__)
            raise

    async def get(self, key: str) -> Any | None:
        """
        Get a value from the cache (checks L1 then L2).

        Args:
            key: Cache key

        Returns:
            Cached value or None if not found
        """
        if not self._initialized:
            await self.initialize()

        # Try L1 cache first
        if self._l1_cache:
            value = await self._l1_cache.get(key)
            if value is not None:
                return value

        # Try L2 cache
        if self._l2_cache:
            value = await self._l2_cache.get(key)
            if value is not None:
                # Populate L1 cache for faster future access
                if self._l1_cache:
                    await self._l1_cache.set(key, value, self.config.l1_ttl)
                return value

        return None

    async def set(self, key: str, value: Any, ttl: int | None = None) -> bool:
        """
        Set a value in the cache (sets in both L1 and L2).

        Args:
            key: Cache key
            value: Value to cache
            ttl: Time-to-live in seconds

        Returns:
            bool: True if at least one cache succeeded, False otherwise
        """
        if not self._initialized:
            await self.initialize()

        success = False

        # Set in L1 cache
        if self._l1_cache:
            l1_ttl = min(ttl or self.config.l1_ttl, self.config.l1_ttl)
            if await self._l1_cache.set(key, value, l1_ttl):
                success = True

        # Set in L2 cache
        if self._l2_cache:
            l2_ttl = ttl or self.config.l2_ttl
            if await self._l2_cache.set(key, value, l2_ttl):
                success = True

        return success

    async def delete(self, key: str) -> bool:
        """
        Delete a value from all cache levels.

        Args:
            key: Cache key

        Returns:
            bool: True if at least one cache succeeded, False otherwise
        """
        if not self._initialized:
            await self.initialize()

        success = False

        # Delete from L1 cache
        if self._l1_cache and await self._l1_cache.delete(key):
            success = True

        # Delete from L2 cache
        if self._l2_cache and await self._l2_cache.delete(key):
            success = True

        return success

    def _build_query_cache_key(
        self,
        question: str,
        language: str,
        provider: str,
        top_k: int | None = None,
        store_type: str | None = None,
        tenant_id: str | None = None,
    ) -> str:
        """Build a deterministic cache key for exact query caching.

        Args:
            question: User question.
            language: Target language code.
            provider: Identifier of the LLM provider.
            top_k: Optional number of retrieved chunks requested.
            store_type: Optional vector store label.
            tenant_id: Optional tenant identifier for strict namespace isolation.

        Returns:
            str: Namespaced cache key.
        """
        if tenant_id is not None:
            from ragbot.multi_tenant.isolation import validate_tenant_id

            validate_tenant_id(tenant_id)
            scope = f"tenant:{tenant_id}"
        else:
            scope = "global"

        identity = ["exact-helper-v2", scope, question, language, provider, top_k, store_type]
        digest = hashlib.sha256(
            json.dumps(identity, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")
        ).hexdigest()
        return f"{self._query_cache_prefix}{scope}:{digest}"

    async def get_cached_query_result(
        self,
        question: str,
        language: str,
        provider: str,
        *,
        top_k: int | None = None,
        store_type: str | None = None,
        tenant_id: str | None = None,
    ) -> dict[str, Any] | None:
        """Fetch a cached query result when query caching is enabled."""

        async with self._query_cache_lock:
            if (
                not self.query_cache_enabled
                or self._query_cache_blocked
                or tenant_id in self._failed_tenant_invalidations
            ):
                return None

            cache_key = self._build_query_cache_key(
                question, language, provider, top_k, store_type, tenant_id=tenant_id
            )
            # Redis is authoritative for scoped query snapshots when configured.
            # Local reads must not race a clear in the same manager.
            if tenant_id is not None and (self._l2_cache is not None or (self.config.l2_enabled and settings.enable_redis)):
                if not self._initialized:
                    await self.initialize()
                value = await self._l2_cache.get(cache_key) if self._l2_cache is not None else None
            else:
                value = await self.get(cache_key)
            return value if isinstance(value, dict) else None

    async def cache_query_result(
        self,
        question: str,
        language: str,
        provider: str,
        payload: dict[str, Any],
        *,
        top_k: int | None = None,
        store_type: str | None = None,
        ttl: int | None = None,
        tenant_id: str | None = None,
    ) -> None:
        """Persist a query result snapshot for future reuse."""

        if not self.query_cache_enabled:
            return

        cache_key = self._build_query_cache_key(
            question, language, provider, top_k, store_type, tenant_id=tenant_id
        )
        ttl_to_use = ttl or self.query_cache_ttl

        async with self._query_cache_lock:
            if self._query_cache_blocked or tenant_id in self._failed_tenant_invalidations:
                return
            if self.query_cache_max_size <= 0:
                return
            # Enforce upper bound of cached entries
            if (
                cache_key not in self._query_cache_index
                and len(self._query_cache_index) >= self.query_cache_max_size
            ):
                # Evict the oldest entry in the index
                oldest_key = self._query_cache_index.pop(0)
                await self.delete(oldest_key)

            if tenant_id is not None and (self._l2_cache is not None or (self.config.l2_enabled and settings.enable_redis)):
                if not self._initialized:
                    await self.initialize()
                stored = self._l2_cache is not None and await self._l2_cache.set(cache_key, payload, ttl=ttl_to_use)
            else:
                stored = await self.set(cache_key, payload, ttl=ttl_to_use)

            if stored and cache_key not in self._query_cache_index:
                self._query_cache_index.append(cache_key)

    async def trim_caches(self, aggressive: bool = False) -> dict[str, int]:
        """Trim in-memory and Redis caches to reclaim memory.

        Args:
            aggressive: Whether to evict a larger portion of cached entries.

        Returns:
            Dict[str, int]: Number of entries removed per cache layer.
        """

        removed_l1 = 0
        removed_l2 = 0

        percent = 0.5 if aggressive else 0.25

        if self._l1_cache and hasattr(self._l1_cache, "trim"):
            removed_l1 = await self._l1_cache.trim(percent=percent)

        if self._l2_cache and hasattr(self._l2_cache, "trim"):
            removed_l2 = await self._l2_cache.trim(percent=percent)

        async with self._query_cache_lock:
            if aggressive:
                # Clear bookkeeping indexes entirely when aggressive
                self._query_cache_index.clear()
            else:
                # Keep index in sync with existing keys by dropping oldest portion
                to_remove = int(len(self._query_cache_index) * percent)
                if to_remove > 0:
                    del self._query_cache_index[:to_remove]

        return {"l1": removed_l1, "l2": removed_l2}

    async def _ensure_redis_for_invalidation(self) -> None:
        """Explicit invalidation may retry a failed Redis startup."""
        if self.config.l2_enabled and settings.enable_redis and self._l2_cache is None:
            async with self._initialize_lock:
                if self._l2_cache is None:
                    candidate = RedisCache(default_ttl=self.config.l2_ttl)
                    try:
                        if not await candidate.ping():
                            raise ConnectionError("Redis unavailable")
                    except BaseException:
                        await candidate.close()
                        raise
                    self._l2_cache = candidate

    async def clear(self) -> bool:
        """Clear owned cache levels; incomplete invalidation blocks exact helpers."""
        if not self._initialized:
            await self.initialize()

        async with self._query_cache_lock:
            self._query_cache_blocked = True
            success = True
            try:
                await self._ensure_redis_for_invalidation()
                if self._l2_cache and not await self._l2_cache.clear():
                    success = False
            except Exception as exc:
                logger.warning("Shared cache clear incomplete", error_type=type(exc).__name__)
                success = False
            if self._l1_cache and not await self._l1_cache.clear():
                success = False
            if self._semantic_cache is not None:
                success = await self.clear_semantic_cache() and success

            self._query_cache_index.clear()
            if success:
                self._failed_tenant_invalidations.clear()
                self._query_cache_blocked = False
            return success

    # Specialized caching methods

    async def cache_embedding(
        self, text: str, model: str, embedding: list[float]
    ) -> bool:
        """
        Cache an embedding with optimized TTL.

        Args:
            text: Original text
            model: Embedding model name
            embedding: Embedding vector

        Returns:
            True if successful, False otherwise
        """
        key = CacheKey.embedding(text, model)
        return await self.set(key, embedding, self.config.embedding_ttl)

    async def get_cached_embedding(
        self, text: str, model: str
    ) -> list[float] | None:
        """
        Get a cached embedding.

        Args:
            text: Original text
            model: Embedding model name

        Returns:
            Cached embedding or None if not found
        """
        key = CacheKey.embedding(text, model)
        return await self.get(key)

    async def cache_document_chunks(
        self, source: str, chunks: list[str], chunk_size: int, overlap: int
    ) -> bool:
        """
        Cache document chunks.

        Args:
            source: Document source
            chunks: Text chunks
            chunk_size: Chunk size used
            overlap: Overlap used

        Returns:
            True if successful, False otherwise
        """
        key = CacheKey.document_chunks(source, chunk_size, overlap)

        cache_data = {
            "chunks": chunks,
            "chunk_size": chunk_size,
            "overlap": overlap,
            "timestamp": time.time(),
        }

        return await self.set(key, cache_data, self.config.l2_ttl)

    async def get_cached_document_chunks(
        self, source: str, chunk_size: int, overlap: int
    ) -> list[str] | None:
        """
        Get cached document chunks.

        Args:
            source: Document source
            chunk_size: Chunk size used
            overlap: Overlap used

        Returns:
            Cached chunks or None if not found
        """
        key = CacheKey.document_chunks(source, chunk_size, overlap)
        cache_data = await self.get(key)

        if cache_data and isinstance(cache_data, dict):
            chunks = cache_data.get("chunks")
            if isinstance(chunks, list) and all(
                isinstance(chunk, str) for chunk in chunks
            ):
                return chunks

        return None

    # Semantic cache methods

    async def get_semantic_answer(
        self,
        query: str,
        *,
        tenant_id: str | None = None,
        index_version: str | None = None,
        embedding_model: str | None = None,
        prompt_version: str | None = None,
        retrieval_strategy: str | None = None,
    ) -> dict[str, Any] | None:
        """
        Get a semantically similar answer from the cache.

        Args:
            query: User query
            tenant_id: Optional tenant identifier for cache isolation

        Returns:
            Cached answer with metadata or None if not found
        """
        if not self._initialized:
            await self.initialize()

        if not self._semantic_cache:
            return None

        try:
            cached_entry = await self._semantic_cache.get_similar_answer(
                query,
                tenant_id=tenant_id,
                index_version=index_version,
                embedding_model=embedding_model,
                prompt_version=prompt_version,
                retrieval_strategy=retrieval_strategy,
            )
            if cached_entry:
                # Record metrics
                if self._cache_metrics:
                    self._cache_metrics.record_cache_hit()

                return {
                    "answer": cached_entry.answer,
                    "context": cached_entry.context,
                    "confidence": cached_entry.confidence_score,
                    "metadata": cached_entry.metadata,
                    "cached": True,
                }
            else:
                # Record metrics
                if self._cache_metrics:
                    self._cache_metrics.record_cache_miss()

                return None

        except Exception as e:
            logger.error(f"Error getting semantic answer: {e!s}")
            return None

    async def cache_semantic_answer(
        self,
        query: str,
        answer: str,
        context: list[str],
        metadata: dict[str, Any],
        confidence_score: float = 1.0,
        *,
        tenant_id: str | None = None,
        index_version: str | None = None,
        embedding_model: str | None = None,
        prompt_version: str | None = None,
        retrieval_strategy: str | None = None,
    ) -> bool:
        """
        Cache a semantic answer.

        Args:
            query: User query
            answer: Generated answer
            context: Context chunks used
            metadata: Additional metadata
            confidence_score: Confidence score of the answer
            tenant_id: Optional tenant identifier for cache isolation

        Returns:
            True if successful, False otherwise
        """
        if not self._initialized:
            await self.initialize()

        if not self._semantic_cache:
            return False

        try:
            published = await self._semantic_cache.cache_answer(
                query=query,
                answer=answer,
                context=context,
                metadata=metadata,
                confidence_score=confidence_score,
                tenant_id=tenant_id,
                index_version=index_version,
                embedding_model=embedding_model,
                prompt_version=prompt_version,
                retrieval_strategy=retrieval_strategy,
            )

            # Update metrics only after successful publication.
            if published and self._cache_metrics:
                self._cache_metrics.update_cache_size(len(self._semantic_cache.cache))

            return published

        except Exception as e:
            logger.error(f"Error caching semantic answer: {e!s}")
            return False

    async def get_semantic_cache_stats(self) -> dict[str, Any]:
        """
        Get semantic cache statistics.

        Returns:
            Dictionary containing semantic cache statistics
        """
        if not self._initialized:
            await self.initialize()

        if not self._semantic_cache:
            return {"error": "Semantic cache not initialized"}

        try:
            stats = await self._semantic_cache.get_cache_stats()

            # Add metrics if available
            if self._cache_metrics:
                metrics_summary = self._cache_metrics.get_metrics_summary()
                stats.update(metrics_summary)

            return stats

        except Exception as e:
            logger.error(f"Error getting semantic cache stats: {e!s}")
            return {"error": str(e)}

    async def clear_semantic_cache(self, tenant_id: str | None = None) -> bool:
        """Clear the semantic cache (globally or scoped to ``tenant_id``)."""
        if not self._initialized:
            await self.initialize()

        if not self._semantic_cache:
            return False

        try:
            await self._semantic_cache.clear_cache(tenant_id=tenant_id)

            # Reset metrics only when clearing globally
            if tenant_id is None and self._cache_metrics:
                self._cache_metrics.update_cache_size(0)

            return True

        except Exception as e:
            logger.error(f"Error clearing semantic cache: {e!s}")
            return False

    async def clear_tenant_cache(self, tenant_id: str) -> bool:
        """Clear all L1, L2, and semantic cache entries belonging to ``tenant_id``."""
        from ragbot.multi_tenant.isolation import validate_tenant_id

        validate_tenant_id(tenant_id)
        if not self._initialized:
            await self.initialize()

        pattern = f"{self._query_cache_prefix}tenant:{tenant_id}:*"
        async with self._query_cache_lock:
            if tenant_id not in self._failed_tenant_invalidations:
                if len(self._failed_tenant_invalidations) >= max(1, self.query_cache_max_size):
                    self._query_cache_blocked = True
                    logger.warning("Exact helper invalidation tracking saturated")
                else:
                    self._failed_tenant_invalidations.add(tenant_id)
            success = True
            try:
                await self._ensure_redis_for_invalidation()
                await self.invalidate_pattern(pattern, strict=True)
            except Exception:
                success = False
            self._query_cache_index = [
                k
                for k in self._query_cache_index
                if not k.startswith(f"{self._query_cache_prefix}tenant:{tenant_id}:")
            ]
            if self._semantic_cache is not None:
                success = await self.clear_semantic_cache(tenant_id=tenant_id) and success
            if success:
                self._failed_tenant_invalidations.discard(tenant_id)
            return success

    async def invalidate_pattern(self, pattern: str, *, strict: bool = False) -> int:
        """
        Invalidate cache entries matching a pattern.

        Args:
            pattern: Pattern to match (supports wildcards)

        Returns:
            Number of keys invalidated
        """
        if not self._initialized:
            await self.initialize()

        invalidated = 0
        failed = self.config.l2_enabled and settings.enable_redis and self._l2_cache is None

        # For Redis, use bounded SCAN instead of blocking KEYS
        if self._l2_cache:
            try:
                if hasattr(self._l2_cache, "clear_namespace"):
                    invalidated += await self._l2_cache.clear_namespace(pattern, strict=strict)
                else:
                    redis = await self._l2_cache._get_redis()
                    keys = [key async for key in redis.scan_iter(match=pattern, count=200)]
                    if keys:
                        await redis.delete(*keys)
                        invalidated += len(keys)
            except Exception as e:
                failed = True
                logger.error("Error invalidating Redis namespace", error_type=type(e).__name__)

        # For memory cache, we need to iterate (less efficient)
        if self._l1_cache:
            try:
                import fnmatch

                keys_to_delete = [
                    key
                    for key in self._l1_cache._cache
                    if fnmatch.fnmatch(key, pattern)
                ]

                for key in keys_to_delete:
                    await self._l1_cache.delete(key)
                    invalidated += 1

            except Exception as e:
                failed = True
                logger.error("Error invalidating memory cache namespace", error_type=type(e).__name__)

        if strict and failed:
            raise RuntimeError("Cache namespace invalidation incomplete")
        logger.info("Cache entries invalidated", count=invalidated, incomplete=failed)
        return invalidated

    async def get_cache_stats(self) -> dict[str, Any]:
        """
        Get comprehensive cache statistics.

        Returns:
            Dictionary containing cache statistics
        """
        if not self._initialized:
            await self.initialize()

        stats: dict[str, Any] = {
            "config": {
                "l1_enabled": self.config.l1_enabled,
                "l2_enabled": self.config.l2_enabled,
                "l1_ttl": self.config.l1_ttl,
                "l2_ttl": self.config.l2_ttl,
                "embedding_ttl": self.config.embedding_ttl,
                "query_ttl": self.config.query_ttl,
            }
        }

        # L1 cache stats
        if self._l1_cache:
            stats["l1_cache"] = self._l1_cache.get_cache_info()

        # L2 cache stats
        if self._l2_cache:
            stats["l2_cache"] = await self._l2_cache.get_cache_info()

        return stats

    async def health_check(self) -> dict[str, Any]:
        """
        Perform health check on all cache backends.

        Returns:
            Health check results
        """
        if not self._initialized:
            await self.initialize()

        health: dict[str, Any] = {"overall_status": "healthy", "checks": {}}

        # Check L1 cache
        if self._l1_cache:
            try:
                test_key = "health_check_l1"
                test_value = "test"

                await self._l1_cache.set(test_key, test_value, 10)
                retrieved = await self._l1_cache.get(test_key)
                await self._l1_cache.delete(test_key)

                if retrieved == test_value:
                    health["checks"]["l1_cache"] = "healthy"
                else:
                    health["checks"]["l1_cache"] = "unhealthy"
                    health["overall_status"] = "degraded"

            except Exception as e:
                health["checks"]["l1_cache"] = f"error: {e!s}"
                health["overall_status"] = "degraded"

        # Check L2 cache
        if self._l2_cache:
            try:
                if await self._l2_cache.ping():
                    health["checks"]["l2_cache"] = "healthy"
                else:
                    health["checks"]["l2_cache"] = "unhealthy"
                    health["overall_status"] = "degraded"

            except Exception as e:
                health["checks"]["l2_cache"] = f"error: {e!s}"
                health["overall_status"] = "degraded"

        return health

    async def close(self) -> None:
        """Close all owned backends after startup has released its lock."""
        async with self._initialize_lock:
            await self._close_backends()

    async def _close_backends(self) -> None:
        self._initialized = False
        for attribute in ("_l1_cache", "_l2_cache", "_semantic_cache"):
            backend = getattr(self, attribute)
            setattr(self, attribute, None)
            if backend is not None:
                try:
                    await backend.close()
                except Exception as e:
                    logger.warning("Cache backend close failed", backend=attribute,
                                   error_type=type(e).__name__)
        self._cache_metrics = None
        self._query_cache_index.clear()
        logger.info("CacheManager closed")


# Global cache manager instance
cache_manager = CacheManager()
