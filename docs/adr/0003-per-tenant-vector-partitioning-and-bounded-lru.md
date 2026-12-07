# ADR-0003: Per-Tenant Vector Store Partitioning with Bounded LRU Eviction

- **Status:** Accepted
- **Scope:** `ragbot/services/rag_service.py`, `ragbot/configs/settings.py`, `ragbot/rag/store/factory.py`

## Context

Sharing a single mutable in-memory FAISS index across tenants creates cross-tenant reset hazards and KNN score pollution, whereas caching an unbounded dictionary of per-tenant store instances linearly exhausts worker RSS as tenant count scales (observed `1,000` cached instances and `+5.19 MB` baseline RSS overhead before Phase 4.3 hardening).

## Decision

1. **Per-tenant isolated store partitions:** Each tenant resolves to its own persisted subdirectory (`tenants/<tenant_id>/`) and retriever instance. Store resolution failures raise explicit `TenantStorageError` (`HTTP 503`), never silently falling back to the shared default store.
2. **Bounded `OrderedDict` LRU cache:** `RAGService._tenant_vector_stores` and `_tenant_retrievers` use bounded LRU eviction controlled by `MultiTenantSettings.max_cached_tenant_stores` (default `64`, verified `<= 64` resident stores under 1,000-tenant stress tests).
3. **Consistent proxy delegation:** `AwaitableStoreProxy` explicitly delegates `clear()`, `save()`, `load()`, `update_documents()`, `search_with_metadata_filter()`, `hybrid_search()`, `semantic_search()`, `get_document*()`, `health_check()`, and `get_stats()` so factory-wrapped tenant stores support `POST /api/v1/documents/reset` cleanly.

## Consequences

- Tenant resets are fast, deterministic, and isolated from sibling tenants.
- Workloads exceeding 64 hot tenants per worker re-open cold tenant stores from disk on cache miss; operators can adjust `MULTI_TENANT_MAX_CACHED_TENANT_STORES` to match memory budgets.
