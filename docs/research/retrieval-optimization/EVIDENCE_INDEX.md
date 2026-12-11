# Reproduction and evidence index

All commands from repository root in an environment installed using the project lock/development extras. The committed artifacts are historical local runs; timestamps and latency vary. The scripts intentionally overwrite their corresponding research artifacts on rerun; copy them first if retaining earlier results.

| Command | Evidence |
|---|---|
| python -m scripts.verification.capture_retrieval_baseline | artifacts/baseline-environment.json, baseline-dev-*.json, baseline-cache.json |
| python -m scripts.verification.run_retrieval_research | artifacts/fusion-dev-summary.json/.csv, fusion-dev-traces.jsonl, fusion-dev-per-query.jsonl |
| python -m scripts.verification.run_neural_reranker_research | artifacts/neural-reranker-dev.json; pinned local snapshot required |
| python -m scripts.verification.analyze_retrieval_research | artifacts/research-analysis-dev.json and fusion-dev-per-query.csv |
| python -m scripts.verification.run_neural_dense_research | artifacts/neural-dense-dev.json; pinned E5 offline, 400 rows, smoke vectors and provenance |
| python -m scripts.verification.analyze_neural_dense_research | artifacts/neural-dense-analysis-dev.json and neural-dense-per-query-dev.csv; 90 matched answerable queries, 28 clusters |
| python -m pytest tests/evaluation -q --no-cov | New checkpoint 29 passed, 4 warnings; two newly reproduced cache regressions passed after fix |
| python -m pytest tests/evaluation tests/security tests/integration/test_multi_tenant_isolation.py -q --no-cov | New checkpoint 311 passed, 8 warnings (includes the 29 evaluation tests) |
| python -m pytest tests/evaluation tests/security tests/integration/test_multi_tenant_isolation.py -q --no-cov | Final 309 passed, 8 warnings |
| python -m scripts.verification.build_retrieval_corpus_pilot | evals/bilingual_corpus_v2_pilot (96 queries, 48 records) |
| python -m scripts.verification.benchmark_retrieval_research pilot | artifacts/grouped-pilot.json (fixed dev/held-out configurations) |
| python -m scripts.verification.benchmark_retrieval_research scale --sizes 100 1000 10000 --tenants 2 --queries 12 | artifacts/synthetic-scale.json |
| python -m ruff check . --no-fix | Pass |
| python -m scripts.verification.secret_scan | Pass, 491 tracked files scanned, zero findings |
| python -m bandit -c pyproject.toml -r ragbot -ll -q | Pass, medium/high |
| python -m mypy ragbot/evaluation/research_fusion.py ragbot/evaluation/research_statistics.py --follow-imports=skip --ignore-missing-imports | Pass, restricted two-file scope |
| python -m pytest tests/security tests/integration/test_multi_tenant_isolation.py -q --no-cov | 282 passed, 8 dependency/runtime warnings |

Model snapshots are not bundled. To obtain E5 when network allows: download intfloat/multilingual-e5-small, revision 614241f622f53c4eeff9890bdc4f31cfecc418b3, using Hugging Face Hub snapshot_download; use safe weights and tokenizer/config files. The runner explicitly uses local_files_only. Cross-encoder snapshot: cross-encoder/mmarco-mMiniLMv2-L12-H384-v1 revision 1427fd652930e4ba29e8149678df786c240d8825. See runner source for expected local cache path. No provider API secrets are needed.

Per-query IDs, ranks, scores, and metrics are from the existing repository's evaluation corpus. Answer strings were omitted from baseline artifacts; do not use these scripts to publish private customer content. No new release or deployment is included.

See [interim report](FINAL_RESEARCH_REPORT.md) for evidence boundaries. No new held-out evaluation is claimed. Remaining tasks are tracked in the root ledger.

## Continuation replay

- `node scripts/verification/replay_neural_fusion.mjs` (optional standalone Node.js 18+, no npm dependencies; archive existing output first): `artifacts/neural-fusion-replay-dev.json`, exact pinned source Git blobs, 132 configs, 11880 answerable config/query scores, 1800 metric checks and 3663 candidate tenant checks.
- `python -m pytest tests/evaluation/test_corpus_scope.py -q --no-cov`: 5 intended failures on original exact corpus module, 7 passed after patch in isolated Python 3.13; full repo CI pending.
- Source-head remote checks: runs 48601334165 and 48601334689. See CONTINUATION_REPLAY_REPORT.md.

## Reconnected neural evidence

- run_e5_reranker_research: e5-reranker-dev.json, 400 rows, paired rank-only and threshold metrics.
- benchmark_neural_matched: neural-matched-performance-dev.json, 1400 independent retrieval and 504 batch-arrival rows.
- benchmark_reranker_runtime: reranker-runtime-dev.json, 96 public wrapper calls and 24 batch-size comparisons.
- test_reranker_invalid_scores.py and test_reranker_timeout_research.py: red-to-green regressions. See NEURAL_RERANKING_RUNTIME_REPORT.md for hashes, commands and scope.

## Development diagnostics and second multilingual model

See [Phase 6 continuation report](PHASE6_CONTINUATION_REPORT.md) for exact commands, metrics, artifact hashes and limitations:
- `tenantrag retrieval-research`: 400 actual/oracle extractive development rows; no generative LLM or V3 scoring.
- `python -m scripts.verification.run_second_reranker`: pinned offline Horizon-Labs multilingual-reranker-small, 400 rank-only rows.
- `python -m scripts.verification.benchmark_tenant_scale_matrix`: 1,152 synthetic batch-arrival rows over 2/5/10 tenants.
- `tests/security/test_cache_version_boundary.py`: five red-to-green regressions, explicit cache version matching and service boundary namespace bump.

## V3 AI-assisted exploratory evidence

See [V3_AI_REVIEW_REPORT.md](V3_AI_REVIEW_REPORT.md). Frozen protocol/labels commit 98143666223f2c5514e1388ec2656fc7c20f6f68. Raw AI submissions and 104 pair adjudications; 1,200 real retrieval rows (run_v3_ai_pilot retrieval); 18 real Qwen BF16 calls (run_v3_ai_local_generation --feasibility-only). No independent human labels or final holdout. Six metadata rerank/dedup red-to-green regressions; affected suite 51 passed. Prior exact-head CI 48627663174/48627663197 green; latest head needs fresh CI.

## HTTP and runtime continuation

See [HTTP_RUNTIME_CONTINUATION_REPORT.md](HTTP_RUNTIME_CONTINUATION_REPORT.md) and [artifacts/v3-http-combined.json](artifacts/v3-http-combined.json). Six arms, 252 measured HTTP rows; experimental fusion and per-loop contention regressions, local cache boundary tests. Prior exact 1129b50 CI green; fresh commit requires verification.

## Runtime concurrency and metric integrity

[Audit](RUNTIME_CONCURRENCY_AUDIT.md): exact previous CI green, 504 current-source local passes/1 skip, nine real Redis tests, four metric integrity regressions, two security regressions. Fresh Qdrant archive truncated; no pin bypass. Distributed scope and release gates open.

## Final scoped acceptance

[Final acceptance](FINAL_PHASE6_ACCEPTANCE.md): exact implementation f849dfc, all 20 verification jobs and package smoke checks passed. 41/42 terminal scoped ledger tasks, no in-progress items, release NO-GO.
