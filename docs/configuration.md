# ⚙️ Configuration Reference Guide

RAGBot utilizes **Pydantic Settings** to validate and manage configuration values from environment variables and `.env` files.

---

## 1. HTTP Server & Network

| Environment Variable | Type | Default | Description |
|:---|:---|:---|:---|
| `HOST` | `string` | `"0.0.0.0"` | Network interface to bind the API server to. |
| `PORT` | `integer` | `8000` | Port number to bind the API server to. |
| `WORKERS` | `integer` | `1` | Multi-tenant API requires 1 worker; development reload also uses 1. |
| `RELOAD` | `boolean` | `false` | Enable live code reload (for development only). |

---

## 2. LLM Provider Settings

Configures the Large Language Model provider used by `QAChain` to formulate answers.

| Environment Variable | Type | Default | Description |
|:---|:---|:---|:---|
| `LLM_PROVIDER` | `string` | `"openai"` | Active provider: `openai`, `anthropic`, `openrouter`, `ollama`, `hf_local`. |
| `LLM_MODEL` | `string` | `"gpt-3.5-turbo"` | Model identifier (e.g. `gpt-4o-mini`, `claude-3-haiku-20240307`, `x-ai/grok-4-fast:free`, `llama3`). |
| `OPENAI_API_KEY` | `string` | `None` | Secret key for OpenAI API. |
| `ANTHROPIC_API_KEY` | `string` | `None` | Secret key for Anthropic Claude API. |
| `OPENROUTER_API_KEY` | `string` | `None` | Secret key for OpenRouter API. |
| `LLM_BASE_URL` | `string` | `None` | Custom API base URL (for OpenRouter, vLLM, or Ollama proxy). |
| `LLM_TEMPERATURE` | `float` | `0.7` | Sampling temperature between `0.0` and `2.0`. |
| `LLM_MAX_TOKENS` | `integer` | `1000` | Maximum number of tokens in generated answer. |
| `LLM_TIMEOUT` | `float` | `30.0` | HTTP request timeout in seconds for upstream LLM calls. |
| `LLM_HF_MODEL` | `string` | `None` | HuggingFace model checkpoint path (when using `hf_local`). |
| `LLM_HF_DEVICE` | `string` | `"auto"` | Hardware device for local models (`"cpu"`, `"cuda"`, `"auto"`). |

---

## 3. Embedding Model Settings

Controls the embedding model used for vectorizing documents and incoming user questions.

| Environment Variable | Type | Default | Description |
|:---|:---|:---|:---|
| `EMBED_PROVIDER` | `string` | `"sentence_transformers"` | Provider: `sentence_transformers`, `openai`, `huggingface`. |
| `EMBED_MODEL` | `string` | `"intfloat/e5-small-v2"` | Model identifier (e.g. `intfloat/e5-small-v2`, `text-embedding-3-small`). |
| `EMBED_BATCH_SIZE` | `integer` | `32` | Number of chunks encoded in each embedding batch. |
| `EMBED_TIMEOUT` | `float` | `30.0` | Timeout in seconds for embedding generation. |

---

## 4. Vector Store Settings

| Environment Variable | Type | Default | Description |
|:---|:---|:---|:---|
| `VECTOR_STORE_DEFAULT_STORE` | `string` | `"faiss"` | Default vector store backend: `faiss`, `qdrant` (conditional); Chroma aliases are rejected in the Phase 7 candidate. |
| `VECTOR_STORE_AVAILABLE_STORES` | `list` | `["faiss", "qdrant"]` | Enabled vector store types. |
| `VECTOR_STORE_PERSIST_PATH` | `string` | `"./data/vector_stores"` | Local filesystem directory for storing index files. |

---

## 5. Caching & Semantic Cache Settings

TenantRAG implements a multi-tier cache to avoid redundant embedding generation and LLM calls.

| Environment Variable | Type | Default | Description |
|:---|:---|:---|:---|
| `ENABLE_CACHE` | `boolean` | `true` | Globally enable or disable the caching subsystem. |
| `CACHE_TYPE` | `string` | `"memory"` | Primary cache driver: `"memory"` or `"redis"`. |
| `ENABLE_REDIS` | `boolean` | `false` | Enable Redis as L2 distributed cache backend. |
| `REDIS_URL` | `string` | `"redis://localhost:6379/0"` | Connection URI for Redis. |
| `CACHE_TTL` | `integer` | `3600` | Expiration time for cached responses (in seconds). |
| `CACHE_SIMILARITY_THRESHOLD`| `float` | `0.85` | Cosine similarity threshold for returning semantic cache hits. |

---

## 6. Security & Rate Limiting

