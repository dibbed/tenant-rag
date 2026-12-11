# Phase 6: Retrieval Research & Optimization

Base: `0b5f945a84c85e278bc09330d513e4de6c029915` (remote main). Branch `research/phase6-retrieval-optimization` created from origin/main; local main, v1.0.0 and pre-existing untracked prompt preserved. First fetch failed Windows trust chain; command-local OpenSSL backend succeeded without disabling TLS. GitHub PR #15 merged; #16 open; base push Verification Pipeline succeeded. Source version 1.0.0. No new release authorized.

This is an evidence-backed interim ledger, not the full definition of done. Statuses apply to scoped experiments as described, not generalized production claims. Some independent tasks ran concurrently; grouped pilot was created after v1 exploration, and fixed pilot configurations were chosen before pilot held-out scoring. V1 historical held-out outcomes were not used for new tuning. No post-pilot held-out tuning.

Status counts: VERIFIED_EXISTING=1; EXPERIMENT_COMPLETE=20; FIXED_VERIFIED=18; IN_PROGRESS=0; BLOCKED=1; REJECTED_WITH_EVIDENCE=2; TODO=0. Terminal scoped tasks: 41/42 (97.6%); not a measure of release readiness.

| Task | Objective | Status | Evidence / remaining work |
|---|---|---|---|
| RR-01 | Repository state | VERIFIED_EXISTING | Base/remote/PR and branch protection, version, evaluation/production call paths inspected; main and pre-existing prompt preserved. |
| RR-02 | Reproduce baseline | EXPERIMENT_COMPLETE | capture_retrieval_baseline; four strategies, 100 dev queries, six cache checks; first 45 s attempt timed out, retry succeeded. |
| RR-03 | Per-query evaluation | FIXED_VERIFIED | research_fusion; run_retrieval_research + analyze; 12,500 rows, JSONL/CSV, stable IDs/ranks/metrics. Neural and legacy output separate. |
| RR-04 | Paired win/tie/loss | EXPERIMENT_COMPLETE | 125 configurations; matched ID, tolerance and severe losses; research-analysis-dev.json. |
| RR-05 | Failure attribution | EXPERIMENT_COMPLETE | All 36 actual calls on prespecified 12 dev IDs, BM25/RRF/oracle, full retrospective AI semantic review and paired attribution; no independent grading or general generation claim. |
| RR-06 | Language evaluation | EXPERIMENT_COMPLETE | Separate EN/FA v1 summaries; grouped pilot includes bilingual, no claim of external coverage. |
| RR-07 | Corpus audit | EXPERIMENT_COMPLETE | Prior overlap/language review; both v1 and v2 gold/citation tenant IDs checked across 256 queries, no mismatches. Validator gaps in document-level scope and required checksums reproduced and patched; 7 isolated tests passed, full CI pending. |
| RR-08 | Expanded corpus | EXPERIMENT_COMPLETE | Owner-authorized single-AI reviewer alternative complete: 300/300 and 104 flagged pairs; frozen V3 fully scored. Independent human requirement not met; original candidate preserved; release remains blocked. |
| RR-09 | Frozen splits | FIXED_VERIFIED | V2 grouped pilot freeze remains valid; V3 AI exploratory snapshot/protocol committed pre-scoring (9814366), 198/97 primary rows; second split now evaluated, not untouched independent release holdout. |
| RR-10 | Paired statistical analysis | EXPERIMENT_COMPLETE | Clustered 2000 bootstrap/sign-flip; Holm, effect sizes; 28 v1 clusters; four statistics tests passed. |
| RR-11 | BM25 baseline | EXPERIMENT_COMPLETE | Actual existing k1/b and normalization; reproduced and matched windows. No arbitrary retuning or production changes. |
| RR-12 | Dense baseline | EXPERIMENT_COMPLETE | Pinned E5-small safe snapshot recovered and offline multilingual smoke passed. 400 strategy/query rows; E5 nDCG .978057, RRF E5 .989542; paired analysis and CSV recorded. See NEURAL_RETRIEVAL_REPORT.md. Dev only. |
| RR-13 | RRF audit | FIXED_VERIFIED | Legacy hybrid not pure RRF; conventional k=60 tested. Independent E5 replay exactly reproduces 100 RRF rankings and sweeps weighted RRF over stored prefixes. |
| RR-14 | Linear fusion | FIXED_VERIFIED | Min-max and rank score normalization, finite/empty/equal/missing/tie handling, sparse weight validation and tenant guard; tests and experiments. |
| RR-15 | Development-only tuning | EXPERIMENT_COMPLETE | Prior hash grid; new E5 replay 132 configurations, 11880 answerable configuration/query results, best rank-normalized linear .990014 on dev only. No default changes. |
| RR-16 | Candidate windows | EXPERIMENT_COMPLETE | 5/10/20/50/100, equal requested budgets except cap at 100; corpus size caveat; raw metrics. |
| RR-17 | BM25 + cross-encoder | EXPERIMENT_COMPLETE | Genuine local pinned mMARCO multilingual CE, four candidate families scored, no fallback; rank-only comparison. |
| RR-18 | Multilingual rerankers | EXPERIMENT_COMPLETE | Second pinned Horizon-Labs multilingual-reranker-small real CPU rank-only replay on identical E5 dev candidates (400 rows); four paired CIs include zero, Holm p=1, severe losses; no adoption. See PHASE6_CONTINUATION_REPORT.md. |
| RR-19 | Reranking optimization | EXPERIMENT_COMPLETE | Scoped real CPU cache cold/warm, widths 1/4/8, 24 queries/phase, six-query batch-size 1/4/8/32 comparison and independent CE component timing. No default changes; broader server load unverified. |
| RR-20 | Reranker diagnostics | EXPERIMENT_COMPLETE | E5 CE 400 per-query rows, rank-only and actual thresholded metrics, paired clustered statistics and severe losses; prior hash artifact retained. |
| RR-21 | Query taxonomy | EXPERIMENT_COMPLETE | Category summaries and explicit numeric/code query-only rule (43 exact-like/57 other); limited taxonomy. |
| RR-22 | Query-dependent fusion | REJECTED_WITH_EVIDENCE | Exploratory rule .959317 vs .976557, four severe losses; do not adopt current rule. |
| RR-23 | Adaptive routing | REJECTED_WITH_EVIDENCE | Counterfactual rule .977449, only one improvement, CI includes zero; no justification for added production complexity. Not a rejection of every adaptive method. |
| RR-24 | Acceptance criteria | FIXED_VERIFIED | METHODOLOGY defines future .01 minimum gain/noninferiority, language and security limits; proposed before new pilot outcomes. |
| RR-25 | Pre-fusion isolation audit | FIXED_VERIFIED | Controlled foreign-owner regressions plus actual FAISS/Chroma/local and network Qdrant tenant factory, identical IDs, concurrent searches, deletion/reset/reopen verified. Legacy unlabelled documents rely on partition; no universal or hostile-backend guarantee. |
| RR-26 | Adversarial tenant evaluation | EXPERIMENT_COMPLETE | Earlier 384 conflicting-tenant combinations; new AI pilot 1,200 strategy/query rows with zero observed candidate scope violations. Foreign candidate tests and cache regressions; no broad API security proof. |
| RR-27 | Cache consistency | FIXED_VERIFIED | Prior reranker cache regressions fixed. Five new red-to-green semantic cache version regressions: exact explicit namespace matching and generation boundary version bump. Full authorization/concurrency matrix outstanding under RR-28/36. |
| RR-28 | Concurrency/failure handling | FIXED_VERIFIED | Scoped single-owner serving: nine real Redis tests, local revision and per-loop inference fences, CLI rejects multiple tenant workers, real lifespan takes local root locks, independent process contention/release proven. Distributed multi-writer and multi-host rollout explicitly rejected under ADR-0006; not implemented. |
| RR-29 | Matched performance | EXPERIMENT_COMPLETE | Scoped six-arm HTTP serving benchmark complete: 252 requests, pinned neural models, separate process RSS/setup, widths 1/4/nominal 8, uncached/prime/warm, zero observed HTTP errors/scope violations; 36 local LLM calls separate. Not production LLM serving, sustained load, or multi-worker coherence. |
| RR-30 | Corpus scalability | EXPERIMENT_COMPLETE | Prior 100/1000/10000 sequential sweep plus 1k/2,5,10 tenants and 10k/10 tenants, arrival widths 1/4/8, 24 matched queries/strategy/cell, 1152 rows, zero observed scope violations/errors. Synthetic in-process workload only; real server capacity not claimed. |
| RR-31 | Pareto analysis | EXPERIMENT_COMPLETE | Frozen six-arm exploratory quality/latency and descriptive quality/HTTP p95/RSS frontiers recorded, seven Holm comparisons; no significant adoption. Different quality and serving samples, no causal or production Pareto claim. |
| RR-32 | Configuration | FIXED_VERIFIED | Explicit validated legacy/rrf/linear opt-in runtime settings, fixed windows, strict tenant scope, shared research primitive and cache identity; ten red-to-green tests. Existing defaults preserved; no production adoption claim. |
| RR-33 | CLI | FIXED_VERIFIED | Public corpus-review and retrieval-research implemented; installed CLI audit/export/retrieval smoke passed in all four clean wheel/sdist Python 3.11/3.12 package jobs at 66b8e7a, run 48627663197. |
| RR-34 | Report generation | FIXED_VERIFIED | Machine-readable artifacts and interim report, evidence index, methodology, security/scale/limitations and dataset cards. |
| RR-35 | Unit/regression tests | FIXED_VERIFIED | New finite/aligned neural output and timeout tests; combined focused suite 326 passes (8 warnings) on final local source; Ruff/Bandit passed. |
| RR-36 | Integration/security tests | FIXED_VERIFIED | Current focused combined 374 pass/1 skip (network Qdrant stopped); separate actual 4-backend matrix 4 pass, Redis/backend/ratelimit 10 pass. Prior exact HEAD 46f2b4a security 400 per Python and real PostgreSQL 23 pass. Fresh complete CI tracked RR-37. |
| RR-37 | CI gates | FIXED_VERIFIED | Exact implementation f849dfce1dd7335bece6bc25821938c8a76700c4: verification 48811646676 all 20 jobs success, 1298 passed/36 skipped per Python, security 404/no skips each, PostgreSQL 23, core dependency audit 150 packages/zero advisories; package 48811646580 build/four smoke tests success. Optional reports still contain findings. |
| RR-38 | Final regression audit | FIXED_VERIFIED | Scoped final implementation f849dfc: combined local 516 pass/1 skip, real Redis 9 pass, full CI green including MyPy; frozen corpus unchanged, all 12 aggregate source hashes verified, secret scan 583 files/zero findings. Prior real network Qdrant pass preserved; fresh archive download mismatch rejected. Multi-host operation unsupported under ADR-0006. |
| RR-39 | Documentation | FIXED_VERIFIED | Bilingual READMEs and changelog, methodology/report/evidence/limitations. Historical results preserved. |
| RR-40 | Research transparency | FIXED_VERIFIED | Raw historical outputs, corpus hashes, pinned model and environment, commands, limitations and negative results committed; no fabricated independent judgment. |
| RR-41 | Release readiness | BLOCKED | Final NO-GO decision: independent human gold absent, no untouched release holdout, optional dependency advisories unpatched, no justified default adoption. Single-owner scoped implementation CI green; distributed rollout rejected. No main/version/tag/release change. |
| RR-42 | Community follow-up | FIXED_VERIFIED | COMMUNITY_FOLLOWUP_DRAFT.md prepared; not posted. |

