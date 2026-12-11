# Tenant isolation evidence

The existing service constructs tenant-specific stores/retrievers. Research snapshots require the tenant_id metadata to match before fusion; Candidate and fuse reject mismatched tenants, even zero-weight inputs. Each synthetic pilot split uses independent per-tenant FAISS and keyword indexes. All 96 queries times four strategies completed with zero observed candidate scope violations; scale runs also completed without violations. This establishes only the tested paths, not all backend or service configurations.

Three red regressions reproduced incorrect reranker cache reuse for different candidate sets, including direct reuse across tenants and caller mutation of cached results. Fingerprint, defensive copying, tenant invalidation, and in-flight generation guard now cover the reproduced cases. The normal service uses tenant-specific reranker instances, so a service API leak has not been established. Cache behavior with every model/back-end/authorization-policy transition remains unverified.

Final combined local evaluation + security + multi-tenant integration: 309 passed, 8 warnings (27 evaluation and 282 security/integration). Bandit medium/high passed. Full pytest cancelled after partial progress; local MyPy full dependency walk timed out with missing stubs. At the original checkpoint, live PostgreSQL/Redis-specific release gates and remote CI remained unverified. Continuation recovered successful remote CI at 36b728f, including real PostgreSQL RLS/auth (23 tests) and both full security jobs. The new checkpoint reproduced and corrected transient neural fallback caching and misleading hit/miss telemetry; combined local evaluation/security/multi-tenant integration 311 passed (8 warnings). These are component and scoped integration findings, not proof of an API-level cross-tenant exposure or exhaustive concurrency/authorization coverage. Fresh remote verification remains necessary.

## Reconnected continuation

Invalid neural score output and ineffective asyncio timeout reproduced and fixed; one worker per reranker instance remains active after timeout until inference finishes. Combined local focused suite 326 passed after final polish. Real public wrapper 96 calls preserved scoped candidate rankings and 24 verified cache hits. This is not a full authorization or live multi-backend audit.

## 2026-12-10: explicit owner-mismatch defense in depth

Two controlled red regressions reproduced (1) a foreign-labelled candidate from a test tenant backend reaching the generation context before the prior citation-only scope filter and (2) caller-supplied tenant metadata overriding the trusted storage owner. These are service-boundary reproductions using synthetic data, not evidence that a correctly configured production backend returned another tenant's documents. The new tenant-aware HybridRetriever contract was also missing before implementation.

| Boundary | New check | Evidence |
|---|---|---|
| Ingestion | Stamp trusted tenant at storage write, after caller/chunk metadata | Regression test |
| Keyword index population | Exclude explicit foreign ownership before token indexing | Mocked backend, real keyword/fusion code |
| Dense/keyword fusion | Exclude explicit foreign ownership before merge, including zero-weight input | Mocked backend, real hybrid code |
| Advanced basic retrieval | Exclude foreign candidates before reranker invocation | Mocked backend and inference, real AdvancedRetriever |
| Service result | Recheck before custom scoring and model context | Mocked retriever/backend and generator; answer echoes context |

All four new tests pass, 23 tests in the focused tenant storage module. Surrounding run before the fourth test: 52 passed, 1 skipped, 6 warnings, including local Chroma/Qdrant hybrid and multi-tenant integration. Security manifest grew from 391 to 395 tests, zero removals. The helper accepts legacy unlabelled documents from the caller's isolated store; physical/collection isolation remains authoritative. This does not certify malicious or misconfigured stores that remove or forge ownership labels, global authentication, backend-side pre-scoring filtering, or actual server-backed Qdrant/Chroma. Full current-head CI and live backend matrix remain outstanding.
