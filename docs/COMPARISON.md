# Architectural & Capability Comparison (`docs/COMPARISON.md`)

This document compares **TenantRAG** (pinning the hardened `main` codebase using `fastapi==0.141.1`, `sqlalchemy==2.0.31`, `alembic==1.13.2`, `faiss-cpu==1.12.0`, `redis==5.0.7`, and optional `chromadb==1.5.9` / `qdrant-client==1.19.1`) against common alternative approaches for building multi-tenant RAG backends.

> **Verification boundary:** Facts describing **TenantRAG** in this document come directly from verified source files, CI gates, PostgreSQL 17 tests, offline bilingual RAG evaluations (`scripts/verification/run_rag_eval.py`), and matched performance runs (`docs/reviews/tenant-rag-hardening/performance-report.md`). Descriptions of alternative stacks reflect architectural design patterns rather than live head-to-head throughput or accuracy benchmarks; where external live benchmarks were not executed, this is stated explicitly.

---

## 1. Comparison Matrix

| Dimension | TenantRAG (`main`) | DIY FastAPI + Metadata-Filtered Vector Store | Generic RAG Toolkits (LangChain / LlamaIndex core chains) | External Vector-Only SaaS / Standalone Qdrant/Chroma |
|---|---|---|---|---|
| **Primary Tenant Isolation** | Defense-in-depth: credential-bound principal (`X-API-Key` scrypt / SHA-256 session), PostgreSQL 17 Forced RLS + `NOBYPASSRLS` role, per-tenant vector store partition, `_tenant_index` semantic cache. | Application-supplied `WHERE tenant_id = ?` or vector payload filter (`filter={"tenant_id": ...}`). | Bring-your-own auth/tenancy; chains operate on supplied retriever instances. | Native namespaces/collections or payload filters, but no relational tenant/user/key control plane. |
| **Privilege Escalation Resistance** | Role strictly separated from key permissions (`UserRole.SUPER_ADMIN` only for cross-tenant); `403` on cross-tenant `X-Tenant-ID`. | Dependent on custom FastAPI middleware discipline on every endpoint. | Out of scope of core retrieval libraries. | Handled outside the vector store in custom API gateway code. |
| **Semantic Cache Isolation & Freshness** | Per-tenant `_tenant_index`, hashed tenant+model+fact key, synchronous expiry & invalidation on ingest/reset. | Rarely included by default; naive cosine caches risk cross-tenant reply leakage. | Usually process-local or flat key-value caches without tenant-aware fact versioning. | Vector DB alone provides search, not end-to-end LLM answer caching. |
| **Edge Hardening** | Included: `TrustedProxyMiddleware` allowlist, strict CORS origins, sliding-window `RateLimitMiddleware` (local or Redis), `BodySizeLimitMiddleware` (`HTTP 413`), SSRF fetch guards. | Must be assembled and maintained manually across Starlette/FastAPI middlewares. | Not provided; toolkit-level components focus on prompts/retrievers. | Managed endpoints rate-limit vector calls, not tenant document uploads, SSRF URL loaders, or LLM spend. |
| **Bilingual (EN/FA) Retrieval & Offline Eval** | ZWNJ/diacritic normalization, light bilingual stemming, hybrid BM25 + dense + optional CrossEncoder, CI regression gate with unanswerable abstention + prompt-injection cases. | Custom text normalization and evaluation harness required. | Broad ecosystem integrations; bilingual normalization and CI abstention gates must be authored separately. | Focuses on dense/hybrid vector matching rather than bilingual token normalization or QA abstention. |
| **Horizontal Multi-Pod Vector Scaling** | **Tradeoff:** Default `FAISSStore` writes tenant partitions to local/shared filesystem; horizontal stateless multi-pod scaling requires shared storage or `qdrant` backend (`--extra vectorstores`). | Single shared remote DB (e.g., `pgvector` or remote Qdrant) scales across stateless pods out of the box. | Delegates storage scaling to the configured remote vector DB connector. | Purpose-built distributed sharding and replication (especially managed Qdrant/cluster setups). |
| **Admin Dashboard / SSO Portal** | **Omitted by design:** API-first + CLI (`tenantrag`) + OpenAPI docs; no bundled browser admin UI or OIDC/SAML enterprise login portal. | Requires custom admin frontend or external IAM integration. | Not included in core library; companion commercial tooling sold separately. | Typically ships managed cloud console/RBAC for DB ops, not tenant end-user portals. |

---

## 2. When to Choose TenantRAG vs Alternatives

### Choose TenantRAG when:

- You want an **API-first FastAPI backend** with **enforced multi-tenant control plane** (PostgreSQL Forced RLS, salted scrypt API keys, immediate multi-worker revocation, quota accounting, audit records) already wired into document ingestion, querying, caching, and reset endpoints.
- You serve **bilingual English/Persian (FA)** or mixed-script corpora needing ZWNJ handling, offline reproducible evaluation (`run_rag_eval.py`), and prompt-injection / unanswerable-query abstention baselines.
- You require **verifiable CI gates** (secret scanning, lockfile parity, isolated `pip-audit`, CycloneDX SBOM, Hypothesis invariants, security manifest enforcement with 0 allowed skips).

### Choose a shared Postgres+pgvector or distributed Qdrant-first stack directly when:

- Your fleet scales to **dozens of stateless horizontal API replicas sharing high-write live indices** without shared NFS/EFS volumes, making local per-tenant FAISS directories operationally awkward (note: TenantRAG itself supports `qdrant` via `[vectorstores]` for externalized vector storage, though per-tenant FAISS remains its zero-external-vector-DB default).
- You need a turnkey enterprise browser UI, OIDC/SAML SSO directory sync, or hosted multi-region SaaS replication out of the box without building a frontend consumer over the TenantRAG REST API.

---

## 3. Non-Comparable / Unmeasured Areas (Explicit Disclosure)

To avoid unsubstantiated marketing claims:

- **No head-to-head external latency/recall benchmarks** were run against LangChain, LlamaIndex, Haystack, or `pgvector` under identical corpora in this repository. Measured TenantRAG numbers (`320.79 ms` cold CLI import, `0.1841 ms` mean 1,000-tenant semantic cache lookup, `<= 64` resident tenant stores, deterministic offline retrieval metrics) reflect **TenantRAG's own before/after telemetry** documented in [Performance Report](reviews/tenant-rag-hardening/performance-report.md) and [RAG Evaluation Report](reviews/tenant-rag-hardening/rag-evaluation-report.md).
- **Live upstream LLM throughput/quality** depends directly on the operator's chosen provider (`OpenAI`, `Anthropic`, `OpenRouter`, `Ollama`, or `HuggingFace`) and is not benchmarked globally here.
