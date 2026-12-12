# Actual public-package migration qualification

P7-03-02: verified on candidate 138ed2fab3006c41537654ce17a4df8339d888f8, GitHub Actions run 48903279040 (3/3 jobs). This is synthetic isolated migration evidence, not G03 or production authorization.

## Reproducible scope

- Actual PyPI 1.0.0 and 2.0.0b1 wheel/sdist hashes verified against registry; independent frozen historical dependency installations from corresponding source tags, actual wheels installed without dependency re-resolution. Separate installed noneditable candidate. Historical dependencies are not supported serving environments.
- PostgreSQL 17.12 pinned image digest and Python 3.12.16; three independent disposable databases per job; migration-owner and restricted runtime roles. Explicit administrator grant SET ON PARAMETER "app.is_system_admin" to migration owner only; never grant superuser/BYPASSRLS to runtime. Preserve ACLs on dump and restore.
- Each historical environment creates three tenants, three document fixtures (including Persian and legacy missing ownership metadata), three users, nine keys, three sessions; original data and vector bytes remain unchanged. Clone equality verified before candidate execution. All five historical schema migration files identical; head phase5_0005.
- Compare actual constraint definitions (32) and index definitions (16) byte for byte between historical, migrated, and fresh databases. Validate ownership, FORCE RLS, function grants and default denial; check active/revoked/expired keys and sessions; selected settings equal.
- Actual FAISS and application service retrieval with deterministic embedding/QA doubles, citations, physical isolation, cache invalidation, persistent deletion/reset and foreign tenant preservation. Real SIGKILL during migration leaves incomplete candidate unavailable; retry from fresh copy succeeds. Future revision refusal and repeat upgrade pass.
- PostgreSQL regression 23/23, local focused tests 76/76; no failures or skips in these runs.

## Operational boundaries and rollback

Use the matching source checkout for Alembic, not an assumed packaged migration directory. Quiesce and stop the old owner, preserve exact prior wheel/lock, consistent database/vector/config snapshot and authorized separate key references before any upgrade. Restore to a new isolated destination; verify role/ACL, schema, document identity and counts, manifests, keys and queries before switching ownership. Never run this CI fixture on user data. Never downgrade in place: stop the candidate, preserve evidence and restore a verified pre-upgrade snapshot with exact previous package/config into a fresh destination. Post-upgrade writes may be lost unless explicitly reconciled. These operational backup/restore and acknowledgment guarantees are not certified by migration testing.

## Remaining acceptance

P7-03-03 verified encrypted backup/restore, P7-03-04 process/disk fault and cross-store acknowledgment reconciliation, P7-03-05 cumulative acceptance. Real-model and full HTTP release gates remain separate. No native Windows migration qualification or production changes claimed here. Initial migration-owner permission failure and later fixture invalid-setting failure retained in qualification.json. Full evidence: artifacts/03/actual-upgrade-138ed2f/.
