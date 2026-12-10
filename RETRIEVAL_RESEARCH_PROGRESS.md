# Phase 6: Retrieval Research & Optimization

Base: `0b5f945a84c85e278bc09330d513e4de6c029915` (remote main). Branch `research/phase6-retrieval-optimization` created from origin/main; local main, v1.0.0 and pre-existing untracked prompt preserved. First fetch failed Windows trust chain; command-local OpenSSL backend succeeded without disabling TLS. GitHub PR #15 merged; #16 open; base push Verification Pipeline succeeded. Source version 1.0.0. No new release authorized.

This is an evidence-backed interim ledger, not the full definition of done. Statuses apply to scoped experiments as described, not generalized production claims. Some independent tasks ran concurrently; grouped pilot was created after v1 exploration, and fixed pilot configurations were chosen before pilot held-out scoring. V1 historical held-out outcomes were not used for new tuning. No post-pilot held-out tuning.

Status counts: VERIFIED_EXISTING=1; EXPERIMENT_COMPLETE=13; FIXED_VERIFIED=11; IN_PROGRESS=12; BLOCKED=2; REJECTED_WITH_EVIDENCE=2; TODO=1. Terminal scoped tasks: 27/42 (64.3%); not a measure of release readiness.

| Task | Objective | Status | Evidence / remaining work |
|---|---|---|---|
| RR-01 | Repository state | VERIFIED_EXISTING | Base/remote/PR and branch protection, version, evaluation/production call paths inspected; main and pre-existing prompt preserved. |
| RR-02 | Reproduce baseline | EXPERIMENT_COMPLETE | capture_retrieval_baseline; four strategies, 100 dev queries, six cache checks; first 45 s attempt timed out, retry succeeded. |
| RR-03 | Per-query evaluation | FIXED_VERIFIED | research_fusion; run_retrieval_research + analyze; 12,500 rows, JSONL/CSV, stable IDs/ranks/metrics. Neural and legacy output separate. |
| RR-04 | Paired win/tie/loss | EXPERIMENT_COMPLETE | 125 configurations; matched ID, tolerance and severe losses; research-analysis-dev.json. |
| RR-05 | Failure attribution | IN_PROGRESS | Active-source-aware CSV diagnostic; retrieval miss, truncation, fusion demotion; neural before/after ranks. Full answer-generation attribution pending. |
| RR-06 | Language evaluation | EXPERIMENT_COMPLETE | Separate EN/FA v1 summaries; grouped pilot includes bilingual, no claim of external coverage. |
| RR-07 | Corpus audit | EXPERIMENT_COMPLETE | V1 gold-doc overlap 36/36 held-out, only tenant_alpha queries, no bilingual mixed queries; review provenance inspected. |
| RR-08 | Expanded corpus | IN_PROGRESS | V2 synthetic pilot 96 queries/48 documents, two tenants, 12 families. Manifest and integrity test verified. 300-600 diverse, independently judged labels remain outstanding. |
| RR-09 | Frozen splits | FIXED_VERIFIED | Pilot grouped 8/4 families, 64/32 queries, SHA256 manifest, disjoint tenant indexes; fixed 4 configurations before evaluation; no further holdout tuning. |
| RR-10 | Paired statistical analysis | EXPERIMENT_COMPLETE | Clustered 2000 bootstrap/sign-flip; Holm, effect sizes; 28 v1 clusters; four statistics tests passed. |
| RR-11 | BM25 baseline | EXPERIMENT_COMPLETE | Actual existing k1/b and normalization; reproduced and matched windows. No arbitrary retuning or production changes. |
| RR-12 | Dense baseline | EXPERIMENT_COMPLETE | Pinned E5-small safe snapshot recovered and offline multilingual smoke passed. 400 strategy/query rows; E5 nDCG .978057, RRF E5 .989542; paired analysis and CSV recorded. See NEURAL_RETRIEVAL_REPORT.md. Dev only. |
| RR-13 | RRF audit | FIXED_VERIFIED | Legacy hybrid not pure RRF; conventional k=60 opt-in primitive, tests and dev/pilot comparisons. |
| RR-14 | Linear fusion | FIXED_VERIFIED | Min-max and rank score normalization, finite/empty/equal/missing/tie handling, sparse weight validation and tenant guard; tests and experiments. |
| RR-15 | Development-only tuning | EXPERIMENT_COMPLETE | 11 weights x two normalizations x five windows; near-zero gains at best. No default changes. |
| RR-16 | Candidate windows | EXPERIMENT_COMPLETE | 5/10/20/50/100, equal requested budgets except cap at 100; corpus size caveat; raw metrics. |
| RR-17 | BM25 + cross-encoder | EXPERIMENT_COMPLETE | Genuine local pinned mMARCO multilingual CE, four candidate families scored, no fallback; rank-only comparison. |
| RR-18 | Multilingual rerankers | IN_PROGRESS | One genuine model measured EN/FA; other candidates documented not evaluated. |
| RR-19 | Reranking optimization | IN_PROGRESS | Shared union scores for research efficiency, cache identity corrected; independent batch/latency optimization not established. |
| RR-20 | Reranker diagnostics | EXPERIMENT_COMPLETE | Per-query before/after metrics and ranks, severe regressions, language tradeoffs; neural-reranker-dev and research-analysis-dev. |
| RR-21 | Query taxonomy | EXPERIMENT_COMPLETE | Category summaries and explicit numeric/code query-only rule (43 exact-like/57 other); limited taxonomy. |
| RR-22 | Query-dependent fusion | REJECTED_WITH_EVIDENCE | Exploratory rule .959317 vs .976557, four severe losses; do not adopt current rule. |
| RR-23 | Adaptive routing | REJECTED_WITH_EVIDENCE | Counterfactual rule .977449, only one improvement, CI includes zero; no justification for added production complexity. Not a rejection of every adaptive method. |
| RR-24 | Acceptance criteria | FIXED_VERIFIED | METHODOLOGY defines future .01 minimum gain/noninferiority, language and security limits; proposed before new pilot outcomes. |
| RR-25 | Pre-fusion isolation audit | IN_PROGRESS | Tenant-specific service construction inspected, FAISS/sparse snapshot rejects wrong tenant, fusion guard; all backends/live paths not exhaustively audited. |
| RR-26 | Adversarial tenant evaluation | EXPERIMENT_COMPLETE | Two synthetic conflicting tenants, zero candidate scope violations in 384 pilot strategy/query combinations; foreign candidate tests, cache regressions; no broad API security proof. |
| RR-27 | Cache consistency | FIXED_VERIFIED | Prior three regressions and two newly reproduced component defects: hit/miss telemetry and transient neural-failure cache reuse; both red before fix, green after. Existing fingerprint and invalidation retained. Full authorization/concurrency matrix outstanding under RR-28/36. |
| RR-28 | Concurrency/failure handling | IN_PROGRESS | In-flight invalidation regression; full model failures/concurrent workload matrix not run. |
| RR-29 | Matched performance | IN_PROGRESS | Direct retrieval-only benchmark for 4 offline strategies, CE shared scoring; full neural strategy times, cold/resource/cache/concurrency matrix outstanding. |
| RR-30 | Corpus scalability | IN_PROGRESS | 100/1000/10000 synthetic total docs, two tenants, 12 queries per phase; no alternate tenant-count/concurrency sweep. |
| RR-31 | Pareto analysis | IN_PROGRESS | Small corpus BM25 and large exact-ID FAISS tradeoffs, CE cost; no real embedding or independent strategy resource matrix. |
| RR-32 | Configuration | TODO | New research primitives only; existing production configuration/defaults preserved. Public opt-in strategies not integrated. |
| RR-33 | CLI | IN_PROGRESS | Reproducible python -m scripts.verification commands; benchmark argparse interface; existing public CLI integration pending. |
| RR-34 | Report generation | FIXED_VERIFIED | Machine-readable artifacts and interim report, evidence index, methodology, security/scale/limitations and dataset cards. |
| RR-35 | Unit/regression tests | FIXED_VERIFIED | Fusion, statistics, cache and grouped pilot test modules; targeted suite passed; full CI pending. |
| RR-36 | Integration/security tests | IN_PROGRESS | Existing security suite + multi-tenant integration 282 pass; additional new live-service/backend matrix pending. |
| RR-37 | CI gates | IN_PROGRESS | PR workflow runs 48598081631 and 48598081623 at 36b728f succeeded: full suites 1204 passed/34 skipped each on 3.11 and 3.12, real PostgreSQL 23 passed, blocking static/security/dependency and build/smoke jobs passed. New checkpoint needs fresh CI; branch protection API returned 403. |
| RR-38 | Final regression audit | BLOCKED | Prior local 309 passed; local full pytest and broad MyPy incomplete. Prior HEAD remote full CI succeeded (see RR-37), new local combined evaluation/security/multi-tenant integration 311 passed (8 warnings); Ruff/Bandit passed. Current HEAD full local and remote gates not yet established. |
| RR-39 | Documentation | FIXED_VERIFIED | Bilingual READMEs and changelog, methodology/report/evidence/limitations. Historical results preserved. |
| RR-40 | Research transparency | FIXED_VERIFIED | Raw historical outputs, corpus hashes, pinned model and environment, commands, limitations and negative results committed; no fabricated independent judgment. |
| RR-41 | Release readiness | BLOCKED | Version/tag 1.0.0 unchanged; complete audit, final corpus and live CI absent; no release candidate or publication. |
| RR-42 | Community follow-up | FIXED_VERIFIED | COMMUNITY_FOLLOWUP_DRAFT.md prepared; not posted. |

