# Stage 01: accepted stable support target

**Status: ACCEPTED_TARGET_NOT_CERTIFIED.** Source: `d99d2bac899d92d291bd1658b942f6f929e80c2e`. G00 has passed. These rows define proposed target requirements, not current product certification. No package/runtime changes or new release.

## Reference profiles

- **production**: Authenticated API, Linux CPU, FAISS, PostgreSQL forced RLS, one owner/worker, Redis on/off, legacy fusion
- **local_dev**: Windows, Python >=3.11.5,<3.13; CLI/import/storage and reopen on local NTFS; no Windows production claim
- **filesystem**: Local OS-lock capable filesystem; canonical roots; no shared NFS or multi-host lease claim; stop serving owner before maintenance writes and restore
- **network**: Explicit trusted proxy and origin configuration; public sanitized health; restrict docs and operator metrics at network boundary; no unmounted route claims
- **providers**: Explicit hf_local and sentence_transformers reference proposal, pinned revisions and token/resource limits to freeze before qualification; existing defaults unchanged
- **versions**: Exact service versions and official image digests selected in Stage 02; separately test Python floor
- **qualification**: ACCEPTED_TARGET_NOT_CERTIFIED

## Scope decisions accepted under owner-delegated authority

### D-SCOPE (ACCEPTED TARGET)

Approve the narrow authenticated Linux CPU reference with local FAISS, PostgreSQL, Redis on/off, one serving owner, and Windows local/developer support. Untested OS, shared filesystem and distributed writers outside stable scope.

### D-BACKEND (ACCEPTED TARGET)

Qdrant qualifies only if secure dependency and actual server recovery gates pass. Chroma excluded from the reference until safe dependency and recovery evidence exists. If unresolved at Stage 02, restrict affected install paths and preserve user data and documented export/migration options.

### D-PROVIDER (ACCEPTED TARGET)

Require real local CPU embedding and generation through the HTTP API. Other provider adapters retain their existing code and configuration, conditional experimental until real qualification. No paid calls without budget authorization or silent changes to defaults.

### D-OCR (ACCEPTED TARGET)

OCR disabled in minimum stable reference. Optional engine profiles may qualify only after safe package graph and bounded real engine tests; otherwise document and enforce exclusions without deleting user files.

### D-EXTENSION (ACCEPTED TARGET)

Trusted operator-only plugins and non-reference analytics and advanced tooling experimental; no new compatibility guarantee without tests. Preserve supported CLI aliases and required migration workflow.

### D-RESEARCH (ACCEPTED TARGET)

Approve separate scoped stable core criteria while retaining historical RR-41 research NO-GO. Legacy retrieval default unchanged; no independent review or distributed support claim.

## Coverage

- 109 rows: STABLE_REQUIRED=63, UNSUPPORTED=11, EXPERIMENTAL=35.
- All six entrypoints, nine declared extras plus core, 35 distinct CLI parser names (30 active, five legacy-only), seven mounted application routes, framework docs and operational boundaries.
- Legacy-only: benchmark-stores, config-migrate, migrate, migrate-store, verify-migration. Their existence does not establish a callable public command.
- Planned job labels describe future verification work; no claim that these jobs or capabilities are already qualified.
- Conditional Qdrant/Chroma decisions depend on Stage 02 safety evidence and later real backend tests. Conditional exclusions approved in principle; preserve data/history and verify export and configuration refusal before implementation.

## Deployment

| ID | Capability | Target | Entry point | Task and planned check | Migration and docs | Decision |
|---|---|---|---|---|---|---|
| SM-001 | Linux reference production | STABLE_REQUIRED | MULTI_TENANT_ENABLED=true; WORKERS=1; VECTOR_DB=faiss; DATABASE_URL; ENABLE_REDIS on/off; local CPU provider; local filesystem | P7-02-05, P7-05-03, P7-07-04, P7-08-01, P7-09-02; Real services, container, supported Python and soak | Source checkout for migration until packaged path verified; docs/DEPLOYMENT.md, docs/configuration.md, SECURITY.md | D-SCOPE |
| SM-002 | Windows local/developer | STABLE_REQUIRED | Windows local CLI/import, storage/reopen and locks | P7-02-05, P7-03-05, P7-04-01, P7-09-02; Clean install, CLI and independent process ownership | No unattended Windows production claim; docs/DEPLOYMENT.md, docs/configuration.md, SECURITY.md | D-SCOPE |
| SM-003 | Python range | STABLE_REQUIRED | >=3.11.5,<3.13 | P7-02-05, P7-09-02; Test floor separately; 3.11/3.12 clean wheel/sdist | Do not narrow without approval; docs/DEPLOYMENT.md, docs/configuration.md, SECURITY.md | Within accepted target core |
| SM-004 | Other unverified OS/architectures | UNSUPPORTED | macOS and untested platforms | P7-08-02, P7-09-02; No unsupported compatibility claim | Preserve data; separate qualification; docs/DEPLOYMENT.md, docs/configuration.md, SECURITY.md | D-SCOPE |
| SM-005 | Single owner/local filesystem | STABLE_REQUIRED | WORKERS=1; serving_owner; ASGI lifespan | P7-04-01, P7-04-02, P7-08-01; Canonical roots, process conflict, shutdown, restart | Stop service for maintenance or replacement; docs/DEPLOYMENT.md, docs/configuration.md, SECURITY.md | Within accepted target core |
| SM-006 | Multi-host/multi-writer/shared filesystem | UNSUPPORTED | Multiple replicas/workers; shared NFS roots | P7-04-01, P7-05-05, P7-08-02; Refuse detectable unsupported topology; no remote lease claim | One owner per dataset; no HA claim; docs/DEPLOYMENT.md, docs/configuration.md, SECURITY.md | D-SCOPE |

## Auth