## Evidence and continuation

- [Research report](docs/research/retrieval-optimization/FINAL_RESEARCH_REPORT.md), [methodology](docs/research/retrieval-optimization/METHODOLOGY.md), [evidence index with exact commands/files/test results](docs/research/retrieval-optimization/EVIDENCE_INDEX.md), [limitations](docs/research/retrieval-optimization/LIMITATIONS.md).
- All raw artifacts in `docs/research/retrieval-optimization/artifacts/`; pilot corpus in `evals/bilingual_corpus_v2_pilot/`. Scripts under `scripts/verification/`; tests under `tests/evaluation/`.
- Commit and PR tracking: [Draft PR #17](https://github.com/dibbed/tenant-rag/pull/17). Cache fix and regressions: `3c65d3fbc592a96ad628e7d3152a9019ae98ef50`; research, corpus, reports and initial evidence ledger: `b0a9363bab81f5792fff29bd414143817474f469`. The ledger follow-up commit is obtained with `git log --oneline -- RETRIEVAL_RESEARCH_PROGRESS.md`. PR is not merged; required CI and outstanding review must be checked before merge.
- Prioritize richer independently reviewed corpus, E5 candidate neural reranking, independently timed matched neural and concurrent performance, justified opt-in config/CLI integration, fresh full CI and release gate verification. Do not reset or rerun already completed work unnecessarily. Do not change production defaults or publish until evidence supports it.

## Continuation checkpoint

See [independent replay and CI report](docs/research/retrieval-optimization/CONTINUATION_REPLAY_REPORT.md). ComputerPilot tunnel unavailable; remote-only continuation; local checkout must be inspected and fast-forwarded safely after reconnection. No local model inference or human review fabricated. No task count changed because remaining scope is not complete.

## Reconnected checkpoint

Local research branch fast-forwarded to 9d505484; see [neural reranking and runtime report](docs/research/retrieval-optimization/NEURAL_RERANKING_RUNTIME_REPORT.md). No V3 scoring or independent judgment. No default, main, release or tag changes.

## Live backend and V3 completion checkpoint

See [live backend and V3 completion report](docs/research/retrieval-optimization/LIVE_BACKEND_AND_V3_COMPLETION_REPORT.md). Five scoped tasks resolved; remaining five in progress and release blocked. Separate unverified working-tree changes are not part of this checkpoint.

## HTTP runtime checkpoint

See [HTTP runtime continuation](docs/research/retrieval-optimization/HTTP_RUNTIME_CONTINUATION_REPORT.md). Owner-authorized AI-only scope completed, independent release requirement remains unmet; six serving arms completed. Local runtime tests verified; final exact-head CI and deployment boundaries tracked separately.

## Dependency disclosure checkpoint

New 2026-12-10 upstream disclosure; core dependency removed without an exception. See [security verification pipeline](docs/features/security-verification-pipeline/README.md#2026-12-11-orjson-disclosure). Optional Chroma remains affected. No owner environment uninstall performed.

## Runtime concurrency and metric integrity checkpoint

See [runtime concurrency audit](docs/research/retrieval-optimization/RUNTIME_CONCURRENCY_AUDIT.md). Exact previous checkpoint green, current local Redis and regression tests pass. No unsupported distributed or release claim.

## Single-owner serving scope decision

[ADR-0006](docs/adr/0006-single-owner-tenant-serving.md) defines supported single-owner serving and rejects distributed rollout. Exact c7248ef CI green. New source has local topology proof; exact new CI mandatory. No human review or distributed guarantee fabricated.

## Final scoped engineering acceptance

[Final acceptance report](docs/research/retrieval-optimization/FINAL_PHASE6_ACCEPTANCE.md). All engineering tasks have a terminal scoped disposition; release remains blocked. Verification evidence refers to exact implementation f849dfc; subsequent evidence-only documentation commit does not change executable code.
