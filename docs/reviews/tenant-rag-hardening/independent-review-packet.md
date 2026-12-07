# Independent Code Review & External Validation Packet (`PROD-05`)

> **Validation Status:** **BLOCKED (External Participant Availability Required)**  
> This repository cannot self-certify independent external code review or simulate feedback from 3–5 external volunteer developers. This packet prepares every reproducible artifact, focus checklist, and collection template so external reviewers and voluntary test users can inspect and report findings independently without friction.

---

## 1. Reproducible Verification Commands for Reviewers

All reviewers should verify behavior against a clean checkout of `main`:

```bash
# 1. Reconcile exact locked environment
python -m pip install "uv==0.6.14"
uv sync --frozen --extra dev --extra test

# 2. Verify repository hygiene, secrets, and lockfile parity
python scripts/verification/secret_scan.py
uv lock --check
python scripts/verification/dependency_audit.py --isolated-export

# 3. Run full test suite (with branch coverage & 0 failures), security regression suite (391 tests, 0 skips), and RAG eval
python scripts/verification/run_suite.py full
python scripts/verification/run_suite.py security
python scripts/verification/run_rag_eval.py

# 4. Run standalone end-to-end two-tenant walkthrough (offline or against PostgreSQL 17)
python examples/two_tenant_demo.py --mode offline
# Optional PostgreSQL RLS verification:
TEST_DATABASE_URL="postgresql+asyncpg://postgres:<pw>@127.0.0.1:5432/tenantrag_test" \
  python examples/two_tenant_demo.py --mode offline --database-url "$TEST_DATABASE_URL"

# 5. Run critical-path mutation check (security/isolation/caching invariants)
python scripts/verification/run_mutation_check.py
```

---

## 2. High-Priority Security & Architecture Audit Targets

Independent reviewers are specifically invited to audit:

1. **Identity, Privilege Separation, and Fail-Closed Access Control:**
   - [ragbot/api/dependencies.py](../../../ragbot/api/dependencies.py) (`get_current_principal`, `get_authorized_tenant_context`, `require_tenant_admin`, `require_reset_permission`)
   - [ragbot/multi_tenant/authorization.py](../../../ragbot/multi_tenant/authorization.py)
   - [ragbot/api/access_mode.py](../../../ragbot/api/access_mode.py)
2. **PostgreSQL Row-Level Security & Bootstrap RPCs:**
   - [ragbot/database/tenant_context.py](../../../ragbot/database/tenant_context.py)
   - `alembic/versions/` through `phase5_0005`
   - [tests/postgres/test_phase5_postgres.py](../../../tests/postgres/test_phase5_postgres.py)
3. **Cross-Tenant Cache, Vector Store Partitioning & Backup Envelopes:**
   - [ragbot/caching/semantic_cache.py](../../../ragbot/caching/semantic_cache.py) (`_tenant_index`, `cache_version`, synchronous expiration/clear)
   - [ragbot/services/rag_service.py](../../../ragbot/services/rag_service.py) (`get_vector_store`, `OrderedDict` LRU bounded by `max_cached_tenant_stores`, `reset_store`)
   - [ragbot/rag/store/factory.py](../../../ragbot/rag/store/factory.py) (`AwaitableStoreProxy` delegation)
   - [ragbot/security/secure_backup.py](../../../ragbot/security/secure_backup.py)
4. **Release & CI Integrity:**
   - [.github/workflows/ci.yml](../../../.github/workflows/ci.yml)
   - [.github/workflows/publish.yml](../../../.github/workflows/publish.yml)
   - [scripts/verification/generate_sbom.py](../../../scripts/verification/generate_sbom.py)

---

## 3. Existing Evidence Index

- [Quality & Packaging Report](quality-and-packaging-report.md)
- [Performance Report](performance-report.md)
- [RAG Evaluation Report](rag-evaluation-report.md)
- [Case Study: Tenant Partitioning & RLS](../../architecture/tenant-partitioning-rls-case-study.md)
- [Architecture Decision Records](../../adr/README.md)
- [Bilingual Onboarding (EN)](../../ONBOARDING.md) | [Bilingual Onboarding (FA)](../../ONBOARDING.fa.md)

---

## 4. Collecting External Reviewer & Developer Feedback

Share [feedback-template.md](feedback-template.md) with external code reviewers and 3–5 voluntary test users attempting a fresh install + [ONBOARDING.md](../../ONBOARDING.md) walkthrough. Record raw findings directly in the repository tracker before marking external validation complete.
