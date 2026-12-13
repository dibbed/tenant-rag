# TenantRAG REST API Specification

## 1. Overview

TenantRAG exposes a high-performance RESTful HTTP API built on **FastAPI**. It allows web applications, microservices, and external clients to ingest diverse document types, trigger RAG question-answering workflows, check system health, and manage knowledge base state.

- **Default Base URL**: `http://localhost:8000`
- **Interactive Documentation**:
  - Swagger UI: `http://localhost:8000/docs`
  - ReDoc: `http://localhost:8000/redoc`
  - OpenAPI Schema: `http://localhost:8000/openapi.json`

---

## 2. Global Request Handling & Middleware

### Rate Limiting
Requests are rate limited with a sliding window except health endpoints (`/health`, `/api/v1/health`, `/health/live`) and documentation endpoints. Authenticated requests count against the principal (API key or session); other requests, failed authentication attempts included, count against the client address. The client address is the TCP peer, unless the request comes through a proxy listed in `SECURITY_TRUSTED_PROXIES`.
- **Default Limit**: 10 requests per 60 seconds for each principal or client address (configurable via `SECURITY_RATE_LIMIT_REQUESTS` and `SECURITY_RATE_LIMIT_WINDOW`).
- **Response Headers**:
  - `X-RateLimit-Limit`: Maximum requests permitted per window.
  - `X-RateLimit-Remaining`: Requests remaining in current window.
  - `X-RateLimit-Reset`: UTC epoch timestamp when current window resets.
- **Rate Limit Exceeded**: Returns `HTTP 429 Too Many Requests` with a `Retry-After: <seconds>` header.

### CORS
No browser origin is allowed by default. List the allowed origins in `SECURITY_CORS_ALLOWED_ORIGINS`, for example `https://app.example.com`. `*` allows every origin without credentials and is accepted only with `ENVIRONMENT=development`. Browser code can read `Retry-After` and the `X-RateLimit-*` headers.

### Request correlation
The managed application generates an `X-Request-ID` response header. An inbound request ID is not trusted as the server correlation ID.

### Office archive limits
DOCX, PPTX and XLSX uploads are checked before parsing for malformed ZIP containers, invalid members, entry count and declared expanded bytes. XLSX uses the DOCX archive limits; PPTX uses its own settings. These are bounded preflight checks, not a parser sandbox or a guarantee against all resource exhaustion.

### Request Size
Request bodies above `SECURITY_MAX_FILE_SIZE_MB` (default 50 MB) are refused with `HTTP 413 Request Entity Too Large` before or while they are read. The response states the limit, for example `{"detail": "Request body exceeds maximum allowed size of 50MB", "max_size_mb": 50, "max_size_bytes": 52428800}`.

### Tenant Authentication & Authorization Model

When multi-tenancy is enabled (`MULTI_TENANT_ENABLED=true`), API endpoints enforce strict zero-trust identity and boundary authorization:

1. **Authentication vs Routing**:
   - **Identity Authentication**: Clients must supply credentials via `X-API-Key: rgb_<key_id>_<secret>` or `Authorization: Bearer <token>`.
   - **Routing Context**: Clients specify the target tenant context via `X-Tenant-ID: <tenant_id>`. If omitted, the tenant associated with the authenticated principal is used automatically.
2. **Boundary Enforcement & Status Codes**:
   - **401 Unauthorized**: Missing credentials, invalid API key, expired key, or revoked key.
   - **403 Forbidden**: Cross-tenant access attempt (e.g. Tenant A trying to access Tenant B), inactive or suspended tenant, or insufficient permissions for the action.
   - **Reset Authorization**: `POST /api/v1/documents/reset` takes no JSON request body (`requestBody` is empty) and accepts optional `X-Tenant-ID` routing. Access follows this exact matrix:
     - **Missing / invalid / revoked / expired API key (`MULTI_TENANT_ENABLED=true`)**: `401 Unauthorized`
     - **`system_admin` (`role` in `{super_admin, system_admin}` with `is_super_admin=true`)**: Allowed (`200 OK`) for any `X-Tenant-ID` and for global reset (no tenant context). If `is_super_admin=false`, privileges drop to `tenant_admin`.
     - **`tenant_admin` (`role` in `{admin, tenant_admin}`)**: Allowed (`200 OK`) for its own tenant only; cross-tenant `X-Tenant-ID` or global reset returns `403 Forbidden`.
     - **Non-admin (`manager`, `user`, `viewer`, `api_user`)**: `403 Forbidden` unless granted the explicit `delete_documents` key permission on its **own** tenant (`manage_tenant` permission never grants reset rights). Cross-tenant and global resets always return `403 Forbidden`.
     - **Single-tenant (`MULTI_TENANT_ENABLED=false`)**: Requests are rejected with `401 Unauthorized` unless both `ENVIRONMENT=development` and `ALLOW_ANONYMOUS=true` are enabled.
