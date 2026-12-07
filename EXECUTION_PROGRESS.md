# TenantRAG Master Execution Progress

**Workspace:** `G:\Project\tenetrag`  
**Repository:** https://github.com/dibbed/tenant-rag  
**Base Main (Pre-PR #7):** `362b8a6a008d62419566f35655b3c935c9c2021b`  
**Reconciled Main (Post-PR #7/#9/#10/#11):** `b06983e` (`4f85249` Phase 4.1, `ae419fe` Phase 4.2, `b06983e` discoverability docs)  
**Started:** 2026-12-07  

Status legend (`TenantRAG_Master_Execution_Prompt.md`): `TODO` | `IN_PROGRESS` | `VERIFIED_EXISTING` | `FIXED_VERIFIED` | `BLOCKED` | `NOT_APPLICABLE`

---

## Summary Counts

- **Total Tracked Roadmap Tasks:** 53
- **`FIXED_VERIFIED`:** 34 (`ENV-01`..`ENV-03`, `SEC-01`..`SEC-13`, `RAG-01`..`RAG-09`, `PERF-01`..`PERF-09`)
- **`VERIFIED_EXISTING`:** 0
- **`IN_PROGRESS`:** 0
- **`BLOCKED`:** 0
- **`NOT_APPLICABLE`:** 0
- **`TODO`:** 19 (`PKG-01`..`PKG-07`, `DOC-01`..`DOC-02`, `CI-01`..`CI-04`, `PROD-01`..`PROD-06`)

---

## Task Ledger

| Task ID | Phase | Severity | Status | Summary & Implementation Notes | Verification / Evidence | Commit / PR | Blockers / Residual Risks |
|---|---|---|---|---|---|---|---|
| `ENV-01` | Phase 0 | P0 | `FIXED_VERIFIED` | Cloned `dibbed/tenant-rag` into `G:\Project\tenetrag` preserving `TenantRAG_Master_Execution_Prompt.md`; verified Python 3.11.9 & 3.12.8, uv 0.8.4, isolated PG 17.5 (`127.0.0.1:55432`), WSL Redis 6.0.16 (`127.0.0.1:6379`). | `git remote -v`, `psql`, `redis-cli ping`, `.venv` synced (168 packages). | local setup | Docker CLI not installed on Windows host (container check verified in GitHub Actions). |
| `ENV-02` | Phase 0 | P0 | `FIXED_VERIFIED` | Audited PR #7 (`088837c`), updated `main` branch protection to retire obsolete Python 3.10 checks and require 3.11/3.12 + PostgreSQL + Static Analysis checks (`strict: true`, `enforce_admins: true`), merged PR #7 to `main` (`b539f02`). | `gh pr merge 7 --merge`; `main` Verification Pipeline run `47767910349` passed all 20 jobs. | PR #7 / `b539f02` | Optional extras (`ocr`, `vectorstores`, `full`, `dev`, `test`) report upstream advisories in CI report-only jobs. |
| `ENV-03` | Phase 0 | P0 | `FIXED_VERIFIED` | Captured baseline metrics, OpenAPI routes, CLI subcommands, Alembic revisions (`phase5_0005`), coverage (`57.49%` line / `41.66%` branch under existing omits), static checks, and dep audit; wrote `docs/reviews/tenant-rag-hardening/`. | Full suite `1139 passed, 11 skipped`; Security suite `358 passed, 0 skipped`; PG suite `20 passed`; Ruff/MyPy/Bandit PASS; pip-audit `133` pkgs `0` blocking. | `docs/tenant-rag-phase0-baseline` | 10 `chromadb` tests skipped (optional extra), 1 OpenAI API-key test skipped. |
| `SEC-01` | Phase 4.1 | P0 | `FIXED_VERIFIED` | Fixed fail-closed `_resolve_api_key` across PG/SQLite on deactivated/missing users, evicted cached denials, wired CLI `--tenant-id` + `cmd_security` subcommands, pruned removed permissions + revoked sessions on role downgrade. | Security suite (`391 passed`) + PG suite (`test_pg_deactivated_user_api_key_and_role_downgrade`, `22 passed`) | PR #9 / `4f85249` | None |
| `SEC-02` | Phase 4.1 | P0 | `FIXED_VERIFIED` | Verified cross-tenant isolation across API routes, FAISS/Chroma/Qdrant stores, Redis cache, and document/file storage via Hypothesis + matrix tests. | `tests/security/test_phase4_1_security_hardening.py` + `tests/security/test_phase2_tenant_storage_isolation.py` | PR #9 / `4f85249` | None |
| `SEC-03` | Phase 4.1 | P0 | `FIXED_VERIFIED` | Verified real PostgreSQL RLS, `FORCE ROW LEVEL SECURITY`, non-owner runtime role, and Alembic `phase5_0005` schema against live PostgreSQL 17.5. | `pytest tests/postgres/test_phase5_postgres.py` (`22 passed`) | PR #9 / `4f85249` | None |
| `SEC-04` | Phase 4.1 | P0 | `FIXED_VERIFIED` | Configured bounded `pool_timeout=10.0`, `pool_recycle=1800`, asyncpg `timeout`/`command_timeout`, `now >= expires_at`, and verified PG pool reuse/rollback isolation. | `ragbot/database/engine.py` + `test_pg_connection_pool_reuse_and_rollback_context_isolation` (`22 passed`) | PR #9 / `4f85249` | None |
| `SEC-05` | Phase 4.1 | P0 | `FIXED_VERIFIED` | Added Redis URL credential masking, `tenant:<id>:` query cache namespacing + `SCAN` invalidation (`clear_namespace`, `clear_tenant_cache`), partitioned local Chroma/Qdrant paths, and returned HTTP `503` on storage failures. | Security suite (`391 passed`) + live Redis (`TEST_REDIS_URL=redis://localhost:6379/15`) | PR #9 / `4f85249` | None |
| `SEC-06` | Phase 4.1 | P0 | `FIXED_VERIFIED` | Enforced NFKC/ASCII validation + Windows reserved device names on tenant IDs, sanitized upload filenames, and added `safe_resolve_under` containment across stores/documents/keys. | `tests/security/test_phase4_1_security_hardening.py` + Hypothesis fuzzing | PR #9 / `4f85249` | None |
| `SEC-07` | Phase 4.1 | P0 | `FIXED_VERIFIED` | Blocked IPv6 zone IDs, enforced allowed content types and 5 MiB decompressed streaming limit (`read_limited_response_text`), stripped cross-origin redirect headers/cookies, and restricted `html_loader.py` test hook to real Mocks. | `tests/security/test_phase2_ssrf_protection.py` + `test_phase4_1_security_hardening.py` + `tests/unit/test_url_loader.py` | PR #9 / `4f85249` | None |
| `SEC-08` | Phase 4.1 | P0 | `FIXED_VERIFIED` | Bound `_verified_key_cache` via `_cache_digest(raw_key, stored_hash)`, evicted denials, enforced `>=` expiry bounds, revoked API keys on deactivation (`ApiKeyRepository.revoke_for_user`), and tested Redis/PG state. | `test_phase4_1_security_hardening.py` + `test_pg_deactivated_user_api_key_and_role_downgrade` | PR #9 / `4f85249` | None |
| `SEC-09` | Phase 4.1 | P0 | `FIXED_VERIFIED` | Added tenant-scoped backup directories/keys/manifests (`tenant_id` schema + signed `manifest.json`), exact path/basename matching, UUID temp dirs, mandatory HMAC verify inside `_decrypt_backup_file`, and `cmd_security` CLI fixes. | `tests/security/test_phase4_1_security_hardening.py` | PR #9 / `4f85249` | None |
| `SEC-10` | Phase 4.1 | P0 | `FIXED_VERIFIED` | Disabled `diagnose` on logger sinks, added regex secret redaction (`redact_sensitive_text`), and scrubbed plaintext queries/URLs/filenames from request/analytics/error logs. | `ragbot/outputs/logger.py`, `ragbot/api/routes/`, `test_phase4_1_security_hardening.py` | PR #9 / `4f85249` | None |
| `SEC-11` | Phase 4.1 | P0 | `FIXED_VERIFIED` | Escaped & wrapped retrieved chunks in `<untrusted_document>` tags, separated OpenAI/OpenRouter/Anthropic system vs user prompts (`build_qa_messages`), and filtered cross-tenant retrieved chunks/citations in `RAGService.query_documents`. | `ragbot/rag/qa/`, `ragbot/services/rag_service.py`, `test_phase4_1_security_hardening.py` | PR #9 / `4f85249` | None |
| `SEC-12` | Phase 4.1 | P0 | `FIXED_VERIFIED` | Replaced XOR key storage with `AES-256-GCM` (`KeyManager`, `AESGCMV1` + `0600` `.master.key`), fixed cross-process enum deserialization, and updated `SECURITY.md` truthfully. | `ragbot/security/key_manager.py`, `SECURITY.md`, `test_phase4_1_security_hardening.py` | PR #9 / `4f85249` | None |
| `SEC-13` | Phase 4.1 | P0 | `FIXED_VERIFIED` | Extended `Settings` PostgreSQL/Redis URL validation & credential masking, added `validate_production_safety()`, and verified 0 Bandit high/medium & clean test/dev secret boundaries. | `ragbot/configs/settings.py`, `bandit` (`0` high/med), `test_phase4_1_security_hardening.py` | PR #9 / `4f85249` | None |
| `RAG-01` | Phase 4.2 | P1 | `FIXED_VERIFIED` | Created versioned bilingual corpus `evals/bilingual_corpus_v1/` (`48` docs across `tenant_alpha`/`tenant_beta`, `100` dev + `60` held-out = `160` EN/FA queries across 8 categories, SHA-256 `manifest.json`). | `verify_corpus_manifest()` (`verified: true`, 0 dev/held-out overlap) | PR #10 / `ae419fe` | None |
| `RAG-02` | Phase 4.2 | P1 | `FIXED_VERIFIED` | Populated gold passages, gold answers, required citations, expected facts, forbidden substrings, `should_abstain` labels, `review_status=verified`, and documented curation protocol in `evals/README.md`. | `tests/evaluation/test_rag_eval_gate.py` | PR #10 / `ae419fe` | None |
| `RAG-03` | Phase 4.2 | P1 | `FIXED_VERIFIED` | Implemented `Recall@k`, `Precision@k`, `MRR`, `nDCG@k`, latency p50/p95, and CLI `ragbot eval` subcommand with EN/FA & per-category reporting. | `python -m ragbot.cli eval --split dev --strategy all` | PR #10 / `ae419fe` | None |
| `RAG-04` | Phase 4.2 | P1 | `FIXED_VERIFIED` | Implemented citation precision/recall/F1, `abstention_accuracy`, `faithfulness_grounding`, `answer_correctness`, and `injection_resistance` evaluators. | `scripts/verification/run_rag_eval.py` (`dev` + `heldout`) | PR #10 / `ae419fe` | None |
| `RAG-05` | Phase 4.2 | P1 | `FIXED_VERIFIED` | Hardened `SemanticCache` with `extract_fact_signature` guards (numbers, versions, dates, EN/FA negations, antonym contrasts), synchronous read-time TTL enforcement, and deterministic char/token embeddings. | `evaluate_semantic_cache_safety` (`6/6`) + `test_semantic_cache_fact_guards_versions_and_ttl` | PR #10 / `ae419fe` | None |
| `RAG-06` | Phase 4.2 | P1 | `FIXED_VERIFIED` | Fixed `CacheManager.get_semantic_answer` tenant scoping, added `index_version`/`embedding_model`/`prompt_version`/`retrieval_strategy` cache keys, guarded sync `_start_cleanup_task`, and wired `RAGService.invalidate_tenant_caches` into ingest/delete/reset. | `test_cache_manager_and_rag_service_invalidation_lifecycle` | PR #10 / `ae419fe` | None |
| `RAG-07` | Phase 4.2 | P1 | `FIXED_VERIFIED` | Built versioned `RUBRIC_V1` judge specification with offline `DeterministicRubricJudge` and credential-guarded `OpenAICompatibleJudge` adapter. | `test_versioned_judge_and_cli_parser_wiring` | PR #10 / `ae419fe` | Live external LLM judge skipped without `OPENAI_API_KEY`. |
| `RAG-08` | Phase 4.2 | P1 | `FIXED_VERIFIED` | Ran fair `bm25`/`dense`/`hybrid`/`hybrid_reranked` baselines; upgraded `SimpleKeywordStore` to BM25+bigrams, added `text_normalization.py` ZWNJ/digit/compound-split/stemmer, fixed `HybridRetriever` score sync + RRF, and fixed `reranker` + `AdaptiveChunker` defects. | `dev` (`R@5=0.9944`, `MRR=0.9815`) & frozen `heldout` (`R@5=0.9851`, `MRR=0.9732`) | PR #10 / `ae419fe` | Evaluated under offline deterministic hash embedder (neural HF CrossEncoder optional). |
| `RAG-09` | Phase 4.2 | P1 | `FIXED_VERIFIED` | Wired `scripts/verification/run_rag_eval.py` gate step into `.github/workflows/ci.yml`, added pytest gate `tests/evaluation/test_rag_eval_gate.py`, and wrote `rag-evaluation-report.md`. | Full suite `1182 passed, 11 skipped`; CI workflow check PASS | PR #10 / `ae419fe` | None |
| `PERF-01` | Phase 4.3 | P1 | `FIXED_VERIFIED` | Built reproducible protocol (`benchmarks/protocol.py`, `suite.py`, `run_benchmarks.py`) capturing hardware, OS, live Redis/PG state, percentiles, RSS, and external-call separation. | `benchmarks/run_benchmarks.py`, `tests/unit/test_performance_benchmarks.py` | Pending PR (`perf/tenant-rag-phase4-3`) | None |
| `PERF-02` | Phase 4.3 | P1 | `FIXED_VERIFIED` | Benchmarked 1/10/100/1000 tenant isolation footprints, 1/8/32 concurrent search workers, and 1,000-tenant `SemanticCache` lookups before & after. | `1000` tenants resident `1000 -> 64` (`+5.19 -> +0.04 MB`); cache `0.303 -> 0.184 ms` | Pending PR (`perf/tenant-rag-phase4-3`) | None |
| `PERF-03` | Phase 4.3 | P1 | `FIXED_VERIFIED` | Measured TXT/Markdown/HTML/Persian ingestion throughput + real `TXT`/`Markdown`/`HTML`/`DOCX` loaders and corrupt PDF rejection. | `perf_after.json` (`AdaptiveChunker` 701 chunks / `114.6 ms`; corrupt PDF rejected `2.55 ms`) | Pending PR (`perf/tenant-rag-phase4-3`) | None |
| `PERF-04` | Phase 4.3 | P1 | `FIXED_VERIFIED` | Separated deterministic embedder, hybrid+rerank internal retrieval, warm `SemanticCache` hit, live WSL Redis L2 (`SET`/`GET`/`SCAN`), and excluded LLM delay (`25 ms`). | `perf_after.json` (`warm cache p50=0.122 ms`, Redis `GET p50=0.295 ms`) | Pending PR (`perf/tenant-rag-phase4-3`) | None |
| `PERF-05` | Phase 4.3 | P1 | `FIXED_VERIFIED` | Injected failures across `CircuitBreaker`, unreachable Redis port (`6399`), and PostgreSQL 17 pooled query rollback/recovery. | `CircuitBreaker` short-circuit & HALF_OPEN recovery PASS; unreachable Redis `4089 -> 503 ms`; PG pool rollback PASS | Pending PR (`perf/tenant-rag-phase4-3`) | None |
| `PERF-06` | Phase 4.3 | P1 | `FIXED_VERIFIED` | Executed 80-cycle multi-tenant create/query/evict/reset soak monitoring `tracemalloc`, RSS delta, and open Windows handles. | `tracemalloc` peak `0.70 MB`, RSS `+0.40 MB`, handles `+1` (`0` runaway leak) | Pending PR (`perf/tenant-rag-phase4-3`) | None |
| `PERF-07` | Phase 4.3 | P1 | `FIXED_VERIFIED` | Profiled `SemanticCache` lookup hotspots via `cProfile`, subprocess cold import latency (`~9s -> ~0.29s`), and AST module complexity. | `perf_before.json` vs `perf_after.json`; `cProfile` (`_find_best_match`, `builtins.sum` removed) | Pending PR (`perf/tenant-rag-phase4-3`) | Structural split of `rag_service.py` (`3308` LOC) & `settings.py` (`2468` LOC) noted cleanly. |
| `PERF-08` | Phase 4.3 | P1 | `FIXED_VERIFIED` | Implemented PEP 562 lazy package exports & deferred CLI/ML imports, bounded `OrderedDict` LRU tenant caches (`64`), indexed `SemanticCache`, `FAISSStore` lock+offload, `MemoryOptimizer` loop guard, and Redis backoff. | Startup `28x–39x` faster (`-91%` to `-94%` RSS), full suite `1192 passed`, `test_performance_benchmarks.py` `10 passed` | Pending PR (`perf/tenant-rag-phase4-3`) | None |
| `PERF-09` | Phase 4.3 | P1 | `FIXED_VERIFIED` | Documented exact hardware, test conditions, matched before/after deltas, simulated-LLM separation, and remaining limitations in `performance-report.md`. | `docs/reviews/tenant-rag-hardening/performance-report.md` | Pending PR (`perf/tenant-rag-phase4-3`) | Single-host CPU-only reproducible measurements. |
| `PKG-01` | Phase 4.4 | P0 | `TODO` | Lockfile & export consistency verification. | Pending | — | — |
| `PKG-02` | Phase 4.4 | P0 | `TODO` | Reconcile security upgrade & Python 3.11.5–3.12 support across repo. | Pending | — | — |
| `PKG-03` | Phase 4.4 | P1 | `TODO` | Repository hygiene & legacy documents archival (`docs/legacy/`). | Pending | — | — |
| `DOC-01` | Phase 4.4 | P1 | `TODO` | Concise bilingual READMEs & separated docs architecture. | Pending | — | — |
| `DOC-02` | Phase 4.4 | P0 | `TODO` | Exact API reset & role contract verified against OpenAPI/runtime. | Pending | — | — |
| `PKG-04` | Phase 4.4 | P0 | `TODO` | Standalone Wheel/sdist build, Twine, clean outside-checkout CLI/onboarding tests. | Pending | — | — |
| `PKG-05` | Phase 4.4 | P0 | `TODO` | Real migration, Docker & Compose verification. | Pending | — | — |
| `CI-01` | Phase 4.4 | P1 | `TODO` | Coverage omission audit, property-based tests (Hypothesis), mutation testing. | Pending | — | — |
| `CI-02` | Phase 4.4 | P0 | `TODO` | Static checks, dependency audit, secret scanning, SBOM & provenance. | Pending | — | — |
| `CI-03` | Phase 4.4 | P0 | `TODO` | Main protection & workflow correctness verification. | Pending | — | — |
| `CI-04` | Phase 4.4 | P1 | `TODO` | Truthful badges, test statistics & quality evidence links. | Pending | — | — |
| `PKG-06` | Phase 4.4 | P0 | `TODO` | Verify PyPI ownership & execute OIDC publishing + clean `pip install` check. | Pending | — | — |
| `PKG-07` | Phase 4.4 | P1 | `TODO` | SemVer, CHANGELOG, GitHub Release & provenance. | Pending | — | — |
| `PROD-01` | Phase 4.5 | P1 | `TODO` | Reproducible real two-tenant demonstration script/profile. | Pending | — | — |
| `PROD-02` | Phase 4.5 | P1 | `TODO` | Tested bilingual onboarding walkthrough. | Pending | — | — |
| `PROD-03` | Phase 4.5 | P2 | `TODO` | Engineering case study & ADRs. | Pending | — | — |
| `PROD-04` | Phase 4.5 | P2 | `TODO` | Fair comparison with comparable RAG frameworks. | Pending | — | — |
| `PROD-05` | Phase 4.5 | P2 | `TODO` | Independent review packet & feedback template (external human review tracked separately). | Pending | — | — |
| `PROD-06` | Phase 4.5 | P2 | `TODO` | Update `dibbed/dibbed` & `dibbed/dibbed.github.io` after verified release. | Pending | — | — |

---

## Newly Discovered Findings During Baseline Inspection (Pre-SEC Deep Dive)

1. **`ragbot/api/routes/query.py` & `documents.py` (SEC-10):** `integration_service.track_user_action(user_id="api_user", ...)` forwards `payload.question[:100]`, `filename`, and `url` with a shared `api_user` ID, risking sensitive query/document leakage and cross-tenant analytics mixing.
2. **`ragbot/outputs/logger.py` (SEC-10):** Console logger configures `diagnose=True` (can dump local variables including credentials/tenant documents on exceptions) and has no redaction filter for API keys/auth headers.
3. **`ragbot/rag/loaders/url_guard.py` (SEC-07):** `fetch_text_safely()` reads unbounded `await response.text()` without maximum response size, decompression bomb protection, or content-type allowlisting; needs IPv6 zone-ID / header forwarding on cross-origin redirects checks.
4. **`ragbot/cli.py` (SEC-01 / SEC-09 / PKG-04):** `cmd_security` reads `args.list_keys`/`args.rotate_keys`/`args.backup`/`args.restore` while `_build_parser()` defines positional `action` and `--backup-path`; `reset` and `batch-ingest` lack `--tenant-id`.
5. **`migrations/env.py` & `ragbot/__init__.py` (PERF-07 / PKG-05):** Importing `ragbot.database.engine` executes `ragbot/__init__.py`, importing heavy ML dependencies (`torch`, `transformers`, `sentence_transformers`, `faiss`) just to run Alembic migrations or CLI help.
6. **`pyproject.toml` `[tool.coverage.run]` (CI-01):** `omit` excludes critical subsystems (`ragbot/services/*`, `ragbot/caching/*`, `ragbot/rag/store/faiss_store.py`, `ragbot/configs/settings.py`, `ragbot/rag/qa/*`, `ragbot/rag/loaders/url.py`, `pdf.py`, `text.py`).
