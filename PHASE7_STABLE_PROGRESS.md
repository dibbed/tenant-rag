# Phase 7 stable progress

**Current: G00-G03 PASSED. P7-04-03 FIXED_VERIFIED, P7-04-04 IN_PROGRESS, 23/58 terminal tasks (39.66%), 4/12 gates.** Exact head `244c170` all five workflows passed; full 1492 pass/36 skip each, security 499/499 each, Redis 15/15 each, PG 23/23. [Acceptance](docs/releases/phase7/artifacts/04/cache-acceptance-244c170/qualification.json). G04 remains ACTIVE.

**Current: G00-G03 PASSED. P7-04-03 IN_PROGRESS; 22/58 terminal tasks (37.93%), 4/12 gates.** Prior head `000ce47`: real Redis 15/15 in both Python lanes, security 491/491 each, full 3.11 passed; full 3.12 one unsupported supervisor cleanup failure. Candidate `d287fa2` fixes expansion-cache privacy/bounds and strengthens the owner probe; 226 focused pass/1 skip, 14 owner lifecycle pass, manifest 499, blocking static checks pass. [Supplement](docs/releases/phase7/artifacts/04/cache-expansion-d287fa2/CACHE_EXPANSION_ADDENDUM.md) | [Evidence](docs/releases/phase7/artifacts/04/cache-expansion-d287fa2/qualification.json). New-head cumulative CI pending; no G04 or release.

**Current: G00-G03 PASSED. P7-04-03 reopened (IN_PROGRESS); P7-04-04 paused with prior health checkpoint preserved; 22/58 terminal tasks (37.93%), 4/12 gates.** Candidate `531f84c`: ten reproduced defects fixed; 222 local passes, 1 registered skip; manifest 491, all prior 465 retained; Ruff/MyPy/Bandit pass. Fifteen actual Redis nodes collected, new-head CI required. [Requalification evidence](docs/releases/phase7/artifacts/04/cache-requalification-531f84c/qualification.json). G04 ACTIVE; no version change.

**Current: G00-G03 PASSED. P7-04-03 FIXED_VERIFIED, P7-04-04 next; 23/58 terminal tasks (39.66%), 4/12 gates.** Exact-head CI 21/21 at `c014854` with real Redis and PostgreSQL services; 1465 pass/36 registered skip/0 fail on Python 3.12; security manifest 462 with 10 added and 0 removed. [Cache inventory and audit](docs/releases/phase7/CACHE_CONTRACT_AUDIT.md) | [Evidence](docs/releases/phase7/artifacts/04/cache-bounds-d97b108/qualification.json). G04 ACTIVE; no version change.

**Prior: P7-04-03 IN_PROGRESS; 22/58 terminal tasks (37.93%), 4/12 gates.** Local cache checkpoint `d618e32`: 22 new regression tests, final 128/128, manifest 452/452 collection, Ruff/MyPy/Bandit blocking pass. Actual new-code Redis failure matrix and cumulative CI pending; [audit](docs/releases/phase7/CACHE_CONTRACT_AUDIT.md) | [evidence](docs/releases/phase7/artifacts/04/cache-contract-d618e32/qualification.json). G04 ACTIVE, no version change.

**Current: G00-G03 PASSED. P7-04-02 FIXED_VERIFIED; P7-04-03 IN_PROGRESS; 22/58 terminal tasks (37.93%), 4/12 gates.** Exact-head CI 21/21, 1432 passed/36 skipped per Python, security 430/430 each, actual PG 23/23, real Redis 9/9 each; package, crash/recovery and upgrades green. [Mutation acceptance](docs/releases/phase7/artifacts/04/mutation-acceptance-cf6cf68/qualification.json). G04 ACTIVE; no version change.

**Current: G00-G03 PASSED. P7-04-02 IN_PROGRESS, local mutation ordering candidate 3f18656 green; 21/58 terminal tasks (36.21%), 4/12 gates.** 114 focused tests, security manifest 430/430 collection, all prior 404 retained, Ruff/MyPy/Bandit pass; actual cumulative CI, crash/recovery/upgrade pending. [Audit](docs/releases/phase7/MUTATION_ORDERING_AUDIT.md) | [Evidence](docs/releases/phase7/artifacts/04/mutation-ordering-3f18656/qualification.json). G04 ACTIVE; no version change.

**Current: G00-G03 PASSED. P7-04-01 FIXED_VERIFIED; P7-04-02 IN_PROGRESS, Stage 04 ACTIVE; 21/58 terminal tasks (36.21%), 4/12 gates.** Exact-head CI 21/21, 1416 passed/36 skipped per Python; security 404/404 each, actual PG 23/23, package and crash/recovery green. [Owner acceptance](docs/releases/phase7/artifacts/04/owner-acceptance-41ccb60/qualification.json). No G04 promotion or version change.

**Current: G00-G03 PASSED. Stage 04 ACTIVE; P7-04-01 reopened (IN_PROGRESS) pending exact-head cumulative CI, 20/58 terminal tasks, 4/12 gates.** Prior recovery/upgrade/crash jobs passed; full CI 48962078670 failed both Python lanes. Test-only candidate 7e125a6 passes 3/3 focused with branch coverage. [Regression evidence](docs/releases/phase7/artifacts/04/owner-ci-regression-7e125a6/qualification.json). G04 open, no version change.

