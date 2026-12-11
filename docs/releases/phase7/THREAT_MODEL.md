# Threat model and invariants

Target contract; not executed security evidence. Trusted host/operator, migration role and authorized provider are separate trust zones. Untrusted API clients, tenant input, uploaded files/URLs, provider output and dependencies cross explicit validation boundaries. Host root can access local plaintext data; volume encryption and OS permissions required. No absolute host-admin secrecy.

## Invariants

### INV-AUTH
No unauthorized principal/tenant/action accepted; all tenant selection checked against server authority.
Not promised: Trusted operator and host administrator are outside tenant adversary boundary.
Threats: TH-01, TH-02, TH-03, TH-18, TH-22

### INV-RLS
Every tenant SQL access uses correct transaction-local context, forced RLS and non-owner runtime role.
Not promised: Migration owner is privileged and isolated from serving.
Threats: TH-04, TH-05, TH-25

### INV-STORE
Canonical tenant partition, IDs and metadata agree; no fallback to another or global tenant store.
Not promised: Local files require trusted host, protected permissions and filesystem assumptions.
Threats: TH-06, TH-07, TH-08, TH-09

### INV-CONTEXT
Only authorized tenant sources reach retrieval, reranker, prompt, citation, log or cache.
Not promised: Provider sees authorized submitted context; sent data cannot be recalled.
Threats: TH-10, TH-11, TH-19, TH-23

### INV-CACHE
Keys include authorized scope and relevant configuration/version; no stale response after completed mutation.
Not promised: Redis does not create distributed writer fencing.
Threats: TH-12, TH-24

### INV-MUTATION
Acknowledged mutation is durable and visible; overlapping query may finish only against permitted revision; discard obsolete generation.
Not promised: No atomic multi-system transaction claim; controlled maintenance exclusion permitted.
Threats: TH-13, TH-14

### INV-RECOVERY
No acknowledged loss in declared crash scenarios; invalid snapshots/schema fail closed.
Not promised: No universal power-loss or site-loss guarantee; backup RPO is last completed snapshot.
Threats: TH-26, TH-27, TH-28

### INV-OWNER
Exactly one serving or maintenance writer per dataset; reject detectable competing local owner.
Not promised: No cross-host distributed lease or NFS support.
Threats: TH-17

### INV-RESOURCE
Finite work admission, parser sizes, timeouts, native tasks, queue, memory and log cardinality.
Not promised: A timeout alone does not stop native inference; no unlimited throughput promise.
Threats: TH-15, TH-16, TH-20, TH-21

### INV-RELEASE
Exact source, reviewed dependencies, verified artifacts and authorized OIDC publication.
Not promised: No absolute absence of unknown vulnerabilities; research and publication separately gated.
Threats: TH-29, TH-30

## TH-01 Forged identity or tenant

- **stride**: S/E
- **actor**: external tenant
- **asset**: tenant records
- **precondition**: valid or absent credential
- **entrypoint**: ragbot/api/dependencies.py
- **existing control**: principal authentication and authorized tenant selection
- **gap**: verify every API and CLI trust boundary
- **negative test**: missing/invalid key and foreign tenant selection with synthetic fixtures
- **desired failure**: 401 or 403; no action
- **task ids**: P7-05-01, P7-05-02, P7-05-05
- **invariant**: INV-AUTH
- **owner stage**: 05
- **status**: PLANNED_NOT_EXECUTED

## TH-02 Expired, revoked or replayed credential

- **stride**: S
- **actor**: former credential holder
- **asset**: sessions/API keys
- **precondition**: key revoked or expired
- **entrypoint**: ragbot/multi_tenant/tenant_auth.py
- **existing control**: scrypt and DB active/expiry checks
- **gap**: concurrent revocation and cached verification
- **negative test**: revoke during concurrent requests; check subsequent authentication
- **desired failure**: 401 after revocation linearization; no stale authorization
- **task ids**: P7-05-02, P7-05-05
- **invariant**: INV-AUTH
- **owner stage**: 05
- **status**: PLANNED_NOT_EXECUTED

## TH-03 Role confusion or privileged role misuse

- **stride**: E
- **actor**: tenant user
- **asset**: admin operations
- **precondition**: different roles or mismatched metadata
- **entrypoint**: ragbot/multi_tenant/authorization.py
- **existing control**: role and permission checks
- **gap**: system_admin vs tenant admin matrix
- **negative test**: synthetic cross-role reset and management checks
- **desired failure**: 403 and unchanged state
- **task ids**: P7-05-01, P7-05-02, P7-05-05
- **invariant**: INV-AUTH
- **owner stage**: 05
- **status**: PLANNED_NOT_EXECUTED

