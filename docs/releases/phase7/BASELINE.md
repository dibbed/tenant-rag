# Stage 00 baseline (PASSED)

Observed at 2026-12-11T17:13:11.030280+00:00; exact implementation source `cc823f348ff36fea8a0f3bd2fdc1f32d2924812a`; published 2.0.0b1.

## Verified

- [Repository identity and branch protection](artifacts/00/baseline-cc823f3/repository.json); [package verification](artifacts/00/baseline-cc823f3/package-verification.json): actual publish/dry-run, wheel/sdist digests and sizes match PyPI and GitHub; SBOM component version 2.0.0b1, 30 components.
- [Exact-source Linux CI 48819418165](https://github.com/dibbed/tenant-rag/actions/runs/48819418165): 20 successful jobs, full 1299 passed/36 skipped per Python, security 404 passed per Python (zero skips/fails), dedicated PostgreSQL 23 passed, blocking static and container success. Optional audits report-only. [Report hashes](artifacts/00/baseline-cc823f3/ci_summary.json).
- [Fresh isolated Windows core OSV audit](artifacts/00/baseline-cc823f3/fresh-core-audit.json): 132 packages, zero advisories/lookup errors. Lock check and core export parity pass.
- [Local isolated test matrix](artifacts/00/baseline-cc823f3/local_matrix_summary.json): Python 3.11.9 and 3.12.8, 167 compatible distributions each, 1335 collected and 404 security manifest matches each, deterministic RAG gate and 6/6 cache checks each. Collection is not full test execution.
- [Skip register](SKIP_REGISTER.md): 36 distinct IDs, 23 exact IDs proven in dedicated PostgreSQL job, 13 pending later feature/service decisions.
- [Environment](artifacts/00/baseline-cc823f3/environment.json), [surface](artifacts/00/baseline-cc823f3/surface_inventory.json), [research identity](artifacts/00/baseline-cc823f3/research_identity.json): V1/V2 verified, V3 snapshot integrity pass with expected rejection by release corpus verifier, 12 source hashes and unchanged freeze tree, four historical model cache revisions present. Human review count zero; exposed second split; no research adoption.

## Findings and limits

- Existing exact-source optional audits: full/vectorstores 11 blocking findings each, dev 7, OCR 5, test 1; counts can overlap. Stage 02 must refresh and remediate.
- Four-worker deployment examples need scope reconciliation with the enforced single-owner tenant topology. No runtime changes in Stage 00.
- Local Docker absent; CI container evidence used. Owner Redis/PostgreSQL untouched, server version not inferred from client version; future real-service tests disposable. Python 3.11.5 floor and provider/backend coverage to be frozen in Stage 01.
- First registry repeat read truncated; safe retry successful. No tests removed, no package upgrades, no publication.

## Gate decision

Five inventory tasks have verified terminal evidence. G00 PASSED after [PR #20](https://github.com/dibbed/tenant-rag/pull/20) merged normally into `d99d2bac899d92d291bd1658b942f6f929e80c2e`. [PR CI 48833911511](https://github.com/dibbed/tenant-rag/actions/runs/48833911511) and [exact-main CI 48836395351](https://github.com/dibbed/tenant-rag/actions/runs/48836395351) each succeeded in all 20 jobs. All 23 raw report summaries per run and exact skip sets reconciled; 16 original canonical Git evidence digests verified. See [gate closure](../phase7/artifacts/00/closure-d99d2ba/g00-verification.json). No runtime change or publication. Stage 01 now active; later stages locked.
