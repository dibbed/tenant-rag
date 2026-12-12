# ADR-0006: Single-owner tenant serving boundary

Status: Accepted for the scoped Phase 6 research branch; distributed rollout rejected.

Tenant stores and keyword/revision state are process-local. Redis can coordinate rate limits and shared cache operations, not an atomic mutation across FAISS, embedded Chroma, Qdrant, semantic cache, and native inference. The verified revision fence discards stale local generation after a completed local mutation; it cannot recall a prompt already sent to a provider.

Decision: the package launcher rejects more than one worker in multi-tenant serving (reload remains one worker). The real FastAPI lifespan holds OS file locks on the canonical configured data directory and selected local tenant index root before service initialization and until shutdown. A competing cooperating local API process fails startup rather than opening the index. Independently configured local roots can be served separately. No new dependency: filelock is already a core dependency.

Migration: set WORKERS=1 and one replica per tenant dataset; stop the old owner before launching a replacement. Preserve local lockfiles while the owner runs; do not remove or move index roots while serving. Use local filesystems with supported OS locks. A leftover lockfile is not an active lock, and must not be used as a readiness signal. For remote vector stores, different host-local data roots, direct library use, custom lifespan, and external ingestion/mutation tools, this lock cannot enforce exclusive ownership; operators must avoid concurrent writers/servers. This is intentionally not a distributed lease or fencing token. No change to anonymous single-process development defaults or retrieval strategy defaults.

Tests: CLI rejection, independent process conflict and subsequent successful acquisition, disjoint roots, and fatal real-lifespan conflict before service initialization. Existing entrypoint suite remains compatible for non-tenant mode.

Distributed multi-writer consistency and cluster-wide model scheduling require a separate architecture and validation. They are explicitly out of the accepted serving scope, not implemented or certified by this ADR.

Verification: 12 topology/entrypoint tests passed; combined security/evaluation/Redis/backend/HTTP/demo/retriever/metrics/entrypoint suite: 516 passed, one network Qdrant skip, zero failures. Ruff and changed-runtime Bandit pass. Local MyPy exceeded timeout; exact-head CI remains mandatory. Previous c7248ef CI: 1294 passed/36 skipped per Python, security 404 each, real PostgreSQL 23, all 20 verification jobs and four packaging smoke tests passed.

## Phase 7 Stage 04 qualification supplement

The managed normal ASGI path fails startup on required-service failure, rejects preopened singleton adoption and unowned lazy request initialization, and uses the same configured FAISS root as the owner and maintenance protocol. Lifespan cleanup runs in finally under the owner context. Docker/Compose default to one worker and no reload; reload is a local development operation. A direct uvicorn multiprocess supervisor is unsupported even if the individual worker owner check refuses a second process. Do not infer readiness from a supervisor PID.

Canonical exact-root locks protect the same configured roots and aliases. Nested roots within one deployment are permitted; different deployments must use disjoint directory trees. Arbitrary ancestor/descendant overlap with different lock locations, custom lifespan/lifespan=off, external/direct-library writers and remote datasets shared across distinct local roots are not automatically fenced. Direct-library callers must hold equivalent exclusive ownership before opening stores through all close operations, or stop the managed owner first. Remote Qdrant is experimental and operator-bounded. This does not certify native-worker drain/cancellation, distributed or power-loss durability. See [Stage 04 owner audit](../releases/phase7/OWNER_LIFECYCLE_AUDIT.md).