| ID | Capability | Target | Entry point | Task and planned check | Migration and docs | Decision |
|---|---|---|---|---|---|---|
| SM-007 | PostgreSQL authority and forced RLS | STABLE_REQUIRED | MULTI_TENANT_ENABLED=true; DATABASE_URL; dedicated app/migration roles | P7-03-02, P7-05-02, P7-05-05; Real PostgreSQL RLS, pooled context, roles and revocation | Actual 1.0.0/b1 migration; preserve credential security; docs/DEPLOYMENT.md, docs/configuration.md, SECURITY.md | Within accepted target core |
| SM-008 | API key and session principal authorization | STABLE_REQUIRED | X-API-Key; Authorization; authorized X-Tenant-ID selection | P7-05-01, P7-05-02, P7-05-05; 401/403, role/tenant forging, expired and revoked keys | Document actual compatibility; docs/API.md, README.md, README.fa.md | Within accepted target core |
| SM-009 | Anonymous single-process development | EXPERIMENTAL | MULTI_TENANT_ENABLED=false; ENVIRONMENT=development; ALLOW_ANONYMOUS=true | P7-05-04, P7-05-05, P7-08-02; Explicit development-only and production refusal | Never expose as production; docs/DEPLOYMENT.md, docs/configuration.md, SECURITY.md | D-SCOPE |
| SM-010 | Anonymous production | UNSUPPORTED | Missing tenant authority outside permitted dev mode | P7-05-02, P7-05-04; Reject without credentials | Require authenticated tenant profile; docs/DEPLOYMENT.md, docs/configuration.md, SECURITY.md | Within accepted target core |

## Api

| ID | Capability | Target | Entry point | Task and planned check | Migration and docs | Decision |
|---|---|---|---|---|---|---|
| SM-011 | GET /health | STABLE_REQUIRED | GET /health | P7-04-05, P7-05-01, P7-08-01; Actual OpenAPI and HTTP tests; public sanitized health or tenant-authorized operation; no foreign context | Compare 1.0.0/b1 schemas; document changes; docs/API.md, README.md, README.fa.md | Within accepted target core |
| SM-012 | GET /api/v1/health | STABLE_REQUIRED | GET /api/v1/health | P7-04-05, P7-05-01, P7-08-01; Actual OpenAPI and HTTP tests; public sanitized health or tenant-authorized operation; no foreign context | Compare 1.0.0/b1 schemas; document changes; docs/API.md, README.md, README.fa.md | Within accepted target core |
| SM-013 | POST /api/v1/query | STABLE_REQUIRED | POST /api/v1/query | P7-04-02, P7-05-01, P7-05-05, P7-06-03; Actual OpenAPI and HTTP tests; public sanitized health or tenant-authorized operation; no foreign context | Compare 1.0.0/b1 schemas; document changes; docs/API.md, README.md, README.fa.md | Within accepted target core |
| SM-014 | POST /api/v1/documents/text | STABLE_REQUIRED | POST /api/v1/documents/text | P7-03-01, P7-05-01, P7-05-05; Actual OpenAPI and HTTP tests; public sanitized health or tenant-authorized operation; no foreign context | Compare 1.0.0/b1 schemas; document changes; docs/API.md, README.md, README.fa.md | Within accepted target core |
| SM-015 | POST /api/v1/documents/upload | STABLE_REQUIRED | POST /api/v1/documents/upload | P7-03-01, P7-05-01, P7-05-04; Actual OpenAPI and HTTP tests; public sanitized health or tenant-authorized operation; no foreign context | Compare 1.0.0/b1 schemas; document changes; docs/API.md, README.md, README.fa.md | Within accepted target core |
| SM-016 | POST /api/v1/documents/url | STABLE_REQUIRED | POST /api/v1/documents/url | P7-03-01, P7-05-01, P7-05-04; Actual OpenAPI and HTTP tests; public sanitized health or tenant-authorized operation; no foreign context | Compare 1.0.0/b1 schemas; document changes; docs/API.md, README.md, README.fa.md | Within accepted target core |
| SM-017 | POST /api/v1/documents/reset | STABLE_REQUIRED | POST /api/v1/documents/reset | P7-03-01, P7-04-02, P7-05-01, P7-05-05; Actual OpenAPI and HTTP tests; public sanitized health or tenant-authorized operation; no foreign context | Compare 1.0.0/b1 schemas; document changes; docs/API.md, README.md, README.fa.md | Within accepted target core |
| SM-018 | Swagger/ReDoc/OpenAPI | STABLE_REQUIRED | /docs; /redoc; /openapi.json | P7-05-01, P7-05-04, P7-08-02; Actual schema, access and no private runtime state | Restrict network exposure as needed; docs/API.md, README.md, README.fa.md | Within accepted target core |
| SM-019 | Readiness and metrics contract | STABLE_REQUIRED | Existing /health; separate helper registration must be verified | P7-04-05, P7-05-01, P7-08-01; Actual readiness/liveness and sanitized operator metrics | Do not invent mounted endpoints; verify access; docs/DEPLOYMENT.md, docs/configuration.md, SECURITY.md | Within accepted target core |
| SM-020 | Unadvertised admin/delete/list/SDK HTTP routes | UNSUPPORTED | Not mounted in baseline aggregate router | P7-05-01, P7-08-02; OpenAPI diff; no unexpected exposure | Trusted administrative CLI instead; docs/API.md, README.md, README.fa.md | Within accepted target core |

## Storage

