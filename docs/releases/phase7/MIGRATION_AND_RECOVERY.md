# G03: Migration and recovery acceptance

PASS for exact product candidate d9d29a77e24869e9fe81e7ecf1b61fcc3570a64d (2.0.0b2 source, no new release). PR merge-test 3a4e1445a10bf506f8f0095621ddbb6dfcaf99f8 has identical tree.

- Actual old wheel upgrades 1.0.0 and b1, fresh/retry/refusal, 23 PostgreSQL tests: run 48957990595.
- Coordinated backup/restore: 10 tenants, 1000 source IDs, 2000 chunks, 1,069,690,409 encrypted bytes; 78.53 s to ASGI canaries (900 s limit). Snapshot age 55.88 s at initial near-cap staging and 95.28 s at the separate ready-candidate staging; RPO last completed verified snapshot. Run 48957990584.
- Real SIGKILL: 9 boundaries, 3 acknowledged reopen, 6 uncertain fenced; 7 fresh-clone reconciliations, 6 prior and 1 committed selection, 3 usage rows corrected, original and foreign state unchanged. Run 48957990581.
- Cumulative CI 48957997049: each Python 3.11/3.12 1402 passed, 36 skipped, zero failures; 404/404 blocking security per interpreter, real Redis, PostgreSQL, static, build and dependency gates pass. Exact skipped PostgreSQL nodes separately passed 23/23; Chroma excluded (11), Qdrant server (1) and provider (1) remain outside this gate. Package build and four install lanes pass 48957997023; publication jobs skipped by design.
- Initial two citation regressions corrected, then full local 1389/1438 pass with 49 explicitly skipped. B608 string construction corrected to literal queries; final 24/24 focused and Bandit 0 high/medium, 94 low. No new suppression.

Scope: Managed authenticated single-owner local Linux PostgreSQL 17 + FAISS. Whole-deployment restore, operator-provided source archive, separate protected key and storage, deterministic provider doubles, actual ASGI in-process. Historical daily document/logical bytes usage, not live physical quota. No power-loss, distributed, tenant-only or native Windows recovery claims. Legacy/incomplete receipts refused; unknown outcome requires verified reconciliation, not automatic retry.

Next: Stage 04 concurrency/cache linearization and runtime lifecycle; G05 optional Qdrant server; G06 real model/provider evaluation; later gates and exact stable GO. No release authorization. PR merge requires current branch checks; evidence-only follow-up will not change product code.

[Machine-readable gate evidence](artifacts/03/acceptance-d9d29a7/G03-verification.json).

Historical report: [RECOVERY_ACCEPTANCE.md](RECOVERY_ACCEPTANCE.md). The original indexed evidence is preserved unchanged.
