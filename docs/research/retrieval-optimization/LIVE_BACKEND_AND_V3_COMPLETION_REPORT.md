# Phase 6 continuation: live backends and complete V3 exploratory probes

Date: 2026-12-11. Scope: research branch, frozen AI-reviewed V3, not independent gold or release qualification.

## Results and decisions

- Completed both pinned multilingual reranker replays on the frozen top-10 RRF trace: 300 rows each; 1,800 total retrieval/rerank rows across six arms. No post-score tuning or production default change.
- Dev nDCG@5: RRF .501664, mMARCO .606793, Horizon .611007. Second split: .587739, .767378, .754242 respectively. Second-split rerank component-sum p95: 362.25 ms and 464.67 ms; not measured integrated server latency. Separate rerank processes sampled peak RSS 1,431,564,288 and 1,274,167,296 bytes; model loading 3.60 and 3.90 seconds. Retrieval RSS is pooled, not per strategy.
- Seven-comparison Holm family: all second-split adjusted p=1; minimum dev adjusted p=.1924. Only three second-split dependency clusters. Second-split quality/latency Pareto: BM25, E5, rank-linear, RRF, mMARCO. No adoption justified; preserve the validated opt-in research configuration and existing production defaults. Resource and deployment Pareto not established.
- Completed the entire prespecified 12-query local Qwen BF16 feasibility sample, 36 actual calls. The prior 6 IDs and new disjoint 6 IDs cover the frozen list. Separate retrospective AI semantic review of every output (not independent or blinded): BM25 2 correct / 2 partial / 8 wrong; RRF 1 / 4 / 7; oracle 4 / 2 / 6. Lexical correctness .283/.209/.424; no parsed citations in any answer; ten completions hit token cap. Missing evidence on 6 BM25 and 7 RRF rows. Oracle failures show retrieval alone cannot explain generation failures. Actual in-process E2E p95 32.88s / 30.00s / 19.33s. Not a serving or general quality benchmark.

## Live infrastructure and regressions

Redis 5.0.14.1 on existing local port 6379, DB 15. UUID-scoped keys only; no FLUSHDB/FLUSHALL against owner server. Reproduced stale cross-CacheManager L1 exact-query hit after tenant clear, eight connection pools on eight concurrent first calls, and eight initialization paths on concurrent manager startup. Fixed shared exact-query helpers to use Redis authoritative L2 for tenant-scoped entries, no stale L1 fallback when configured Redis unavailable, and serialized initialization. Existing local-only mode preserved. TTL, malformed payload and reserved-port outage tested. Added exact-query namespace to global clear (not run on owner Redis). This is not a distributed semantic-cache invalidation protocol; RAGService's per-process semantic cache and racing mutation/write/outage recovery remain open.

Actual tenant service factory matrix: FAISS, embedded Chroma 1.5.9, embedded Qdrant client 1.19.1, HTTP Qdrant 1.19.2. Same IDs across tenants, 12 concurrent retrieval calls, scoped deletion and reset/reopen; actual storage and basic retriever, deterministic synthetic embedder. Windows local Qdrant delete/recreate resurrected prior point after reopen. Changed clear to delete all points in the existing scoped collection with wait and exact zero-count check; preserves indexes. Reproduced and verified locally and over HTTP. Chroma installed from existing locked extra with uv sync --frozen --extra dev --extra test --extra vectorstores --inexact (no lock changes).

No Docker; used temporary WSL Ubuntu-22.04 loopback server, verified official archive SHA256 50b253243309ed0ae50a19f678f0d0adcc4f0b567b3bd2c5c0c7e02fa8404bb6, bound 16333/16334, terminated and cleaned. First path setup and first unsupported client context-manager test failed; corrected harness, then 4 passed, 5 warnings. New tests plus two safe real Redis rate-limit tests: 10 passed, no skips. Combined current local security/evaluation/new live tests/real Uvicorn/two-tenant demo: 374 passed, 1 skipped (remote Qdrant intentionally stopped; separately passed), 13 warnings. Ruff and changed production file Bandit medium/high passed. Prior exact HEAD 46f2b4a CI 48639139519: all 20 jobs success, 1261 passed/34 skipped per Python, security 400 per Python, PostgreSQL 23; package 48639139545 build and four clean install smoke jobs success. New commit needs fresh CI.

## Commands and evidence

- python -m scripts.verification.run_v3_ai_pilot mmarco; python -m scripts.verification.run_v3_ai_pilot horizon (see replay artifacts for pinned model and runner hashes).
- python -m scripts.verification.run_v3_ai_local_generation --remaining-only
- python -m scripts.verification.analyze_v3_combined
- TEST_REDIS_URL=redis://127.0.0.1:6379/15 (set in test subprocess only)
- python -m pytest tests/security tests/evaluation tests/integration/test_live_redis_research.py tests/integration/test_live_tenant_backend_matrix.py tests/integration/test_edge_uvicorn_server.py tests/e2e/test_two_tenant_demo.py -q --no-cov
- python -m scripts.verification.run_wsl_qdrant_matrix (explicitly downloads and runs temporary pinned server).

Artifacts: v3-ai-pilot-rerank-{mmarco,horizon}.json, v3-ai-pilot-local-generation-remaining6.{json,jsonl}, v3-ai-generation-semantic-review.json, v3-ai-pilot-combined-analysis.json (input hashes, paired statistics, attribution, Pareto, resource measurements). Earlier raw artifacts preserved. The combined analysis includes all seven specified comparisons and retains all non-primary rows in raw files.

## Remaining acceptance boundaries

Independent human gold and an untouched release holdout are not available. AI alternative complete, not independent. Tenant-scoped storage and controlled pre-fusion boundary verified for tested paths, not all hostile backends or distributed deployments. Actual Redis and network Qdrant tested, but global native-model contention, distributed semantic-cache invalidation and full model-serving/cold-process-per-arm latency and memory matrix remain unverified. Fresh full CI required. No merge, release, tag or default strategy change. Keep release NO-GO.