**Current: G00-G03 PASSED and merged PR23 at fef5c958; Stage 04 ACTIVE, P7-04-01 locally FIXED_VERIFIED, next P7-04-02. 21/58 tasks, 4/12 gates.** [Owner lifecycle audit](docs/releases/phase7/OWNER_LIFECYCLE_AUDIT.md) and [proof](docs/releases/phase7/artifacts/04/owner-lifecycle-65db6a5/qualification.json). Final 41/41, 14 real owner probes; actual recovery/cumulative CI pending, no G04. Public package versions unchanged.

**Current: G00-G03 PASSED. Stage 03 complete within the managed reference scope; 20/58 tasks, 4/12 gates. Stage 04 unlocked, not started.** [Migration and recovery acceptance](docs/releases/phase7/MIGRATION_AND_RECOVERY.md) on exact product d9d29a7. Public beta 2.0.0b2 and stable 1.0.0 unchanged; PR 23 integration requires current protected checks. No stable certification.

## Historical execution checkpoints

G00, G01 and G02 PASSED. Stage 03 ACTIVE, P7-03-01 and P7-03-02 FIXED_VERIFIED, P7-03-03 IN_PROGRESS; 17/58 tasks terminal, 3/12 gates passed. Public beta 2.0.0b2 remains immutable; stable 1.0.0 remains latest stable. Actual migration from both published packages passes at 138ed2f (CI 3/3, PostgreSQL 23/23, local focused 76/76; 32 constraints and 16 indexes identical per lane). Operational encrypted backup/restore, crash acknowledgment and cross-store reconciliation remain pending. No G03 certification. [Ledger](docs/releases/phase7/ledger.json) | [Migration](docs/releases/phase7/MIGRATION_QUALIFICATION.md) | [Verification](docs/releases/phase7/artifacts/03/actual-upgrade-138ed2f/qualification.json).

P7-03-03 partial: legacy backup safety audit and regressions at f228b31 (55/55 local; 12/12 prior synthetic archives preserved). Complete coordinated PostgreSQL+FAISS snapshot/restore remains pending. [Audit](docs/releases/phase7/BACKUP_RECOVERY_AUDIT.md).

P7-03-03 partial: [coordinated encrypted recovery](docs/releases/phase7/artifacts/03/coordinated-recovery-164b057/qualification.json) passed real PostgreSQL+FAISS 3-tenant offline drill in 20.95s. Full declared scope, fault negatives and readiness still pending. 87 local tests, MyPy 185 files, actual upgrade regression 3/3 green.

P7-03-03 partial: [count-boundary coordinated recovery](docs/releases/phase7/artifacts/03/coordinated-recovery-9f6ff14/qualification.json) passed (10 tenants/1000 source IDs/2000 chunks, 26.95s offline, 1.19 MB); controlled partial restore and active writer refusal. Full local 1364 passed/49 skipped/0 failed (1413). [Runbook](docs/releases/phase7/RECOVERY_RUNBOOK.md). Activation/readiness and later crash/cross-store gates pending.

P7-03-03: [activation/ASGI and capacity evidence](docs/releases/phase7/artifacts/03/recovery-activation-2df41a9/qualification.json) passes 81.92s readiness canary, 2/2 actual envelope faults, 1,068,499,472-byte transport in 13.36s. [Activation supplement](docs/releases/phase7/RECOVERY_ACTIVATION_QUALIFICATION.md). Exact integrated count/near-cap CI aa378c6 pending; no G03 promotion.

P7-03-03 FIXED_VERIFIED; P7-03-04 IN_PROGRESS. 18/58 tasks terminal, 3/12 gates. [Final recovery qualification](docs/releases/phase7/RECOVERY_FINAL_QUALIFICATION.md): both count and near-cap real PG/FAISS/ASGI lanes pass; 1,069,690,456 bytes, 78.57s; no G03 certification.

P7-03-04 IN_PROGRESS: [Crash checkpoint](docs/releases/phase7/CRASH_RECOVERY_CHECKPOINT.md) records real PG 9 SIGKILL cases at 53a1296, 3 ACK reopen/6 uncertain fenced; prior recovery/migration green. 5c6b72b preserves previous FAISS generation, 63/63 local and 11 actual vector SIGKILL cases. Actual cross-store reconciliation and exact cumulative acceptance pending. 18/58 tasks, 3/12 gates.

P7-03-04 FIXED_VERIFIED; P7-03-05 IN_PROGRESS. 19/58 tasks, 3/12 gates. [Reconciliation runbook](docs/releases/phase7/PENDING_MUTATION_RECOVERY.md) and [actual seven-case proof](docs/releases/phase7/artifacts/03/reconciliation-8998abf/qualification.json). 8998abf actual crash/recovery/upgrade all pass; full 2 citation regressions fixed 4778746 with 36/36 targeted. Exact integrated and cumulative G03 acceptance pending.

P7-03-05 FIXED_VERIFIED; G03 PASSED on exact d9d29a7 product candidate. 20/58 tasks terminal, 4/12 gates. [Recovery acceptance](docs/releases/phase7/RECOVERY_ACCEPTANCE.md). 32 CI checks successful, two publication skips; both Python lanes 1402 pass, 36 skip, 0 fail; security 404/404 each; actual 23 PG; 9 kills/7 reconciliations; near-cap restore 78.53s. Stage 04 eligible, not started. Branch integration subject to current PR checks. No stable publication.

P7-04-01 locally FIXED_VERIFIED at 65db6a5, final 41/41 with 14 new tests, actual Uvicorn and process-death probes, no skips. G03 merge and main CI success. Next P7-04-02, G04 open.