| ID | Capability | Target | Entry point | Task and planned check | Migration and docs | Decision |
|---|---|---|---|---|---|---|
| SM-021 | FAISS CPU local index | STABLE_REQUIRED | VECTOR_DB=faiss; STORE_STORE_PATH; DATA_DIR; canonical local roots | P7-03-01, P7-03-02, P7-03-03, P7-03-04, P7-04-01, P7-05-03; Real same-ID isolation, persistence, crash, restore, migration | Preserve backup and format provenance; docs/VECTOR_STORES.md, docs/configuration.md, README.md, README.fa.md | Within accepted target core |
| SM-022 | Qdrant embedded | EXPERIMENTAL | VECTOR_DB=qdrant; STORE_QDRANT_PATH | P7-02-02, P7-03-05, P7-05-03; Secure graph, real embedded/server, mutation/restart and recovery; conditional promotion only | Preserve data; operator single-owner, no remote lease; docs/VECTOR_STORES.md, docs/configuration.md, README.md, README.fa.md | D-BACKEND |
| SM-023 | Qdrant network server | EXPERIMENTAL | VECTOR_DB=qdrant; STORE_QDRANT_URL | P7-02-02, P7-03-05, P7-05-03; Secure graph, real embedded/server, mutation/restart and recovery; conditional promotion only | Preserve data; operator single-owner, no remote lease; docs/VECTOR_STORES.md, docs/configuration.md, README.md, README.fa.md | D-BACKEND |
| SM-024 | Chroma and current unsafe install path | UNSUPPORTED | VECTOR_DB=chromadb; full/vectorstores extras | P7-02-01, P7-02-02, P7-05-03; Refresh advisories; if unsafe exclude install path and reject configuration | Preserve source/history/data; only verified trusted export; docs/VECTOR_STORES.md, docs/configuration.md, README.md, README.fa.md | D-BACKEND |
| SM-025 | GPU FAISS and other unverified engines | UNSUPPORTED | GPU flags, Weaviate config references | P7-02-02, P7-05-03, P7-08-02; Reject unsupported configuration without cross-tenant fallback | CPU reference; no silent switch; docs/VECTOR_STORES.md, docs/configuration.md, README.md, README.fa.md | D-SCOPE |

## Cache

| ID | Capability | Target | Entry point | Task and planned check | Migration and docs | Decision |
|---|---|---|---|---|---|---|
| SM-026 | Redis enabled and disabled | STABLE_REQUIRED | ENABLE_REDIS; REDIS_URL; SECURITY_RATE_LIMIT_STORAGE_URL | P7-04-03, P7-04-05, P7-05-03, P7-07-03; Real disposable Redis, local mode, outage/recovery and namespace invariants | Derived cache invalidated on restore; preserve semantic answer bypass when Redis on; docs/DEPLOYMENT.md, docs/configuration.md, SECURITY.md | Within accepted target core |
| SM-027 | Local tenant semantic cache | STABLE_REQUIRED | CACHE_ENABLE_SEMANTIC_CACHE; Redis disabled | P7-04-02, P7-04-03, P7-06-03; Mutation fence, same query across tenants, citation shape | No stale reuse after migration/restore; docs/DEPLOYMENT.md, docs/configuration.md, SECURITY.md | Within accepted target core |
| SM-028 | Distributed exact-answer/write fencing | UNSUPPORTED | Unused exact-query helpers, cross-host semantic synchronization | P7-04-03, P7-08-02; Verify local helper limitations; no distributed guarantee | Do not activate unused helper in main path; docs/DEPLOYMENT.md, docs/configuration.md, SECURITY.md | Within accepted target core |

## Generation

| ID | Capability | Target | Entry point | Task and planned check | Migration and docs | Decision |
|---|---|---|---|---|---|---|
| SM-029 | hf_local | STABLE_REQUIRED | LLM_PROVIDER=hf_local | P7-04-04, P7-06-01, P7-06-03, P7-07-02; Actual HTTP RAG path; bounded provider; frozen model and rubric; mocks insufficient for stable | Retain configuration syntax; no silent provider default change; README.md, README.fa.md, docs/configuration.md, docs/DEPLOYMENT.md | D-PROVIDER |
| SM-030 | openai | EXPERIMENTAL | LLM_PROVIDER=openai | P7-04-04, P7-06-01, P7-06-03, P7-07-02; Actual HTTP RAG path; bounded provider; frozen model and rubric; mocks insufficient for stable | Retain configuration syntax; no silent provider default change; README.md, README.fa.md, docs/configuration.md, docs/DEPLOYMENT.md | D-PROVIDER |
| SM-031 | anthropic | EXPERIMENTAL | LLM_PROVIDER=anthropic | P7-04-04, P7-06-01, P7-06-03, P7-07-02; Actual HTTP RAG path; bounded provider; frozen model and rubric; mocks insufficient for stable | Retain configuration syntax; no silent provider default change; README.md, README.fa.md, docs/configuration.md, docs/DEPLOYMENT.md | D-PROVIDER |
| SM-032 | openrouter | EXPERIMENTAL | LLM_PROVIDER=openrouter | P7-04-04, P7-06-01, P7-06-03, P7-07-02; Actual HTTP RAG path; bounded provider; frozen model and rubric; mocks insufficient for stable | Retain configuration syntax; no silent provider default change; README.md, README.fa.md, docs/configuration.md, docs/DEPLOYMENT.md | D-PROVIDER |
| SM-033 | ollama | EXPERIMENTAL | LLM_PROVIDER=ollama | P7-04-04, P7-06-01, P7-06-03, P7-07-02; Actual HTTP RAG path; bounded provider; frozen model and rubric; mocks insufficient for stable | Retain configuration syntax; no silent provider default change; README.md, README.fa.md, docs/configuration.md, docs/DEPLOYMENT.md | D-PROVIDER |

## Embedding

| ID | Capability | Target | Entry point | Task and planned check | Migration and docs | Decision |
|---|---|---|---|---|---|---|
| SM-034 | sentence_transformers | STABLE_REQUIRED | EMBED_PROVIDER=sentence_transformers | P7-03-02, P7-06-01, P7-06-03; Pinned real embeddings, model dimension/revision and tenant scope | Do not mix incompatible vectors; verified reindex only; docs/VECTOR_STORES.md, docs/configuration.md, README.md, README.fa.md | D-PROVIDER |
| SM-035 | huggingface | EXPERIMENTAL | EMBED_PROVIDER=huggingface | P7-03-02, P7-06-01, P7-06-03; Pinned real embeddings, model dimension/revision and tenant scope | Do not mix incompatible vectors; verified reindex only; docs/VECTOR_STORES.md, docs/configuration.md, README.md, README.fa.md | D-PROVIDER |
| SM-036 | openai | EXPERIMENTAL | EMBED_PROVIDER=openai | P7-03-02, P7-06-01, P7-06-03; Pinned real embeddings, model dimension/revision and tenant scope | Do not mix incompatible vectors; verified reindex only; docs/VECTOR_STORES.md, docs/configuration.md, README.md, README.fa.md | D-PROVIDER |

