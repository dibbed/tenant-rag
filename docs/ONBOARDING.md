# End-to-End Developer & Operator Onboarding (`EN`)

This guide walks from a fresh Python 3.11/3.12 environment to a running multi-tenant TenantRAG API backed by PostgreSQL Row-Level Security (RLS), FAISS vector partitioning, and Redis caching/rate limiting, followed by clean teardown.

> **Release note:** [TenantRAG 1.0.0](https://pypi.org/project/tenant-rag/1.0.0/) is published. A fresh Windows Python 3.12.8 environment installed it from PyPI, passed dependency checks and both CLI help checks. For the full PostgreSQL/Alembic workflow below, use the source checkout. See the [Publishing Guide](PUBLISHING.md).

> **Phase 7 upgrade scope:** 1.0.0 remains the stable published release; [2.0.0b2](https://pypi.org/project/tenant-rag/2.0.0b2/) is a published prerelease. The recovery changes in the current source candidate are not in those immutable distributions. Actual published 1.0.0 and b1 upgrades have been qualified in isolated PostgreSQL 17/FAISS fixtures. Use a matching source checkout for Alembic (do not assume migrations are inside the wheel). Stop the sole owner, preserve exact prior package/config and an immutable verified snapshot, restore into a fresh isolated database/root, run the migration and verify RLS, auth, vector identity, citations and readiness before switching. Never downgrade in place.

See [migration qualification](releases/phase7/MIGRATION_QUALIFICATION.md), [encrypted recovery](releases/phase7/RECOVERY_RUNBOOK.md), [activation](releases/phase7/RECOVERY_ACTIVATION_QUALIFICATION.md) and [pending-mutation reconciliation](releases/phase7/PENDING_MUTATION_RECOVERY.md). The reference maintenance lane is whole-deployment Linux local PostgreSQL 17 + FAISS. Qdrant/tenant-only restore and native Windows recovery are not certified. Back up authorized original sources and provision encryption keys separately. No production service or stable-v2 certification follows from synthetic fixtures.

---

## 1. Prerequisites

- **Python:** 3.11.5 through 3.12 (`python --version`)
- **PostgreSQL 17** (required for multi-tenant metadata persistence & RLS enforcement)
- **Redis 6/7+** (optional; recommended for shared rate limiting and distributed L2 cache)
- **Provider API key** (for live LLM generation: OpenAI, OpenRouter, or Anthropic) **or** use the built-in `--mode offline` deterministic evaluation/demo mode without external LLM calls.

---

## 2. Environment Setup & Installation

```bash
git clone https://github.com/dibbed/tenant-rag.git
cd tenant-rag

# Recommended reproducible environment with uv:
python -m pip install "uv==0.13.14"
uv sync --frozen --extra vectorstores --extra dev --extra test

# Or standard venv + pip:
python -m venv .venv
source .venv/bin/activate        # Windows PowerShell: .\.venv\Scripts\Activate.ps1
pip install -e ".[vectorstores]"
```

Generate a starter configuration file (works inside the repository or from any external working directory using the packaged template):

```bash
ragbot-setup --template example
```

Edit `.env` to set safe runtime values (never commit real secrets):

```env
ENVIRONMENT=production
HOST=127.0.0.1
PORT=8000

MULTI_TENANT_ENABLED=true
MULTI_TENANT_MAX_CACHED_TENANT_STORES=64

# Runtime PostgreSQL role (non-owner, NOBYPASSRLS)
DATABASE_URL=postgresql+asyncpg://tenantrag_app:<runtime_password>@127.0.0.1:5432/tenantrag

# Optional shared Redis for caching and distributed sliding-window rate limits
ENABLE_REDIS=true
REDIS_URL=redis://127.0.0.1:6379/0
SECURITY_RATE_LIMIT_STORAGE_URL=redis://127.0.0.1:6379/1

VECTOR_DB=faiss
VECTOR_STORE_DEFAULT_STORE=faiss

# LLM & Embeddings (replace placeholders before live queries)
LLM_PROVIDER=openai
LLM_MODEL=gpt-4o-mini
OPENAI_API_KEY=<your_provider_api_key>
```

> **Local single-tenant smoke option:** When testing without `MULTI_TENANT_ENABLED=true`, anonymous access is denied (`401`) unless you explicitly opt in for local development via `ENVIRONMENT=development` and `ALLOW_ANONYMOUS=true`. In multi-tenant mode, `ALLOW_ANONYMOUS` is ignored and valid credentials are always required.

---

## 3. PostgreSQL Provisioning, Migrations & Runtime Role

TenantRAG separates the **migration owner** (runs `alembic upgrade head`) from the **runtime role** (`tenantrag_app` with `NOSUPERUSER`, `NOBYPASSRLS`, `NOINHERIT`):

Run these provisioning commands as a database administrator. Grant the custom parameter only to the migration owner, not the runtime role. Preserve function ACLs during logical restore.

```sql
CREATE ROLE tenantrag_owner LOGIN PASSWORD '<owner_password>' NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
GRANT SET ON PARAMETER "app.is_system_admin" TO tenantrag_owner;
CREATE DATABASE tenantrag OWNER tenantrag_owner;

\c tenantrag

CREATE ROLE tenantrag_app
    LOGIN
    PASSWORD '<runtime_password>'
    NOSUPERUSER
    NOCREATEDB
    NOCREATEROLE
    NOINHERIT
    NOBYPASSRLS;
```

Run Alembic migrations as the migration owner:

```bash
DATABASE_URL="postgresql+asyncpg://tenantrag_owner:<owner_password>@127.0.0.1:5432/tenantrag" \
  python -m alembic upgrade head
```

Grant least-privilege runtime access to `tenantrag_app` (see [PostgreSQL Multi-Tenancy Reference](features/postgresql-multitenancy/README.md) for the exact SQL grants, including `EXECUTE` on the five narrow `SECURITY DEFINER` bootstrap/cleanup functions):

```sql
GRANT CONNECT ON DATABASE tenantrag TO tenantrag_app;
GRANT USAGE ON SCHEMA public TO tenantrag_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO tenantrag_app;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO tenantrag_app;
GRANT EXECUTE ON FUNCTION public.lookup_api_key_auth(text) TO tenantrag_app;
GRANT EXECUTE ON FUNCTION public.lookup_session_auth(text) TO tenantrag_app;
GRANT EXECUTE ON FUNCTION public.list_tenant_ids_admin(boolean) TO tenantrag_app;
GRANT EXECUTE ON FUNCTION public.deactivate_expired_api_keys_admin(timestamptz) TO tenantrag_app;
GRANT EXECUTE ON FUNCTION public.delete_expired_sessions_admin(timestamptz) TO tenantrag_app;
```

Verify schema & RLS invariants against a disposable verification database before deployment:

```bash
TEST_DATABASE_URL="postgresql+asyncpg://tenantrag_owner:<owner_password>@127.0.0.1:5432/tenantrag_test" \
  python scripts/verification/run_postgres_checks.py
```

---

## 4. Two-Tenant Walkthrough (CLI + HTTP API)

### Option A: Automated Self-Contained Demo (No External Secrets Required)

Run the end-to-end two-tenant verification workflow in offline mode (uses deterministic bilingual embeddings, real FAISS tenant partitioning, real `SemanticCache`, `TenantAuth` scrypt keys, and FastAPI HTTP routes):

```bash
python examples/two_tenant_demo.py --mode offline
```

To execute the same HTTP workflow against real PostgreSQL RLS persistence (using unique synthetic tenant IDs that are cleaned up automatically in `finally`):

```bash
python examples/two_tenant_demo.py --mode offline \
  --database-url "postgresql+asyncpg://tenantrag_owner:<owner_password>@127.0.0.1:5432/tenantrag"
```

### Option B: Manual CLI + Live HTTP Server

1. **Create two tenants and API keys:**

   ```bash
   tenantrag tenant create --tenant-id tenant_alpha --name "Alpha Corp" --tier free --plan trial
   tenantrag tenant create --tenant-id tenant_beta  --name "Beta Inc"  --tier free --plan trial

   # Store the returned rgb_<key_id>_<secret> immediately; only its salted scrypt hash is saved.
   tenantrag tenant create-api-key --tenant-id tenant_alpha --name "alpha-ops"
   tenantrag tenant create-api-key --tenant-id tenant_beta  --name "beta-ops"
   ```

2. **Start the API server** (with `DATABASE_URL` pointing to `tenantrag_app`):

   ```bash
   uvicorn ragbot.api.app:app --host 127.0.0.1 --port 8000
   ```

3. **Check health (`200 OK`):**

   ```bash
   curl -s http://127.0.0.1:8000/health
   ```

4. **Ingest distinct tenant-scoped documents (`POST /api/v1/documents/text`):**

   ```bash
   curl -s -X POST http://127.0.0.1:8000/api/v1/documents/text \
     -H "Content-Type: application/json" \
     -H "X-API-Key: <alpha_api_key>" \
     -d '{"title": "alpha_sla", "text": "Alpha guarantees 99.95% uptime and routes alerts to noc-alpha@example.invalid."}'

   curl -s -X POST http://127.0.0.1:8000/api/v1/documents/text \
     -H "Content-Type: application/json" \
     -H "X-API-Key: <beta_api_key>" \
     -d '{"title": "beta_sla", "text": "Beta guarantees 99.50% uptime and routes alerts to ops-beta@example.invalid."}'
   ```

5. **Query twice as Tenant Alpha (miss, then SemanticCache hit) and once as Tenant Beta:**

   ```bash
   curl -s -X POST http://127.0.0.1:8000/api/v1/query \
     -H "Content-Type: application/json" \
     -H "X-API-Key: <alpha_api_key>" \
     -d '{"question": "What is our SLA uptime target?", "top_k": 4}'

   # Repeat to observe cached response metadata (metadata.cached = true when confidence > 0.7)
   curl -s -X POST http://127.0.0.1:8000/api/v1/query \
     -H "Content-Type: application/json" \
     -H "X-API-Key: <alpha_api_key>" \
     -d '{"question": "What is our SLA uptime target?", "top_k": 4}'

   # Tenant Beta receives only Beta citations
   curl -s -X POST http://127.0.0.1:8000/api/v1/query \
     -H "Content-Type: application/json" \
     -H "X-API-Key: <beta_api_key>" \
     -d '{"question": "What is our SLA uptime target?", "top_k": 4}'
   ```

6. **Verify cross-tenant access fails (`403 Forbidden`):**

   ```bash
   curl -i -X POST http://127.0.0.1:8000/api/v1/query \
     -H "Content-Type: application/json" \
     -H "X-API-Key: <alpha_api_key>" \
     -H "X-Tenant-ID: tenant_beta" \
     -d '{"question": "What is our SLA uptime target?"}'
   ```

7. **Reset Tenant Alpha's store (`200 OK`) without affecting Tenant Beta:**
   Requires `admin` role + `delete_documents` permission (or `super_admin` with `X-Tenant-ID`), and an empty POST body:

   ```bash
   curl -s -X POST http://127.0.0.1:8000/api/v1/documents/reset \
     -H "X-API-Key: <alpha_admin_key>"
   ```

8. **Revoke an API key immediately (`401 Unauthorized` on next request):**

   ```bash
   tenantrag tenant list-api-keys --tenant-id tenant_alpha
   tenantrag tenant revoke-api-key --tenant-id tenant_alpha --key-id <key_id>
   ```

---

## 5. Verification & Teardown

Run targeted local checks or clean up disposable test artifacts:

```bash
# Reproducible RAG evaluation & static security scans
python scripts/verification/run_rag_eval.py
python scripts/verification/secret_scan.py

# Clean up disposable local test database when finished
dropdb --if-exists tenantrag_test
```

For full HTTP schemas, see [API Reference](API.md); for security boundaries and troubleshooting common status codes (`401`, `403`, `413`, `429`, `503`), see [SECURITY.md](../SECURITY.md) and [Edge Protection](features/edge-protection/README.md).