3. **Cryptographic Key Storage**:
   - Raw keys follow the format `rgb_<key_id>_<secret>` (`key_id`: 32 hex characters used for lookup; `secret`: `secrets.token_urlsafe(32)`) and are only displayed once upon generation.
   - Keys are stored only as salted scrypt hashes (`key_hash`, format `scrypt$n$r$p$salt$hash`) in PostgreSQL `tenant_api_keys`, protected by tenant RLS. Legacy SHA-256 keys are rejected with a migration error (see SECURITY.md, 'API key migration').
   - Listing keys (`tenantrag tenant list-api-keys`) masks secrets, displaying only a 12-character prefix (`rgb_...`) and metadata.
4. **Single-Tenant Mode**:
   - When multi-tenancy is disabled (`MULTI_TENANT_ENABLED=false`, the default), API requests are rejected with `HTTP 401` unless `ENVIRONMENT=development` and `ALLOW_ANONYMOUS=true` are both set (insecure local development mode). Health checks stay open.

---

## 3. Endpoints

### 3.1 Health & Subsystem Status

#### `GET /health/live`
Returns HTTP 200 with `{"status": "alive"}` if the process can respond. This does not establish model, storage or database readiness. The liveness route is exempt from the application rate limiter. Use readiness, not liveness, to decide whether to route application traffic.

#### `GET /health` or `GET /api/v1/health`
Evaluates the real-time operational status of all attached subsystems without leaking internal API keys or credentials.

- **Status Codes**:
  - `200 OK`: System healthy or operating in degraded mode.
  - `503 Service Unavailable`: Required subsystem failure or unknown readiness; missing model credentials or unavailable PostgreSQL authority in multi-tenant mode must not imply readiness.

**Response Schema (`HealthResponse`):**
```json
{
  "status": "healthy",
  "timestamp": 1726815892.41,
  "components": {
    "vector_store": {"status": "healthy", "store_type": "faiss", "documents_count": 42},
    "embedder": {"status": "healthy", "provider": "sentence_transformers"},
    "cache": {"status": "healthy", "type": "multi_tier"},
    "qa_chain": {"status": "healthy", "provider": "openrouter"}
  },
  "issues": []
}
```

---

### 3.2 Question Answering / RAG Query

#### `POST /api/v1/query`
Executes semantic vector retrieval against the knowledge base and synthesizes a grounded answer using the configured Large Language Model.

**Request Schema (`QueryRequest`):**
```json
{
  "question": "What are the chunking strategies supported by TenantRAG?",
  "language": "en",
  "top_k": 4,
  "similarity_threshold": 0.6
}
```

| Parameter | Type | Required | Default | Description |
|:---|:---|:---|:---|:---|
| `question` | `string` | **Yes** | — | Question prompt (min 1 character). |
| `language` | `string` | No | `null` (system default) | Target language code (`"en"` or `"fa"`). |
| `top_k` | `integer` | No | `null` (config default) | Number of relevant chunks to retrieve (`1` to `20`). |
| `similarity_threshold` | `float` | No | `null` (config default) | Minimum cosine similarity threshold (0.0 to 1.0). |

**Response Schema (`QueryResponse`):**
```json
{
  "answer": "TenantRAG supports token, semantic, hierarchical, and adaptive chunking strategies...",
  "sources": [
    "chunking_guide.pdf (Page 4)",
    "loaders_spec.md"
  ],
  "confidence_score": 0.88,
  "processing_time": 1.12,
  "language": "en",
  "retrieved_chunks": ["Example authorized document excerpt."],
  "metadata": {}
}
```

**Error Codes:**
- `422 Unprocessable Entity`: Question empty or threshold out of range.
- `503 Service Unavailable`: Required model/retrieval/storage unavailable, or runtime capacity exhausted. Capacity rejection includes `Retry-After: 1`.
- `504 Gateway Timeout`: Managed model/query deadline exceeded. A timeout does not guarantee remote or native computation has stopped.
- `500 Internal Server Error`: Vector search failure or internal exception.

---

### 3.3 Document Ingestion

#### `POST /api/v1/documents/upload`
Uploads and processes a local document file using `multipart/form-data`.
- **Allowed Formats**: `pdf`, `docx`, `txt`, `html`, `md`, `pptx`, `xlsx`, `png`, `jpg`, `jpeg`, `tiff`, `bmp`.
- **Max File Size**: 50 MB (configurable via `SECURITY_MAX_FILE_SIZE_MB`).

**Example `curl` Request (set TENANTRAG_API_KEY to an authorized key first):**
```bash
curl -X POST "http://localhost:8000/api/v1/documents/upload" \
  -H "X-API-Key: ${TENANTRAG_API_KEY}" \
  -F "file=@/path/to/report.pdf"
```

**Response Schema (`IngestResponse`):**
```json
{
  "success": true,
  "document_id": "doc_e3b0c44298fc1c14",
  "chunks_created": 18,
  "processing_time": 2.45,
  "error_message": null,
  "metadata": {
    "file_size": 2048576,
    "pages": 12,
    "source_type": "pdf"
  }
}
```

