# Execution Log

## 2026-12-07 — Phase 0 (`ENV-01`, `ENV-02`, `ENV-03`)

- Cloned `https://github.com/dibbed/tenant-rag.git` into `G:\Project\tenetrag` while preserving `TenantRAG_Master_Execution_Prompt.md`.
- Confirmed `https://pypi.org/pypi/tenant-rag/json` returns HTTP 404 (not published).
- Audited PR #7 (`088837c`), updated `main` branch protection to replace retired Python 3.10 required contexts with Python 3.11/3.12, PostgreSQL Verification, and Static Analysis blocking checks (`strict: true`, `enforce_admins: true`), merged PR #7 cleanly (`b539f02`), and verified `main` push run `47767910349` passed.
- Provisioned local `.venv` (Python 3.12.8, 168 locked packages), isolated PostgreSQL 17.5 cluster (`127.0.0.1:55432`), and user-space WSL Redis 6.0.16 (`127.0.0.1:6379`).
- Executed baseline suites:
  - Full suite: `1139 passed, 0 failed, 0 errors, 11 skipped`
  - Security suite: `358 passed, 0 failed, 0 errors, 0 skipped`
  - Real PostgreSQL suite: `alembic upgrade head` (`phase5_0005`) + `20 passed`
  - Ruff (`0`), MyPy (`0`), Bandit (`0 HIGH / 0 MEDIUM / 92 LOW`)
  - Locked prod Py 3.11.9 `pip-audit`: `133 packages audited: 0 blocking, 0 accepted, 0 non-blocking`
  - Line/branch coverage with current `pyproject.toml` omits: `57.49%` lines (`9031/15710`), `41.66%` branches (`1954/4690`).
- Identified initial baseline defects for Phase 4.1 (`cli.py`, `url_guard.py`, `logger.py`, `query.py`/`documents.py` analytics logging) and Phase 4.3/4.4 (`ragbot/__init__.py` eager heavy imports, `pyproject.toml` coverage omits).

## 2026-12-07 — Phase 4.1 (`SEC-01`..`SEC-13`)

- Hardened multi-tenant authentication/authorization (`tenant_auth.py`, `repositories.py`, `cli.py`), storage/filesystem/Redis/SQLAlchemy pool isolation (`isolation.py`, `engine.py`, `redis_cache.py`, `cache_manager.py`, `rag_service.py`, `documents.py`, `document_service.py`), SSRF/ingestion bounds (`url_guard.py`, `url.py`, `html_loader.py`), tenant-scoped backups & `AES-256-GCM` key storage (`secure_backup.py`, `key_manager.py`, `SECURITY.md`), privacy-safe log redaction (`logger.py`, `query.py`, `documents.py`), prompt trust boundaries (`prompting.py`, `chain.py`), and production safety validation (`settings.py`).
- Verified locally on branch `security/tenant-rag-phase4-1` against live WSL Redis 6.0.16 (`127.0.0.1:6379/15`) and PostgreSQL 17.5 (`127.0.0.1:55432`):
  - `ruff check . --no-fix`: `All checks passed!` (`0` errors)
  - `mypy ragbot --ignore-missing-imports`: `Success: no issues found in 168 source files`
  - `bandit -c pyproject.toml -r ragbot -q -ll`: `0 HIGH / 0 MEDIUM`
  - `scripts/verification/run_suite.py security`: `391 passed, 0 failed, 0 errors, 0 skipped` (`== PASS ==`)
  - `pytest -q --no-cov tests/postgres/test_phase5_postgres.py`: `22 passed`
  - `scripts/verification/run_suite.py full`: `1174 passed, 0 failed, 0 errors, 11 skipped` (10 optional `chromadb`, 1 OpenAI API key)

## 2026-12-07 — Phase 4.2 (`RAG-01`..`RAG-09`)

- Merged Phase 4.1 PR #9 into `main` (`4f85249`); branched `rag/tenant-rag-phase4-2`.
- Built versioned bilingual EN/FA corpus (`evals/bilingual_corpus_v1/`, 48 docs, 100 dev + 60 held-out = 160 queries), IR/citation/abstention/faithfulness/safety evaluator (`ragbot/evaluation/`), `RUBRIC_V1` judge (`DeterministicRubricJudge` offline + `OpenAICompatibleJudge`), and CLI `ragbot eval`.
- Fixed real retrieval/chunking/caching defects (`text_normalization.py`, BM25+RRF in `hybrid_search.py`, offline scoring fallback & `enable_model_load` in `reranker.py`, fact signatures/sync cleanup/version stamping in `semantic_cache.py`, tenant isolation in `cache_manager.py`, mutation invalidation & multi-turn contextualization in `rag_service.py`, boundary preservation in `adaptive_chunker.py`).
- Verified locally on `rag/tenant-rag-phase4-2`:
  - `ruff check . --no-fix`: `0` errors
  - `mypy ragbot --ignore-missing-imports`: `0` issues (`174` source files)
  - `bandit -c pyproject.toml -r ragbot -q -ll`: `0 HIGH / 0 MEDIUM`
  - `scripts/verification/run_suite.py security` (`TEST_REDIS_URL=redis://localhost:6379/15`): `391 passed, 0 skipped`
  - `pytest -q --no-cov tests/postgres/test_phase5_postgres.py`: all passed
  - `scripts/verification/run_rag_eval.py`: `dev` `R@5=0.9944`, `MRR=0.9815`, `heldout` `R@5=0.9851`, `MRR=0.9732`, `injection_resistance=1.0`, `semantic_cache_safety=6/6`
  - `scripts/verification/run_suite.py full`: `1182 passed, 0 failed, 11 skipped` (10 optional `chromadb`, 1 OpenAI API key)