## Evidence and continuation

- [Research report](docs/research/retrieval-optimization/FINAL_RESEARCH_REPORT.md), [methodology](docs/research/retrieval-optimization/METHODOLOGY.md), [evidence index with exact commands/files/test results](docs/research/retrieval-optimization/EVIDENCE_INDEX.md), [limitations](docs/research/retrieval-optimization/LIMITATIONS.md).
- All raw artifacts in `docs/research/retrieval-optimization/artifacts/`; pilot corpus in `evals/bilingual_corpus_v2_pilot/`. Scripts under `scripts/verification/`; tests under `tests/evaluation/`.
- Commit and PR tracking: [Draft PR #17](https://github.com/dibbed/tenant-rag/pull/17). Cache fix and regressions: `3c65d3fbc592a96ad628e7d3152a9019ae98ef50`; research, corpus, reports and initial evidence ledger: `b0a9363bab81f5792fff29bd414143817474f469`. The ledger follow-up commit is obtained with `git log --oneline -- RETRIEVAL_RESEARCH_PROGRESS.md`. PR is not merged; required CI and outstanding review must be checked before merge.
- Prioritize richer independently reviewed corpus, E5 candidate neural reranking, independently timed matched neural and concurrent performance, justified opt-in config/CLI integration, fresh full CI and release gate verification. Do not reset or rerun already completed work unnecessarily. Do not change production defaults or publish until evidence supports it.
