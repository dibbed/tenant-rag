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
| `RAG-01` | Phase 4.2 | P1 | `FIXED_VERIFIED` | Versioned bilingual (EN/FA) evaluation corpus (`160` queries) | `evals/bilingual_corpus_v1/`, `ragbot/evaluation/corpus.py` |
| `RAG-02` | Phase 4.2 | P1 | `FIXED_VERIFIED` | Gold answers, passage IDs, citations & review protocol | `evals/README.md`, `evals/bilingual_corpus_v1/manifest.json` |
| `RAG-03` | Phase 4.2 | P1 | `FIXED_VERIFIED` | Retrieval metrics & `ragbot-cli eval` CLI evaluator | `ragbot/evaluation/metrics.py`, `ragbot/cli.py` |
| `RAG-04` | Phase 4.2 | P1 | `FIXED_VERIFIED` | Groundedness, citation precision/recall & abstention eval | `ragbot/evaluation/runner.py`, `ragbot/evaluation/metrics.py` |
| `RAG-05` | Phase 4.2 | P1 | `FIXED_VERIFIED` | Semantic cache fact guards & bilingual query normalization | `ragbot/caching/semantic_cache.py`, `ragbot/rag/text_normalization.py` |
| `RAG-06` | Phase 4.2 | P1 | `FIXED_VERIFIED` | Tenant/version cache lifecycle invalidation on mutations | `ragbot/caching/cache_manager.py`, `ragbot/services/rag_service.py` |
| `RAG-07` | Phase 4.2 | P1 | `FIXED_VERIFIED` | Versioned `RUBRIC_V1` judge (offline + optional LLM adapter) | `ragbot/evaluation/judge.py` |
| `RAG-08` | Phase 4.2 | P1 | `FIXED_VERIFIED` | Controlled BM25/dense/hybrid/reranked baselines & fixes | `ragbot/rag/retrieve/`, `ragbot/rag/chunkers/adaptive_chunker.py` |
| `RAG-09` | Phase 4.2 | P1 | `FIXED_VERIFIED` | CI evaluation gate & error analysis report | `scripts/verification/run_rag_eval.py`, `docs/reviews/tenant-rag-hardening/rag-evaluation-report.md` |
| `PERF-01`..`PERF-09` | Phase 4.3 | P1 | `FIXED_VERIFIED` | Benchmark protocol, 1..1000 tenants, ingest, cache, faults, soak, profiling, fixes, report | `benchmarks/`, `ragbot/__init__.py`, `ragbot/services/rag_service.py`, `ragbot/caching/{semantic_cache.py,redis_cache.py}`, `ragbot/rag/store/faiss_store.py`, `tests/unit/test_performance_benchmarks.py` |
| `PKG-01`..`PKG-05`, `DOC-01`..`DOC-02`, `CI-01`..`CI-04` | Phase 4.4 | P0/P1 | `FIXED_VERIFIED` | Lock/deps, hygiene, docs/OpenAPI parity, wheel/sdist CLI, PG migration, un-omitted cov, property+mutation, SBOM/secret scan | `pyproject.toml`, `MANIFEST.in`, `docs/`, `tests/`, `.github/workflows/`, `quality-and-packaging-report.md` |
| `PKG-06`..`PKG-07` | Phase 4.4 | P0/P1 | `IN_PROGRESS` | Authorized PyPI OIDC publish check, clean `pip install`, SemVer release & provenance | `.github/workflows/publish.yml`, `CHANGELOG.md` |
| `PROD-01`..`PROD-04` | Phase 4.5 | P1/P2 | `FIXED_VERIFIED` | Two-tenant demo (`examples/two_tenant_demo.py`) + proxy/flush bug fixes, bilingual onboarding, case study/ADRs, bounded comparison | `examples/`, `docs/`, `ragbot/` |
| `PROD-05` | Phase 4.5 | P2 | `BLOCKED` | Independent human code review & 3–5 voluntary developer onboarding tests prepared in review packet + feedback template | `docs/reviews/tenant-rag-hardening/` |
| `PROD-06` | Phase 4.5 | P2 | `IN_PROGRESS` | GitHub profile (`dibbed/dibbed`) & portfolio (`dibbed/dibbed.github.io`) PRs pending `main` merge SHA | External profile repos |
