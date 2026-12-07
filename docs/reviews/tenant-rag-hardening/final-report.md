# TenantRAG Final Engineering, Security, Performance & Release Readiness Report

**Repository:** [https://github.com/dibbed/tenant-rag](https://github.com/dibbed/tenant-rag)  
**Authoritative Progress Ledger:** [EXECUTION_PROGRESS.md](../../../EXECUTION_PROGRESS.md)  
**Changelog:** [CHANGELOG.md](../../../CHANGELOG.md)

---

## 1. Repository Overview & Hardened Architecture

TenantRAG (`tenant-rag`, package `ragbot`, version `1.0.0`, Python `>=3.11.5,<3.13`) is an API-first multi-tenant Retrieval-Augmented Generation (RAG) platform built on FastAPI, SQLAlchemy 2.x async/Alembic + PostgreSQL 17, FAISS/Chroma/Qdrant vector storage, and L1/L2/semantic caching with bilingual English/Persian retrieval support.

The hardened multi-layered architecture enforces isolation at four independent boundaries:

1. **Edge Protection (`ragbot/api/edge/`):** Trusted proxy header resolution (`TrustedProxyMiddleware`), strict CORS origin allowlisting, per-principal or client-address sliding-window rate limiting (`RateLimitMiddleware`, Redis-backed or instance-local fallback), UTF-8 byte upload limits (`BodySizeLimitMiddleware`, `HTTP 413`), and SSRF validation with redirect header stripping in URL ingestion.
2. **Authentication & Authorization (`ragbot/multi_tenant/`, `ragbot/api/dependencies.py`):** Salted `scrypt` API keys (`rgb_<key_id>_<secret>`) and SHA-256 interactive sessions validated in constant time, strict role-vs-permission separation (`AuthorizationLevel.SYSTEM_ADMIN` exclusively from `UserRole.SUPER_ADMIN`, never API key permissions), cross-tenant `X-Tenant-ID` rejection (`HTTP 403`), fail-closed single-tenant anonymous access (`HTTP 401` unless `ENVIRONMENT=development` and `ALLOW_ANONYMOUS=true`), and admin+`delete_documents` enforcement on `/api/v1/documents/reset`.
3. **Database Authority (`ragbot/database/`, `alembic/` `phase5_0005`):** PostgreSQL 17 is the sole runtime tenant store across seven tables with `ENABLE ROW LEVEL SECURITY` and `FORCE ROW LEVEL SECURITY`, a non-owner `NOBYPASSRLS` runtime role (`tenantrag_app`), transaction-local `SET LOCAL app.tenant_id`, owner-gated `app.is_system_admin`, and five narrow `SECURITY DEFINER` bootstrap/cleanup functions with pinned `search_path` and `PUBLIC` execution revoked.
4. **Vector Partitioning & Caching (`ragbot/services/rag_service.py`, `ragbot/caching/semantic_cache.py`, `ragbot/rag/store/factory.py`):** Per-tenant vector stores bounded by `OrderedDict` LRU (`max_cached_tenant_stores = 64`), fail-closed `TenantStorageError` (`HTTP 503`), `AwaitableStoreProxy` delegation across store lifecycle methods (including `clear()`), and `_tenant_index` + pre-normalized unit vectors in `SemanticCache` with synchronous version invalidation on ingest and reset.

See also:
- [System Architecture](../../ARCHITECTURE.md)
- [Case Study: Tenant Partitioning & PostgreSQL RLS](../../architecture/tenant-partitioning-rls-case-study.md)
- [Architecture Decision Records (`docs/adr/`)](../../adr/README.md)

---

## 2. Implemented Fixes & Roadmap Summary (`53` Tracked Tasks)

52 of 53 roadmap tasks are verified; one remains blocked by independent human review and volunteer feedback. Engineering changes were integrated across protected PRs (`PR #7`, `PR #8`, `PR #9`, `PR #10`, `PR #11`, `PR #12`, `PR #13`, and Phase 4.5 PR):

- **Phase 0 (`ENV-01`..`ENV-03`) — `FIXED_VERIFIED` (`PR #7`, `PR #8`):** Reconciled main protection (`strict: true`, `enforce_admins: true`, 11 required checks), verification scripts, and real PostgreSQL 17.5 / Redis 6.0.16 test runtimes.
- **Phase 4.1 (`SEC-01`..`SEC-13`) — `FIXED_VERIFIED` (`PR #9`, `4f85249`):** Remediated authorization escalation, role-downgrade session invalidation, SSRF/redirect leakage, log secret leakage, backup manifest/HMAC validation, prompt trust-boundary framing, connection-pool RLS leakage, and fail-closed tenant storage errors.
- **Phase 4.2 (`RAG-01`..`RAG-09`) — `FIXED_VERIFIED` (`PR #10`, `ae419fe`; `PR #11`, `b06983e`):** Built versioned 160-query bilingual EN/FA corpus (`evals/bilingual_corpus_v1/`), ZWNJ/numeral normalization & stemming (`ragbot/rag/text_normalization.py`), BM25+bigram keyword retrieval, RRF hybrid sync, chunker/reranker fixes, `RUBRIC_V1` judge, and blocking CI evaluation gate (`scripts/verification/run_rag_eval.py`).
- **Phase 4.3 (`PERF-01`..`PERF-09`) — `FIXED_VERIFIED` (`PR #12`, `7b9f779`):** Built matched-baseline telemetry (`benchmarks/suite.py`), PEP 562 lazy package exports (`28x–39x` cold startup speedup, `-91%` to `-94%` RSS), bounded `OrderedDict` tenant LRU (`1,000 -> 64` resident stores), `_tenant_index` semantic cache optimization (`0.303 -> 0.184 ms`), FAISS thread lock & `asyncio.to_thread` save offload, `MemoryOptimizer` loop guard, and Redis connect-timeout/backoff (`4,089 -> 503 ms`).
- **Phase 4.4 (`PKG-01`..`PKG-05`, `DOC-01`..`DOC-02`, `CI-01`..`CI-04`) — `FIXED_VERIFIED` (`PR #13`, `0036378`):** Validated `uv.lock` (`249` pkgs) / `requirements.txt` parity, aligned Python `>=3.11.5,<3.13`, isolated runtime `pip-audit` (`133` pkgs, `0` findings), archived legacy `.docx`/`.txt` docs (`docs/legacy/`), packaged `ragbot/configs/env.example` with outside-checkout support, verified clean outside-checkout Wheel/sdist installs and empty PG `alembic upgrade head`, aligned `docs/API.md` & OpenAPI contract tests, removed coverage omits & enabled `branch = true`, added Hypothesis & AST mutation suites, and wired `secret_scan.py` & CycloneDX SBOM (`167` components) into CI/publish workflows.
- **Phase 4.4 Release (`PKG-06`..`PKG-07`) — `FIXED_VERIFIED`:** Initial publish run `47853019338` was blocked by an upstream PyPI upload freeze. After recovery, exact-commit [Verification Pipeline](https://github.com/dibbed/tenant-rag/actions/runs/47861597937) and [OIDC publication](https://github.com/dibbed/tenant-rag/actions/runs/47893936093) passed for `6ca0099601ba5cabd6c58e8a20a5bf781c0c2d84`. [PyPI 1.0.0](https://pypi.org/project/tenant-rag/1.0.0/) wheel and sdist checksums match the CI artifacts; direct registry install in a separate Windows Python 3.12.8 environment passed compatibility (134 installed distributions), import/version and both CLI checks. The [v1.0.0 GitHub release](https://github.com/dibbed/tenant-rag/releases/tag/v1.0.0) points to the exact SHA and contains verified distribution files, SHA-256 checksums, the build environment SBOM (30 components), and a Windows/Python 3.12 installed-runtime SBOM (133 dependency components). These environment-specific SBOMs are distinct from the earlier 167-component development environment inventory.
- **Phase 4.5 (`PROD-01`..`PROD-04`) — `FIXED_VERIFIED`:** Added executable two-tenant demo (`examples/two_tenant_demo.py`) + e2e suite (`tests/e2e/test_two_tenant_demo.py`) verified under both offline mode and live PostgreSQL 17.5 RLS, diagnosing and fixing two production defects during verification (`AwaitableStoreProxy` delegation of `clear()`/`health_check()`/`get_stats()` in `ragbot/rag/store/factory.py` and missing `await session.flush()` before `tenant_api_keys` insert in `ragbot/multi_tenant/tenant_auth.py`). Added bilingual onboarding (`docs/ONBOARDING.md`, `docs/ONBOARDING.fa.md`), RLS case study & 5 ADRs (`docs/architecture/`, `docs/adr/`), and honest architectural comparison (`docs/COMPARISON.md`).
- **Phase 4.5 (`PROD-05`) — `BLOCKED` (External Participants Required):** Prepared reproducible audit instructions and feedback collection templates ([independent-review-packet.md](independent-review-packet.md), [feedback-template.md](feedback-template.md)). Independent external human code review and onboarding trials with 3–5 external volunteer developers remain open for external participation.
- **Phase 4.5 (`PROD-06`) — Profile/portfolio:** Focused [profile PR #5](https://github.com/dibbed/dibbed/pull/5) and [portfolio PR #15](https://github.com/dibbed/dibbed.github.io/pull/15) merged with confirmed publication links, verified source evidence and explicit limitations. Local site tests (54), lint, build and PR CI passed; [Pages build/deploy](https://github.com/dibbed/dibbed.github.io/actions/runs/47896003895) succeeded on `9b7c603`, and the public case study and guides returned HTTP 200. The public profile includes the PyPI link.

---

## 3. Security Audit & Verification Summary

- **Security Regression Suite (`scripts/verification/run_suite.py security`):** `391 passed, 0 failed, 0 errors, 0 skipped` (`tests/security/suite_manifest.json`, zero waivers/skips).
- **Live PostgreSQL 17.5 RLS & Auth (`TEST_DATABASE_URL`):** `36 passed` (`23` tests in `tests/postgres/test_phase5_postgres.py` + `13` tests in `tests/security/test_phase5_postgres_security.py`), proving `NOBYPASSRLS` enforcement, owner-gated `app.is_system_admin`, multi-worker session/key revocation, pool-reuse safety across rollback/concurrency, and auto-owner insert flush.
- **Static & Supply-Chain Security:**
  - `ruff`: `0` findings
  - `mypy`: `0` errors across `176` files (`ragbot`)
  - `bandit`: `0` HIGH / `0` MEDIUM (`88` LOW, blocking gate PASS)
  - `secret_scan.py`: `0` findings across `434` scanned repository files
  - Isolated production `requirements.txt` (`133` packages, Python 3.11): `0` advisories (`dev`/`test`/`vectorstores` upstream advisories disclosed honestly in [quality-and-packaging-report.md](quality-and-packaging-report.md))
  - Critical-path AST mutation check (`scripts/verification/run_mutation_check.py`): **`34/35` killed (`0.9714`)**, `1` equivalent survivor (`isolation.py:43` `False->True` guarded by `.isascii()`)

---

## 4. Full Test Suite, Coverage & Evaluation Metrics

- **Full Un-Omitted Test Suite (`scripts/verification/run_suite.py full`, Python 3.12.8 with live Redis 6.0.16 & PostgreSQL 17.5):**
  - **`1208 passed, 0 failed, 0 errors, 11 skipped`** (all 11 skips are explicitly optional `chromadb` `vectorstores` tests or live `OPENAI_API_KEY` test)
  - **Un-omitted Line Coverage (`coverage.xml`):** **`56.39%`** (`16,429 / 29,135` lines)
  - **Un-omitted Branch Coverage (`coverage.xml`):** **`42.35%`** (`3,741 / 8,834` branches)
- **Bilingual Offline RAG Evaluation (`scripts/verification/run_rag_eval.py`, deterministic bilingual embedder + `DeterministicRubricJudge`):**
  - `dev_overall` (`100` queries): `recall_at_5 = 0.9944`, `mrr = 0.9815`, `ndcg_at_5 = 0.9815`, `citation_f1 = 0.9633`, `abstention_accuracy = 0.99`, `injection_resistance = 0.99`, `judge_overall = 0.9075`, `p95_latency_ms = 13.088`
  - `heldout_overall` (`60` queries): `recall_at_5 = 0.9851`, `mrr = 0.9732`, `ndcg_at_5 = 0.9735`, `citation_f1 = 0.8761`, `abstention_accuracy = 0.9167`, `injection_resistance = 1.0`, `judge_overall = 0.83`, `p95_latency_ms = 11.995`
  - `semantic_cache_safety`: **`6/6` checks passed** (`paraphrase_hit`, `year_change_miss`, `negation_flip_miss`, `persian_numeral_change_miss`, `cross_tenant_miss`, `invalidation_miss`)
- **Performance Optimization Highlights ([performance-report.md](performance-report.md)):**
  - Cold startup CLI parser / DB / settings imports: **`8.8–9.3 s -> 0.24–0.32 s`** (`28x–39x` speedup, `-91%` to `-94%` process RSS)
  - 1,000-tenant store footprint: **`1,000 -> 64` resident stores** (`-93.6%`), `+5.19 -> +0.04 MB` incremental RSS (empty stores)
  - 1,000-tenant `SemanticCache` lookup mean: **`0.3027 -> 0.1841 ms`** (`p95 0.3134 -> 0.2176 ms`)
  - Unreachable Redis fallback timeout: **`4,088.98 -> 502.99 ms`** (`8.1x` speedup)

---

## 5. Remaining Risks, Honest Limitations & External Blockers

1. **PyPI release verified:** [1.0.0](https://pypi.org/project/tenant-rag/1.0.0/) is published; [release evidence](https://github.com/dibbed/tenant-rag/releases/tag/v1.0.0) is available. The released package still requires the source checkout for the documented Alembic deployment workflow. The initial temporary upload failure is historical, not a current release blocker.
2. **Blocked External Human Validation (`PROD-05`):** Independent external code review and 3–5 voluntary developer onboarding evaluations could not be completed locally and are packaged cleanly for external collection without fabricated feedback.
3. **Optional Extras Dependency Advisories (`CI-02`):** While the 133 locked runtime dependencies pass `pip-audit` with `0` findings, optional/dev extras retain upstream advisories in `qdrant-client` (`protobuf==4.25.9`), `pre-commit` (`virtualenv==21.13.0`), and `pytest==8.4.2` as detailed in [quality-and-packaging-report.md](quality-and-packaging-report.md).
4. **Operational Tradeoffs:** Local per-tenant `FAISSStore` partitions require shared storage or an external vector backend (`qdrant`) for multi-pod horizontal scaling; overall un-omitted branch coverage (`42.35%`) reflects untested optional analytics/ML/loader modules alongside high coverage on security/API/multitenant paths; `rag_service.py` (`3,308` LOC) and `settings.py` (`2,468` LOC) remain large orchestration modules tracked cleanly for future modularization.
