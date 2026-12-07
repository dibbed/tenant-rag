# TenantRAG Master Execution Progress

**Workspace:** `G:\Project\tenetrag`  
**Repository:** https://github.com/dibbed/tenant-rag  
**Base Main (Pre-PR #7):** `362b8a6a008d62419566f35655b3c935c9c2021b`  
**Reconciled Main (Post-PR #7):** `b539f02cd08d28419318108770a8c99be930ac1a`  
**Started:** 2026-12-07  

Status legend (`TenantRAG_Master_Execution_Prompt.md`): `TODO` | `IN_PROGRESS` | `VERIFIED_EXISTING` | `FIXED_VERIFIED` | `BLOCKED` | `NOT_APPLICABLE`

---

## Summary Counts

- **Total Tracked Roadmap Tasks:** 53
- **`FIXED_VERIFIED`:** 3 (`ENV-01`, `ENV-02`, `ENV-03`)
- **`VERIFIED_EXISTING`:** 0
- **`IN_PROGRESS`:** 1 (`SEC-01`)
- **`BLOCKED`:** 0
- **`NOT_APPLICABLE`:** 0
- **`TODO`:** 49 (`SEC-02`..`SEC-13`, `RAG-01`..`RAG-09`, `PERF-01`..`PERF-09`, `PKG-01`..`PKG-07`, `DOC-01`..`DOC-02`, `CI-01`..`CI-04`, `PROD-01`..`PROD-06`)

---

## Task Ledger

| Task ID | Phase | Severity | Status | Summary & Implementation Notes | Verification / Evidence | Commit / PR | Blockers / Residual Risks |
|---|---|---|---|---|---|---|---|
| `ENV-01` | Phase 0 | P0 | `FIXED_VERIFIED` | Cloned `dibbed/tenant-rag` into `G:\Project\tenetrag` preserving `TenantRAG_Master_Execution_Prompt.md`; verified Python 3.11.9 & 3.12.8, uv 0.8.4, isolated PG 17.5 (`127.0.0.1:55432`), WSL Redis 6.0.16 (`127.0.0.1:6379`). | `git remote -v`, `psql`, `redis-cli ping`, `.venv` synced (168 packages). | local setup | Docker CLI not installed on Windows host (container check verified in GitHub Actions). |
| `ENV-02` | Phase 0 | P0 | `FIXED_VERIFIED` | Audited PR #7 (`088837c`), updated `main` branch protection to retire obsolete Python 3.10 checks and require 3.11/3.12 + PostgreSQL + Static Analysis checks (`strict: true`, `enforce_admins: true`), merged PR #7 to `main` (`b539f02`). | `gh pr merge 7 --merge`; `main` Verification Pipeline run `47767910349` passed all 20 jobs. | PR #7 / `b539f02` | Optional extras (`ocr`, `vectorstores`, `full`, `dev`, `test`) report upstream advisories in CI report-only jobs. |
| `ENV-03` | Phase 0 | P0 | `FIXED_VERIFIED` | Captured baseline metrics, OpenAPI routes, CLI subcommands, Alembic revisions (`phase5_0005`), coverage (`57.49%` line / `41.66%` branch under existing omits), static checks, and dep audit; wrote `docs/reviews/tenant-rag-hardening/`. | Full suite `1139 passed, 11 skipped`; Security suite `358 passed, 0 skipped`; PG suite `20 passed`; Ruff/MyPy/Bandit PASS; pip-audit `133` pkgs `0` blocking. | `docs/tenant-rag-phase0-baseline` | 10 `chromadb` tests skipped (optional extra), 1 OpenAI API-key test skipped. |
| `SEC-01` | Phase 4.1 | P0 | `TODO` | Authorization, identity, roles, API keys, CLI bypass/wiring (`cli.py` `security`/`reset` defects noted). | Pending | — | — |
| `SEC-02` | Phase 4.1 | P0 | `TODO` | Exhaustive cross-tenant A/B matrix across endpoints & backends. | Pending | — | — |
| `SEC-03` | Phase 4.1 | P0 | `TODO` | Real PostgreSQL RLS, forced RLS, non-owner runtime role, migrations. | Pending | — | — |
| `SEC-04` | Phase 4.1 | P0 | `TODO` | Connection pool & transaction context leakage under reuse/rollback/concurrency. | Pending | — | — |
| `SEC-05` | Phase 4.1 | P0 | `TODO` | Cache, storage, reset, and failure isolation across Redis/FAISS/Chroma/Qdrant. | Pending | — | — |
| `SEC-06` | Phase 4.1 | P0 | `TODO` | Tenant IDs, filesystem, Unicode, Windows reserved names, archives. | Pending | — | — |
| `SEC-07` | Phase 4.1 | P0 | `TODO` | SSRF and URL ingestion (limits, compression/decompression, content-type, DNS/IPv6). | Pending | — | — |
| `SEC-08` | Phase 4.1 | P0 | `TODO` | API-key expiration, revocation & multi-worker distributed state. | Pending | — | — |
| `SEC-09` | Phase 4.1 | P0 | `TODO` | Tenant-specific backup, restore, manifest, key isolation, recovery. | Pending | — | — |
| `SEC-10` | Phase 4.1 | P0 | `TODO` | Privacy-safe logs (`diagnose=True` / query text in analytics), metrics, tracing. | Pending | — | — |
| `SEC-11` | Phase 4.1 | P0 | `TODO` | Prompt injection & retrieved content trust boundary + citation scoping. | Pending | — | — |
| `SEC-12` | Phase 4.1 | P0 | `TODO` | Encryption at rest & truthful security contract verification. | Pending | — | — |
| `SEC-13` | Phase 4.1 | P0 | `TODO` | Test credentials, secrets scanning, `.env.test` separation & prod validation. | Pending | — | — |
| `RAG-01` | Phase 4.2 | P1 | `TODO` | Versioned bilingual (EN/FA) evaluation corpus (100–300 questions, dev/held-out split). | Pending | — | — |
| `RAG-02` | Phase 4.2 | P1 | `TODO` | Gold answers, passages & citation ground truth + review workflow. | Pending | — | — |
| `RAG-03` | Phase 4.2 | P1 | `TODO` | Retrieval metrics (Recall@k, MRR, nDCG) & CLI evaluator. | Pending | — | — |
| `RAG-04` | Phase 4.2 | P1 | `TODO` | Grounded answers, citation correctness & abstention evaluation. | Pending | — | — |
| `RAG-05` | Phase 4.2 | P1 | `TODO` | Semantic cache correctness (dates, numbers, negations, tenants, versions). | Pending | — | — |
| `RAG-06` | Phase 4.2 | P1 | `TODO` | Cache lifecycle & invalidation across update/delete/re-ingest/model changes. | Pending | — | — |
| `RAG-07` | Phase 4.2 | P1 | `TODO` | LLM-as-judge with versioned rubric & offline deterministic adapter. | Pending | — | — |
| `RAG-08` | Phase 4.2 | P1 | `TODO` | Fair retrieval baselines (BM25, dense, hybrid/rerank) & evidence-based tuning. | Pending | — | — |
| `RAG-09` | Phase 4.2 | P1 | `TODO` | Evaluation release gate in CI & error analysis report. | Pending | — | — |
| `PERF-01` | Phase 4.3 | P1 | `TODO` | Reproducible benchmark protocol & runner. | Pending | — | — |
| `PERF-02` | Phase 4.3 | P1 | `TODO` | Tenant cardinality (1/10/100/1000) & concurrent load matrix. | Pending | — | — |
| `PERF-03` | Phase 4.3 | P1 | `TODO` | Ingestion workload & multi-format matrix + limits. | Pending | — | — |
| `PERF-04` | Phase 4.3 | P1 | `TODO` | Cold/warm query & cache benchmark (internal vs provider timing). | Pending | — | — |
| `PERF-05` | Phase 4.3 | P1 | `TODO` | Fault injection & recovery (Redis, PG, vector store, timeouts). | Pending | — | — |
| `PERF-06` | Phase 4.3 | P1 | `TODO` | Soak & memory leak analysis (`tracemalloc`, RSS, handles, GC). | Pending | — | — |
| `PERF-07` | Phase 4.3 | P1 | `TODO` | Profile complexity & hotspots (`rag_service.py`, cold imports, `faiss_store.py`). | Pending | — | — |
| `PERF-08` | Phase 4.3 | P1 | `TODO` | Targeted performance improvements matched before/after. | Pending | — | — |
| `PERF-09` | Phase 4.3 | P1 | `TODO` | Reproducible performance report with explicit limitations. | Pending | — | — |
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
