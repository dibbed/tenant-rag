# Phase 7 coordinated recovery runbook (candidate, not release authorization)

This procedure is separate from the legacy vector-only `security backup|restore` helpers and unencrypted `scripts/backup.sh`. Those do not establish deployment recovery. Do not run any drill on an owner's actual data. Until G03 and later release gates are accepted, use the following only on an isolated candidate dataset.

## Scope and trust boundary

- Linux reference lane, trusted local filesystem, PostgreSQL 17 on loopback, dedicated TenantRAG public schema, local FAISS with validated current generation manifests. One serving/maintenance owner. No multi-host writer guarantee.
- Whole-deployment restore only. A single-tenant vector export is not a single-tenant database restore. Do not restore an individual tenant by filtering a global SQL dump. Qdrant is experimental and needs its own official service recovery matrix; do not point this tool at Qdrant data.
- Reference small scope: 10 tenants, at most 1,000 source IDs and 2,000 chunks, bounded payload 1 GiB. Measure bytes and duration for actual fixtures; do not extrapolate to disaster recovery or larger storage.
- The operator must stop admission, drain requests, stop all API/CLI/library/worker writers, and shut down all database clients for the source database. Supply the **actual configured** data and FAISS roots and explicitly selected authoritative source-file directory. The tool takes the existing local API owner locks and PostgreSQL SHARE locks with NOWAIT; these are not a distributed lease or a fence against an external operator who bypasses them.
- Use an independently authorized, privileged PostgreSQL maintenance account for official logical dump/restore. Do not run the service as that account. The application role is a separate non-owner, NOBYPASSRLS, no inherited privileged memberships. Matching migration-owner/runtime role definitions and parameter/function privileges must be preprovisioned separately; never copy passwords or wrapping keys into an evidence report.
- Source model name/revision, dimension, exact source Git revision and package version must match verified deployed config. The revision is operator-supplied provenance; a Git hash string is not proof of package integrity. Use the actual pinned installation and matching checkout. Preserve the nonsecret deployment config and separately authorized application encryption-key references. The envelope key is not the application key database or a replacement for existing keys.
- AES-256-GCM encrypts/authenticates the snapshot file. Key file is exactly 32 random bytes, mode 0600, provisioned and backed up independently under authorized custody. Never supply the raw key or DB password as command arguments, upload them as CI artifacts, or commit them. The staging volume **must be protected by host-level encryption and operator-only access**; private temporary plaintext is necessary for pg_dump and authenticated validation. SIGKILL can leave private staging files; inspect/quarantine abandoned temp roots under authorized incident procedure, not blanket deletion. No hardware/power-loss claim.

## Capture

Prepare the explicit original-source folder (not an arbitrary home/config directory). Exclude derived Redis and semantic cache state; preserve original source records and application key material separately through the approved key process. Use a protected staging volume outside data/index/source roots, separate snapshot output directory, and an independent key file. Obtain PostgreSQL credentials via an approved local secret provisioning process with `PGHOST=127.0.0.1`, `PGPORT`, `PGUSER`, `PGPASSWORD`. Use official PostgreSQL 17 pg_dump and pg_restore in PATH.

```bash
python -m ragbot.security.maintenance_snapshot backup \
  --confirm-quiesced \
  --database tenantrag_source \
  --owner-role tenantrag_owner --runtime-role tenantrag_app \
  --data-root /srv/tenantrag/data --vector-root /srv/tenantrag/vector_store \
  --sources /srv/tenantrag/original_sources \
  --staging /mnt/protected-staging \
  --output /mnt/backup/unique-snapshot.trag \
  --key-file /mnt/key-custody/snapshot.key --key-ref snapshot-key-2026 \
  --revision "$EXACT_SOURCE_SHA" --model "$EMBEDDING_MODEL" \
  --model-revision "$EMBEDDING_REVISION" --dimension "$EMBEDDING_DIMENSION"
```