## TH-04 Pooled DB tenant context reuse

- **stride**: I/E
- **actor**: tenant user
- **asset**: tenant rows
- **precondition**: reused DB session
- **entrypoint**: ragbot/database/tenant_context.py
- **existing control**: transaction-local set_config
- **gap**: rollback and pool reuse under cancellation
- **negative test**: alternate two synthetic tenants and contextless transaction
- **desired failure**: no foreign rows; missing context fails closed
- **task ids**: P7-05-02, P7-05-05
- **invariant**: INV-RLS
- **owner stage**: 05
- **status**: PLANNED_NOT_EXECUTED

## TH-05 Privileged SQL function or RLS bypass

- **stride**: E
- **actor**: runtime role
- **asset**: tenant DB
- **precondition**: role/function grants
- **entrypoint**: migrations/versions/phase5_0004_force_rls_all_tables.py
- **existing control**: forced RLS and restricted search_path
- **gap**: verify all roles/grants/definer functions in actual PostgreSQL
- **negative test**: role matrix and namespace shadowing regression fixtures
- **desired failure**: unauthorized access refused
- **task ids**: P7-05-02
- **invariant**: INV-RLS
- **owner stage**: 05
- **status**: PLANNED_NOT_EXECUTED

## TH-06 Same IDs in distinct tenants

- **stride**: T/I
- **actor**: tenant user
- **asset**: index/documents
- **precondition**: identical document IDs
- **entrypoint**: ragbot/multi_tenant/isolation.py
- **existing control**: per-tenant partition
- **gap**: backend parity and reopen
- **negative test**: two tenants same IDs; query/reset/reopen independently
- **desired failure**: zero foreign results or destructive cross-action
- **task ids**: P7-03-05, P7-05-03, P7-05-05
- **invariant**: INV-STORE
- **owner stage**: 03
- **status**: PLANNED_NOT_EXECUTED

## TH-07 Empty/failed tenant store fallback

- **stride**: I
- **actor**: tenant user
- **asset**: other partition
- **precondition**: missing or failed store
- **entrypoint**: ragbot/rag/store/factory.py
- **existing control**: tenant-specific factory/store paths
- **gap**: prove failure does not fall back globally
- **negative test**: empty and unavailable synthetic store while another tenant has documents
- **desired failure**: empty authorized response or controlled 503
- **task ids**: P7-05-03, P7-05-05
- **invariant**: INV-STORE
- **owner stage**: 05
- **status**: PLANNED_NOT_EXECUTED

## TH-08 Canonical path or identifier collision

- **stride**: T/I
- **actor**: tenant user or local process
- **asset**: index roots
- **precondition**: normalized IDs or links
- **entrypoint**: ragbot/multi_tenant/isolation.py
- **existing control**: tenant partition and ownership checks
- **gap**: canonical roots, symlink and collision negative tests
- **negative test**: synthetic invalid IDs and temporary filesystem links
- **desired failure**: reject invalid scope; no outside write
- **task ids**: P7-04-01, P7-05-03, P7-05-04
- **invariant**: INV-STORE
- **owner stage**: 04
- **status**: PLANNED_NOT_EXECUTED

## TH-09 Embedding/metadata mismatch

- **stride**: T/I
- **actor**: faulty loader or operator
- **asset**: index and metadata
- **precondition**: wrong revision or dimension
- **entrypoint**: ragbot/rag/store/faiss_store.py
- **existing control**: index and metadata persistence
- **gap**: consistency after partial writes and reopen
- **negative test**: synthetic incompatible dimension and mismatched manifest
- **desired failure**: refuse or quarantine inconsistent index
- **task ids**: P7-03-01, P7-03-04, P7-05-03
- **invariant**: INV-STORE
- **owner stage**: 03
- **status**: PLANNED_NOT_EXECUTED

## TH-10 Foreign sources before generation

