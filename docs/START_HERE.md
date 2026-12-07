# Start here: TenantRAG

## Who this is for

SaaS backend developers needing tenant-scoped document retrieval, especially English and Persian text.

## Three practical use cases

1. Build a help-center search service where each tenant owns a separate knowledge base.
2. Compare keyword and vector retrieval for Persian and English questions.
3. Invalidate a tenant's cached answers after adding or removing documents.

## First experience

Use the [source installation and tenant provisioning guide](../README.md#quickstart-source-checkout). In the configured checkout, run `python scripts/verification/run_rag_eval.py` for the deterministic offline regression gate. It needs the project's installed dependencies, but no external LLM credentials or model downloads. Do not confuse the synthetic evaluation corpus with customer data.

## Where it fits

Use a general retrieval pipeline library for arbitrary pipeline composition; consider TenantRAG when the tenant API/storage boundary is central. On the included held-out corpus, BM25 and hybrid + reranking have identical Recall@5 and citation F1, with BM25 faster. No cross-project performance comparison has been executed.

| Reference project | Scope stated in its documentation |
| --- | --- |
| [Haystack](https://docs.haystack.deepset.ai/docs/documentjoiner) | Composable retrieval pipelines, including hybrid retrieval |
| [TenantRAG](../README.md) | Tenant-scoped API and semantic cache with an English/Persian evaluation corpus |

Documentation-based comparison, reviewed 2026-12-07; no comparative latency, quality or security tests were run.

## Inspectable evidence

[Evaluation report](reviews/tenant-rag-hardening/rag-evaluation-report.md), [corpus documentation](../evals/README.md), [isolation tests](../tests/integration/test_multi_tenant_isolation.py).

## Feedback

[Report installation friction or a reproducible issue](https://github.com/dibbed/tenant-rag/issues/new/choose). Include OS, version, minimal reproduction and expected versus actual behavior. Never include API keys, personal data or production backups.
