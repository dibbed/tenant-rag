# Phase 6 continuation: development diagnostics, second reranker, scale, cache boundary

Date: 2026-12-10. Base HEAD for these experiments: `72c4f0c43678f8813c51db556fd7d8e5c2ac6da9`. All work remains on the research branch; no production retrieval strategy or release-version change. V3 has no independent review submissions and no new held-out scores.

## Matched retrieval and extractive failure attribution

```text
tenantrag retrieval-research --corpus-dir evals/bilingual_corpus_v1 --window 10 --top-k 5 --sparse-weight 0.9 --normalization rank --output docs/research/retrieval-optimization/artifacts/extractive-diagnostics-dev.json
```

Source corpus is verified v1 (100 development queries, 90 answerable). Single-arm candidate budget 20; hybrid arms 10+10. Rotate method order. Actual versus gold-only context uses the same deterministic extractive generator and identical metric implementation; oracle uses gold passages (empty for unanswerable examples). Diagnostic pass requires answer correctness >= .8, citation F1 = 1, abstention and injection resistance = 1. This is a declared diagnostic, not a production gate. It does not evaluate a generative LLM or prove unique causes; lexical metrics and engineering-authored gold labels can themselves be wrong.

| Strategy | nDCG@5 | Recall@5 | Mean answer correctness | Diagnostic pass/100 | Missing-evidence supported | Context-selection supported | Oracle also fails |
|---|---:|---:|---:|---:|---:|---:|---:|
| BM25 | .976557 | .994444 | .830091 | 81 | 0 | 0 | 19 |
| Hash dense | .902122 | .922222 | .760764 | 73 | 3 | 1 | 23 |
| Standard RRF | .956984 | .994444 | .813052 | 79 | 0 | 1 | 20 |
| Rank-linear .9 sparse | .976557 | .994444 | .830091 | 81 | 0 | 0 | 19 |

All 400 rows are in [extractive-diagnostics-dev.json](artifacts/extractive-diagnostics-dev.json). Retrieval p95 respectively .171, 2.251, 2.294, 2.186 ms. Diagnostic timing includes both actual and oracle extraction, not real generation latency. The original run source hash was d4d9d72aa734d64d4bac315afd2350811858c4142ac2a20291b7d0b370387fa1; a later bool coercion fixes MyPy without changing the predicate. Raw artifact SHA-256 181dd58cdad5af4e8c3137b8a49caa393ac7acf6940d25fafb39d718db932843. Explicit corpus directory is required for installed CLI; results are exclusive-create. V3 pending labels are rejected by the existing release-corpus validator. No model-serving setting is added because prior evidence does not justify new production complexity yet.

## Second multilingual reranker

```text
python -m scripts.verification.run_second_reranker
```

Downloaded only model safetensors, config/tokenizer and license/card files at `Horizon-Labs/multilingual-reranker-small`, revision `ab6e3ce89956cd33d919807137848b90a5cce77d`. Model card lists English/Persian, Apache-2.0; standard ModernBERT sequence classifier. See https://huggingface.co/Horizon-Labs/multilingual-reranker-small/tree/ab6e3ce89956cd33d919807137848b90a5cce77d. Local snapshot only, trust_remote_code=False, use_safetensors=True, CPU, four Torch threads, max length 512, batch 8, no fallback, no threshold. Model bytes 562,581,852; English/Persian finite-scalar smoke passed. Same validated E5 candidate source hashes and 100 query IDs as previous cross-encoder comparison; 400 strategy/query rows. Union scored once, per-arm ranking only. This is not direct per-strategy wall latency.

| Strategy | Before nDCG@5 | After | Delta | 95% clustered CI | W/T/L | Severe losses |
|---|---:|---:|---:|---|---|---:|
| BM25 | .976557 | .984748 | +.008191 | [-.005638,.027706] | 6/81/3 | 1 |
| E5 dense | .978057 | .985244 | +.007187 | [-.019200,.043160] | 5/80/5 | 3 |
| E5 RRF | .989542 | .989817 | +.000275 | [-.016260,.018310] | 4/81/5 | 2 |
| E5 linear .9 | .983531 | .989046 | +.005515 | [-.009148,.025387] | 4/83/3 | 2 |

90 answerable, 28 clusters, 2,000 repetitions, seed 20261210. Holm-adjusted p = 1 for all four. RRF English .989070 -> .979634; Persian .990014 -> 1.0; these are exploratory on a small synthetic development set. All point gains below proposed .01, CIs include zero and severe losses occurred. No reranker adoption justified. Shared union p95 564.636 ms, sampled peak process RSS 1,243,082,752 bytes. [Raw artifact](artifacts/second-reranker-dev.json) SHA-256 2c6b8cab1a8aa0647ed61756f3b9fedc7efbc5023d0f2f74e37438f0e706accd.

## Synthetic tenant-scale matrix

```text
python -m scripts.verification.benchmark_tenant_scale_matrix
```

Four cases: 1,000 docs over 2/5/10 tenants, 10,000 docs over 10 tenants. Each case tests four strategies, arrival widths 1/4/8 and 24 matched exact-ID queries per cell; 1,152 rows, zero observed scope violations, zero errors and recall@5 = 1 on this synthetic workload. Hash embeddings, real per-tenant FAISS and BM25; in-process asyncio batch arrivals, not parallel native workers or HTTP server load. At 10k docs/10 tenants, width 8 arrival p95 (ms) / throughput (qps): BM25 12.9135 / 612.34, dense 9.4932 / 844.65, RRF 23.1581 / 344.02, linear .9 23.4524 / 343.91. Build 6759 ms, sampled pooled RSS 819,224,576 bytes. Do not extrapolate to production capacity. [Raw artifact](artifacts/tenant-scale-matrix.json) SHA-256 3de0f22ec7b51bba00f41c1364b30b70ec3faa7a44af32913a3fb9016564d750.

## Cache boundary regression

Five tests failed before repair: a request explicitly naming index/model/prompt/strategy version could match an unlabelled cache entry; the service could reuse a cache entry from the prior generation-context boundary. Explicitly requested values now require exact equality; callers omitting versions retain existing behavior. Service prompt namespace bumped from v2_untrusted_boundary to v3_tenant_context_boundary. This is a cache compatibility change, not a strategy default change. Five tests pass after fix, 34 surrounding cache/eval/integration tests pass. Security suite manifest increased 395 -> 400 with no removals. Does not prove a live breach or certify every cache/concurrency path.

## Verification and release

Prior exact HEAD 72c4f0c: all 20 Verification jobs and package workflow succeeded; 1242 passed/34 skipped per Python, security 395 each and real PostgreSQL 23, container and static/dependency checks passed. New focused research/CLI suite 72 passed (4 warnings), scoped cache/eval suite 34 passed (4 warnings); final combined current-source run 106 passed, zero failed/skipped, 4 warnings. Full-repository Ruff and changed-file medium/high Bandit passed. Dependency-following local MyPy timed out; isolated MyPy of the two research/CLI files identified and then passed after fixing no-any-return. New clean wheel/sdist smoke now checks installed CLI outside checkout using explicit source corpus paths. Its actual CI result and full new-head gates must be checked separately. No independent review, real LLM/provider generation, live server-backed multi-backend matrix or final V3 holdout; no release or merge. Production retrieval opt-in deferred until quality and safety evidence justifies it.