**Error Codes:**
- `400 Bad Request`: Empty (0-byte) file uploaded.
- `413 Request Entity Too Large`: File exceeds size limit.
- `415 Unsupported Media Type`: File extension not allowed.

---

#### `POST /api/v1/documents/text`
Directly ingests a raw string payload into the knowledge base without filesystem uploads.

**Request Schema (`TextIngestRequest`):**
```json
{
  "text": "Antigravity is an advanced agentic coding system designed by Google DeepMind.",
  "title": "antigravity_overview",
  "metadata": {
    "category": "ai",
    "version": "2.0"
  }
}
```

**Response Schema (`IngestResponse`):**
```json
{
  "success": true,
  "document_id": "doc_a1b2c3d4e5f60718",
  "chunks_created": 1,
  "processing_time": 0.32,
  "error_message": null,
  "metadata": {
    "category": "ai",
    "version": "2.0"
  }
}
```

**Error Codes:**
- `400 Bad Request`: Text content empty or whitespace only.
- `413 Request Entity Too Large`: Text exceeds the size limit (counted in UTF-8 bytes).

---

#### `POST /api/v1/documents/url`
Fetches a remote web page, cleans and extracts structural content, splits it into chunks, and stores embeddings.

**Request Schema (`URLIngestRequest`):**
```json
{
  "url": "https://en.wikipedia.org/wiki/Retrieval-augmented_generation",
  "metadata": {
    "domain": "wikipedia.org"
  }
}
```

**Response Schema (`IngestResponse`):**
```json
{
  "success": true,
  "document_id": "doc_c8d7e6f5a4b3c2d1",
  "chunks_created": 24,
  "processing_time": 3.81,
  "error_message": null,
  "metadata": {
    "domain": "wikipedia.org",
    "status_code": 200
  }
}
```

**Error Codes:**
- `400 Bad Request`: Invalid URL scheme (only `http` and `https` permitted).
- `500 Internal Server Error`: HTTP network fetch failure or parsing exception.

---

#### `POST /api/v1/documents/reset`
Wipes all documents from the target tenant vector store (or global store for `system_admin` without tenant context) and purges associated semantic and L1/L2 caches. Requires no JSON request body; irreversible once executed.

**Example Request:**
```bash
curl -X POST "http://localhost:8000/api/v1/documents/reset" \
  -H "X-Tenant-ID: acme_corp" \
  -H "X-API-Key: rgb_9f8a2b3c4d5e6f708192a3b4c5d6e7f8_EXAMPLE-SECRET-DO-NOT-USE-0000000000000"
```

**Response Schema (`ResetResponse`):**
```json
{
  "success": true,
  "message": "Vector store and cache successfully reset",
  "cache_cleared": true
}
```

A durable reset can return `success: true` with `cache_cleared: false` when cache invalidation is incomplete. Do not interpret that as a fully successful cache reset.

**Authorization Error Codes:**
- `401 Unauthorized`: Missing or invalid API key in multi-tenant mode, or single-tenant mode without `ENVIRONMENT=development` and `ALLOW_ANONYMOUS=true`.
- `403 Forbidden`: Caller lacks `tenant_admin` / `system_admin` role or `delete_documents` permission for the target tenant, or attempted a cross-tenant / global reset without `system_admin`.

---

## 4. Standard Error Response Format

When an API error occurs, FastAPI normally returns a JSON object with a `detail` field (a string for ordinary HTTP errors; a list for validation errors). Specialized middleware can add fields:

```json
{
  "detail": "Descriptive error message"
}
```

### Common HTTP Status Codes
| Code | Reason | Cause |
|:---|:---|:---|
| `400` | Bad Request | Empty file, empty text, or malformed URL scheme. |
| `413` | Request Entity Too Large | Uploaded file or text content exceeds size limits. |
| `415` | Unsupported Media Type | File extension is not in `allowed_file_types`. |
| `422` | Unprocessable Entity | Pydantic schema validation failure. |
| `429` | Too Many Requests | Rate limit threshold exceeded. Check `Retry-After`. |
| `500` | Internal Server Error | Unhandled server error or vector store search failure. |
| `503` | Service Unavailable | Required dependency/storage or PostgreSQL authentication authority unavailable, or admission exhausted. |
| `504` | Gateway Timeout | Managed query or document processing deadline exceeded. |

### Compatibility notes

The seven original routes remain available; `/health/live` is additive. The generated OpenAPI describes request/response shapes but does not enumerate every runtime status or authentication alternative; consult the authorization and error contracts above. The managed v2 reference is authenticated, single-owner Linux PostgreSQL/FAISS, with optional Redis. Multiple workers for a tenant dataset and Chroma are not supported in that reference. See the Phase 7 support matrix and recovery runbooks for migration and rollback.
