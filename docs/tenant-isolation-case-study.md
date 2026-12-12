# Case study: two tenants, one question, different answers

A reproducible, offline walkthrough using the published **TenantRAG 1.0.0** package. This is a maintainer-run synthetic demonstration, not an external security audit, production load test or claim of adoption.

## The problem

Two SaaS customers ask the same question about their service-level agreement. Customer Alpha has a 99.95% uptime target and a 15-minute escalation window; Customer Beta has a 99.50% uptime target and a 60-minute escalation window. Returning the wrong customer’s document or cached answer would violate the application’s intended tenant boundary.

The example uses deliberately synthetic documents and non-deliverable `example.invalid` email addresses. No actual customers, external LLM provider or live service is involved.

## Reproduce the released-package check

Use Python 3.11.5–3.12 and a dedicated directory outside your operational checkout. Do not copy any production `.env` file, keys, or database settings into it. These commands illustrate PowerShell; in a POSIX shell use the corresponding virtual-environment interpreter and environment-variable syntax.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install tenant-rag==1.0.0
.\.venv\Scripts\python.exe -m pip check
New-Item -ItemType Directory -Force examples | Out-Null
Invoke-WebRequest -Uri "https://raw.githubusercontent.com/dibbed/tenant-rag/v1.0.0/examples/two_tenant_demo.py" -OutFile examples\two_tenant_demo.py
# Do not connect this demonstration to a real database.
Remove-Item Env:DATABASE_URL, Env:TEST_DATABASE_URL -ErrorAction SilentlyContinue
$env:HF_HUB_OFFLINE = "1"
$env:TRANSFORMERS_OFFLINE = "1"
$env:ENABLE_REDIS = "false"
$env:ENABLE_ANALYTICS = "false"
$env:ENVIRONMENT = "development"
.\.venv\Scripts\python.exe examples\two_tenant_demo.py --mode offline
```

On Linux/macOS, substitute `.venv/bin/python`; this particular reproduction was performed on Windows. The first dependency installation and tokenizer initialization may need network access for public artifacts. A cold import may take longer than a short timeout. The deterministic QA workflow does not use external inference APIs. For a strict offline environment, prepare and verify dependency/tokenizer caches first.

The demo exercises actual FastAPI routes via in-process ASGI transport, real FAISS partitioning and SemanticCache, real TenantAuth, and an ephemeral tenant directory adapter. It creates temporary vector stores, checks responses using assertions, and cleans up its own synthetic resources. It is not a listening HTTP server or a PostgreSQL RLS demonstration.

## Observed results

Observed 2026-12-09 on Windows, Python 3.12.8, fresh installation of the published 1.0.0 distribution using uv. The dependency check reported 134 compatible installed packages. A first run timed out at 48 seconds; a retry with an 85-second process budget exited successfully. This was not a latency benchmark. The demo ran with an allowlisted child environment excluding provider credentials and database URLs.

| Check | Observed outcome |
| --- | --- |
| Health | HTTP 200 |
| Unauthenticated query | HTTP 401 |
| Alpha/Beta ingestion | One chunk each |
| Alpha citation | alpha_sla_policy only |
| Repeated Alpha question | Cache hit |
| Same question as Beta | beta_sla_policy only |
| Alpha key + Beta tenant query | HTTP 403 |
| Alpha key + Beta tenant reset | HTTP 403 |
| Revoked Alpha key | HTTP 401 |
| Reset Alpha with rotated key | Successful; Alpha sources empty |
| Query Beta after Alpha reset | Beta cache intact; Beta store still returns beta_sla_policy |

[Machine-readable result](tenant-isolation-case-study-result.json). Generated tenant IDs and key prefixes were intentionally omitted; only fixture outcomes are included.

## What this does and does not establish

The tested request flow maintained separate fixture answers and citations, blocked explicitly mismatched tenant credentials, and did not erase Beta’s data when resetting Alpha. The offline directory adapter does not exercise production PostgreSQL RLS, Redis, live LLM generation, adversarial coverage, or production performance. It cannot establish that all attack paths are closed.

For real PostgreSQL and Redis setup, use the [operator onboarding guide](ONBOARDING.md) and [security boundaries](../SECURITY.md), with disposable services first. Never run the reset endpoint against actual customer data just to demonstrate isolation.

[Source demo at v1.0.0](https://github.com/dibbed/tenant-rag/blob/v1.0.0/examples/two_tenant_demo.py) · [Published package](https://pypi.org/project/tenant-rag/1.0.0/) · [Evaluation corpus and methodology](../evals/README.md)
