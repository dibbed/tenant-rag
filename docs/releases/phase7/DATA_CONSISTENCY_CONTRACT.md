# Data consistency, durability and rollback contract

Frozen target. Existing implementation is not certified by this document.

## Trust And Scope

Authenticated Linux local filesystem, one exclusive owner, PostgreSQL non-owner runtime role, FAISS; conditional Qdrant only with own recovery matrix. Separate operator/maintenance role and source checkout for Alembic until packaged migration proven. WSL native Linux filesystem only; Windows NTFS local lane. No NFS, shared roots or multi-host writers.

## Acknowledgment

- **ingest**: Return success only after authorized source/chunks, index generation, document-ID mapping and required durable metadata/usage state agree and are recoverable after process restart; completed revision visible to subsequent authorized query. Reject uncommitted or inconsistent data.
- **reset_delete**: Return success only after specified authorized scope durably removed, metadata/accounting reconciled, retrieval/keyword/cache revision published; subsequent query cannot see deleted sources. Delete maintenance if not exposed via actual API.
- **linearization**: Per-tenant serialized writer publishes a recoverable committed generation and advances logical revision before reporting success. Query captures authorized generation; validate before any provider context submission and again before publishing response/cache. If mutation overlaps and revision changed, bounded retry or controlled 409/503 according to verified API contract. A response already committed before mutation may be delivered later; a prompt already sent cannot be recalled. No stale cache publication.
- **failure**: Pre-commit failure leaves prior committed generation or unavailable tenant with explicit recovery marker. Post-commit response loss is an unknown outcome, not proof of rollback: operator/client reconciles via documented idempotent retry or verified state before replay. No unverified exactly-once claim. Do not retry destructive operations blindly.
- **cross_store**: No claimed atomic distributed transaction across PostgreSQL and vector storage. Stage 03 proves recoverable journal/manifest or other minimal mechanism and fault handling. If safe online coordination cannot be demonstrated, do not pass online mutation gate; select and enforce explicitly quiesced maintenance contract with documented API compatibility decision before acceptance.

## Durability

- **process_crash**: Zero acknowledged persistent loss in tested process-kill/restart at each write/commit/ack boundary on supported local filesystem with PostgreSQL durable configuration. Check actual sync settings and file/directory durability behavior in Stage 03.
- **power_loss**: Process kill is not host/power-loss proof. Do not claim hardware/controller, sudden power or remote disaster durability unless specifically proven; specify OS flush and storage assumptions.
- **startup**: Validate version, owner, tenant, IDs/counts, embedding dimensions/model revision, manifest/hash and database agreement before serving. Fail closed on ambiguous partial commits; do not silently initialize empty or foreign store. Preserve suspect files, recover to fresh destination, verify and re-open.

## Snapshot

- **strategy**: Quiesced consistent snapshot: stop admission, drain and stop serving owner, hold exclusive maintenance ownership; confirm no other writer. Capture PostgreSQL logical backup and schema/roles/extensions/version, each selected tenant index/document mapping, config/model provenance and required encryption key references with authorized separate key provisioning. No plaintext secrets in reports.
- **per_tenant**: Export only scoped tenant data with tenant identity, IDs, key/role behavior and dependencies; prove restoration into isolated destination without foreign rows/files. If backend cannot safely do tenant-only restore, explicitly restrict to verified whole-deployment recovery, with tenant export as separate contract requiring scope decision.
- **global**: Capture all tenants and shared authoritative schema in same quiescence window. Derived caches excluded/invalidate on restore; never restore stale response cache as authority. Manifest has generation, source version, schema revision, file hashes/sizes, tenant counts, UTC completion, backup scope and restore prerequisites; publish complete marker only after verification. Encrypt protected artifacts and store authorized keys separately.
- **restore**: Verify manifest, hashes, expected tenant, schema/version and space before writing. Restore to new isolated roots/DB while old snapshot remains intact; reconcile RLS/roles/auth, index/metadata counts, citation and canary queries, tenant separation, mutation/reopen and readiness. Switch owner only after all checks pass; refuse corrupted/truncated/mismatched snapshot without touching old serving data.
- **rpo**: Last completed verified snapshot for local backup recovery (measure actual age and loss window); process crash zero acknowledged loss under stated assumptions; no universal disaster RPO.
- **rto_seconds**: 900
- **small_scope**: 10 tenants, <=1000 source documents, <=2000 chunks, <=1 GiB snapshot; actual measured time from recovery start to verified ready including checks. Larger dataset report separate measured results.
- **retention**: Never delete existing owner backups or source data. Keep immutable pre-upgrade snapshot and verified off-host copy policy; retention separately authorized.