Only `status: sealed` means the complete envelope was authenticated and atomically published without replacing an earlier backup. On errors, preserve the original source and existing snapshots. A publication/transport response failure after commit can have unknown outcome: verify the exact file instead of blindly overwriting. Record the snapshot point, generation, encrypted size and SHA-256, source release/config provenance and operator custody separately. Verify an authorized off-host encrypted copy and retain old snapshots according to explicit owner policy.

## Restore to a new isolated destination

Create a **new empty** database using the matching migration owner. Do not reuse the original database or a previously failed destination. Before running restore, the database administrator must revoke runtime CONNECT on that new database, including inherited PUBLIC permission. Do not run these commands against the source.

```sql
CREATE DATABASE tenantrag_recovery OWNER tenantrag_owner;
REVOKE CONNECT ON DATABASE tenantrag_recovery FROM PUBLIC, tenantrag_app;
```

The target directory must not exist. Use the same exact package/revision and model/config provenance, and independently provisioned keys.

```bash
python -m ragbot.security.maintenance_snapshot restore \
  --confirm-quiesced \
  --database tenantrag_recovery \
  --owner-role tenantrag_owner --runtime-role tenantrag_app \
  --input /mnt/backup/unique-snapshot.trag \
  --destination /srv/recovery/new-candidate \
  --staging /mnt/protected-staging \
  --key-file /mnt/key-custody/snapshot.key --key-ref snapshot-key-2026 \
  --revision "$EXACT_SOURCE_SHA" --model "$EMBEDDING_MODEL" \
  --model-revision "$EMBEDDING_REVISION" --dimension "$EMBEDDING_DIMENSION"
```

Authentication, manifest, file digests, model and version are checked before destination writes. pg_restore uses a transaction and preserves schema ACLs; row/catalog digests and persisted FAISS identities are compared. The result is deliberately **staged-not-ready**, not service readiness. Both the data and vector roots contain a recovery-pending marker. Runtime CONNECT remains disabled. No derived caches are restored.

Keep the candidate isolated. A separately authorized operator can allow a restricted offline runtime connection for credential/RLS and retrieval canaries, then revoke CONNECT again if validation fails. Verify all required keys/config, row and index counts, tenant isolation, source IDs, query citations and fresh cache behavior; perform destructive mutation/reopen tests only on a separate disposable clone. Keep the marker until the verified release-specific activation and readiness procedure is accepted. Do not manually clear markers to evade a failed check. The current candidate does not provide certified online promotion.

A failed stage may have restored the database while file materialization failed; it remains fenced, has no completion receipt, and cannot be retried in place. Preserve failure evidence, leave the original intact, provision a new database/root and repeat using the original verified encrypted snapshot. Do not downgrade applied migrations. Rollback uses exact previous package/config and immutable pre-upgrade snapshot in a fresh destination; reconcile any writes after snapshot explicitly.

## Timing and evidence

RPO is the last verified snapshot point relative to the actual incident/recovery time. Snapshot age is measured, not a universal zero-loss guarantee. RTO starts at recovery initiation and ends at verified readiness. The first 3-tenant drill at 164b057 measured 20.95 s including offline authentication/retrieval/mutation canary (49,771 encrypted bytes; snapshot age at staged restore 26.69 s). This is not a full-scope or live readiness RTO certificate.

Actual CI: `.github/workflows/phase7-recovery.yml` and `scripts/verification/phase7/phase7_recovery.sh`; only the pinned disposable PostgreSQL service and synthetic sources/credentials. Commit hashes and sanitized results go in the Phase 7 ledger. Never commit database dumps, vector indexes, raw keys or plaintext credentials.

Expanded count-boundary drill at 9f6ff14 passed (10 tenants, 1,000 source IDs, 2,000 chunks, 999 original source files, 1,191,470 encrypted bytes; 26.95 s offline drill, snapshot age 32.42 s at staged restore). Actual ENOSPC injected after pg_restore kept both pending markers and runtime CONNECT disabled; active DB writer and wrong tenant/accessible target refused. Source unchanged. P7-03-03 remains in progress pending certified activation and readiness acceptance. P7-03-04 separately verifies process-crash/disk and acknowledged cross-store consistency; G03 is not yet passed.
