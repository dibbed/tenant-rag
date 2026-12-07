# TenantRAG Hardening Backlog

Ledger synced with `TenantRAG_Master_Execution_Prompt.md` and `EXECUTION_PROGRESS.md`.

| ID | Phase | Priority | Status | Title | Target Files / Scope |
|---|---|---|---|---|---|
| `ENV-01` | Phase 0 | P0 | `FIXED_VERIFIED` | Clone into `G:\Project\tenetrag` & verify tooling | Local workspace, Python, uv, PG 17.5, WSL Redis 6.0.16 |
| `ENV-02` | Phase 0 | P0 | `FIXED_VERIFIED` | Reconcile PR #7 & branch protection | GitHub branch protection, PR #7 -> `b539f02` |
| `ENV-03` | Phase 0 | P0 | `FIXED_VERIFIED` | Inventory and baseline reproduction | `docs/reviews/tenant-rag-hardening/`, `EXECUTION_PROGRESS.md` |
| `SEC-01` | Phase 4.1 | P0 | `TODO` | Authorization, identity, roles & API keys | `ragbot/multi_tenant/`, `ragbot/api/dependencies.py`, `ragbot/cli.py` |
| `SEC-02` | Phase 4.1 | P0 | `TODO` | Exhaustive cross-tenant A/B matrix | All `/api/v1/*` routes, stores, caches, files |
| `SEC-03` | Phase 4.1 | P0 | `TODO` | Real PostgreSQL RLS & migrations | `migrations/versions/`, `ragbot/database/`, `tests/postgres/` |
| `SEC-04` | Phase 4.1 | P0 | `TODO` | Connection pool & transaction context leakage | `ragbot/database/engine.py`, `tenant_context.py`, `tenant_manager.py` |
| `SEC-05` | Phase 4.1 | P0 | `TODO` | Cache, storage, reset & failure isolation | `ragbot/caching/`, `ragbot/rag/store/`, `ragbot/services/rag_service.py` |
| `SEC-06` | Phase 4.1 | P0 | `TODO` | Tenant IDs, filesystem & archive handling | `ragbot/multi_tenant/isolation.py`, `faiss_store.py`, `secure_backup.py` |
| `SEC-07` | Phase 4.1 | P0 | `TODO` | SSRF & URL ingestion | `ragbot/rag/loaders/url_guard.py`, `url.py`, `html_loader.py` |
| `SEC-08` | Phase 4.1 | P0 | `TODO` | API-key expiration, revocation & multi-worker state | `ragbot/multi_tenant/tenant_auth.py`, `api_key_hashing.py` |
| `SEC-09` | Phase 4.1 | P0 | `TODO` | Tenant-specific backup, restore & recovery | `ragbot/security/secure_backup.py`, `ragbot/cli.py` |
| `SEC-10` | Phase 4.1 | P0 | `TODO` | Privacy-safe logs, metrics & tracing | `ragbot/outputs/logger.py`, `metrics.py`, `api/routes/*`, `tenant_analytics.py` |
| `SEC-11` | Phase 4.1 | P0 | `TODO` | Prompt injection & retrieved content trust boundary | `ragbot/rag/qa/prompting.py`, `chain.py`, `rag_service.py` |
| `SEC-12` | Phase 4.1 | P0 | `TODO` | Encryption at rest & truthful security contract | `ragbot/security/encryption.py`, `key_manager.py`, `SECURITY.md` |
| `SEC-13` | Phase 4.1 | P0 | `TODO` | Test credentials, secrets & dependency integrity | `.env.test*`, `env.example`, `ragbot/configs/settings.py`, CI secret scan |
| `RAG-01`..`RAG-09` | Phase 4.2 | P1 | `TODO` | Bilingual eval corpus, metrics, baselines, semantic cache, judge, gate | `ragbot/caching/`, `ragbot/rag/retrieve/`, `ragbot/rag/qa/`, eval suite |
| `PERF-01`..`PERF-09` | Phase 4.3 | P1 | `TODO` | Benchmark protocol, 1..1000 tenants, ingest, cache, faults, soak, profiling, fixes, report | `benchmarks/`, `ragbot/services/rag_service.py`, `ragbot/__init__.py` |
| `PKG-01`..`PKG-07`, `DOC-01`..`DOC-02`, `CI-01`..`CI-04` | Phase 4.4 | P0/P1 | `TODO` | Lock/deps, hygiene, docs parity, wheel/sdist CLI, Docker/Compose, coverage/mutation, SBOM, branch rules, PyPI release | `pyproject.toml`, `docs/`, `tests/`, `.github/workflows/` |
| `PROD-01`..`PROD-06` | Phase 4.5 | P1/P2 | `TODO` | Two-tenant demo, onboarding, case study/ADRs, framework comparison, review packet, profile/portfolio | `examples/`, `docs/`, external profile repos |
