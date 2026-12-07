# TenantRAG Packaging, Coverage, Mutation & Release Readiness Report (`Phase 4.4`)

**Date:** `2026-12-07`  
**Branch:** `release/tenant-rag-phase4-4` (base commit `7b9f779`)  

---

## 1. Lockfile, Python Runtime Alignment & Dependency Audit (`PKG-01`, `PKG-02`, `CI-02`)

- **Lock & Export Consistency (`uv.lock` vs `requirements.txt`):**
  - `uv lock --check` resolved `249` locked packages cleanly (`exit 0`).
  - `uv export --frozen --no-emit-project --format requirements.txt` matched `requirements.txt` byte-for-byte after the 2-line generator header (`1,655` lines).
- **Python `3.11.5–3.12` Reconciliation:**
  - Updated `[tool.ruff] target-version` from `"py310"` to `"py311"` in `pyproject.toml`, applied `UP017`/`UP036`/`UP041`/`RUF100` cleanup (`128` auto-fixed + `6` manual cleanups), removed dead Python `3.10` `tomli` fallbacks in `static_analysis.py` & `test_workflow_config.py`, and confirmed `main` branch protection requires only `Python 3.11` & `3.12` checks.
- **Dependency Audit (`pip-audit 2.10.1`, OSV database):**
  - **Production Locked Runtime (`requirements.txt`, Python `3.11.9` isolated venv, `133` packages):** **`0` blocking (`HIGH`/`CRITICAL`/unknown) and `0` non-blocking advisories (`PASS`)**.
  - **Combined Dev/Test Environment (`.venv`, Python `3.12.8`, `167` packages including `[dev, test]` extras):** Disclosed separately — `8` blocking (`protobuf==4.25.9` `GHSA-7gcm-g887-7qv7` pulled in by optional `qdrant-client`, `virtualenv==21.13.0` `GHSA-*` x7 pulled in by `pre-commit`) and `10` non-blocking (`pytest==8.4.2` `GHSA-6w46-j5rx-g56g` MODERATE + `virtualenv==21.13.0` MOD/LOW). Production default installs do **not** pull `qdrant-client`, `pre-commit`, or `pytest`.

---

## 2. Repository Hygiene, Packaging & Outside-Checkout Smoke Installs (`PKG-03`, `PKG-04`, `PKG-05`)

- **Legacy Document Archival (`PKG-03`):** Moved `ragbot_project_guide.docx`, `ragbot_project_questions.txt`, and `ragbot_technical_guide.docx` via `git mv` into `docs/legacy/` with `docs/legacy/README.md`.
- **Distribution Packaging (`MANIFEST.in`, `pyproject.toml`, `setup.py` / `migrate.py`):**
  - Added `MANIFEST.in` including license/docs/`env.example`/`alembic.ini`/`migrations/` and pruning `tests/`, `benchmarks/`, `evals/`, `docs/legacy/`, `.env*`, `data/`, `logs/`, `cache/`, `*.db`, `*.sqlite*`, `*.key`, `*.pem`, `*.docx`, `coverage.xml`, `htmlcov/`.
  - Packaged `ragbot/configs/env.example` as package data and fixed `ConfigurationSetup` (`ragbot/configs/setup.py`) and `ConfigurationMigrator` (`ragbot/configs/migrate.py`) to locate templates and target `.env` in `Path.cwd()` outside source checkouts (`tests/verification/test_release_security_tools.py` verified).
  - Built Wheel (`181` entries, includes `ragbot/cli.py` + `ragbot/configs/env.example`, excludes `tests/`/`benchmarks/`/`evals/`) and sdist (`230` entries, includes `migrations/versions/`, excludes `tests/`/`docs/legacy/`/`.env*`), both passing `twine check --strict`.
  - Installed **Wheel on Python `3.12.8`** and **sdist on Python `3.11.9`** into clean virtual environments outside `G:\Project\tenetrag`: `134` packages compatible (`uv pip check`), `importlib.metadata.version('tenant-rag') == ragbot.__version__`, `tenantrag --help`, `tenant-rag --help`, `ragbot-cli --help`, and `ragbot-setup --template example --force` (`7,815`-byte `.env` created outside checkout) all succeeded.
- **Database Migration & Container Parity (`PKG-05`):**
  - Created disposable empty PostgreSQL `17.5` database (`tenantrag_mig_verify`), ran `alembic upgrade head` across `phase5_0001` -> `phase5_0005 (head)`, verified all `7` tables have `relrowsecurity=t` and `relforcerowsecurity=t`, and dropped the temporary DB.
  - Updated `Dockerfile` to install the local package (`pip install --no-cache-dir --no-deps .`) so console entrypoints (`tenantrag`) and `importlib.metadata` work inside the non-root container; Container Build Check runs live in GitHub Actions `ubuntu-24.04` (`docker` CLI absent on local Windows host).