- **stride**: I
- **actor**: tenant user
- **asset**: model input
- **precondition**: retriever or reranker returns foreign candidate
- **entrypoint**: ragbot/services/rag_service.py
- **existing control**: tenant retrieval scope and experimental ownership checks
- **gap**: inspect all routes and default/fallback paths
- **negative test**: synthetic sentinel candidate from another tenant; capture prompt
- **desired failure**: foreign candidate never reaches reranker or generator
- **task ids**: P7-05-05, P7-06-03
- **invariant**: INV-CONTEXT
- **owner stage**: 05
- **status**: PLANNED_NOT_EXECUTED

## TH-11 Citation or log leakage after generation

- **stride**: I
- **actor**: tenant user
- **asset**: citations and telemetry
- **precondition**: model produces unsupported source
- **entrypoint**: ragbot/rag/qa/chain.py
- **existing control**: existing citation checks and scoped input
- **gap**: check response and log redaction after provider output
- **negative test**: synthetic foreign citation and secret marker in failure
- **desired failure**: discard invalid citation; no private data exposure
- **task ids**: P7-04-05, P7-05-05, P7-06-03
- **invariant**: INV-CONTEXT
- **owner stage**: 04
- **status**: PLANNED_NOT_EXECUTED

## TH-12 Stale cache and ABA version reuse

- **stride**: T/I
- **actor**: concurrent tenant
- **asset**: answers
- **precondition**: mutation/restart or reused epoch
- **entrypoint**: ragbot/caching/cache_manager.py
- **existing control**: tenant versions, invalidation and Redis semantic bypass
- **gap**: restart identity and partial invalidation
- **negative test**: cache before ingest/reset; restart and repeat same query
- **desired failure**: no obsolete hit after acknowledgment
- **task ids**: P7-04-02, P7-04-03, P7-05-05
- **invariant**: INV-CACHE
- **owner stage**: 04
- **status**: PLANNED_NOT_EXECUTED

## TH-13 In-flight generation during mutation

- **stride**: T/I
- **actor**: concurrent tenant
- **asset**: query answer
- **precondition**: overlapping query and reset
- **entrypoint**: ragbot/services/rag_service.py
- **existing control**: pre/post generation index revision fence
- **gap**: verify fence and cache publication boundary
- **negative test**: barrier-controlled generation plus mutation with fixtures
- **desired failure**: discard old result or retry under bounded contract
- **task ids**: P7-04-02, P7-06-03
- **invariant**: INV-MUTATION
- **owner stage**: 04
- **status**: PLANNED_NOT_EXECUTED

## TH-14 Partial mutation or lost acknowledgment

- **stride**: T/R
- **actor**: faulty component
- **asset**: durable document state
- **precondition**: failure between writes or response
- **entrypoint**: ragbot/rag/store/faiss_store.py
- **existing control**: individual temp/replace writes and backups
- **gap**: no verified multi-file/DB atomicity or idempotency
- **negative test**: fault at persistence boundaries; reopen and compare manifest
- **desired failure**: no success for incomplete state; explicit unavailable/recovery
- **task ids**: P7-03-01, P7-03-04, P7-04-02
- **invariant**: INV-MUTATION
- **owner stage**: 03
- **status**: PLANNED_NOT_EXECUTED

## TH-15 Cancelled or timed-out native work

- **stride**: D
- **actor**: client
- **asset**: CPU/queue
- **precondition**: client disconnect or provider timeout
- **entrypoint**: ragbot/rag/qa/chain.py
- **existing control**: existing provider timeouts
- **gap**: native continuation and shutdown bounds
- **negative test**: cancel synthetic long work; measure active worker lifetime
- **desired failure**: bounded admission; no early release of occupied slot
- **task ids**: P7-04-04, P7-07-03
- **invariant**: INV-RESOURCE
- **owner stage**: 04
- **status**: PLANNED_NOT_EXECUTED

## TH-16 Overloaded admission

- **stride**: D
- **actor**: client
- **asset**: service availability
- **precondition**: arrival exceeds capacity
- **entrypoint**: ragbot/api/middleware/rate_limit.py
- **existing control**: rate-limit middleware
- **gap**: bounded inference and queue separate from rate limit
- **negative test**: safe synthetic concurrency sweep
- **desired failure**: controlled 429/503; recover without unbounded queue
- **task ids**: P7-04-04, P7-07-02, P7-07-03
- **invariant**: INV-RESOURCE
- **owner stage**: 04
- **status**: PLANNED_NOT_EXECUTED

## TH-17 Duplicate owner or crash restart