## Retrieval

| ID | Capability | Target | Entry point | Task and planned check | Migration and docs | Decision |
|---|---|---|---|---|---|---|
| SM-037 | Legacy dense/sparse/hybrid and bilingual English/Persian | STABLE_REQUIRED | ADVANCED_RETRIEVAL_EXPERIMENTAL_FUSION=legacy | P7-06-02, P7-06-03, P7-06-05; Known-answer/citations and scoped real model; deterministic gate retained | Legacy default unchanged; README.md, README.fa.md, docs/configuration.md | Within accepted target core |
| SM-038 | RRF and linear fusion opt-ins | EXPERIMENTAL | ADVANCED_RETRIEVAL_EXPERIMENTAL_FUSION=rrf\|linear | P7-06-04, P7-06-05; Opt-in regression; independent adoption gate required | RR-41 remains blocked; exposed second split not holdout; README.md, README.fa.md, docs/configuration.md | D-RESEARCH |
| SM-039 | Non-reference advanced reranking/expansion/chunking | EXPERIMENTAL | ADVANCED_RETRIEVAL_*; ADV_CHUNK_* | P7-04-04, P7-06-03, P7-06-05; Bound native work; preserve required default behavior | No silent promotion or default change; README.md, docs/configuration.md | D-EXTENSION |

## Loader

| ID | Capability | Target | Entry point | Task and planned check | Migration and docs | Decision |
|---|---|---|---|---|---|---|
| SM-040 | Raw text/TXT | STABLE_REQUIRED | documents/text; .txt | P7-03-01, P7-05-04, P7-06-03; Actual synthetic API fixtures; parse/resource limits, malformed input, SSRF where relevant | No data deletion; document format bounds; docs/API.md, README.md, README.fa.md, docs/configuration.md | Within accepted target core |
| SM-041 | PDF text | STABLE_REQUIRED | .pdf | P7-03-01, P7-05-04, P7-06-03; Actual synthetic API fixtures; parse/resource limits, malformed input, SSRF where relevant | No data deletion; document format bounds; docs/API.md, README.md, README.fa.md, docs/configuration.md | Within accepted target core |
| SM-042 | DOCX | STABLE_REQUIRED | .docx | P7-03-01, P7-05-04, P7-06-03; Actual synthetic API fixtures; parse/resource limits, malformed input, SSRF where relevant | No data deletion; document format bounds; docs/API.md, README.md, README.fa.md, docs/configuration.md | Within accepted target core |
| SM-043 | XLSX | STABLE_REQUIRED | .xlsx | P7-03-01, P7-05-04, P7-06-03; Actual synthetic API fixtures; parse/resource limits, malformed input, SSRF where relevant | No data deletion; document format bounds; docs/API.md, README.md, README.fa.md, docs/configuration.md | Within accepted target core |
| SM-044 | PPTX | STABLE_REQUIRED | .pptx | P7-03-01, P7-05-04, P7-06-03; Actual synthetic API fixtures; parse/resource limits, malformed input, SSRF where relevant | No data deletion; document format bounds; docs/API.md, README.md, README.fa.md, docs/configuration.md | Within accepted target core |
| SM-045 | HTML/Markdown | STABLE_REQUIRED | .html, .md; .htm only when allowed | P7-03-01, P7-05-04, P7-06-03; Actual synthetic API fixtures; parse/resource limits, malformed input, SSRF where relevant | No data deletion; document format bounds; docs/API.md, README.md, README.fa.md, docs/configuration.md | Within accepted target core |
| SM-046 | URL | STABLE_REQUIRED | documents/url; HTTP/HTTPS | P7-03-01, P7-05-04, P7-06-03; Actual synthetic API fixtures; parse/resource limits, malformed input, SSRF where relevant | No data deletion; document format bounds; docs/API.md, README.md, README.fa.md, docs/configuration.md | Within accepted target core |

## Ocr

| ID | Capability | Target | Entry point | Task and planned check | Migration and docs | Decision |
|---|---|---|---|---|---|---|
| SM-047 | pytesseract | EXPERIMENTAL | RAG_OCR_ENGINE=pytesseract; PNG/JPG/JPEG/TIFF/BMP | P7-02-02, P7-05-04, P7-08-02; Secure graph and real bounded engine; credential authorization for remote | OCR off in reference profile; reject unsupported image path; preserve files; docs/API.md, README.md, README.fa.md, docs/configuration.md | D-OCR |
| SM-048 | easyocr | EXPERIMENTAL | RAG_OCR_ENGINE=easyocr; PNG/JPG/JPEG/TIFF/BMP | P7-02-02, P7-05-04, P7-08-02; Secure graph and real bounded engine; credential authorization for remote | OCR off in reference profile; reject unsupported image path; preserve files; docs/API.md, README.md, README.fa.md, docs/configuration.md | D-OCR |
| SM-049 | google | EXPERIMENTAL | RAG_OCR_ENGINE=google; PNG/JPG/JPEG/TIFF/BMP | P7-02-02, P7-05-04, P7-08-02; Secure graph and real bounded engine; credential authorization for remote | OCR off in reference profile; reject unsupported image path; preserve files; docs/API.md, README.md, README.fa.md, docs/configuration.md | D-OCR |

## Plugins

