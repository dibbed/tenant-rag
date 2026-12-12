# Backup and recovery audit (P7-03-03 in progress)

## Observed call paths and risks

- SecureBackupManager exports document JSON and metadata into directories keyed by backend type. Two same-type sources overwrite each other in one archive. This is not a byte-for-byte FAISS index generation snapshot, nor a PostgreSQL/FAISS coordinated snapshot.
- Legacy archive encryption uses AES-256-GCM and appended HMAC via the existing encryption/key manager; temporary plaintext staging/decryption and key database custody must be considered separately. Archive integrity verification is not application restore verification. The local backup metadata SQLite database is not the authoritative tenant PostgreSQL schema.
- The previous restore returned completed even without destination stores, and selected the first matching destination backend. Actual three-case red test with real FAISS and real encrypted archives reproduced all three defects (duplicate source type, absent destination, duplicate destination type).
- The old Bash script created unencrypted project archives without a coordinated PostgreSQL dump, pruned all but ten archives and could overwrite a reused name. Disposable fixture with twelve existing archives lost four. Do not use the legacy file archive as a protected or application-consistent backup: arbitrary project contents may contain sensitive files even when env files are excluded.
- Existing ASGI owner lock is in ragbot/api/serving_topology.py, using canonical data/index roots and .tenantrag-api-owner.lock. The legacy manager does not hold a coordinated maintenance fence. Direct library writers and remote storage require additional operator exclusion; do not infer consistency from a local API lock alone.
- Legacy CLI global restore had no explicit target and falsely returned completed. It now fails closed via the manager; do not assume working global recovery until the new maintenance workflow is proven. Existing tenant explicit-target CLI test passes.

## Verified hardening at f228b31

Reject empty/duplicate backend sources, absent/duplicate restore targets, missing or inconsistent manifest/backend sets, mismatched document counts and duplicate document IDs before restore writes. Legacy format remains vector-only; this does not prove atomic writes across multiple destinations or verify actual IDs inserted. No change to applied migration files.

Bash no longer prunes old archives; restrictive umask and no-clobber output, bounded safe backup name, explicit warning about unencrypted legacy scope. All twelve fixture archives retained with exact bytes; duplicate name and traversal refused. No owner backups modified or removed. Runner: scripts/verification/phase7/probe_legacy_archive_retention.py; use only synthetic fixture.

Three red regressions became green. Focused nine and broader 55 security/backup tests pass; Ruff and bash syntax pass. See artifacts/03/legacy-backup-f228b31/regression.json. Earlier migration evidence remains tied to 138ed2f, not this new source.

## Remaining required work

Design and qualify quiesced full and tenant-scoped authoritative snapshots with operator and serving ownership fence, official PostgreSQL logical backup and role/ACL/tenant reconciliation, actual FAISS generation and source identity, strict versioned manifest, protected staging/at-rest encryption with separate authorized key custody, atomic completion and refusal of corrupt/interrupted/foreign roots. Restore to a new disposable database and roots, verify credentials/citations/cache reset/tenant isolation, measure RPO/RTO. Prove negative fault cases and no owner writes. No unsupported backend promotion. No G03 or complete backup certification.