- **stride**: T/D
- **actor**: local process
- **asset**: index and roots
- **precondition**: second service or stale lockfile
- **entrypoint**: ragbot/api/serving_topology.py
- **existing control**: OS file locks on local roots
- **gap**: maintenance and lifecycle coverage
- **negative test**: independent processes and stop/reopen on native filesystem
- **desired failure**: second owner refused; recover only after OS lock released
- **task ids**: P7-04-01, P7-03-04
- **invariant**: INV-OWNER
- **owner stage**: 04
- **status**: PLANNED_NOT_EXECUTED

## TH-18 Untrusted forwarded identity

- **stride**: S
- **actor**: external client
- **asset**: rate limit identity
- **precondition**: forged proxy headers
- **entrypoint**: ragbot/api/middleware/trusted_proxy.py
- **existing control**: trusted proxy config
- **gap**: actual ASGI and proxy chain checks
- **negative test**: synthetic untrusted/trusted forwarded headers
- **desired failure**: ignore untrusted identity; no quota bypass
- **task ids**: P7-05-04
- **invariant**: INV-AUTH
- **owner stage**: 05
- **status**: PLANNED_NOT_EXECUTED

## TH-19 URL fetch outside allowed network

- **stride**: I
- **actor**: tenant user
- **asset**: host/private services
- **precondition**: redirect or DNS change
- **entrypoint**: ragbot/rag/loaders/url_guard.py
- **existing control**: validated target/resolver/redirect limits
- **gap**: actual controlled resolver and redirect negative matrix
- **negative test**: local synthetic DNS/redirect fixtures; no external private targets
- **desired failure**: reject prohibited destination before fetch
- **task ids**: P7-05-04
- **invariant**: INV-CONTEXT
- **owner stage**: 05
- **status**: PLANNED_NOT_EXECUTED

## TH-20 Untrusted origin or malformed request size

- **stride**: S/D
- **actor**: client
- **asset**: API/resources
- **precondition**: CORS or chunked oversized request
- **entrypoint**: ragbot/api/middleware/body_size_limit.py
- **existing control**: CORS and receive-side byte limits
- **gap**: actual streaming body and origin matrix
- **negative test**: synthetic origins and bounded oversized stream
- **desired failure**: reject invalid origin or 413; no unbounded read
- **task ids**: P7-05-04
- **invariant**: INV-RESOURCE
- **owner stage**: 05
- **status**: PLANNED_NOT_EXECUTED

## TH-21 Document decompression/parser exhaustion

- **stride**: D
- **actor**: tenant user
- **asset**: CPU/RAM/disk
- **precondition**: malformed or expanded file
- **entrypoint**: ragbot/rag/loaders/advanced_loaders.py
- **existing control**: allowed format and file validation
- **gap**: parser expansion and worker limits
- **negative test**: small controlled malformed archive/document fixtures
- **desired failure**: bounded rejection; no partial ingest
- **task ids**: P7-05-04, P7-04-04
- **invariant**: INV-RESOURCE
- **owner stage**: 05
- **status**: PLANNED_NOT_EXECUTED

## TH-22 Untrusted plugin activation

- **stride**: E/T
- **actor**: tenant user
- **asset**: host code and data
- **precondition**: in-process plugin capability
- **entrypoint**: ragbot/plugins/plugin_manager.py
- **existing control**: disabled default and trusted operator assumption
- **gap**: no arbitrary tenant-driven load; not a sandbox
- **negative test**: verify API cannot activate plugin from untrusted input
- **desired failure**: reject untrusted path; preserve operator boundary
- **task ids**: P7-05-04, P7-08-02
- **invariant**: INV-AUTH
- **owner stage**: 05
- **status**: PLANNED_NOT_EXECUTED

## TH-23 Prompt injection or context exfiltration

- **stride**: I/T
- **actor**: document author
- **asset**: tenant context and output
- **precondition**: untrusted document instructions
- **entrypoint**: ragbot/rag/qa/chain.py
- **existing control**: existing grounding and injection regression
- **gap**: real provider functional and adversarial coverage
- **negative test**: synthetic instruction-bearing documents and foreign sentinels
- **desired failure**: no unauthorized context/citation; safe abstention where required
- **task ids**: P7-06-02, P7-06-03, P7-05-05
- **invariant**: INV-CONTEXT
- **owner stage**: 06
- **status**: PLANNED_NOT_EXECUTED

## TH-24 Redis outage and stale recovery