---

## 3. Documentation Parity & OpenAPI Runtime Contract (`DOC-01`, `DOC-02`, `CI-04`)

- Updated `docs/API.md` to match live FastAPI `app.openapi()` schemas (`QueryRequest.top_k` `1..20`, `URLIngestRequest` `{url, metadata}`, `IngestResponse` `{success, document_id, chunks_created, processing_time, error_message, metadata}`, `ResetResponse` `{success, message, cache_cleared}`) and explicit `/api/v1/documents/reset` role/permission matrix (empty request body; `401` unauthenticated, `200` for `super_admin` (`system_admin`), own-tenant `admin` (`tenant_admin`), or own-tenant explicit `delete_documents`, `403` for `manager`/`manage_tenant`/cross-tenant). Verified by `tests/api/test_openapi_doc_contract.py`.
- Synchronized `README.md` & `README.fa.md` (FastAPI `0.141+`, held-out evaluation table in `README.fa.md`, real `python -m benchmarks.run_benchmarks` entrypoint, `pip install -e . --no-deps`), and removed stale hardcoded static test-count blocks (`1036`/`345`/`1046`) in `README.md`, `README.fa.md`, and `docs/testing.md` in favor of live Verification Pipeline links (`CI-04`).

---

## 4. Un-Omitted Coverage, Property Testing & Mutation Testing (`CI-01`, `CI-02`, `CI-03`)

- **Coverage Omission Audit (`pyproject.toml [tool.coverage.run]`):** Removed runtime omits (`ragbot/services/*`, `ragbot/caching/*`, `ragbot/configs/settings.py`, `ragbot/rag/store/faiss_store.py`, `ragbot/rag/qa/*`, `ragbot/rag/loaders/*`, `ragbot/outputs/*`, etc.) and enabled `branch = true` across all `ragbot/` sources (omitting only test/setup files).
  - Measured full un-omitted coverage (`1205 passed, 11 skipped`, `Python 3.12.8`):
    - **Line coverage:** **`56.18%`** (`16,354 / 29,110` statements)
    - **Branch coverage:** **`42.04%`** (`3,714 / 8,834` branches)
    - Security-critical highlights: `api.edge` `96.1%`/`90.1%`, `api.middleware` `90.6%`/`85.7%`, `security` `83.5%`/`63.2%`, `database` `85.1%`/`57.4%`, `evaluation` `85.5%`/`69.4%`.
- **Property-Based Tests (Hypothesis):** Added `tests/unit/test_property_invariants.py` verifying `validate_tenant_id`, traversal/separator rejection, `sanitize_upload_filename`, `safe_resolve_under`, multi-role/flag cross-tenant & reset authorization boundaries, and `RedisCache` JSON/non-finite-float invariants.
- **Focused AST Mutation Testing (`scripts/verification/run_mutation_check.py`):**
  - Targets: `ragbot/multi_tenant/authorization.py` (`20` mutants) & `ragbot/multi_tenant/isolation.py` (`15` mutants) = **`35` total AST mutants**.
  - Baseline score: `28 / 35` killed (`0.8000`, `7` survivors).
  - After adding targeted assertions in `tests/unit/test_property_invariants.py` for empty tenant IDs under `super_admin`, missing `is_super_admin` attribute default, role-mapping coverage, and trailing `/` or `.` filenames: **`34 / 35` killed (`0.9714`), `1` survived (`isolation.py:43`, `False -> True`)**, which is mathematically **equivalent** behind `tenant_id.isascii()` on line 40 (no ASCII string differs under NFKC normalization) -> **`100%` non-equivalent kill rate**.
- **Secret Scan & CycloneDX 1.5 SBOM (`CI-02`):**
  - Added `scripts/verification/secret_scan.py` (fixed `sk-prod-*`/`sk-proj-*` placeholder strings in `docs/DEPLOYMENT.md` & `scripts/integration_test.sh`): `424` tracked files scanned, **`0` findings (`pass`)**.
  - Added `scripts/verification/generate_sbom.py`: emits spec-compliant CycloneDX `1.5` JSON SBOM (`167` components with PURLs, licenses, git SHA, and artifact SHA-256 digests). Wired both into `.github/workflows/ci.yml` (`dependency-audit`) and `.github/workflows/publish.yml` (`build`) using existing SHA-pinned actions (`tests/verification/test_workflow_config.py` passing).