## 2026-12-07 — Phase 4.3 (`PERF-01`..`PERF-09`)

- Merged Phase 4.2 PR #10 (`ae419fe`), reconciled PR #11 discoverability updates (`b06983e`), and branched `perf/tenant-rag-phase4-3`.
- Built reproducible benchmark harness (`benchmarks/protocol.py`, `benchmarks/suite.py`, `benchmarks/run_benchmarks.py`) covering fresh-subprocess cold startup, 1/10/100/1000 multi-tenant store/cache scaling, 1/8/32 concurrent search workers, TXT/MD/HTML/DOCX/corrupt-PDF ingestion & bilingual throughput, live WSL Redis L2, fault injection (`CircuitBreaker`, unreachable Redis, PostgreSQL 17 pool rollback/recovery), 80-cycle `tracemalloc` soak, and `cProfile`/AST complexity telemetry.
- Fixed root-cause bottlenecks via PEP 562 lazy package exports & CLI/cache deferred imports, bounded `OrderedDict` LRU tenant caches (`max_cached_tenant_stores=64`), per-tenant indexed `SemanticCache` with pre-normalized unit vectors & `O(1)` access counters, thread-safe `FAISSStore.search` `RLock` + `asyncio.to_thread` persistence offload, `MemoryOptimizer` loop guard, and `RedisCache` connect timeout/backoff.
- Verified locally on `perf/tenant-rag-phase4-3`:
  - `benchmarks.run_benchmarks`: `import ragbot.database.engine` `9092 -> 321 ms` (`530.7 -> 45.1 MB`), `import ragbot.configs.settings` `9328 -> 241 ms`, `cli_help_entrypoint` `8812 -> 291 ms`; `1,000`-tenant resident stores `1000 -> 64` (`+5.19 -> +0.04 MB` RSS); `Redis` unreachable fallback `4089 -> 503 ms`.
  - `ruff check . --no-fix`: `All checks passed!` (`0` errors)
  - `mypy ragbot --ignore-missing-imports`: `0` issues (`174` source files)
  - `bandit -c pyproject.toml -r ragbot -q -ll`: `0 HIGH / 0 MEDIUM`
  - `scripts/verification/run_suite.py security` (`TEST_REDIS_URL=redis://localhost:6379/15`): `391 passed, 0 skipped`
  - `pytest -q --no-cov tests/postgres/test_phase5_postgres.py`: `22 passed`
  - `scripts/verification/run_rag_eval.py`: `"status": "passed"` (`semantic_cache_safety: 6/6`)
  - `tests/unit/test_performance_benchmarks.py`: `10 passed`
  - `scripts/verification/run_suite.py full`: `1192 passed, 0 failed, 0 errors, 11 skipped` (10 optional `chromadb`, 1 OpenAI API key)

## 2026-12-07 — Phase 4.4 (`PKG-01`..`PKG-05`, `DOC-01`..`DOC-02`, `CI-01`..`CI-04`)

- Merged Phase 4.3 PR #12 into `main` (`7b9f779`); branched `release/tenant-rag-phase4-4`.
- Archived legacy guides (`docs/legacy/`), added `MANIFEST.in` + packaged `ragbot/configs/env.example`, updated `Dockerfile`, reconciled Python `3.11.5–3.12` targets (`pyproject.toml`, `static_analysis.py`, `test_workflow_config.py`), aligned `docs/API.md` / `README.md` / `README.fa.md` / `docs/testing.md`, removed artificial `[tool.coverage.run]` omits (`branch = true`), and added Hypothesis property tests, OpenAPI contract tests, AST mutation testing, repository secret scanning, and CycloneDX `1.5` SBOM generation.
- Verified locally on `release/tenant-rag-phase4-4` (`quality-and-packaging-report.md`):
  - `uv lock --check` (`249` pkgs) & `uv export --frozen` vs `requirements.txt`: exact match
  - Isolated `pip-audit` (`Python 3.11.9`, `requirements.txt`, `133` pkgs): `0` blocking / `0` non-blocking (`PASS`); dev/test `.venv` (`167` pkgs) optional-extra advisories (`protobuf==4.25.9`, `virtualenv==21.13.0`, `pytest==8.4.2`) disclosed separately
  - Wheel (`Py 3.12.8`) & sdist (`Py 3.11.9`): `twine check --strict` PASS; clean outside-checkout installs + `tenantrag --help` + `ragbot-setup --template example` PASS
  - Empty PostgreSQL `17.5` (`tenantrag_mig_verify`): `alembic upgrade head` -> `phase5_0005` (`7` tables, all RLS + FORCE RLS) PASS
  - `ruff check . --no-fix` (`0`), `mypy` (`0` / `174` files), `bandit` (`0 HIGH/MED`), `secret_scan.py` (`0/424`), `generate_sbom.py` (`167` components)
  - `scripts/verification/run_mutation_check.py`: `34/35` killed (`0.9714`, `1` equiv behind `.isascii()`)
  - `scripts/verification/run_suite.py security`: `391 passed, 0 skipped`; `tests/postgres/test_phase5_postgres.py`: `22 passed`; `scripts/verification/run_rag_eval.py`: `status=passed`; `tests/unit/test_property_invariants.py` + `tests/api/test_openapi_doc_contract.py` + `tests/verification/`: `102 passed`
  - `scripts/verification/run_suite.py full` (un-omitted coverage): `1205 passed, 0 failed, 0 errors, 11 skipped`; line coverage `56.18%` (`16,354/29,110`), branch coverage `42.04%` (`3,714/8,834`)
