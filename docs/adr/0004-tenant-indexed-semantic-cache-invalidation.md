# ADR-0004: Tenant-Indexed Semantic Cache with Synchronous Version Invalidation

- **Status:** Accepted
- **Scope:** `ragbot/caching/semantic_cache.py`, `ragbot/caching/redis_cache.py`, `ragbot/services/rag_service.py`

## Context

Prior `SemanticCache` lookups scanned all entries across all tenants (`O(N)` total entries), accumulated expired entries lazily in background or post-scan cleanup, computed vector norms repeatedly inside loops, and only cleared entries asynchronously or without fact-version fencing. Meanwhile, unreachable Redis instances caused ~4-second request hangs due to default socket timeouts and zero reconnect backoff.

## Decision

1. **Secondary per-tenant bucket index (`_tenant_index`):** Lookups restrict similarity scanning strictly to the caller's tenant bucket and normalize vectors on write (`_unit_vectors`), achieving `0.1841 ms` mean lookup across 1,000 tenants.
2. **Synchronous expiry & generation invalidation:** Expired candidate entries are purged synchronously during candidate scans; `cache_version` / tenant cache clears are awaited inline on `ingest_document` and `reset_store(tenant_id)`.
3. **Fast-fail Redis resilience (`RedisCache`):** Cap socket/connect timeouts (`<= 0.5s`) and apply `2.0s` cooldown backoff after connection failure so unreachable Redis degrades cleanly in ~`0.5s` (down from `4.09s`) while preserving L1 fallback and process lifecycle cleanup (`aclose()`).

## Consequences

- Eliminates cross-tenant semantic cache pollution and post-reset stale answer replay.
- Requires keeping `SemanticCache` keys hash-bound to tenant ID, embedding model, and active fact version.
