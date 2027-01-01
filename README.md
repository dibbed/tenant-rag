# TenantRAG

**Build tenant-scoped document search for SaaS applications, with English/Persian hybrid retrieval and reproducible offline evaluation.**

[![Verification Pipeline](https://github.com/dibbed/tenant-rag/actions/workflows/ci.yml/badge.svg)](https://github.com/dibbed/tenant-rag/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/tenant-rag.svg)](https://pypi.org/project/tenant-rag/)
[![Python](https://img.shields.io/badge/Python-3.11.5%2B%20%7C%203.12-blue.svg)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.141+-009688.svg)](https://fastapi.tiangolo.com/)
[![License](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

**Published:** [TenantRAG 1.0.0](https://pypi.org/project/tenant-rag/1.0.0/) · [release and verified artifacts](https://github.com/dibbed/tenant-rag/releases/tag/v1.0.0). Install the package with `pip install tenant-rag==1.0.0`; use the source checkout for the [PostgreSQL/Alembic deployment workflow](docs/ONBOARDING.md).

**2.0.0b2 security/compatibility beta:** pre-release for local evaluation, not a production or stable-release recommendation. Use synthetic data, default FAISS and one worker/owner per dataset. Chroma is excluded from all shipped install profiles. Qdrant server, optional OCR and non-reference providers remain conditional or experimental; successful dependency audits do not certify their runtime behavior. Migration/recovery, concurrency, real-model RAG and soak gates are still pending. Legacy retrieval defaults and the separate research NO-GO are unchanged. Read [beta scope and migration](docs/PUBLISHING.md#20-beta-scope).

TenantRAG is an API-first Python microservice providing Retrieval-Augmented Generation (RAG) designed specifically for multi-tenant SaaS architectures. It provides directory-partitioned vector stores per tenant, tenant-scoped semantic caching, API keys stored as salted scrypt hashes, and native support for local and cloud LLMs.

> [!NOTE]
> **مستندات فارسی**: مستندات کامل به زبان فارسی در فایل [README.fa.md](README.fa.md) در دسترس است.

---

![TenantRAG overview card](docs/media/social-preview.png)

## What makes this useful?

- Route each request into its tenant's vector store and semantic cache; use hashed API keys.
- Combine BM25 and dense retrieval with bilingual normalization, legacy rank/score fusion and optional reranking.
- Reproduce the [160-query offline evaluation](docs/reviews/tenant-rag-hardening/rag-evaluation-report.md) and inspect [the corpus](evals/README.md).

| Held-out strategy (60 queries) | Recall@5 | Citation F1 | Reported p95 (ms) |
| --- | ---: | ---: | ---: |
| BM25 | 0.9851 | 0.8761 | 1.496 |
| Dense | 0.8958 | 0.8261 | 4.541 |
| Hybrid | 0.9851 | 0.8761 | 5.237 |
| Hybrid + reranking | 0.9851 | 0.8761 | 13.395 |

These are reported results on the versioned held-out split using a deterministic feature-hashing embedder and offline scoring. They are not live-model quality, production latency or an independent benchmark. BM25 is competitive on this corpus; more components do not automatically improve all metrics. [Methodology and known gaps](docs/reviews/tenant-rag-hardening/rag-evaluation-report.md).

**Phase 6 exploratory research:** [Final scoped acceptance](docs/research/retrieval-optimization/FINAL_PHASE6_ACCEPTANCE.md). RRF and linear fusion are validated opt-ins; the legacy strategy remains the default. No independent human gold or untouched final holdout is claimed.

## Quickstart (source checkout)

### 1. Installation & Setup

Supported Python: 3.11.5 through 3.12. Python 3.10 is no longer supported because security-fixed dependency releases require newer Python. See [publishing instructions](docs/PUBLISHING.md).

```bash
# Clone repository
git clone https://github.com/dibbed/tenant-rag.git
cd tenant-rag

# Create virtual environment and install the locked production dependencies
python -m venv venv
# On Windows: .\venv\Scripts\Activate.ps1 | On Linux/macOS: source venv/bin/activate
pip install -r requirements.txt
pip install -e . --no-deps
# requirements.txt is generated from the committed uv.lock. Do not edit it by hand.

# Configure environment
cp env.example .env
# Note: MULTI_TENANT_ENABLED=true in .env activates tenant partitioning and API key authentication.
# When disabled, API requests are rejected with HTTP 401 unless ENVIRONMENT=development and ALLOW_ANONYMOUS=true (insecure, local development only).
```

### 2. Start the Server

```bash
python main.py
# Server starts at http://localhost:8000
# Interactive OpenAPI Docs: http://localhost:8000/docs
```

### 3. Provision Tenant & API Key (CLI)

```bash
# Create tenant
tenantrag tenant create --tenant-id acme_corp --name "Acme Corporation"

# Issue an API key (stored as a salted scrypt hash; the key is shown once)
tenantrag tenant create-key --tenant-id acme_corp --name "backend_api"
# The printed key has the format rgb_<key_id>_<secret>, for example rgb_9f8a2b3c4d5e6f708192a3b4c5d6e7f8_EXAMPLE-SECRET-DO-NOT-USE-0000000000000
```

### 4. Ingest a Document (cURL)

```bash
curl -X POST "http://localhost:8000/api/v1/documents/text" \
  -H "X-Tenant-ID: acme_corp" \
  -H "X-API-Key: rgb_9f8a2b3c4d5e6f708192a3b4c5d6e7f8_EXAMPLE-SECRET-DO-NOT-USE-0000000000000" \
  -H "Content-Type: application/json" \
  -d '{
    "text": "Acme employees can expense home office equipment up to $500 annually.",
    "title": "expense_policy_2026"
  }'
```

### 5. Query with Grounded Citations (cURL)

```bash
curl -X POST "http://localhost:8000/api/v1/query" \
  -H "X-Tenant-ID: acme_corp" \
  -H "X-API-Key: rgb_9f8a2b3c4d5e6f708192a3b4c5d6e7f8_EXAMPLE-SECRET-DO-NOT-USE-0000000000000" \
  -H "Content-Type: application/json" \
  -d '{
    "question": "What is the annual home office equipment budget?",
    "language": "en"
  }'
```

**Response:**
```json
{
  "answer": "Acme employees are eligible to expense home office equipment up to $500 annually.",
  "sources": ["expense_policy_2026"],
  "confidence_score": 0.95,
  "processing_time": 0.38,
  "language": "en"
}
```

---

## 🏢 Multi-Tenancy Architecture

Unlike shared vector spaces that rely solely on metadata filters, TenantRAG enforces **siloed storage partitioning**:

```
Client Request (X-Tenant-ID: acme_corp, X-API-Key: rgb_...)
       │
       ▼
┌────────────────────────────────────────────────────────┐
│ FastAPI Gateway (Authentication & Tenant Boundary)     │
└───────────────────────────┬────────────────────────────┘
                            │
              ┌─────────────┴─────────────┐
              ▼                           ▼
    ┌──────────────────┐        ┌──────────────────┐
    │ Tenant A: Acme   │        │ Tenant B: Beta   │
    ├──────────────────┤        ├──────────────────┤
    │ • Cache A        │        │ • Cache B        │
    │ • Vector Store A │        │ • Vector Store B │
    │   data/vector_   │        │   data/vector_   │
    │   stores/acme/   │        │   stores/beta/   │
    └──────────────────┘        └──────────────────┘
```

- **Storage Partitioning:** Index files are written to dedicated tenant directories (`data/vector_stores/<tenant_id>/`). Tenant A cannot search, view, or overwrite Tenant B's vectors.
- **Tenant-Scoped Semantic Cache:** Cached query embeddings are keyed by tenant ID. Lookups evaluate cosine similarity only within the authenticated tenant's partition.
- **Authentication Separation:** Identity resolution (`X-API-Key`) is decoupled from routing (`X-Tenant-ID`). Requests attempting to access another tenant's data return `HTTP 403 Forbidden`.
- *Note:* Tenant isolation is enforced via filesystem partitioning and query filtering; it does not encrypt data at rest on disk. See [SECURITY.md](SECURITY.md).

---

## 🏛️ System Architecture

```mermaid
flowchart TD
    Client["Client Applications<br/>(SaaS Backends, Webhooks, Microservices)"]

    subgraph Transport ["1. HTTP Transport & Security Layer (FastAPI)"]
        RL["Rate Limiter<br/>(per principal or client address, HTTP 429)"]
        BodyLimit["Request Size Limit<br/>(HTTP 413)"]
        Proxy["Trusted Proxy Resolver<br/>(client address)"]
        CORS["CORS Origin Allowlist<br/>(no origin by default)"]
        AuthResolver["Identity Resolver<br/>(X-API-Key / Bearer Token)"]
        TenantBoundary["Tenant Authorization Boundary<br/>(X-Tenant-ID Matching & Status)"]
        APIRouter["FastAPI REST Router (/api/v1)"]
    end

    subgraph ServiceLayer ["2. Orchestration & Core Services"]
        IntService["IntegrationService<br/>(Lifespan Engine)"]
        RAGService["RAGService<br/>(Ingest, Query, Reset)"]
        TenantMgr["TenantManager & TenantAuth<br/>(PostgreSQL RLS, Async SQLAlchemy & scrypt)"]
        PluginMgr["PluginManager<br/>(In-Process Lifecycle Hooks)"]
    end

    subgraph CacheSystem ["3. Multi-Tier Caching"]
        SemanticCache["SemanticCache<br/>(Tenant-Partitioned Cosine Matching)"]
        L1Cache["L1 Memory Cache"]
        L2Cache["L2 Redis Cache (Optional)"]
    end

    subgraph RAGCore ["4. Core RAG Pipeline"]
        Loaders["Loaders<br/>(PDF, DOCX, XLSX, PPTX, HTML, Markdown, OCR)"]
        Chunkers["Chunkers<br/>(Token, Semantic, Hierarchical, Adaptive)"]
        Embedders["Embedders<br/>(SentenceTransformers, OpenAI)"]
        Stores["Vector Stores<br/>(FAISS async_lock, conditional Qdrant)"]
        QAChain["QAChain<br/>(Grounded Prompting & Citations)"]
    end

    subgraph Providers ["5. Inference Providers"]
        OpenAI["OpenAI (GPT-4o, GPT-3.5)"]
        Claude["Anthropic Claude"]
        OpenRouter["OpenRouter (Hosted Models)"]
        Ollama["Ollama (Local Models)"]
        HFLocal["HuggingFace Local (CPU/GPU)"]
    end

    Client --> Proxy --> CORS --> RL --> BodyLimit --> AuthResolver --> TenantBoundary --> APIRouter
    APIRouter --> IntService
    APIRouter --> RAGService

    RAGService <--> PluginMgr
    RAGService <--> TenantMgr
    RAGService <--> SemanticCache

    RAGService --> Loaders --> Chunkers --> Embedders --> Stores
    RAGService --> Stores --> QAChain --> Providers
    SemanticCache --> L1Cache
    SemanticCache --> L2Cache
```

---

## ✨ Verified Capabilities

1. **Multi-Tenant by Design:** PostgreSQL is the authoritative store for tenant metadata, users, API keys, sessions, quotas, usage, and audit records. PostgreSQL RLS enforces tenant row boundaries, while vector indices and semantic caches remain partitioned per tenant.
2. **Headless FastAPI Microservice:** Designed as a standalone REST API microservice rather than a full visual AI application platform. Standard JSON schemas, automated Pydantic validation, and interactive OpenAPI documentation.
3. **Tenant-Scoped Semantic Cache:** Reuses responses for semantically similar queries by computing embedding cosine similarity within the caller's tenant partition.
4. **Vector Store Backends:** Modular vector storage with **FAISS** (class-level async locks) and conditionally supported **Qdrant**. Chroma is excluded in the unreleased Phase 7 candidate.
5. **LLM Provider Flexibility:** Connect to **OpenAI**, **Anthropic Claude**, **OpenRouter**, **Ollama** (offline local models), or **HuggingFace Local**.
6. **Salted scrypt API Key Hashing:** Keys (`rgb_<key_id>_<secret>`) are stored only as salted scrypt hashes and looked up by key id. Verification is constant-time (`hmac.compare_digest`). Legacy SHA-256 keys are rejected (see [SECURITY.md](SECURITY.md)).
7. **Transactional Multi-Worker Metadata:** PostgreSQL transactions and atomic quota/usage updates provide cross-worker consistency for tenant metadata, API-key revocation, and sessions. `FAISSVectorStore` still uses class-level `asyncio.Lock()` to protect local file operations when FAISS is selected.
8. **Failure-Isolated Plugins:** In-process plugin architecture supporting lifecycle hooks (`PRE/POST_QUERY`, `PRE/POST_DOCUMENT_INGEST`, `PRE/POST_RESPONSE`). Exceptions in plugins are caught and logged without aborting client requests.
9. **Bilingual English & Persian Support:** Out-of-the-box support for Persian punctuation marks (`؟`, `؛`, `،`), numeral conversion, localized QA prompt templates, and `fas+eng` OCR defaults.
10. **Administrative CLI (`tenantrag`):** Command-line tool for tenant provisioning, key lifecycle, store migration, and benchmarking.

---

## 📡 REST API Reference

| Method | Endpoint | Description | Auth Required |
|:---|:---|:---|:---|
| `GET` | `/health` / `/api/v1/health` | System health check and component status | No |
| `POST` | `/api/v1/query` | Ask questions with grounded source citations | Yes (`X-API-Key`, `X-Tenant-ID`) |
| `POST` | `/api/v1/documents/text` | Ingest raw text directly into tenant index | Yes (`X-API-Key`, `X-Tenant-ID`) |
| `POST` | `/api/v1/documents/upload` | Upload and ingest document files (PDF, DOCX, XLSX, etc.) | Yes (`X-API-Key`, `X-Tenant-ID`) |
| `POST` | `/api/v1/documents/url` | Ingest web content from a remote URL | Yes (`X-API-Key`, `X-Tenant-ID`) |
| `POST` | `/api/v1/documents/reset` | Clear stored vectors and flush tenant cache (empty body) | Yes (`super_admin`, own-tenant `admin`, or `delete_documents`) |

Interactive documentation is available when the server is running:
- **Swagger UI:** [http://localhost:8000/docs](http://localhost:8000/docs)
- **ReDoc:** [http://localhost:8000/redoc](http://localhost:8000/redoc)

---

## 🛠️ Administrative CLI

TenantRAG provides `tenantrag` (aliased to `ragbot-cli` for backward compatibility):

```bash
# View CLI commands
tenantrag --help

# Create a tenant
tenantrag tenant create --tenant-id org_alpha --name "Alpha Organization"

# Issue an API key
tenantrag tenant create-key --tenant-id org_alpha --name "production_key"

# List active keys
tenantrag tenant list-keys --tenant-id org_alpha

# Revoke an API key
tenantrag tenant revoke-key --tenant-id org_alpha --key-id <key_id>

# Ingest local file directly via CLI
tenantrag ingest --file handbook.pdf --tenant-id org_alpha

# Query index directly via CLI
tenantrag query --question "What is the policy?" --tenant-id org_alpha
```

---

## 📊 Reproducible Benchmarks

TenantRAG includes a reproducible end-to-end benchmark suite under `benchmarks/` paired with [performance-report.md](docs/reviews/tenant-rag-hardening/performance-report.md):

```bash
# Run full benchmark suite (cold startup, 1..1000 tenant scaling, ingest, cache, faults, soak, cProfile)
python -m benchmarks.run_benchmarks --output benchmarks/results_latest.json

# Individual micro-benchmarks
python benchmarks/bench_cache.py --iterations 50
python benchmarks/bench_memory.py --chunks 1000
python benchmarks/bench_concurrency.py --concurrency 10 --tenants 3 --ops 10
python benchmarks/bench_ingest.py --backend faiss --chunks 500
```

All benchmark scripts output structured JSON containing system metadata, Python version, duration, and latency percentiles.

---

## 🧪 Testing & Verification

The test suite runs with strict CPU isolation to guarantee deterministic execution without GPU dependencies:

```bash
# Windows (PowerShell):
$env:CUDA_VISIBLE_DEVICES = ""
$env:TORCH_DEVICE = "cpu"
pytest -q

# Linux / macOS:
export CUDA_VISIBLE_DEVICES=""
export TORCH_DEVICE="cpu"
pytest -q
```

Live verification status is published by the [Verification Pipeline](https://github.com/dibbed/tenant-rag/actions/workflows/ci.yml) on every pull request and commit to `main` (Python `3.11` & `3.12` full and security suites, PostgreSQL 17 RLS checks, dependency audit, secret scan, CycloneDX SBOM, Container Build Check, and blocking Ruff, MyPy, Bandit, and RAG evaluation gates). See [execution-log.md](docs/reviews/tenant-rag-hardening/execution-log.md) and [evidence-index.md](docs/reviews/tenant-rag-hardening/evidence-index.md) for audited local & CI run records (tests requiring an unavailable provider or network service are tracked in the skip register; historical Chroma tests are retained as excluded in the Phase 7 candidate). Run the local pipeline with `make verify`. See [docs/features/security-verification-pipeline/README.md](docs/features/security-verification-pipeline/README.md).

---

## 🐳 Docker Deployment

A standalone container setup is provided via `Dockerfile` and `docker-compose.yml`:

```bash
# Build and start container on port 8000
docker compose up --build -d

# Verify health endpoint
curl http://localhost:8000/api/v1/health
```

*Note:* Docker Compose binds to port `8000`. See [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) for production deployment topologies.

---

## 📚 Documentation Index

- 🛡️ [Security & Tenant Boundaries](SECURITY.md)
- 🤝 [Contributing Guidelines](CONTRIBUTING.md)
- 📖 [Architecture Deep-Dive](docs/ARCHITECTURE.md)
- 📡 [REST API Specification](docs/API.md)
- ⚙️ [Configuration Guide](docs/configuration.md)
- 🚀 [Deployment Guide](docs/DEPLOYMENT.md)
- 🗄️ [Vector Stores Reference](docs/VECTOR_STORES.md)
- 📚 [Document Format Loaders](docs/MULTI_FORMAT_SUPPORT.md)
- 💡 [API Usage Examples](docs/EXAMPLES.md)
- ❓ [Frequently Asked Questions (FAQ)](docs/FAQ.md)
- 🇮🇷 [Persian Documentation (راهنمای فارسی)](README.fa.md)
- 📜 [Changelog](CHANGELOG.md)
- 📊 [Performance Report](docs/reviews/tenant-rag-hardening/performance-report.md)
- 🧪 [Bilingual RAG Evaluation Report](docs/reviews/tenant-rag-hardening/rag-evaluation-report.md)
- 📦 [PyPI Publishing Guide](docs/PUBLISHING.md)
- 🧭 [End-to-End Onboarding Guide (`EN`)](docs/ONBOARDING.md)
- 👥 [Two-Tenant Isolation Walkthrough (`examples/two_tenant_demo.py`)](examples/two_tenant_demo.py)
- 🏛️ [Case Study: Tenant Partitioning & PostgreSQL RLS](docs/architecture/tenant-partitioning-rls-case-study.md)
- 📝 [Architecture Decision Records (`docs/adr/`)](docs/adr/README.md)
- ⚖️ [Architecture Comparison (`docs/COMPARISON.md`)](docs/COMPARISON.md)
- 🛡️ [Hardening & Release Readiness Report](docs/reviews/tenant-rag-hardening/final-report.md)
- 🗂️ [Archived Legacy Documents](docs/legacy/README.md)

---


## Maintainer

Maintained by **Ali Khalili (Dibbed / ItsDibbed)**.

- [Official website and profile](https://dibbed.github.io/about/)
- [GitHub profile](https://github.com/dibbed)
- [LinkedIn](https://www.linkedin.com/in/itsdibbed/)
- [Telegram](https://t.me/dibbed)

## 📄 License

MIT License © 2025–2026 TenantRAG Maintainers.


[Start here: use cases, examples and limitations](docs/START_HERE.md)