| Environment Variable | Type | Default | Description |
|:---|:---|:---|:---|
| `SECURITY_RATE_LIMIT_REQUESTS` | `integer` | `10` | Maximum requests per Rate Limit Subject (authenticated principal, otherwise client address) within the sliding window. |
| `SECURITY_RATE_LIMIT_WINDOW` | `integer` | `60` | Duration of the sliding window (in seconds). |
| `SECURITY_RATE_LIMIT_STORAGE_URL` | `string` | `""` | `redis://` or `rediss://` URL of a shared rate limit store. Empty: each instance and worker process counts on its own. |
| `SECURITY_TRUSTED_PROXIES` | `string` | `""` | Comma-separated IP addresses or CIDR networks of reverse proxies whose `X-Forwarded-For` header is trusted. Empty: forwarded headers are ignored. |
| `SECURITY_CORS_ALLOWED_ORIGINS` | `string` | `""` | Comma-separated browser origins allowed to call the API. Empty: none. `*` only with `ENVIRONMENT=development`. |
| `SECURITY_MAX_FILE_SIZE_MB` | `integer` | `50` | Maximum upload and text size (in MB). Every request body is limited to this size plus 64 KiB. |
| `SECURITY_ALLOWED_FILE_TYPES` | `list` | `["pdf","docx","txt","html","md","pptx","xlsx","png","jpg","jpeg","tiff","bmp"]` | Allowed document file extensions. |

---

## 7. RAG Chunking & Retrieval Knobs

| Environment Variable | Type | Default | Description |
|:---|:---|:---|:---|
| `RAG_CHUNK_SIZE` | `integer` | `400` | Target chunk size (in tokens). |
| `RAG_CHUNK_OVERLAP` | `integer` | `50` | Overlap size between adjacent chunks (in tokens). |
| `RAG_TOP_K` | `integer` | `5` | Default number of chunks retrieved per query. |
| `RAG_SIMILARITY_THRESHOLD` | `float` | `0.6` | Minimum similarity score required for retrieved context chunks. |
| `RAG_MAX_CONTEXT_TOKENS` | `integer` | `4000` | Maximum token budget for context passed to LLM prompt. |
| `DEFAULT_LANG` | `string` | `"fa"` | Fallback language code (`"fa"` or `"en"`). |
| `LOG_LEVEL` | `string` | `"INFO"` | Logging verbosity: `DEBUG`, `INFO`, `WARNING`, `ERROR`. |

---

## 8. HTML Loader Settings

Fine-tunes the asynchronous HTML and web document ingestion engine.

| Environment Variable | Type | Default | Description |
|:---|:---|:---|:---|
| `MULTI_FORMAT_HTML_EXTRACT_LINKS` | `boolean` | `true` | Extract hyperlinks found in web pages. |
| `MULTI_FORMAT_HTML_EXTRACT_IMAGES`| `boolean` | `true` | Extract image references found in web pages. |
| `MULTI_FORMAT_HTML_CLEAN_CONTENT` | `boolean` | `true` | Strip script, style, and navigation tags. |
| `MULTI_FORMAT_HTML_TIMEOUT` | `float` | `20.0` | Web page HTTP fetch timeout in seconds. |
| `MULTI_FORMAT_HTML_RETRIES` | `integer` | `2` | Number of retry attempts on network fetch failures. |
| `MULTI_FORMAT_HTML_USER_AGENT` | `string` | `"ragbot-html-loader/1.0"` | HTTP User-Agent string sent during web fetches. |

---

## 9. Multi-Tenant Subsystem Settings

Configures tenant isolation, PostgreSQL-backed tenant metadata, API key/session authentication, and quota management.

| Environment Variable | Type | Default | Description |
|:---|:---|:---|:---|
| `MULTI_TENANT_ENABLED` | `boolean` | `false` | Enable multi-tenant data, cache partitioning, and API key authentication. When enabled, `DATABASE_URL` must be PostgreSQL; SQLite is rejected. |
| `DATABASE_URL` | `string` | `sqlite:///./data/ragbot.db` | General database setting. Multi-tenant runtime requires a PostgreSQL/`asyncpg` URL for a non-owner runtime role. Run Alembic with separate migration-owner credentials. |
| `MULTI_TENANT_DEFAULT_TIER` | `string` | `"free"` | Default subscription tier (`free`, `basic`, `premium`, `enterprise`). |
| `MULTI_TENANT_DATA_DIR` | `string` | `"./data/tenants"` | Legacy compatibility setting only; it is no longer the authoritative tenant metadata store. The offline migrator takes the old SQLite file via `--source`. |
| `MULTI_TENANT_AUTO_PROVISION` | `boolean` | `false` | Automatically provision tenants on first detected request. |

For deployment, migration, runtime-role grants, RLS assumptions, and SQLite cutover instructions, see [Phase 5 PostgreSQL Multi-Tenancy Operations](features/postgresql-multitenancy/README.md).

### CLI Key Management Commands
When `MULTI_TENANT_ENABLED=true`, manage API keys via the CLI (both `tenantrag` and `ragbot-cli` work):
- `tenantrag tenant create-api-key --tenant-id <id> --name <label>`: Generate a new raw `rgb_...` API key.
- `tenantrag tenant list-api-keys --tenant-id <id>`: List active keys with masked prefixes.
- `tenantrag tenant revoke-api-key --tenant-id <id> --key-id <key_id_or_token>`: Immediately revoke a key.