| ID | Capability | Target | Entry point | Task and planned check | Migration and docs | Decision |
|---|---|---|---|---|---|---|
| SM-050 | Trusted operator plugins and lifecycle hooks | EXPERIMENTAL | PLUGIN_ENABLED; PLUGIN_AUTO_LOAD; CLI plugin actions | P7-05-04, P7-08-02; Explicit trust; bounded failure; no user-controlled activation | Disabled reference profile; correct PLUGINS_ docs drift; docs/DEPLOYMENT.md, docs/configuration.md, SECURITY.md, README.md | D-EXTENSION |
| SM-051 | Untrusted marketplace/automatic arbitrary execution | UNSUPPORTED | plugin_marketplace.py and loader helpers | P7-05-04, P7-08-02; Reject untrusted code execution; no sandbox claim | No automatic marketplace fetch in stable; docs/DEPLOYMENT.md, docs/configuration.md, SECURITY.md | D-EXTENSION |

## Operations

| ID | Capability | Target | Entry point | Task and planned check | Migration and docs | Decision |
|---|---|---|---|---|---|---|
| SM-052 | Quiesced backup/restore, rollback, migration | STABLE_REQUIRED | Verified maintenance command and Alembic source workflow | P7-03-02, P7-03-03, P7-03-04, P7-03-05, P7-08-01; Actual old package fixtures, checksum, corrupt refusal, recovery drill | Stop service; preserve immutable snapshot; restore old package+snapshot on rollback; docs/DEPLOYMENT.md, docs/configuration.md, SECURITY.md, docs/ONBOARDING.md | Within accepted target core |
| SM-053 | Operational health/logs/resource limits | STABLE_REQUIRED | Operator-only monitoring and health | P7-04-04, P7-04-05, P7-07-03, P7-07-04, P7-08-02; Sanitized logs/metrics, finite cardinality, actual bounded load/soak | No unjudged quality claims; docs/DEPLOYMENT.md, docs/configuration.md, SECURITY.md | Within accepted target core |
| SM-054 | Trusted administrative library/CLI | STABLE_REQUIRED | Trusted operator host; stop serving owner before writes | P7-04-01, P7-05-01, P7-08-01; Actual CLI and import; ownership and maintenance tests | No concurrent same-root mutation; HTTP auth not inherited by library; docs/DEPLOYMENT.md, docs/configuration.md, SECURITY.md | Within accepted target core |
| SM-055 | Advanced analytics/prediction/dashboard | EXPERIMENTAL | analytics; tenant analytics/trends; helper modules | P7-05-01, P7-05-05, P7-08-02; Tenant boundary and trusted operator access | No unverified dashboard or ML claim; docs/DEPLOYMENT.md, docs/configuration.md, SECURITY.md, README.md | D-EXTENSION |

## Entrypoint

| ID | Capability | Target | Entry point | Task and planned check | Migration and docs | Decision |
|---|---|---|---|---|---|---|
| SM-056 | tenantrag | STABLE_REQUIRED | tenantrag = ragbot.cli:main | P7-02-05, P7-05-01, P7-09-02; Installed metadata and help; actual supported invocation | Preserve aliases; README.md, README.fa.md, docs/PUBLISHING.md | Within accepted target core |
| SM-057 | tenant-rag | STABLE_REQUIRED | tenant-rag = ragbot.cli:main | P7-02-05, P7-05-01, P7-09-02; Installed metadata and help; actual supported invocation | Preserve aliases; README.md, README.fa.md, docs/PUBLISHING.md | Within accepted target core |
| SM-058 | ragbot | STABLE_REQUIRED | ragbot = ragbot.main:main | P7-02-05, P7-05-01, P7-09-02; Installed metadata and help; actual supported invocation | Preserve aliases; README.md, README.fa.md, docs/PUBLISHING.md | Within accepted target core |
| SM-059 | ragbot-setup | STABLE_REQUIRED | ragbot-setup = ragbot.configs.setup:main | P7-02-05, P7-05-01, P7-09-02; Installed metadata and help; actual supported invocation | Preserve aliases; README.md, README.fa.md, docs/PUBLISHING.md | Within accepted target core |
| SM-060 | ragbot-migrate | STABLE_REQUIRED | ragbot-migrate = ragbot.configs.migrate:main | P7-02-05, P7-05-01, P7-09-02; Installed metadata and help; actual supported invocation | Preserve aliases; README.md, README.fa.md, docs/PUBLISHING.md | Within accepted target core |
| SM-061 | ragbot-cli | STABLE_REQUIRED | ragbot-cli = ragbot.cli:main | P7-02-05, P7-05-01, P7-09-02; Installed metadata and help; actual supported invocation | Preserve aliases; README.md, README.fa.md, docs/PUBLISHING.md | Within accepted target core |

## Cli

