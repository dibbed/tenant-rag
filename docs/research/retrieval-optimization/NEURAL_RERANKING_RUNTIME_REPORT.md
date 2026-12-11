# Neural reranking and matched runtime continuation

Source checkpoint: 9d505484cdddc85ab969b31b2736e354c642596d; Windows 10, Python 3.12.8 project virtual environment, CPU Torch 2.14.0+cpu, sentence-transformers 6.1.0, four Torch threads. Local checkout fast-forwarded without changing the user-owned untracked prompt. Source CI [verification](https://github.com/dibbed/tenant-rag/actions/runs/48612179241) and [package](https://github.com/dibbed/tenant-rag/actions/runs/48612179264) succeeded: 1213 passed/34 skipped per Python, 391 security tests passed per Python, 23 PostgreSQL tests, blocking static/dependency/container gates passed. No new release or main change.

## Real E5 candidate cross-encoder experiment

Pinned mMARCO multilingual cross-encoder revision 1427fd652930e4ba29e8149678df786c240d8825, local safetensors, no fallback. Source E5 artifact: 100 development queries (90 answerable; 45 EN/45 FA), four strategies, requested top-10 reranking, actual counts differ. Shared union scores for rank-only quality; independently timed private thresholded component calls, not public wrapper or end-to-end. Ties use input order. Threshold 0.7 from current configuration, metadata scoring disabled.

| Strategy | Before nDCG@5 | Rank-only | Threshold 0.7 | Thresholded component p95 ms | Severe threshold losses |
|---|---:|---:|---:|---:|---:|
| BM25 | .976557 | .973241 | .838560 | 248.728 | 17 |
| E5 dense | .978057 | .968171 | .830358 | 279.749 | 20 |
| E5 RRF | .989542 | .976074 | .834459 | 257.512 | 19 |
| E5 linear .9 | .983531 | .969338 | .830358 | 237.833 | 19 |

All rank-only point estimates declined. For RRF, rank-only delta -.013468 (clustered CI [-.033893,.006920], Holm p .661169); thresholded delta -.155083 (CI [-.212256,-.090348], Holm p .003998). All four threshold comparisons are negative with exploratory clustered intervals below zero and Holm-adjusted p < .05 across eight comparisons; no confirmatory held-out inference. English RRF before .989070, rank-only .953932, threshold .805819; Persian .990014, .998216, .863099. The threshold returns no candidates in 21/100 RRF queries (includes unanswerable cases; not an abstention accuracy measure). Model load 3511 ms; sampled RSS 1,424,437,248 bytes. Reject adoption of this evaluated model/configuration on present evidence; do not infer that every reranker or threshold is bad. No threshold tuning on held-out, no generation calls.

## Direct matched E5 retrieval benchmark

Seven configurations, actual independent calls with two 100-query passes, 1400 rows; rotate strategy order. Single requested 20 vs hybrid 10+10; single requested 10 vs rank-linear 5+5. Same real FAISS/BM25 per-tenant indexes, E5-small pinned revision; no cache or provider. All output candidates checked for tenant scope.

| Strategy | Requested total | Repeat nDCG@5 | Repeat p95 ms | Mean unique candidates |
|---|---:|---:|---:|---:|
| BM25 | 20 | .976557 | .216 | 7.75 |
| E5 | 20 | .978057 | 26.377 | 20 |
| RRF | 20 | .989542 | 28.636 | 12.23 |
| Min-max linear .9 | 20 | .983531 | 27.197 | 12.23 |
| BM25 | 10 | .976557 | .216 | 6.63 |
| E5 | 10 | .978057 | 27.142 | 10 |
| Rank-linear .6 | 10 | .990014 | 25.890 | 6.91 |

Quality matches earlier replay. Exploratory Pareto (quality vs measured p95 only): BM25 and rank-linear 5+5 are nondominated on this repeat workload; rank-linear .6 is selected on dev and not a confirmatory winner, and budgets differ. Neural cost is substantial (rank-linear p95 ~120x BM25); pooled model/index RSS 1,429,151,744 bytes, model load 3165 ms, index build 798 ms. Resource readings are pooled, not per-strategy. 504 additional batch-arrival rows (24 queries x 7 configs x 3 widths). RRF p95 arrival at widths 1/4/8: 19.138/71.092/128.126 ms; synchronous embedding means these are event-loop queue timings, not parallel inference or HTTP throughput. First pass is not separate cold-process initialization per strategy. No service capacity claim.

## Reranker correctness and bounded inference

The old scorer accepted incomplete/overlong/nonfinite outputs with non-strict zip, and could cache corrupt results. Six controlled tests: five failed before (2-D shape already fell back), all passed after requiring exactly one finite scalar per pair including per-batch validation and strict alignment. Invalid outputs use existing transient heuristic fallback and are not cached under neural identity. A second red-to-green test showed the previous synchronous predict blocked the asyncio timeout. Offload neural inference to a thread with per-instance lock held until actual worker completion, keep a strong worker reference, and shield the worker from caller cancellation. Waiting callers cancelled before acquisition do not enqueue model work. Native inference is not interrupted by timeout; one per instance remains active until completion. Scope is one event loop/instance, not a global executor or multi-process capacity limit. Eight new deterministic test cases in two modules; test suite manifest unchanged.

Real post-patch public wrapper benchmark: 24 selected v1 RRF queries per phase, 96 calls; all returned IDs matched pre-patch thresholded reference, zero fallback/timeout/scope errors; confirmed warm hits via telemetry and real predict call counts.

| Phase | Arrival width | p95 ms | Inference calls | Cache hits |
|---|---:|---:|---:|---:|
| Cold cache | 1 | 243.612 | 24 | 0 |
| Warm cache | 1 | .266 | 0 | 24 |
| Cold cache | 4 | 905.980 | 24 | 0 |
| Cold cache | 8 | 1883.110 | 24 | 0 |

Batch size probe on six queries (same ten candidates, sizes 1/4/8/32), mean ms 311.984/265.103/238.425/225.168, maximum absolute score drift 4.53e-6 from batch 1. Small, sequential probe; no default batch change. No real API concurrency or all-backend authorization claim.

## Reproduction and integrity

Set HF_HOME to the actual local cache root and HF_HUB_OFFLINE=1, TRANSFORMERS_OFFLINE=1, CUDA_VISIBLE_DEVICES empty, TORCH_DEVICE=cpu before Python starts. Use project virtual environment. Commands: python -m scripts.verification.run_e5_reranker_research; python -m scripts.verification.benchmark_neural_matched; python -m scripts.verification.benchmark_reranker_runtime. Runners refuse to overwrite existing output; use a separate checkout or archive outputs first. No additional downloads or generation.

Artifacts (SHA256 of executed local bytes):
- e5-reranker-dev.json: f33341b706c697b542b68cb847ebba1088eae356cff4abf14926e1f007a23a36 (400 rows).
- neural-matched-performance-dev.json: 8dc0fab7b121342d925c6262b9e7b0091fbd68011443c724d6bc4cb298033a2f (1400 + 504 rows).
- reranker-runtime-dev.json: 1364b99fe1f72e0a2cc83a561e48e735d6f93dbe7429f1ec39c66c6bea0bd2c3.

The first two runner hashes in artifacts refer to the actual executed pre-lint source (ec54b6536c0987bd02fb74343bfdfde01fb3e56765d7281fa4496a30f52b01c4 and 118e82b83f5c911e89c4f078b6a5d63e9a7c2e3a02c26989833f49847da2bd47). Subsequent lint changes only sorted imports and replaced an append loop with an equivalent list comprehension outside the measured retrieval function; current source hashes f055adb39c848bbacc7c0ee2de2b608a068a6582b523b2eb2d1d55b14e3c9ff9 and a91131983f17e17690f93ae458087ea7f983c4d5a9a1852794aee4714cedfecd. The original measurements are preserved, not rehashed as new experiments. The runtime probe used the final async worker source and retains its hash.

V3 manifest five checksums independently verified locally. Labels still pending and no new V3 held-out scoring. A second multilingual model, independently judged/frozen corpus, broader backend and authorization concurrency matrix, scale sweep, production opt-in integration, and final release gates remain outstanding. Current production retrieval defaults unchanged.

## Final local verification

After strong worker reference and lint cleanup: python -m pytest tests/evaluation tests/security tests/integration/test_multi_tenant_isolation.py -q --no-cov: 326 passed, 8 warnings, 28.96 seconds, exit 0. Repository Ruff check and Bandit medium/high (ragbot) passed. Full local pytest -q --no-cov was cancelled after 30 progress dots at roughly 96 seconds because progress was very slow; no complete full-suite result. Current remote CI and broad local MyPy remain to be verified. No tests waived.
