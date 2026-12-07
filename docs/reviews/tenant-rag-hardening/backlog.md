# TenantRAG Hardening Backlog

Ledger synced with `TenantRAG_Master_Execution_Prompt.md` and `EXECUTION_PROGRESS.md`.

| ID | Phase | Priority | Status | Title | Target Files / Scope |
|---|---|---|---|---|---|
| `ENV-01` | Phase 0 | P0 | `FIXED_VERIFIED` | Clone into `G:\Project\tenetrag` & verify tooling | Local workspace, Python, uv, PG 17.5, WSL Redis 6.0.16 |
| `ENV-02` | Phase 0 | P0 | `FIXED_VERIFIED` | Reconcile PR #7 & branch protection | GitHub branch protection, PR #7 -> `b539f02` |
| `ENV-03` | Phase 0 | P0 | `FIXED_VERIFIED` | Inventory and baseline reproduction | `docs/reviews/tenant-rag-hardening/`, `EXECUTION_PROGRESS.md` |
| `SEC-01` | Phase 4.1 | P0 | `FIXED_VERIFIED` | Authorization, identity, roles & API keys | `ragbot/multi_tenant/`, `ragbot/api/dependencies.py`, `ragbot/cli.py` |
| `SEC-02` | Phase 4.1 | P0 | `FIXED_VERIFIED` | Exhaustive cross-tenant A/B matrix across endpoints & backends | `ragbot/api/routes/`, `ragbot/services/rag_service.py`, `ragbot/rag/store/` |
| `SEC-03` | Phase 4.1 | P0 | `FIXED_VERIFIED` | Real PostgreSQL RLS, forced RLS, non-owner runtime role, migrations | `ragbot/database/`, `migrations/`, `tests/postgres/` |
| `SEC-04` | Phase 4.1 | P0 | `FIXED_VERIFIED` | Connection pool & transaction context leakage | `ragbot/database/engine.py`, `ragbot/multi_tenant/tenant_manager.py` |
| `SEC-05` | Phase 4.1 | P0 | `FIXED_VERIFIED` | Cache, storage, reset, and failure isolation | `ragbot/caching/`, `ragbot/api/routes/documents.py`, `ragbot/rag/store/` |
| `SEC-06` | Phase 4.1 | P0 | `FIXED_VERIFIED` | Tenant IDs, filesystem, Unicode, Windows reserved names | `ragbot/multi_tenant/isolation.py`, `ragbot/api/routes/documents.py`, `ragbot/services/document_service.py` |
| `SEC-07` | Phase 4.1 | P0 | `FIXED_VERIFIED` | SSRF and URL ingestion | `ragbot/rag/loaders/` |
| `SEC-08` | Phase 4.1 | P0 | `FIXED_VERIFIED` | API-key expiration, revocation & distributed state | `ragbot/multi_tenant/tenant_auth.py`, `ragbot/database/repositories.py` |
| `SEC-09` | Phase 4.1 | P0 | `FIXED_VERIFIED` | Tenant-specific backup, restore, manifest, key isolation | `ragbot/security/secure_backup.py`, `ragbot/cli.py` |
| `SEC-10` | Phase 4.1 | P0 | `FIXED_VERIFIED` | Privacy-safe logs, metrics, tracing | `ragbot/outputs/logger.py`, `ragbot/api/routes/` |
| `SEC-11` | Phase 4.1 | P0 | `FIXED_VERIFIED` | Prompt injection & retrieved content trust boundary | `ragbot/rag/qa/prompting.py`, `ragbot/rag/qa/chain.py`, `ragbot/services/rag_service.py` |
| `SEC-12` | Phase 4.1 | P0 | `FIXED_VERIFIED` | Encryption at rest & truthful security contract | `ragbot/security/key_manager.py`, `ragbot/security/secure_backup.py`, `SECURITY.md` |
| `SEC-13` | Phase 4.1 | P0 | `FIXED_VERIFIED` | Test credentials, secrets & dependency integrity | `.env.test*`, `env.example`, `ragbot/configs/settings.py` |
| `RAG-01`..`RAG-09` | Phase 4.2 | P1 | `TODO` | Bilingual eval corpus, metrics, baselines, semantic cache, judge, gate | `ragbot/caching/`, `ragbot/rag/retrieve/`, `ragbot/rag/qa/`, eval suite |
| `PERF-01`..`PERF-09` | Phase 4.3 | P1 | `TODO` | Benchmark protocol, 1..1000 tenants, ingest, cache, faults, soak, profiling, fixes, report | `benchmarks/`, `ragbot/services/rag_service.py`, `ragbot/__init__.py` |
| `PKG-01`..`PKG-07`, `DOC-01`..`DOC-02`, `CI-01`..`CI-04` | Phase 4.4 | P0/P1 | `TODO` | Lock/deps, hygiene, docs parity, wheel/sdist CLI, Docker/Compose, coverage/mutation, SBOM, branch rules, PyPI release | `pyproject.toml`, `docs/`, `tests/`, `.github/workflows/` |
| `PROD-01`..`PROD-06` | Phase 4.5 | P1/P2 | `TODO` | Two-tenant demo, onboarding, case study/ADRs, framework comparison, review packet, profile/portfolio | `examples/`, `docs/`, external profile repos |
