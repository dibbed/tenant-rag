# TenantRAG Baseline Report (Phase 0)

**Captured:** 2026-12-07 UTC  
**Workspace:** `G:\Project\tenetrag`  
**Repository:** https://github.com/dibbed/tenant-rag  
**Pre-PR #7 `main` SHA:** `362b8a6a008d62419566f35655b3c935c9c2021b`  
**PR #7 (`chore/tenant-rag-pypi-publishing`) Head SHA:** `088837cb76af520533d75ac95d34c686705892c2`  
**Reconciled `main` SHA:** `b539f02cd08d28419318108770a8c99be930ac1a`  

---

## 1. Environment & Tooling Inventory

| Component | Baseline Value |
|---|---|
| OS | Windows 10 (`Windows-10-10.0.19045-SP0`), WSL2 `Ubuntu-22.04` available |
| Hardware | 12th Gen Intel Core i3-12100F (4 cores / 8 logical), 16 GiB RAM |
| Python (active `.venv`) | `3.12.8` (also available locally: `3.11.9`, `3.13.5`) |
| `uv` | `0.8.4` local (`0.12.19` pinned in CI) |
| PostgreSQL (isolated test cluster) | PostgreSQL `17.5` on `127.0.0.1:55432`, database `tenantrag`, Alembic head `phase5_0005` |
| Redis (isolated user-space WSL) | Redis `6.0.16` on `127.0.0.1:6379` |
| Docker | Not available on Windows host (Docker container build check runs on GitHub Actions `ubuntu-24.04`) |
| ML isolation defaults | `CUDA_VISIBLE_DEVICES=""`, `TORCH_DEVICE="cpu"` |

---

## 2. PR #7 Reconciliation & Branch Protection (`ENV-02`)

1. Verified `https://pypi.org/pypi/tenant-rag/json` returned `404 Not Found` (package not yet published on PyPI).
2. Verified PR #7 had `mergeable: MERGEABLE` and `mergeStateStatus: BLOCKED` solely because `main` branch protection still listed retired Python 3.10 required checks (`Tests (Python 3.10)`, `Security Regression Suite (Python 3.10)`), whereas PR #7 set `requires-python = ">=3.11.5,<3.13"` and passed all Python 3.11/3.12, PostgreSQL, static analysis, dependency audit, container, and build/smoke checks (`runs/47765172456`, `runs/47765172493`).
3. Updated `main` branch protection preserving `strict: true`, `enforce_admins: true`, `allow_force_pushes: false`, `allow_deletions: false`, and requiring the 11 active GitHub Actions blocking checks:
   - `Tests (Python 3.11)`, `Tests (Python 3.12)`
   - `Security Regression Suite (Python 3.11)`, `Security Regression Suite (Python 3.12)`
   - `PostgreSQL Verification`
   - `Static Analysis (ruff, blocking)`, `Static Analysis (mypy, blocking)`, `Static Analysis (bandit, blocking)`
   - `Dependency Vulnerability Check`
   - `Container Build Check`
   - `Verification Summary`
4. Merged PR #7 (`gh pr merge 7 --merge`, keeping branch intact) into `main` (`b539f02`), and verified post-merge `main` Verification Pipeline run `47767910349` passed all 20 jobs.

---

## 3. Baseline Verification Results (Commit `b539f02`)

| Check | Environment | Outcome | Details |
|---|---|---|---|
| Full Test Suite (`run_suite.py full`) | Win10, Py 3.12.8, PG 17.5 + Redis 6.0.16 | **PASS** | `1139 passed, 0 failed, 0 errors, 11 skipped` (238.50s). Skips: 10 `chromadb` optional extra tests, 1 OpenAI API key test (`test_qa_chain_quality_metrics_integration`). |
| Security Regression Suite (`run_suite.py security`) | Win10, Py 3.12.8, Redis 6.0.16 | **PASS** | `358 passed, 0 failed, 0 errors, 0 skipped` (44.00s); matches `tests/security/suite_manifest.json` (`358` tests across `7` paths). |
| Real PostgreSQL RLS/Auth (`test_phase5_postgres.py`) | Win10, Py 3.12.8, PG 17.5 | **PASS** | `alembic upgrade head` (`phase5_0001` -> `phase5_0005`) + `20 passed, 0 failed` (14.39s). |
| Static Analysis: Ruff | `.venv` (`ruff 0.12.12`) | **PASS** | `0 findings in 0 files`. |
| Static Analysis: MyPy | `.venv` (`mypy 1.10.1`) | **PASS** | `0 errors in 0 files`. |
| Static Analysis: Bandit | `.venv` (`bandit 1.7.9`) | **PASS** | `0 HIGH, 0 MEDIUM, 92 LOW` (71 `B110`, 8 `B112`, 4 `B603`, 3 `B311`, 3 `B404`, 3 `B607`). |
| Lock & Export Consistency | `uv 0.8.4` | **PASS** | `uv lock --check` passed; `uv export` matches `requirements.txt` (`1655` lines after header). |
| Dependency Vulnerability Check (`pip-audit 2.10.1`) | Isolated Python 3.11.9 prod venv | **PASS** | `133 packages audited: 0 blocking, 0 accepted, 0 non-blocking advisories`. |
| CI Optional-Extra Audits (`run 47767910349`) | Ubuntu 24.04, Py 3.11 | **Report-only findings** | `ocr`: `protobuf==4.25.9` (HIGH), `pyasn1==0.6.4` (HIGH); `vectorstores`/`full`: `chromadb==1.5.9` (2 CRITICAL, 2 HIGH, no fix), `oauthlib==3.3.1` (2 HIGH), `protobuf==4.25.9` (HIGH); `dev`: `virtualenv==21.13.0` (7 HIGH); `test`: `protobuf==4.25.9` (HIGH). `docs`, `ml`, `hf`, `offline`: clean. |
| Line & Branch Coverage | `pytest --cov=ragbot --cov-branch` | **54% combined** | `9031 / 15710` lines (`57.49%`), `1954 / 4690` branches (`41.66%`) with existing `[tool.coverage.run] omit` list still active. |
| GitHub Actions `main` Push Pipeline | Run `47767910349` | **PASS** | All 20 jobs completed green including `Container Build Check` (UID 10001, HTTP 200 health, HTTP 401 unauthenticated). |
