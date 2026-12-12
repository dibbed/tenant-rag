# Vector store configuration and Phase 7 support boundary

**Unreleased candidate, not stable certification.** The published 2.0.0b1 remains unchanged. This guide describes the candidate target; [the dependency remediation report](releases/phase7/DEPENDENCY_REMEDIATION.md) records the current gates.

## Supported target

| Backend | Status | Deployment boundary |
|---|---|---|
| FAISS CPU | Required reference; qualification pending | Local filesystem, single serving owner |
| Qdrant | Conditional | Embedded local storage or a disposable/verified network service; single writer, no multi-host guarantee |
| Chroma / ChromaDB | Excluded | Configuration refused; no install path or in-place migration |
| Other backends | Unsupported | No silent substitution |

Core uses FAISS. The compatibility extras `full` and `vectorstores` no longer declare Chroma; they currently add Qdrant. Their remaining dependencies and actual service/recovery behavior must pass the relevant gates. Do not treat an optional install or a successful import as security qualification.

## Configuration

Set the backend explicitly before starting a service. The legacy `VECTOR_STORE_DEFAULT_STORE` alias is supported for FAISS/Qdrant; both Chroma aliases are rejected.

```dotenv
VECTOR_DB=faiss
WORKERS=1
MULTI_TENANT_ENABLED=true
DATA_DIR=./data
STORE_PATH=./data/vector_store
STORE_STORE_PATH=./data/vector_store
STORE_SIMILARITY_METRIC=cosine
```

FAISS tuning fields include `STORE_FAISS_NLIST`, `STORE_FAISS_NPROBE`, `STORE_FAISS_HNSW_M`, `STORE_FAISS_HNSW_EF_SEARCH` and `STORE_STORE_KEEP_EMBEDDINGS`. Model revision, embedding dimension and index format must remain compatible; do not change them against an existing dataset without a verified backup and migration.

For a **conditional** Qdrant evaluation, after dependency qualification, use an isolated dataset and explicit configuration:

```dotenv
VECTOR_DB=qdrant
STORE_QDRANT_PATH=./data/vector_store/qdrant
STORE_QDRANT_COLLECTION_NAME=ragbot
STORE_QDRANT_VECTOR_SIZE=384
STORE_QDRANT_TIMEOUT=30
```

The vector size must match the configured embedder. Network mode requires an explicit endpoint and disabling the local path in a verified configuration. The actual server version, recovery, authorization and network deployment tests are pending; do not expose an unverified endpoint or claim distributed ownership.

## Isolation and failure behavior

Tenant partitions are scoped to validated tenant IDs and canonical roots/collections. A missing dependency, excluded or unknown backend, or failed creation must not return another tenant's or a different default store. Normal service initialization and migration use strict factory mode. The legacy direct factory fallback remains available only for callers that explicitly use its legacy non-tenant contract for registered non-excluded stores; it is not a supported tenant serving mode.

Use one serving owner per dataset and quiesced maintenance. Local OS locks are not a distributed lease. See [ADR-0006](adr/0006-single-owner-tenant-serving.md) and [ADR-0007](adr/0007-scoped-stable-core-and-recovery-contract.md).

## Legacy Chroma datasets

Do not install an affected dependency, start a vulnerable server, select FAISS against the same directory, or delete existing Chroma files. Stop the old owner, preserve an immutable copy and package/version provenance, and keep source documents. Export/reindex into a separate supported dataset only after a trusted, isolated and explicitly verified migration path exists. No current in-place Chroma migration is supported. The managed FAISS reference recovery path is documented below; unsupported Chroma data must remain preserved.

Historical Chroma tests and adapter source are preserved in Git; the candidate rejects adapter construction and does not import the excluded third-party package. Historical test results do not authorize a new deployment.

## CLI and operations

Inspect the installed CLI help and current API schema rather than assuming old migration/benchmark command names are available. Stage 05 verifies the active CLI contract. Do not execute legacy examples against owner data. The previous historical guide remains available at [the Stage 01 baseline](https://github.com/dibbed/tenant-rag/blob/85a759f06c0909199f5c710b1b5b43315c4ea482/docs/VECTOR_STORES.md) for provenance only; its Chroma install and migration instructions are superseded.

See [configuration](configuration.md), [onboarding](ONBOARDING.md), [security policy](../SECURITY.md), and the [support contract](releases/phase7/SUPPORT_MATRIX.md).


## Managed FAISS generation and recovery contract

The current source candidate verifies persisted index/document/metadata generation hashes and counts; incomplete or malformed generations fail closed, never initialize empty or fall back to another tenant. The local write protocol preserves the prior verified generation before replacing files and publishes the manifest before success. The managed service additionally preserves its prior generation and durable accounting receipt until the logical commit. Uncertain mutations fence serving and normal backup. Do not repair by deleting pending files or reading arbitrary old pickles.

See [data consistency](releases/phase7/DATA_CONSISTENCY_CONTRACT.md), [actual legacy upgrade qualification](releases/phase7/MIGRATION_QUALIFICATION.md), [whole-deployment recovery](releases/phase7/RECOVERY_RUNBOOK.md), and [pending reconciliation](releases/phase7/PENDING_MUTATION_RECOVERY.md). Use only a fresh verified destination with exact model/schema provenance; retain original roots and exact previous package. Source-candidate recovery is not available in earlier published wheels merely because they share FAISS. Qdrant is experimental, tenant-only restoration is unsupported, and no remote/distributed or power-loss durability is claimed.
