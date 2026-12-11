# Phase 6: HTTP serving and final runtime boundaries

Date: 2026-12-11. Research branch, no release authorization. No default retrieval strategy change.

## Matched serving measurements

All six arms completed in separate fresh Python processes using the fixed first six standalone development query IDs from the frozen V3 protocol, actual loopback Uvicorn, production query/auth/service route, an experimental matched retrieval adapter, pinned CPU E5 and cross-encoders, deterministic QA and ephemeral tenant directory. Each arm has 42 measured requests: 18 uncached, 6 prime and 18 warm; total 252. Actual request authorization probes also rejected unauthenticated and cross-tenant access (401/403). Zero observed HTTP errors or tenant-scope violations. Redis deliberately disabled in this benchmark; no provider credentials or real customer data.

| Arm | Uncached p95 (1), ms | Uncached p95 (nominal 8), ms | Sampled RSS MiB | Setup-to-ready ms |
|---|---:|---:|---:|---:|
| BM25 | 15.44 | 55.33 | 602 | 339 |
| Dense E5 | 33.48 | 175.60 | 1440 | 3356 |
| RRF E5 | 31.41 | 170.44 | 1420 | 3317 |
| Rank-linear E5 | 34.49 | 185.67 | 1441 | 3518 |
| RRF + mMARCO | 262.19 | 1171.30 | 2260 | 7567 |
| RRF + Horizon | 825.43 | 2359.25 | 2123 | 9238 |

The six-query nearest-rank p95 is the maximum, not a statistically reliable production tail. Nominal width 8 contains six actual simultaneous requests; width 4 is a batch of four followed by two. Sampled RSS is not OS high-water mark, and the setup-to-ready timer excludes module imports. BM25 warm 15/18 hits, other arms 18/18; warm hits can bypass retrieval. The first Horizon run failed because the local snapshot request included unused model repository files; restricted allow-list to existing safe model/tokenizer/config files and retried successfully, preserving original five-arm data. Horizon ran later under different host conditions. Raw files retain both runner hashes. These measurements predate the final cache guard; no post-change latency claim.

Reproduce with `python -m scripts.verification.benchmark_v3_http --arm <arm>` (exclusive new output file), then `python -m scripts.verification.analyze_v3_http`. Raw artifacts `v3-http-{bm25,dense_e5,rrf_e5,rank_linear_e5_0.9,rrf_mmarco,rrf_horizon}.json` and validated aggregate `v3-http-combined.json` contain input hashes and counts. Combined descriptive three-axis frontier uses full dev quality and six-query serving measurements from different experiments: BM25, RRF E5, mMARCO, Horizon. No matched causal resource/quality claim. No production LLM HTTP, sustained load, multi-process database/cache coherence, or independent final holdout established. Full 36-call Qwen local generation data remains separate.

## Runtime fixes

- Experimental RRF/linear opt-in uses the same deterministic scoped fusion primitive as research, fixed candidate windows, explicit ownership (reject unlabelled documents in tenant experimental mode), finite score validation, stable order and no legacy threshold or query-length weighting. Legacy default unchanged. Experimental config changes separate semantic cache identity. Ten red-to-green tests, 28-test focused fusion/cache set passed in previous checkpoint.
- Shared per-event-loop native inference lock across tenant rerankers; cancelled waiting callers do not start native inference; active native worker retains permit until done. Raw query/provider error removed from tested retrieval/reranking logs. Four red-to-green tests; 26-test focused set passed. This is not a process-wide or cluster-wide inference scheduler.
- Local semantic cache epochs cannot certify cross-worker invalidation. In Redis-configured tenant deployments bypass local semantic answers (including Redis outage); exact-query Redis helpers remain separate. Recheck local epoch on lookup and before write; two red-to-green security regressions. 44 affected tests passed, security manifest increased 400 to 402 without removals. Does not provide distributed vector-store mutation consistency or atomic in-flight generation cancellation. Local Redis port 6379 timed out on 2026-12-11; previous actual Redis evidence retained. Do not flush owner Redis. Fresh CI has dedicated Redis service.
- Preserve owner-authorized single-AI reviewer alternative, 300/300 and 104 flagged pairs; independent human count zero. Close only the scoped AI experiment, never the independent release requirement. No final heldout or production default change.

## Verification

Last exact committed checkpoint 1129b50b94d851b2dbffb9f280637d07b739448b: verification run 48647102640 all 20 jobs success (1268 passed / 36 skipped each Python; security 400 each with no skips; PostgreSQL 23), package 48647102286 success. Fresh runtime code requires a new complete CI. Local full Ruff and changed runtime Bandit medium/high passed. Focused security/fusion/reranking 44 passed. Release NO-GO: independent evidence and production deployment requirements not met. No main, version, tag, or release changes.
