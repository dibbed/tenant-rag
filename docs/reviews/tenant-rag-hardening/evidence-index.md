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
| Phase 4.2 Bilingual RAG Eval & Optimization | `160`-query EN/FA eval (`dev R@5=0.9944`, `heldout R@5=0.9851`, cache `6/6`, full `1182 passed`) | Pending PR (`rag/tenant-rag-phase4-2`) | [rag-evaluation-report.md](rag-evaluation-report.md), [execution-log.md](execution-log.md) |