| ID | Capability | Target | Entry point | Task and planned check | Migration and docs | Decision |
|---|---|---|---|---|---|---|
| SM-062 | analytics | EXPERIMENTAL | ragbot/cli.py analytics | P7-03-02, P7-05-01, P7-08-01; Active parser; verify actual invocation and authorization. | Preserve documented maintenance paths; stop serving owner before writes; README.md, README.fa.md, docs/API.md, docs/VECTOR_STORES.md | D-EXTENSION |
| SM-063 | audit | EXPERIMENTAL | ragbot/cli.py audit | P7-03-02, P7-05-01, P7-08-01; Active parser; verify actual invocation and authorization. | Preserve documented maintenance paths; stop serving owner before writes; README.md, README.fa.md, docs/API.md, docs/VECTOR_STORES.md | D-EXTENSION |
| SM-064 | auth-user | STABLE_REQUIRED | ragbot/cli.py auth-user | P7-03-02, P7-05-01, P7-08-01; Active parser; verify actual invocation and authorization. | Preserve documented maintenance paths; stop serving owner before writes; README.md, README.fa.md, docs/API.md, docs/VECTOR_STORES.md | Within accepted target core |
| SM-065 | batch-ingest | STABLE_REQUIRED | ragbot/cli.py batch-ingest | P7-03-02, P7-05-01, P7-08-01; Active parser; verify actual invocation and authorization. | Preserve documented maintenance paths; stop serving owner before writes; README.md, README.fa.md, docs/API.md, docs/VECTOR_STORES.md | Within accepted target core |
| SM-066 | benchmark-stores | EXPERIMENTAL | ragbot/cli.py benchmark-stores | P7-03-02, P7-05-01, P7-08-01; Legacy parser only; verify required command or documented equivalent; not currently callable via main. | Preserve documented maintenance paths; stop serving owner before writes; README.md, README.fa.md, docs/API.md, docs/VECTOR_STORES.md | D-EXTENSION |
| SM-067 | compare | EXPERIMENTAL | ragbot/cli.py compare | P7-03-02, P7-05-01, P7-08-01; Active parser; verify actual invocation and authorization. | Preserve documented maintenance paths; stop serving owner before writes; README.md, README.fa.md, docs/API.md, docs/VECTOR_STORES.md | D-EXTENSION |
| SM-068 | comprehensive | EXPERIMENTAL | ragbot/cli.py comprehensive | P7-03-02, P7-05-01, P7-08-01; Active parser; verify actual invocation and authorization. | Preserve documented maintenance paths; stop serving owner before writes; README.md, README.fa.md, docs/API.md, docs/VECTOR_STORES.md | D-EXTENSION |
| SM-069 | config-migrate | STABLE_REQUIRED | ragbot/cli.py config-migrate | P7-03-02, P7-05-01, P7-08-01; Legacy parser only; verify required command or documented equivalent; not currently callable via main. | Preserve documented maintenance paths; stop serving owner before writes; README.md, README.fa.md, docs/API.md, docs/VECTOR_STORES.md | Within accepted target core |
| SM-070 | corpus-review | EXPERIMENTAL | ragbot/cli.py corpus-review | P7-03-02, P7-05-01, P7-08-01; Active parser; verify actual invocation and authorization. | Preserve documented maintenance paths; stop serving owner before writes; README.md, README.fa.md, docs/API.md, docs/VECTOR_STORES.md | D-EXTENSION |
| SM-071 | create | STABLE_REQUIRED | ragbot/cli.py create | P7-03-02, P7-05-01, P7-08-01; Active parser; verify actual invocation and authorization. | Preserve documented maintenance paths; stop serving owner before writes; README.md, README.fa.md, docs/API.md, docs/VECTOR_STORES.md | Within accepted target core |
| SM-072 | create-api-key | STABLE_REQUIRED | ragbot/cli.py create-api-key | P7-03-02, P7-05-01, P7-08-01; Active parser; verify actual invocation and authorization. Alias: create-key | Preserve documented maintenance paths; stop serving owner before writes; README.md, README.fa.md, docs/API.md, docs/VECTOR_STORES.md | Within accepted target core |
| SM-073 | create-user | STABLE_REQUIRED | ragbot/cli.py create-user | P7-03-02, P7-05-01, P7-08-01; Active parser; verify actual invocation and authorization. | Preserve documented maintenance paths; stop serving owner before writes; README.md, README.fa.md, docs/API.md, docs/VECTOR_STORES.md | Within accepted target core |
| SM-074 | eval | EXPERIMENTAL | ragbot/cli.py eval | P7-03-02, P7-05-01, P7-08-01; Active parser; verify actual invocation and authorization. | Preserve documented maintenance paths; stop serving owner before writes; README.md, README.fa.md, docs/API.md, docs/VECTOR_STORES.md | D-EXTENSION |
| SM-075 | export | EXPERIMENTAL | ragbot/cli.py export | P7-03-02, P7-05-01, P7-08-01; Active parser; verify actual invocation and authorization. | Preserve documented maintenance paths; stop serving owner before writes; README.md, README.fa.md, docs/API.md, docs/VECTOR_STORES.md | D-EXTENSION |
| SM-076 | info | STABLE_REQUIRED | ragbot/cli.py info | P7-03-02, P7-05-01, P7-08-01; Active parser; verify actual invocation and authorization. | Preserve documented maintenance paths; stop serving owner before writes; README.md, README.fa.md, docs/API.md, docs/VECTOR_STORES.md | Within accepted target core |
| SM-077 | ingest | STABLE_REQUIRED | ragbot/cli.py ingest | P7-03-02, P7-05-01, P7-08-01; Active parser; verify actual invocation and authorization. | Preserve documented maintenance paths; stop serving owner before writes; README.md, README.fa.md, docs/API.md, docs/VECTOR_STORES.md | Within accepted target core |
| SM-078 | list-api-keys | STABLE_REQUIRED | ragbot/cli.py list-api-keys | P7-03-02, P7-05-01, P7-08-01; Active parser; verify actual invocation and authorization. Alias: list-keys | Preserve documented maintenance paths; stop serving owner before writes; README.md, README.fa.md, docs/API.md, docs/VECTOR_STORES.md | Within accepted target core |
| SM-079 | migrate | STABLE_REQUIRED | ragbot/cli.py migrate | P7-03-02, P7-05-01, P7-08-01; Legacy parser only; verify required command or documented equivalent; not currently callable via main. | Preserve documented maintenance paths; stop serving owner before writes; README.md, README.fa.md, docs/API.md, docs/VECTOR_STORES.md | Within accepted target core |
| SM-080 | migrate-store | STABLE_REQUIRED | ragbot/cli.py migrate-store | P7-03-02, P7-05-01, P7-08-01; Legacy parser only; verify required command or documented equivalent; not currently callable via main. | Preserve documented maintenance paths; stop serving owner before writes; README.md, README.fa.md, docs/API.md, docs/VECTOR_STORES.md | Within accepted target core |
| SM-081 | ml-insights | EXPERIMENTAL | ragbot/cli.py ml-insights | P7-03-02, P7-05-01, P7-08-01; Active parser; verify actual invocation and authorization. | Preserve documented maintenance paths; stop serving owner before writes; README.md, README.fa.md, docs/API.md, docs/VECTOR_STORES.md | D-EXTENSION |
| SM-082 | performance | STABLE_REQUIRED | ragbot/cli.py performance | P7-03-02, P7-05-01, P7-08-01; Active parser; verify actual invocation and authorization. | Preserve documented maintenance paths; stop serving owner before writes; README.md, README.fa.md, docs/API.md, docs/VECTOR_STORES.md | Within accepted target core |
| SM-083 | plugin | EXPERIMENTAL | ragbot/cli.py plugin | P7-03-02, P7-05-01, P7-08-01; Active parser; verify actual invocation and authorization. | Preserve documented maintenance paths; stop serving owner before writes; README.md, README.fa.md, docs/API.md, docs/VECTOR_STORES.md | D-EXTENSION |
| SM-084 | predictive | EXPERIMENTAL | ragbot/cli.py predictive | P7-03-02, P7-05-01, P7-08-01; Active parser; verify actual invocation and authorization. | Preserve documented maintenance paths; stop serving owner before writes; README.md, README.fa.md, docs/API.md, docs/VECTOR_STORES.md | D-EXTENSION |
| SM-085 | query | STABLE_REQUIRED | ragbot/cli.py query | P7-03-02, P7-05-01, P7-08-01; Active parser; verify actual invocation and authorization. | Preserve documented maintenance paths; stop serving owner before writes; README.md, README.fa.md, docs/API.md, docs/VECTOR_STORES.md | Within accepted target core |
| SM-086 | query-advanced | EXPERIMENTAL | ragbot/cli.py query-advanced | P7-03-02, P7-05-01, P7-08-01; Active parser; verify actual invocation and authorization. | Preserve documented maintenance paths; stop serving owner before writes; README.md, README.fa.md, docs/API.md, docs/VECTOR_STORES.md | D-EXTENSION |
| SM-087 | reset | STABLE_REQUIRED | ragbot/cli.py reset | P7-03-02, P7-05-01, P7-08-01; Active parser; verify actual invocation and authorization. | Preserve documented maintenance paths; stop serving owner before writes; README.md, README.fa.md, docs/API.md, docs/VECTOR_STORES.md | Within accepted target core |
| SM-088 | retrieval-research | EXPERIMENTAL | ragbot/cli.py retrieval-research | P7-03-02, P7-05-01, P7-08-01; Active parser; verify actual invocation and authorization. | Preserve documented maintenance paths; stop serving owner before writes; README.md, README.fa.md, docs/API.md, docs/VECTOR_STORES.md | D-EXTENSION |
| SM-089 | revoke-api-key | STABLE_REQUIRED | ragbot/cli.py revoke-api-key | P7-03-02, P7-05-01, P7-08-01; Active parser; verify actual invocation and authorization. Alias: revoke-key | Preserve documented maintenance paths; stop serving owner before writes; README.md, README.fa.md, docs/API.md, docs/VECTOR_STORES.md | Within accepted target core |
| SM-090 | security | STABLE_REQUIRED | ragbot/cli.py security | P7-03-02, P7-05-01, P7-08-01; Active parser; verify actual invocation and authorization. | Preserve documented maintenance paths; stop serving owner before writes; README.md, README.fa.md, docs/API.md, docs/VECTOR_STORES.md | Within accepted target core |
| SM-091 | status | STABLE_REQUIRED | ragbot/cli.py status | P7-03-02, P7-05-01, P7-08-01; Active parser; verify actual invocation and authorization. | Preserve documented maintenance paths; stop serving owner before writes; README.md, README.fa.md, docs/API.md, docs/VECTOR_STORES.md | Within accepted target core |
| SM-092 | tenant | STABLE_REQUIRED | ragbot/cli.py tenant | P7-03-02, P7-05-01, P7-08-01; Active parser; verify actual invocation and authorization. | Preserve documented maintenance paths; stop serving owner before writes; README.md, README.fa.md, docs/API.md, docs/VECTOR_STORES.md | Within accepted target core |
| SM-093 | trends | EXPERIMENTAL | ragbot/cli.py trends | P7-03-02, P7-05-01, P7-08-01; Active parser; verify actual invocation and authorization. | Preserve documented maintenance paths; stop serving owner before writes; README.md, README.fa.md, docs/API.md, docs/VECTOR_STORES.md | D-EXTENSION |
| SM-094 | user | EXPERIMENTAL | ragbot/cli.py user | P7-03-02, P7-05-01, P7-08-01; Active parser; verify actual invocation and authorization. | Preserve documented maintenance paths; stop serving owner before writes; README.md, README.fa.md, docs/API.md, docs/VECTOR_STORES.md | D-EXTENSION |
| SM-095 | validate | EXPERIMENTAL | ragbot/cli.py validate | P7-03-02, P7-05-01, P7-08-01; Active parser; verify actual invocation and authorization. | Preserve documented maintenance paths; stop serving owner before writes; README.md, README.fa.md, docs/API.md, docs/VECTOR_STORES.md | D-EXTENSION |
| SM-096 | verify-migration | STABLE_REQUIRED | ragbot/cli.py verify-migration | P7-03-02, P7-05-01, P7-08-01; Legacy parser only; verify required command or documented equivalent; not currently callable via main. | Preserve documented maintenance paths; stop serving owner before writes; README.md, README.fa.md, docs/API.md, docs/VECTOR_STORES.md | Within accepted target core |

