# Architecture Case Study: Why Tenant Partitioning and PostgreSQL Forced RLS Instead of Vector Metadata Filtering Alone

## Executive Summary

Multi-tenant Retrieval-Augmented Generation (RAG) systems frequently start with a single shared vector index plus a query-time predicate such as `filter={"tenant_id": caller_tenant}`. In production auditing and hardening of TenantRAG, metadata filtering alone proved insufficient across four orthogonal boundaries: retrieval indices, keyword/BM25 statistics, semantic/L2 caches, and control-plane authorization.

TenantRAG replaces single-layer metadata filtering with **defense-in-depth tenant partitioning**:

1. **Identity & Role Separation (`ragbot/api/dependencies.py`, `ragbot/multi_tenant/authorization.py`)**
2. **PostgreSQL 17 Forced Row-Level Security (`ragbot/database/tenant_context.py`, `alembic/` `phase5_0005`)**
3. **Fail-Closed Per-Tenant Vector Partitioning with Bounded LRU (`ragbot/services/rag_service.py`)**
4. **Tenant-Indexed Semantic & L2 Caches (`ragbot/caching/semantic_cache.py`)**

```mermaid
flowchart TD
    Req["HTTP Request (X-API-Key / Bearer + optional X-Tenant-ID)"] --> Edge["Edge Middleware (TrustedProxy, CORS, RateLimit, BodySizeLimit)"]
    Edge --> Auth["TenantAuth (scrypt API Key / SHA-256 Session Lookup)"]
    Auth -->|"SECURITY DEFINER RPC"| DB[("PostgreSQL 17 Forced RLS")]
    Auth --> Guard["Authorization Boundary (role checked separately from key perms)"]
    Guard -->|"Cross-tenant & not super_admin -> HTTP 403"| Reject["403 Forbidden / 401 Unauthorized"]
    Guard --> Service["RAGService"]
    Service --> Cache["SemanticCache (_tenant_index[tenant_id] + cache_version)"]
    Service --> StoreLRU["Bounded Tenant Store LRU (OrderedDict, max=64)"]
    StoreLRU -->|"Tenant Store Unavailable -> HTTP 503"| FailClosed["Fail-Closed TenantStorageError"]
    StoreLRU --> TenantDir["Isolated Store Partition (tenants/tenant_id/)"]
    DB -->|"SET LOCAL app.tenant_id + app.is_system_admin=false"| RLS["Policy + WITH CHECK Enforcement"]
```

---

## 1. Threat Model: Where Metadata-Filtering-Only Fails

| Failure Surface | Metadata-Filter-Only Risk | TenantRAG Control |
|---|---|---|
| **Default or missing filter argument** | A code path or wrapper omitting `tenant_id` silently scans all tenants or falls back to a shared store. | `RAGService.get_vector_store(tenant_id)` raises `TenantStorageError` (`HTTP 503`) if multi-tenant store resolution fails; never silently reads default store for a tenant request. |
| **Shared BM25 / keyword corpus** | Shared keyword indexes compute global IDF and score candidates across tenants before filtering, risking score distortion and fallback leakage. | Per-tenant vector stores and tenant-scoped keyword extractors isolate chunks and retrieval scoring by tenant partition. |
| **Semantic cache poisoning & cross-tenant hits** | Keying cached answers solely on embedding similarity returns Tenant A's answer to Tenant B on identical questions. | `SemanticCache` maintains `_tenant_index[tenant_id]` and hashes tenant + model + fact signature; queries scan only the caller's tenant bucket. |
| **Stale answer replay after ingest/reset** | Vector updates invalidate documents, while cached paraphrase answers continue serving deleted facts. | `ingest_document` and `reset_store(tenant_id)` increment tenant cache version and clear tenant cache buckets synchronously. |
| **Header spoofing & privilege escalation** | Accepting `X-Tenant-ID` ahead of token identity or marking custom API-key strings as `super_admin` bypasses tenant checks. | `AuthenticatedPrincipal` binds tenant from credential lookup; `AuthorizationLevel.SYSTEM_ADMIN` derives exclusively from `UserRole.SUPER_ADMIN`, never API key permissions. |
| **Database connection reuse / missing `WHERE`** | ORM bugs, raw SQL scripts, or pooled sessions forget `WHERE tenant_id = ?`. | Transaction-local `SET LOCAL app.tenant_id` + `ENABLE/FORCE ROW LEVEL SECURITY` + non-owner `NOBYPASSRLS` DB role (`tenantrag_app`). |

---

## 2. Database Layer: Forced RLS & Owner-Gated Privilege Separation

