# Changelog

All notable changes to the RAGBot project are documented in this file.

## Unreleased

## 2.0.0b2 - 2026-12-11 (security and compatibility beta)

- Exclude Chroma/orjson from declared install paths; fail closed on excluded and unknown configured backends. Preserve historical tests and legacy data, with no silent fallback. Qdrant remains conditional.
- Remediate dependency advisories in the supported install sets, including protobuf, Google SDK, pytest, virtualenv, PyASN1 and telemetry constraints. Upgrade uv to 0.13.14 after the blocking critical toolchain finding.
- Require fresh blocking audit evidence for Core, all shipped extras and build tooling; reject missing, stale or duplicate reports and verify actual installed wheel/sdist dependency inventories. Separate runtime and build SBOMs.
- Qualified prior candidate on Linux Python 3.11/3.12 and native Windows core with real-service CI, package checks and clean audits. Version-specific PR/main verification and authorized publication completed; public registry installs and prerelease assets verified. No stable, distributed or independent research certification.

## 2.0.0b1 - 2026-12-11 (beta candidate)

- Publication authorized by the owner; core-only evaluation pre-release selected; the 2.x boundary reflects the incompatible single-worker tenant deployment requirement. Stable release and default adoption remain blocked. Optional dependency advisories are not waived. Publication requires exact-main CI, clean artifact checks and OIDC.

- Enforce single-worker multi-tenant CLI serving and exclusive local API ownership of configured data/index roots. Existing multi-worker deployments must migrate to WORKERS=1 and one replica per dataset. Remote and direct-library multi-writer operation remains unsupported; see ADR-0006.

- Report failed tenant cache invalidation accurately, serialize local writes/clear and recover Redis on explicit retry; verify independent process reads across successful scoped clear. Fence local generation on index revision; remove fabricated runtime relevance/quality observations. Ten new tests including two security regressions. Distributed mutation guarantees remain unverified.

- Remove unused core orjson requirement after four newly disclosed blocking advisories; regenerate core requirements and lock without changing package versions. Chroma optional extras retain the vulnerable transitive dependency; document NO-GO for untrusted workloads. No advisory suppression.

- Complete six-arm scoped HTTP serving benchmark and validated resource/quality analysis. Add validated experimental RRF/linear opt-in with legacy default unchanged; serialize native reranker work per serving loop, redact tested failure logs and guard stale local tenant semantic answers in Redis-configured deployments. Add two security regressions. No default or release changes.

- Complete frozen V3 exploratory reranker and 36-call generation probes; record paired statistics and AI semantic review. Fix Redis tenant exact-query stale L1 and concurrent initialization, and Qdrant scoped clear persistence; add real Redis and four-backend integration matrix. No default or release changes.

- Freeze a separate, explicitly single-model AI-reviewed V3 exploratory corpus and protocol before scoring; preserve the pending independent-review candidate and release gate. Record 1,200 real retrieval rows and 18 local Qwen generation calls including negative results. Fix metadata reranking short-batch score validation/timeout and full-text deduplication, with six red-to-green regressions. No production strategy default or release change.

- Add a development-only `retrieval-research` CLI with matched candidate budgets, validated opt-in research configuration, and actual versus oracle-context extractive answer diagnostics. Compare a second pinned multilingual reranker and record synthetic tenant-count/batch-arrival scale measurements. Extend clean distribution smoke checks to execute research and review CLI commands outside checkout. No production strategy default, model serving configuration, or release version is changed. Reject cache entries missing explicitly requested version labels and bump the generation-context namespace after tenant ownership hardening; legacy versionless callers remain compatible.

- Fix reranker cache candidate identity, defensive copies, and tenant document-change invalidation, with regression tests. Add opt-in Phase 6 offline fusion/statistics experiments, pinned-model comparisons, grouped synthetic pilot, scale measurements, and an interim research ledger. Existing production strategy defaults and released version remain unchanged.

- Record verified 1.0.0 publication, link registry artifacts, and synchronize the evidence ledger. Documentation only; the released code and tag are unchanged.

## 1.0.0 - 2026-12-07