## Migration

- **supported_sources**: ['actual published 1.0.0', 'actual 2.0.0b1', 'fresh install', 'later actual beta/RC upgrade path']
- **procedure**: Inspect actual published package and data format; create synthetic fixtures using old version without touching user data. Record wheel/sdist hashes, schema, DB roles and source/index manifest; backup and verify; stop owner; migrate disposable copy; validate IDs, vectors, metadata, keys/roles, RLS, retrieval, isolation, cache invalidation, retry/restart. Reindex only when required by incompatible model/format and preserve original source. Legacy credentials require documented secure rotation; no weakening of hashing or auth.
- **interruption**: Test interrupted migration and restart/retry from recorded state; incomplete target remains unavailable. Preserve original snapshot and prior package. No destructive downgrade or live schema reversal claim.
- **rollback**: Stop new owner; isolate failed candidate, preserve evidence; reinstall exact previous wheel/lock and restore immutable pre-upgrade DB/index/config into fresh isolated destination; verify role/key behavior and data/canaries; start one verified owner. If writes occurred after upgrade, document loss window/reconcile explicitly; do not claim reverse migration preserves them. No rollback in place using incompatible schema.

## Baseline Gaps

- FAISS _save_sync performs separate os.replace for index, documents and metadata; not proof of a single committed generation, file/directory sync or cross-store consistency.
- reset/delete call invalidate_tenant_caches; inspect persistent write completion and usage/metadata reconciliation in Stage 03/04.
- Process-local revision fence does not by itself prove crash-safe identity or cache publication.
- SecureBackupManager archive verification does not by itself prove complete PostgreSQL+vector snapshot.
- Legacy migration and packaged migration paths need actual old-package and CLI verification.

## Requirements

- {"id": "DATA-01", "requirement": "Durable mutation acknowledgment and commit/fault boundary", "task_ids": ["P7-03-01", "P7-03-04", "P7-04-02"], "gate": "G03/G04"}
- {"id": "DATA-02", "requirement": "Actual old package migration and repeat/restart", "task_ids": ["P7-03-02", "P7-03-05"], "gate": "G03"}
- {"id": "DATA-03", "requirement": "Consistent global and supported tenant backup/restore, RPO/RTO", "task_ids": ["P7-03-03", "P7-03-04", "P7-03-05"], "gate": "G03"}
- {"id": "DATA-04", "requirement": "Single owner and quiesced maintenance exclusion", "task_ids": ["P7-04-01", "P7-08-01"], "gate": "G04/G08"}
- {"id": "DATA-05", "requirement": "Cache/generation revision and no obsolete publication", "task_ids": ["P7-04-02", "P7-04-03", "P7-05-05", "P7-06-03"], "gate": "G04/G05/G06"}
- {"id": "DATA-06", "requirement": "Fault and recovery stress; no owner data mutation", "task_ids": ["P7-07-03", "P7-08-03"], "gate": "G07/G08"}
- {"id": "DATA-07", "requirement": "Actual release upgrade, rollback and supported recovery documentation", "task_ids": ["P7-08-02", "P7-09-02", "P7-09-05"], "gate": "G08/G09"}