- **Phase 4.4 Release Gate & External PyPI Maintenance Block (`main` / `0036378`)**:
  - PR #13 merged (`0036378`), `main` `Verification Pipeline` run `47851319150` passed all 20 jobs; dry-run `publish.yml` (`47852660227`) passed cleanly.
  - Live publish attempt `publish.yml` (`47853019338`, `publish=true`) passed `build`, all 4 `smoke` jobs, `release-gate`, and generated Sigstore/Rekor attestations (`4287428041`, `4287428049`), then stopped at `https://upload.pypi.org/legacy/` with `403 Forbidden: New uploads are temporarily disabled` during upstream incident `https://stspg.io/sr6wl79zqlcl`. Marked `PKG-06` and `PKG-07` `BLOCKED`.
- **Phase 4.5 Two-Tenant Demo, Adoption Docs & Final Verification (`docs/tenant-rag-phase4-5`)**:
  - `PROD-01`: Built `examples/two_tenant_demo.py` and `tests/e2e/test_two_tenant_demo.py`, surfaced and fixed `AwaitableStoreProxy` delegation bug (`ragbot/rag/store/factory.py`) and missing `await session.flush()` before `tenant_api_keys` insert (`ragbot/multi_tenant/tenant_auth.py`), verified in offline and PostgreSQL 17.5 modes (`test_pg_create_api_key_without_user_flushes_auto_owner` PASS; `36/36` PG verification tests).
  - `PROD-02`..`PROD-05`: Wrote bilingual `docs/ONBOARDING.md` / `docs/ONBOARDING.fa.md`, `docs/architecture/tenant-partitioning-rls-case-study.md`, `docs/adr/0001`..`0005`, `docs/COMPARISON.md`, `independent-review-packet.md`, `feedback-template.md`, and `final-report.md`.
  - Post-edit full verification: `ruff` `0`, `mypy` `0` (`176` files), `bandit` `0` HIGH/MED (`88` LOW), `secret_scan` `0/434`, `run_rag_eval` PASS (`dev R@5=0.9944`, `heldout R@5=0.9851`, semantic cache `6/6`), `run_mutation_check` `34/35` (`0.9714`), `security` `391 passed, 0 skipped`, `full` (`Py 3.12.8`, live Redis & PG 17.5) `1208 passed, 0 failed, 11 skipped` (`line 56.39%`, `branch 42.35%`).

## 2026-12-07 — Release recovery and portfolio reconciliation

- The upstream PyPI upload freeze ended. Rechecked exact source SHA `6ca0099601ba5cabd6c58e8a20a5bf781c0c2d84` and [CI](https://github.com/dibbed/tenant-rag/actions/runs/47861597937); triggered [successful OIDC publication](https://github.com/dibbed/tenant-rag/actions/runs/47893936093). PyPI 1.0.0 wheel and source archive hashes exactly matched the downloaded build artifacts.
- Installed the released package directly from PyPI in a new Windows Python 3.12.8 environment; the first download-heavy attempt timed out after preparation, resumed successfully from cache, dependency check (134 installed distributions), version/import and both CLI help checks passed.
- Published [v1.0.0](https://github.com/dibbed/tenant-rag/releases/tag/v1.0.0) at exact source SHA with the distributions, checksums, build environment SBOM and separate runtime environment SBOM.
- Reconciled partially prepared portfolio changes against the latest main branches, kept unrelated project edits, ran 54 site tests, lint and build. The initial release-link placement violated the existing source-file-only evidence test; moved the registry link to the package field without weakening tests. Merged profile PR #5 and portfolio PR #15 after verification.
- Independent external review and genuine volunteer feedback remain pending.
- [Pages run](https://github.com/dibbed/dibbed.github.io/actions/runs/47896003895) passed build and deploy for `9b7c603`. Public case study and guide pages returned HTTP 200; the GitHub profile returned HTTP 200 and contained the confirmed PyPI link. PROD-06 is verified. Final ledger: 52/53 verified, PROD-05 blocked on independent human participants.