---

## 10. Plugin Subsystem Settings

Configures the trusted in-process plugin loader and hook executor.

| Environment Variable | Type | Default | Description |
|:---|:---|:---|:---|
| `PLUGINS_PLUGIN_DIRECTORY` | `string` | `"plugins"` | Filesystem directory containing plugin modules. |
| `PLUGINS_AUTO_LOAD` | `boolean` | `false` | Automatically load all plugins from the directory at startup. |
| `PLUGINS_ALLOW_DYNAMIC_LOADING` | `boolean` | `true` | Allow runtime plugin loading and reloading via CLI or API. |

### Experimental retrieval fusion (opt-in)

These flags are research-backed options, not a recommendation to change the default. Restart the service after configuration changes. The legacy threshold and query-length weighting are not comparable with experimental scores.

| Environment variable | Default | Allowed values |
|---|---|---|
| `ADVANCED_RETRIEVAL_EXPERIMENTAL_FUSION` | `legacy` | `legacy`, `rrf`, `linear` |
| `ADVANCED_RETRIEVAL_EXPERIMENTAL_CANDIDATE_WINDOW` | `10` | 1 through 50 per arm |
| `ADVANCED_RETRIEVAL_EXPERIMENTAL_SPARSE_WEIGHT` | `0.9` | 0 through 1, finite; linear only |
| `ADVANCED_RETRIEVAL_EXPERIMENTAL_NORMALIZATION` | `rank` | `rank`, `minmax`; linear only |
| `ADVANCED_RETRIEVAL_EXPERIMENTAL_RANK_CONSTANT` | `60` | 1 through 1000; RRF only |

Experimental fusion requires advanced hybrid retrieval and a zero legacy min-hybrid-score threshold. It rejects missing or foreign tenant ownership labels before fusion; migrate/verify legacy unlabelled documents before opting in. It does not activate a new reranker or disable expansion automatically. Score ranges are not calibrated relevance probabilities. Keep existing defaults unless an independent evaluation justifies adoption.

When `ENABLE_REDIS=true`, tenant-scoped RAG queries bypass the process-local semantic-answer cache because local index epochs cannot certify cross-worker invalidation. Exact-query Redis cache helpers and rate limiting remain distinct. This is not distributed synchronization of local vector stores; do not infer multi-writer consistency from Redis being enabled. Single-worker/local semantic cache behavior remains available with Redis disabled.

**Phase 7 candidate dependency boundary:** Chroma/orjson are excluded from the candidate's declared dependencies and both backend aliases are rejected. Published 2.0.0b1 is unchanged; do not install its affected extras for untrusted workloads. The remaining conditional Qdrant, OCR and tooling paths require Stage 02 qualification. See [dependency review](releases/phase7/DEPENDENCY_REMEDIATION.md).

For tenant index mutations, use a single serving process/owner per local index. Redis does not coordinate vector-store writers or inference across processes. Local query generation is fenced by index revision before and after generation; already submitted provider context cannot be recalled. Exact-query cache helpers return failure on incomplete tenant invalidation, block the affected local manager's cache until a successful explicit retry, and serialize same-manager writes and clear. This is not a shared mutation/write-fencing protocol. Do not rely on it for multi-writer deployment.

**Serving topology:** [ADR-0006](adr/0006-single-owner-tenant-serving.md) restricts authenticated multi-tenant serving to one worker/replica per dataset. The package launcher rejects multiple workers; the real ASGI lifespan acquires local OS locks on configured data and local tenant index roots. Separate hosts/remote stores require operator-enforced single ownership; no distributed writer guarantee. Stop the serving owner before external index mutation, backup restore, or root replacement.


## Reference maintenance and recovery configuration

For the current Phase 7 source candidate, the verified recovery design uses PostgreSQL 17 and local FAISS, one exclusive owner, matching schema/model revision and embedding dimension, a separate non-owner runtime role, privileged maintenance role, protected staging outside authoritative data/index/source roots, separate encryption key file and a newly allocated fenced scratch/restore database. See [encrypted backup/restore](releases/phase7/RECOVERY_RUNBOOK.md), [activation](releases/phase7/RECOVERY_ACTIVATION_QUALIFICATION.md), [pending-mutation reconciliation](releases/phase7/PENDING_MUTATION_RECOVERY.md) and [migration](releases/phase7/MIGRATION_QUALIFICATION.md). Run Alembic from the matching source checkout; do not assume installed wheels contain migration files. Stop all writers; never overwrite source or bypass markers. Qdrant/tenant-only restoration and native Windows recovery are not certified.

Managed document/chunk IDs are UUID-derived and tenant scope is authoritative; caller source labels are display/citation metadata only. Repeated ingestion is not an idempotency key. Existing daily usage counters track historical document consumption and ingested logical bytes, not current live-document or physical disk usage. Reset/delete do not refund history. Do not interpret these fields as a verified physical-storage quota. Keep authorized original sources and immutable snapshots separately, and do not replay uncertain mutations without reconciliation.