- First [PyPI release](https://pypi.org/project/tenant-rag/1.0.0/) and [GitHub release](https://github.com/dibbed/tenant-rag/releases/tag/v1.0.0) from commit `6ca0099601ba5cabd6c58e8a20a5bf781c0c2d84`; exact-commit CI and Trusted Publishing succeeded. Both distribution hashes match CI; independent Windows clean-environment installation and CLI checks passed.

- **Phase 4.5 End-to-End Adoption, Case Study, Comparison & External Readiness (`2026-12-07`)**:
  - **Two-Tenant Demo & Discovered Root-Cause Fixes (`PROD-01`)**: Added `examples/two_tenant_demo.py` and `tests/e2e/test_two_tenant_demo.py` verifying HTTP provisioning, per-tenant ingest/query/cache hits, cross-tenant `403`, key revocation `401`, and tenant-scoped `POST /api/v1/documents/reset` in both offline mode and live PostgreSQL 17.5 RLS mode. Fixed two defects surfaced by real e2e execution: `AwaitableStoreProxy` delegating `clear()` / lifecycle methods in `ragbot/rag/store/factory.py` and flushing auto-created owner records before `tenant_api_keys` insert in `ragbot/multi_tenant/tenant_auth.py` (with regression test `test_pg_create_api_key_without_user_flushes_auto_owner`).
  - **Bilingual Onboarding, Case Study, ADRs & Comparison (`PROD-02`..`PROD-05`)**: Added `docs/ONBOARDING.md`, `docs/ONBOARDING.fa.md`, `docs/architecture/tenant-partitioning-rls-case-study.md`, five ADRs (`docs/adr/0001`..`0005`), `docs/COMPARISON.md`, `docs/reviews/tenant-rag-hardening/independent-review-packet.md`, `feedback-template.md`, and `final-report.md`. The initial upload encountered upstream PyPI maintenance; `PKG-06`/`PKG-07` were subsequently verified on publication. `PROD-05` remains blocked pending external human reviewers/testers.

- **Phase 4.4 Packaging, Documentation Parity, Coverage/Mutation & Supply-Chain Hardening (`2026-12-07`)**:
  - **Repository Hygiene & Packaging (`PKG-01`..`PKG-05`)**: Verified `uv.lock` (`249` packages) / `requirements.txt` parity; aligned `[tool.ruff] target-version = "py311"` and removed dead Python `3.10` `tomli` fallbacks; archived legacy `.docx`/`.txt` guides to `docs/legacy/` (`docs/legacy/README.md`); added `MANIFEST.in` and packaged `ragbot/configs/env.example` with outside-checkout lookup in `ConfigurationSetup` / `ConfigurationMigrator`; updated `Dockerfile` to install console entrypoints (`pip install --no-cache-dir --no-deps .`); verified clean outside-checkout Wheel (`Py 3.12`) + sdist (`Py 3.11`) installs (`twine check --strict`, `134` packages, `tenantrag`, `ragbot-setup`) and empty PostgreSQL `17.5` `alembic upgrade head` (`7` tables, all RLS-forced).
  - **Documentation & OpenAPI Runtime Parity (`DOC-01`, `DOC-02`, `CI-04`)**: Aligned `docs/API.md` schemas and empty-body `/api/v1/documents/reset` role matrix with live FastAPI OpenAPI/runtime (`tests/api/test_openapi_doc_contract.py`), synchronized `README.md` & `README.fa.md` (FastAPI `0.141+`, held-out eval table, `benchmarks.run_benchmarks`), and removed hardcoded historical test-count blocks in favor of live CI links.
  - **Un-Omitted Coverage, Hypothesis, AST Mutation, Secret Scan & CycloneDX SBOM (`CI-01`..`CI-03`)**: Removed runtime coverage omits in `pyproject.toml` and enabled `branch = true` (`56.18%` line / `42.04%` branch across `29,110` statements), added `tests/unit/test_property_invariants.py` and `scripts/verification/run_mutation_check.py` (`34/35` killed = `0.9714`, `1` equivalent mutant behind `.isascii()`), and wired `secret_scan.py` + `generate_sbom.py` (CycloneDX `1.5`, `167` components) into `.github/workflows/{ci,publish}.yml`.

- **Phase 4.3 Performance, Resilience & Optimization (`2026-12-07`)**:
  - **Lazy Package Imports & Startup (`PERF-07`, `PERF-08`)**: Switched package-root re-exports in `ragbot/__init__.py`, `ragbot/caching/__init__.py`, `ragbot/rag/embeddings/__init__.py`, and `ragbot/security/__init__.py` to PEP 562 `__getattr__`, deferred heavy imports in `ragbot/cli.py` and `SemanticCache`, reducing cold import latency for `ragbot.database.engine` (`9,092 -> 321 ms`, `28.3x`), `ragbot.configs.settings` (`9,328 -> 241 ms`, `38.7x`), and `ragbot.cli` parser startup (`8,812 -> 291 ms`, `30.3x`) while cutting process RSS from `~530 MB` to `33–45 MB`.
  - **Bounded Multi-Tenant LRU, SemanticCache Bucket Indexing & Resilience (`PERF-02`..`PERF-08`)**: Bounded `RAGService._tenant_vector_stores` and `_tenant_retrievers` with configurable `OrderedDict` LRU eviction (`MultiTenantSettings.max_cached_tenant_stores=64`, cutting `1,000`-tenant resident stores by `93.6%` and RSS delta from `5.19` to `0.04 MB`); indexed `SemanticCache` lookups by tenant bucket with pre-normalized unit vectors and `O(1)` access tracking (`0.303 -> 0.184 ms` mean across 1,000 tenants); tightened `FAISSStore.search` `RLock` scope and offloaded blocking saves via `asyncio.to_thread` (`concurrency_32` tail spike `8.90 -> 2.35 ms`); guarded `MemoryOptimizer._start_optimization()` without an active event loop; added bounded connect timeout and backoff to `RedisCache` (`4,089 -> 503 ms` unreachable fallback).
  - **Reproducible Benchmarks & Perf Tests (`PERF-01`..`PERF-09`)**: Added `benchmarks/` (`protocol.py`, `suite.py`, `run_benchmarks.py`), `tests/unit/test_performance_benchmarks.py`, and [performance-report.md](docs/reviews/tenant-rag-hardening/performance-report.md).

- **Phase 4.2 Bilingual RAG Evaluation, Retrieval Fusion & Cache Lifecycle (`2026-12-07`)**:
  - **Bilingual Evaluation Suite & CLI (`RAG-01`..`RAG-04`, `RAG-07`, `RAG-09`)**: Added versioned EN/FA corpus (`evals/bilingual_corpus_v1/`, 48 documents, 100 dev + 60 held-out = 160 verified queries across 8 categories), retrieval/citation/abstention/faithfulness/safety metrics (`ragbot/evaluation/`), versioned `RUBRIC_V1` judge (`DeterministicRubricJudge` offline + `OpenAICompatibleJudge` adapter), `ragbot-cli eval` subcommand, and blocking CI evaluation gate (`scripts/verification/run_rag_eval.py`, `tests/evaluation/test_rag_eval_gate.py`).
  - **Retrieval, Normalization & Chunking Fixes (`RAG-08`)**: Introduced shared EN/FA normalization & lightweight stemming (`ragbot/rag/text_normalization.py` handling Persian numerals, ZWNJ, compound dot/hyphen/underscore sub-tokens), upgraded `SimpleKeywordStore` to IDF-weighted BM25 + bigrams, fixed `HybridRetriever` RRF/doc-score synchronization & count-based cache refresh, improved `CrossEncoderReranker` offline scoring fallback + `enable_model_load` option, and guarded `AdaptiveChunker` section-merge boundaries.
  - **Semantic Cache Fact Guards & Lifecycle Invalidation (`RAG-05`, `RAG-06`)**: Enforced numeric/date/version/negation fact-signature matching and synchronous TTL expiration on `SemanticCache` lookups, guarded `_start_cleanup_task` outside running event loops, fixed `CacheManager.get_semantic_answer` tenant scoping, stamped index/embedding/prompt/strategy versions on cache entries, wired `RAGService.invalidate_tenant_caches` on ingest/delete/reset, and added multi-turn coreference query contextualization.

- **Phase 4.1 Security Hardening (`2026-12-07`)**:
  - **Identity & Role Integrity (`SEC-01`, `SEC-08`)**: Fail closed API-key resolution on missing/inactive users across PostgreSQL and SQLite stores, bind `_verified_key_cache` entries with SHA-256 digests (`raw_key + stored_hash`) and evict on denial, revoke active API keys upon user deactivation, revoke active sessions and prune removed role permissions upon role updates, enforce `now >= expires_at` expiry checks, and wire tenant-scoped `--tenant-id` support across CLI `reset`, `batch-ingest`, and `security` commands.
  - **Tenant Storage, Cache & Pool Isolation (`SEC-02`, `SEC-03`, `SEC-04`, `SEC-05`, `SEC-06`)**: Add NFKC normalization and Windows reserved device-name checks to tenant IDs, sanitize upload filenames and enforce path containment (`safe_resolve_under`) across local Chroma/Qdrant paths and document validation, return HTTP 503 on tenant storage failures, namespace Redis query cache keys by `tenant_id` (`SCAN`-based invalidation), and configure bounded async SQLAlchemy pools (`pool_timeout`, `pool_recycle`, `command_timeout`).
  - **SSRF, Backups & Encryption at Rest (`SEC-07`, `SEC-09`, `SEC-12`)**: Reject IPv6 zone IDs, restrict remote URL fetches to allowed content types and 5 MiB decompressed streaming limits, strip sensitive headers on cross-origin redirects, isolate tenant backups/manifests/HMAC verification (`manifest.json` + exact path matching), and replace legacy XOR key wrapping with `AES-256-GCM` (`KeyManager`).
  - **Privacy Logging, Prompt Boundaries & Production Safety (`SEC-10`, `SEC-11`, `SEC-13`)**: Set `diagnose=False` and apply regex secret redaction across `StructuredLogger` sinks, scrub plaintext queries/filenames/URLs from analytics and request logs, wrap retrieved context in `<untrusted_document>` tags with separated system/user LLM roles and post-retrieval tenant filtering, and enforce `Settings.validate_production_safety()` while keeping `SECURITY.md` accurate.

- Security: raise the minimum Python version to 3.11.5 because fixed upstream dependency releases no longer support 3.10. Update CI and installation documentation accordingly. Upgrade vulnerable runtime dependencies and regenerate the locked requirements; do not waive audit findings.

- Add manual OIDC PyPI publishing with wheel/sdist checks, clean installation checks on Python 3.11–3.12 and exact-commit CI gating. See [publishing instructions](docs/PUBLISHING.md).

## 2026-09-26: Security Verification Pipeline

- **Verification Pipeline**: `.github/workflows/ci.yml` runs the full test suite and a separate Security Regression Suite on Python 3.10, 3.11 and 3.12, a Dependency Vulnerability Check (pip-audit with the OSV database), a Container Build Check and report-only Ruff, MyPy and Bandit checks, and writes a Verification Summary for every run. Details: `docs/features/security-verification-pipeline/README.md`.
- **Security Regression Suite**: a failed, skipped, removed or unlisted security test fails the check. The test list is `tests/security/suite_manifest.json`.
- **Dependency remediation**: removed the unused langchain, langchain-openai, langchain-community and nltk; moved chromadb to the optional `vectorstores` extra; upgraded fastapi to 0.141.1 (starlette 1.7.0), aiohttp to 3.14.3, cryptography to 50.0.1, pyjwt to 2.15.0, orjson to 3.12.0, Pillow to 12.3.0, pypdf to 6.19.0, requests to 2.34.2, torch to 2.14.0, transformers to 5.17.0, sentence-transformers to 6.1.0 and mkdocs-material to 9.7.7. The dependency check has no accepted exceptions.
- **Local checks**: `make verify` and `scripts/verify_pipeline.sh` run the same checks.
- **Test Suite Pass**: 1005 passed, 11 skipped, 0 failed; Security Regression Suite 322 passed, 0 skipped.

## 2026-09-24 — Tenant Authentication, Authorization & API Security Hardening

- **Decoupled Identity & Routing**: Enforced zero-trust separation between identity authentication (`X-API-Key: rgb_<token>` or `Authorization: Bearer <token>`) and routing headers (`X-Tenant-ID`). Requests attempting cross-tenant access are strictly blocked with `HTTP 403 Forbidden`. Requests lacking credentials in multi-tenant mode return `HTTP 401 Unauthorized`.
- **Cryptographic Credential Storage**: Built persistent SQLite credential store (`tenant_api_keys` table in `data/tenants/tenants.db`). Raw keys follow `rgb_<secrets.token_urlsafe(32)>` format, displayed only upon generation. Only SHA-256 hashes (`key_hash`) are persisted with B-tree indexes.
- **Immediate Revocation**: Added immediate persistent key revocation with SQLite deactivation and in-memory cache invalidation.
- **Reset Authorization Protection**: Guarded `/api/v1/documents/reset` with RBAC requiring `admin` or `super_admin` role. Non-admin principals receive `HTTP 403 Forbidden`.
- **CLI Key Management**: Added subcommands under `ragbot-cli tenant`: `create-api-key`, `revoke-api-key`, and `list-api-keys` with secret masking.
- **Test Suite Pass**: Achieved 627 passed, 1 skipped, 0 failed across full test suite.

## 2026-09-22 — Multi-Tenant Subsystem & Plugin Architecture Restoration

- **Multi-Tenant Subsystem Restoration**: Restored `ragbot/multi_tenant/` with durable SQLite persistence (`tenants.db`) with WAL mode and `asyncio.Lock()` protection.
- **Hard Vector Store & Cache Isolation**: Partitioned FAISS (tenant directories), Chroma/Qdrant (tenant collections), and SemanticCache (tenant key prefixing and cosine similarity filtering).
- **Plugin Architecture Restoration**: Restored `ragbot/plugins/` with `PluginManager`, lifecycle integration (`lifespan`), and standard hook points (`PRE/POST_DOCUMENT_INGEST`, `PRE/POST_QUERY`, `PRE/POST_RESPONSE`).
- **Observable Failure Isolation**: Plugin hook exceptions are isolated and logged as warnings; faulty plugins cannot crash host request processing.
- **CLI Management**: Added `ragbot-cli tenant` and `ragbot-cli plugin` administrative commands.

## 2026-09-20 — Core Remediation & Production Hardening

- **Vector Store Concurrency Safety**: Protected `FAISSVectorStore` against race conditions and Windows file sharing collisions (`[WinError 32]`) by wrapping document additions, updates, deletions, clears, and disk saves in an asynchronous class-level lock (`async_lock`).
- **Cache Lifecycle Unification**: Unified semantic cache ownership under `CacheManager.semantic_cache`, added `clear` method alias to `SemanticCache`, and aligned `RAGService.reset_store()` and `/api/v1/documents/reset` to invalidate all active cache layers when the store is reset.
- **API Abuse Prevention & Validation**: Implemented `RateLimitMiddleware` using a thread-safe sliding-window counter per client IP address returning standard RFC `HTTP 429` headers. Added `HTTP 413` payload size validation on direct text ingestion routes.
- **Provider Integrity**: Added native Anthropic Claude (`anthropic.AsyncAnthropic`) support to `QAChain` using the Messages API.
- **Bytecode Artifact Purge**: Removed orphaned legacy Telegram bytecode artifacts (`ragbot/app/`).
- **Test Suite Pass**: Achieved 593 passed, 2 skipped, 0 failed across unit, integration, and API test suites in CPU isolation.

## 2026-09-18 — Telegram Transport Migration to API-First Architecture

- **Transport Migration**: Decommissioned `aiogram 3` Telegram transport layer and established a modern, modular **FastAPI** HTTP REST API application layer under `ragbot/api/`.
- **API Endpoints**: Introduced `/health`, `/api/v1/health`, `/api/v1/query`, `/api/v1/documents/upload`, `/api/v1/documents/text`, `/api/v1/documents/url`, and `/api/v1/documents/reset`.
- **Application Lifespan**: Initialized heavy shared components (`IntegrationService`, `QAChain`, vector stores, embedders) once during FastAPI lifespan startup to avoid per-request reconstruction overhead.
- **Dependency Decoupling**: Removed `aiogram` dependency from `requirements.txt`, `setup.py`, and `pyproject.toml`. Made `BOT_TOKEN` optional in configuration.
- **Entry Points**: Migrated `main.py` and `ragbot/main.py` to start the Uvicorn ASGI server with configurable `--host`, `--port`, `--workers`, and `--reload` parameters.
- **API Test Suite**: Implemented comprehensive test suites in `tests/api/test_api.py` covering application lifecycles, health checks, query execution, document uploads, and security validations.

## 2025-02-14 — Legacy Telegram Bot Improvements

- Implemented Anthropic API health check in `_check_anthropic_api()` (`outputs/health.py`).
- Fixed bare `except` in `app/ui/manager.py`: now catches `(KeyError, ValueError)` for text formatting.
- Added `admin_users` and `admin_users_list` to settings for configurable admin IDs via `ADMIN_USERS` env.
- Replaced hardcoded admin IDs in admin handlers with `settings.admin_users_list`.
- Fixed bug in `split_long_message`: `else` was incorrectly bound to `for` instead of inner `if`.
- Added comprehensive E2E test suite: `tests/e2e/test_project_e2e_complete.py`.
