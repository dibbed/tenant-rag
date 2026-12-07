# Evidence Index

| Artifact / Run | Scope | SHA / Version | Location / URL |
|---|---|---|---|
| Pre-PR #7 `main` baseline | Repository state prior to PR #7 merge | `362b8a6a008d62419566f35655b3c935c9c2021b` | https://github.com/dibbed/tenant-rag/commit/362b8a6a008d62419566f35655b3c935c9c2021b |
| PR #7 verification pipeline | PyPI publishing prep & 10 dep upgrades | `088837cb76af520533d75ac95d34c686705892c2` | https://github.com/dibbed/tenant-rag/actions/runs/47765172456 |
| PR #7 package build & smoke | Wheel & sdist smoke checks (3.11 & 3.12) | `088837cb76af520533d75ac95d34c686705892c2` | https://github.com/dibbed/tenant-rag/actions/runs/47765172493 |
| Reconciled `main` CI run | Full pipeline on merged `main` (20 jobs pass) | `b539f02cd08d28419318108770a8c99be930ac1a` | https://github.com/dibbed/tenant-rag/actions/runs/47767910349 |
| Local machine inventory | Counts, routes, versions, baseline metrics | `b539f02cd08d28419318108770a8c99be930ac1a` | [inventory.json](inventory.json) |
| Local baseline report | Local test/security/PG/static/audit/coverage results | `b539f02cd08d28419318108770a8c99be930ac1a` | [baseline.md](baseline.md) |

| Phase 4.1 Security Hardening | Auth, isolation, RLS, SSRF, backups, encryption, privacy logging & prompt boundary verification (`391` security, `22` PG, `1174` full) | Pending PR commit (`security/tenant-rag-phase4-1`) | [backlog.md](backlog.md), [execution-log.md](execution-log.md) |
| Phase 4.1 Security Hardening (PR #9 merged) | PR #9 merged to `main`; all 20 verification jobs + PyPI smoke checks passed | `4f85249` | [execution-log.md](execution-log.md) |
| Phase 4.2 Bilingual RAG Eval & Optimization (PR #10 merged) | `160`-query EN/FA eval (`dev R@5=0.9944`, `heldout R@5=0.9851`, cache `6/6`, full `1182 passed`); all 20 CI jobs + PyPI smoke checks passed | `ae419fe` | [rag-evaluation-report.md](rag-evaluation-report.md), [execution-log.md](execution-log.md) |
| Project Discoverability Docs (PR #11 merged) | Added `.github/ISSUE_TEMPLATE/`, PR template, `docs/START_HERE.md`, social preview asset, updated `README.md` | `b06983e` | [README.md](../../../README.md) |
| Phase 4.3 Performance, Resilience & Optimization (PR #12 merged) | Benchmarks before/after, lazy exports (`28x–39x` startup speedup), LRU (`1000->64`), indexed cache, thread-safe FAISS, full suite `1192 passed` | `7b9f779` | [performance-report.md](performance-report.md), [execution-log.md](execution-log.md) |
| Phase 4.4 Packaging, Docs Parity, Coverage, Mutation & SBOM | `uv.lock` match, `pip-audit` `0` prod findings, Wheel/sdist outside-checkout installs, PG `phase5_0005`, un-omitted cov `56.39%`/`42.35%`, `34/35` AST mutants, secret scan `0/434`, CycloneDX SBOM `167` comps, `publish.yml` blocked upstream at PyPI (`403`) | Merged PR #13 (`0036378`); PyPI `PKG-06`/`PKG-07` `BLOCKED` (`47853019338`) | [quality-and-packaging-report.md](quality-and-packaging-report.md), [execution-log.md](execution-log.md) |
| Phase 4.5 Adoption, Case Study, Comparison & Readiness | Offline + PG `17.5` two-tenant e2e demo + `AwaitableStoreProxy` / `TenantAuth` flush fixes (`1208 passed, 11 skipped`), bilingual onboarding, PG RLS case study + 5 ADRs, comparison, review packet & final report | Pending PR (`docs/tenant-rag-phase4-5`) | [final-report.md](final-report.md), [independent-review-packet.md](independent-review-packet.md), [execution-log.md](execution-log.md) |