## Cli Action

| ID | Capability | Target | Entry point | Task and planned check | Migration and docs | Decision |
|---|---|---|---|---|---|---|
| SM-097 | Backup and restore | STABLE_REQUIRED | security backup\|restore | P7-03-03, P7-05-01, P7-05-04; Verify operator-only invocation and isolation | Maintenance ownership required; SECURITY.md, docs/DEPLOYMENT.md | Within accepted target core |
| SM-098 | Key management | STABLE_REQUIRED | security rotate-keys\|list-keys | P7-03-03, P7-05-01, P7-05-04; Verify operator-only invocation and isolation | Maintenance ownership required; SECURITY.md, docs/DEPLOYMENT.md | Within accepted target core |
| SM-099 | Plugin management | EXPERIMENTAL | plugin load\|unload\|reload\|list\|status | P7-03-03, P7-05-01, P7-05-04; Verify operator-only invocation and isolation | Maintenance ownership required; SECURITY.md, docs/DEPLOYMENT.md | D-EXTENSION |

## Extra

| ID | Capability | Target | Entry point | Task and planned check | Migration and docs | Decision |
|---|---|---|---|---|---|---|
| SM-100 | dev | STABLE_REQUIRED | tenant-rag[dev] | P7-02-01, P7-02-02, P7-02-03, P7-02-04, P7-02-05; Resolve and audit each profile; runtime support only after actual qualification | No unsafe advertised install path; preserve compatible aliases where verified; pyproject.toml, docs/PUBLISHING.md, README.md | Within accepted target core |
| SM-101 | docs | EXPERIMENTAL | tenant-rag[docs] | P7-02-01, P7-02-02, P7-02-03, P7-02-04, P7-02-05; Resolve and audit each profile; runtime support only after actual qualification | No unsafe advertised install path; preserve compatible aliases where verified; pyproject.toml, docs/PUBLISHING.md, README.md | Within accepted target core |
| SM-102 | full | UNSUPPORTED | tenant-rag[full] | P7-02-01, P7-02-02, P7-02-03, P7-02-04, P7-02-05; Resolve and audit each profile; runtime support only after actual qualification | No unsafe advertised install path; preserve compatible aliases where verified; pyproject.toml, docs/PUBLISHING.md, README.md | D-BACKEND |
| SM-103 | hf | STABLE_REQUIRED | tenant-rag[hf] | P7-02-01, P7-02-02, P7-02-03, P7-02-04, P7-02-05; Resolve and audit each profile; runtime support only after actual qualification | No unsafe advertised install path; preserve compatible aliases where verified; pyproject.toml, docs/PUBLISHING.md, README.md | Within accepted target core |
| SM-104 | ml | EXPERIMENTAL | tenant-rag[ml] | P7-02-01, P7-02-02, P7-02-03, P7-02-04, P7-02-05; Resolve and audit each profile; runtime support only after actual qualification | No unsafe advertised install path; preserve compatible aliases where verified; pyproject.toml, docs/PUBLISHING.md, README.md | Within accepted target core |
| SM-105 | ocr | UNSUPPORTED | tenant-rag[ocr] | P7-02-01, P7-02-02, P7-02-03, P7-02-04, P7-02-05; Resolve and audit each profile; runtime support only after actual qualification | No unsafe advertised install path; preserve compatible aliases where verified; pyproject.toml, docs/PUBLISHING.md, README.md | D-OCR |
| SM-106 | offline | STABLE_REQUIRED | tenant-rag[offline] | P7-02-01, P7-02-02, P7-02-03, P7-02-04, P7-02-05; Resolve and audit each profile; runtime support only after actual qualification | No unsafe advertised install path; preserve compatible aliases where verified; pyproject.toml, docs/PUBLISHING.md, README.md | Within accepted target core |
| SM-107 | test | STABLE_REQUIRED | tenant-rag[test] | P7-02-01, P7-02-02, P7-02-03, P7-02-04, P7-02-05; Resolve and audit each profile; runtime support only after actual qualification | No unsafe advertised install path; preserve compatible aliases where verified; pyproject.toml, docs/PUBLISHING.md, README.md | Within accepted target core |
| SM-108 | vectorstores | UNSUPPORTED | tenant-rag[vectorstores] | P7-02-01, P7-02-02, P7-02-03, P7-02-04, P7-02-05; Resolve and audit each profile; runtime support only after actual qualification | No unsafe advertised install path; preserve compatible aliases where verified; pyproject.toml, docs/PUBLISHING.md, README.md | D-BACKEND |
| SM-109 | Core default distribution | STABLE_REQUIRED | tenant-rag | P7-02-01, P7-02-04, P7-02-05, P7-09-02; Fresh normal and constrained install; blocking audit and metadata | Preserve supported Python range; pyproject.toml, docs/PUBLISHING.md, README.md | Within accepted target core |