PostgreSQL (`alembic` revision `phase5_0005`) is the sole runtime authority for all seven relational tables (`tenants`, `tenant_users`, `tenant_api_keys`, `tenant_quotas`, `tenant_usage`, `tenant_audit_logs`, `tenant_sessions`). Legacy SQLite helpers exist solely for offline migration (`ragbot/configs/migrate.py`) and isolated unit tests.

Key design guarantees verified on live PostgreSQL 17 (`tests/postgres/test_phase5_postgres.py`):

- **Forced RLS for Table Owners Too:** `ENABLE ROW LEVEL SECURITY` + `FORCE ROW LEVEL SECURITY` ensure even owner connections cannot accidentally skip policies unless explicitly entering owner-gated system mode.
- **Unforgeable Runtime GUC:** `set_tenant_context(session, tenant_id)` calls `pg_catalog.set_config('app.is_system_admin', 'false', true)` and `pg_catalog.set_config('app.tenant_id', normalized, true)` scoped strictly to the current transaction (`is_local = true`). Policy expressions accept `app.is_system_admin = 'true'` **only** when `current_user` is the table owner. Thus a compromised or buggy `tenantrag_app` runtime session cannot escalate itself across tenants even if it executes `SET LOCAL app.is_system_admin = 'true'`.
- **Narrow `SECURITY DEFINER` Bootstraps:** Pre-authentication token resolution (`lookup_api_key_auth`, `lookup_session_auth`) and maintenance tasks (`list_tenant_ids_admin`, `deactivate_expired_api_keys_admin`, `delete_expired_sessions_admin`) run through five owner-owned functions with `search_path` pinned and `PUBLIC` execution revoked.

---

## 3. Retrieval & Memory Layer: Partitioned Stores with Bounded LRU

Isolating every tenant into its own store partition (`tenants/<tenant_id>/`) prevents cross-tenant KNN neighbor contamination and allows `reset_store(tenant_id)` to call `store.clear()` (`AwaitableStoreProxy` forwarding to `FAISSStore`, `ChromaStore`, or `QdrantStore`) without expensive metadata re-indexing or accidental multi-tenant deletion.

However, unbounded in-memory caching of per-tenant stores causes RSS to grow linearly with tenant count. Phase 4.3 (`PERF-04`) replaced unbounded dictionaries with an `OrderedDict` LRU capped by `MultiTenantSettings.max_cached_tenant_stores` (default `64`).

Measured impact across **1,000 distinct tenants** (`docs/reviews/tenant-rag-hardening/performance-report.md`):

- Resident cached tenant stores dropped from `1,000` to `64` (`-93.6%`).
- Incremental RSS growth dropped from `+5.19 MB` to `+0.04 MB` for 1,000 synthetic empty stores (`FAISSStore` footprint is larger when vectors are populated).
- Evicted tenant stores cleanly reload from their persisted directory partition on next request.

### Tradeoffs & Operational Considerations

- **Cold eviction latency:** When active tenants exceed `max_cached_tenant_stores`, evicted tenants incur disk reload latency on their next request. Operators hosting >64 concurrently active tenants can tune `MULTI_TENANT_MAX_CACHED_TENANT_STORES` per worker RAM budget.
- **Connection pool vs tenant context:** Because `app.tenant_id` is transaction-local (`is_local = true`), connection pooling (e.g., `asyncpg` pool) never leaks a prior request's tenant context across transactions, provided application code never commits raw connections without resetting transaction boundaries.
- **Backup & Restore:** `SecureBackupManager` wraps exported artifacts in an HMAC-SHA256 verified archive carrying an explicit `tenant_id` manifest (`SEC-07`), rejecting cross-tenant restores and path traversal entries before extracting files.

---

## 4. Explicit Security & Encryption Boundaries

- **Transport & Proxy Trust:** Trusted proxy headers (`X-Forwarded-For`, `X-Real-IP`) are honored strictly from `SECURITY_TRUSTED_PROXIES`; arbitrary clients cannot spoof IP rate-limit buckets.
- **In-Process Plaintext Window:** While optional `EncryptionManager` can encrypt stored vector payloads (`AES-256-GCM`) and backups use authenticated envelopes, retrieved chunks and LLM prompts necessarily exist in worker process RAM during embedding, reranking, and upstream LLM HTTP calls.
- **Deployment Dependencies:** Database disk/backup encryption, TLS (`sslmode=verify-full` for PostgreSQL, `rediss://` for Redis), KMS key management for runtime secrets, and multi-worker secret rotation remain operator infrastructure responsibilities outside the Python package.