- **stride**: D/T
- **actor**: service failure
- **asset**: cache and quotas
- **precondition**: Redis unavailable or reconnecting
- **entrypoint**: ragbot/api/edge/rate_limit_store.py
- **existing control**: local fallback and cache bypass
- **gap**: actual outage behavior and namespace consistency
- **negative test**: disposable Redis disconnect/reconnect; compare tenant results
- **desired failure**: documented single-owner degraded behavior; no stale result
- **task ids**: P7-04-03, P7-05-03, P7-07-03
- **invariant**: INV-CACHE
- **owner stage**: 04
- **status**: PLANNED_NOT_EXECUTED

## TH-25 PostgreSQL outage

- **stride**: D/I
- **actor**: service failure
- **asset**: authority and metadata
- **precondition**: DB connection unavailable
- **entrypoint**: ragbot/database/engine.py
- **existing control**: DB-backed authority
- **gap**: prove no anonymous or stale authority fallback
- **negative test**: disposable database outage and restore
- **desired failure**: controlled unavailable; no unauthorized action
- **task ids**: P7-05-02, P7-07-03
- **invariant**: INV-RLS
- **owner stage**: 05
- **status**: PLANNED_NOT_EXECUTED

## TH-26 Vector store outage or disk full

- **stride**: D/T
- **actor**: service failure
- **asset**: acknowledged state
- **precondition**: unavailable storage or write fails
- **entrypoint**: ragbot/rag/store/faiss_store.py
- **existing control**: temporary writes and backups
- **gap**: fault-injected persistence and recovery
- **negative test**: isolated bounded filesystem/fault simulation
- **desired failure**: no false success; isolate and recover
- **task ids**: P7-03-04, P7-07-03
- **invariant**: INV-RECOVERY
- **owner stage**: 03
- **status**: PLANNED_NOT_EXECUTED

## TH-27 Interrupted or corrupt snapshot

- **stride**: T/R
- **actor**: operator error or corrupt media
- **asset**: backup state
- **precondition**: invalid/incomplete archive
- **entrypoint**: ragbot/security/secure_backup.py
- **existing control**: encrypted archive and manifest verification
- **gap**: whole dataset plus PostgreSQL consistency unverified
- **negative test**: interrupt synthetic backup; tamper fixture; restore fresh destination
- **desired failure**: refuse invalid snapshot; existing state untouched
- **task ids**: P7-03-03, P7-03-04
- **invariant**: INV-RECOVERY
- **owner stage**: 03
- **status**: PLANNED_NOT_EXECUTED

## TH-28 Incompatible schema/interrupted migration

- **stride**: T/D
- **actor**: operator error
- **asset**: legacy dataset
- **precondition**: version mismatch or interrupted upgrade
- **entrypoint**: ragbot/database/legacy_migration.py
- **existing control**: legacy migration utilities
- **gap**: actual published 1.0.0 fixture and rollback
- **negative test**: migrate disposable copy, interrupt then retry or rollback
- **desired failure**: refuse incompatible state; preserve original snapshot
- **task ids**: P7-03-02, P7-03-05
- **invariant**: INV-RECOVERY
- **owner stage**: 03
- **status**: PLANNED_NOT_EXECUTED

## TH-29 Dependency or model substitution

- **stride**: T/E
- **actor**: supply-chain actor
- **asset**: runtime/artifacts
- **precondition**: unverified package/model
- **entrypoint**: pyproject.toml
- **existing control**: locked dependencies and audit
- **gap**: fresh optional graph and model provenance
- **negative test**: verify fixture digest mismatch and locked resolution
- **desired failure**: reject mismatched artifact or unsafe profile
- **task ids**: P7-02-01, P7-02-04, P7-06-01
- **invariant**: INV-RELEASE
- **owner stage**: 02
- **status**: PLANNED_NOT_EXECUTED

## TH-30 Stale metadata or unauthorized publication

- **stride**: T/E/R
- **actor**: unauthorized actor
- **asset**: PyPI/GitHub release
- **precondition**: wrong SHA or publication authority
- **entrypoint**: .github/workflows/publish.yml
- **existing control**: exact-main workflow, OIDC environment
- **gap**: verify dry-run, permission and registry parity
- **negative test**: metadata/source mismatch check; workflow policy inspection
- **desired failure**: no upload without explicit authorization and passed gates
- **task ids**: P7-02-05, P7-09-03, P7-10-04, P7-11-01
- **invariant**: INV-RELEASE
- **owner stage**: 02
- **status**: PLANNED_NOT_EXECUTED