## Recorded documentation discrepancies

- `docs/DEPLOYMENT.md`: Four-worker and Qdrant scale-out examples conflict with single-owner tenant topology. Assigned to P7-08-02.
- `SECURITY.md`: Metadata concurrency is not multi-owner serving; historical optional advisory note is not current stable approval. Assigned to P7-08-02.
- `docs/configuration.md`: Plugin prefix PLUGINS_ differs from PLUGIN_; provider defaults differ between documentation and settings. Assigned to P7-08-02.
- `docs/VECTOR_STORES.md`: Advertised backend support conditional; legacy migration commands not active in main parser. Assigned to P7-05-01.

## Gate separation

- Stable core: not yet qualified.
- Research adoption: RR-41 remains historically blocked; no independent human review or untouched holdout claimed. Legacy defaults unchanged.
- Distributed deployment: not approved. Local single-owner locks are not a distributed lease.
- Optional backend gates: pending dependency and actual service qualification.
- Publication: no authorization recorded.

See [machine-readable matrix](support_matrix.json) for all 29 source hashes, job labels, inventory coverage and decision references. Exact versions and image digests follow Stage 02. G01 PASSED on exact merged main `85a759f06c0909199f5c710b1b5b43315c4ea482`; feature qualification remains pending.

## Dated decision record

2026-12-11T17:56:04.423371+00:00 UTC: owner delegated technical decisions; all six target decisions accepted by executing agent under Section 3 of the master plan. Conditional Qdrant/Chroma decisions still depend on Stage 02 and later tests. WSL2 Ubuntu 22.04.5 native filesystem is a local Linux integration lane, Ubuntu 24.04 CI remains reference evidence. System Python 3.10.12 not supported or replaced. No publication or expenditure approval inferred. Original RR-41 remains unresolved.
