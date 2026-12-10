# Phase 6: Retrieval Research & Optimization

Base: `0b5f945a84c85e278bc09330d513e4de6c029915` (remote main). Branch `research/phase6-retrieval-optimization` created from origin/main; local main, v1.0.0 and pre-existing untracked prompt preserved. First fetch failed Windows trust chain; command-local OpenSSL backend succeeded without disabling TLS. GitHub PR #15 merged; #16 open; base push Verification Pipeline succeeded. Source version 1.0.0. No new release authorized.

This is an evidence-backed interim ledger, not the full definition of done. Statuses apply to scoped experiments as described, not generalized production claims. Some independent tasks ran concurrently; grouped pilot was created after v1 exploration, and fixed pilot configurations were chosen before pilot held-out scoring. V1 historical held-out outcomes were not used for new tuning. No post-pilot held-out tuning.

Status counts: VERIFIED_EXISTING=1; EXPERIMENT_COMPLETE=16; FIXED_VERIFIED=11; IN_PROGRESS=11; BLOCKED=1; REJECTED_WITH_EVIDENCE=2; TODO=0. Terminal scoped tasks: 30/42 (71.4%); not a measure of release readiness.

| Task | Objective | Status | Evidence / remaining work |
|---|---|---|---|
| RR-01 | Repository state | VERIFIED_EXISTING | Base/remote/PR and branch protection, version, evaluation/production call paths inspected; main and pre-existing prompt preserved. |
| RR-02 | Reproduce baseline | EXPERIMENT_COMPLETE | capture_retrieval_baseline; four strategies, 100 dev queries, six cache checks; first 45 s attempt timed out, retry succeeded. |
| RR-03 | Per-query evaluation | FIXED_VERIFIED | research_fusion; run_retrieval_research + analyze; 12,500 rows, JSONL/CSV, stable IDs/ranks/metrics. Neural and legacy output separate. |
| RR-04 | Paired win/tie/loss | EXPERIMENT_COMPLETE | 125 configurations; matched ID, tolerance and severe losses; research-analysis-dev.json. |
| RR-05 | Failure attribution | IN_PROGRESS | E5 reranker before/rank-only/threshold losses recorded. New 400 matched dev actual-vs-gold-only extractive rows distinguish missing evidence, selection-supported and oracle-fails cases. Real generative LLM attribution remains pending; no provider/local generator authorized/configured for experiment. |
| RR-06 | Language evaluation | EXPERIMENT_COMPLETE | Separate EN/FA v1 summaries; grouped pilot includes bilingual, no claim of external coverage. |
| RR-07 | Corpus audit | EXPERIMENT_COMPLETE | Prior overlap/language review; both v1 and v2 gold/citation tenant IDs checked across 256 queries, no mismatches. Validator gaps in document-level scope and required checksums reproduced and patched; 7 isolated tests passed, full CI pending. |
| RR-08 | Expanded corpus | IN_PROGRESS | V3 candidate: 300 AI-authored questions, 120 passages, 30 families, 9 grouped dependencies and two tenants. Executable tenant-scoped blind export/validation/comparison; genuine pinned E5 semantic screen flagged 31 question and 73 passage pairs, including 30 cross-split flags. Independent judgments, adjudication and final freeze remain pending. See V3_REVIEW_WORKFLOW.md. |
| RR-09 | Frozen splits | FIXED_VERIFIED | Prior v2 grouped pilot freeze remains valid. V3 has a proposed 200/100 grouped split; no final freeze or scoring yet, pending independent review. |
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
| RR-25 | Pre-fusion isolation audit | IN_PROGRESS | Explicit foreign metadata reaching generation and caller ownership override reproduced and fixed; tenant-aware keyword/fusion and pre-reranker guards added. Four new security regressions pass. Legacy unlabelled documents rely on partition; full live/backend/authorization audit remains open. |
| RR-26 | Adversarial tenant evaluation | EXPERIMENT_COMPLETE | Two synthetic conflicting tenants, zero candidate scope violations in 384 pilot strategy/query combinations; foreign candidate tests, cache regressions; no broad API security proof. |
| RR-27 | Cache consistency | FIXED_VERIFIED | Prior reranker cache regressions fixed. Five new red-to-green semantic cache version regressions: exact explicit namespace matching and generation boundary version bump. Full authorization/concurrency matrix outstanding under RR-28/36. |
| RR-28 | Concurrency/failure handling | IN_PROGRESS | Invalid output and ineffective timeout reproduced; finite/aligned scores and serialized off-loop inference patched, deterministic tests and real wrapper 96 calls pass. Global/multi-tenant server contention and full failure matrix remain. |
| RR-29 | Matched performance | IN_PROGRESS | Direct E5 independent matched budget timings for 7 configs, 1400 sequential and 504 batch arrival rows; real CE cache and batch probe. Separate cold-process/resource and end-to-end generation/server measurements pending. |
| RR-30 | Corpus scalability | EXPERIMENT_COMPLETE | Prior 100/1000/10000 sequential sweep plus 1k/2,5,10 tenants and 10k/10 tenants, arrival widths 1/4/8, 24 matched queries/strategy/cell, 1152 rows, zero observed scope violations/errors. Synthetic in-process workload only; real server capacity not claimed. |
| RR-31 | Pareto analysis | IN_PROGRESS | Direct dev quality/p95 frontier and new extractive/second-reranker/scale measurements available. Full independent resource and held-out frontier pending; no deployment recommendation. |
| RR-32 | Configuration | IN_PROGRESS | Validated opt-in ResearchConfig and CLI window/top-k/sparse-weight/normalization implemented. Production integration deferred because acceptance criteria not met; no production default changes. |
| RR-33 | CLI | IN_PROGRESS | Public corpus-review commands plus retrieval-research implemented, real dev run and fixture tests pass. Clean installed wheel/sdist smoke extended; fresh CI verification pending. |
| RR-34 | Report generation | FIXED_VERIFIED | Machine-readable artifacts and interim report, evidence index, methodology, security/scale/limitations and dataset cards. |
| RR-35 | Unit/regression tests | FIXED_VERIFIED | New finite/aligned neural output and timeout tests; combined focused suite 326 passes (8 warnings) on final local source; Ruff/Bandit passed. |
| RR-36 | Integration/security tests | IN_PROGRESS | Prior ownership regressions verified; new cache version tests increased manifest to 400 (5 added, zero removed), 34 cache/eval/integration tests pass. Fresh security gate and live-service/backend matrix pending. |
| RR-37 | CI gates | IN_PROGRESS | 9d505484 both workflows success: 1213 passed/34 skipped per Python, security 391 each, PostgreSQL 23, blocking static/dependency/container and package gates. 89c56ab9 both workflows succeeded: 1221 passed/34 skipped per Python, security 391 on 3.12, real PostgreSQL 23, blocking static/dependency/container and clean package gates passed. 72c4f0c: all 20 verification jobs and package smoke succeeded, 1242 passed/34 skipped each Python, 395 security each, PostgreSQL 23. New commits require fresh CI. |
| RR-38 | Final regression audit | IN_PROGRESS | ComputerPilot reconnected and branch fast-forwarded. Prior 72c4f0c exact-head full CI succeeded. New combined research/CLI/cache/eval/integration current-source run 106 pass, no skips/failures; Ruff and changed-file Bandit pass. Dependency-following local MyPy timeout, restricted check passed after repair; fresh new-head CI required. |
| RR-39 | Documentation | FIXED_VERIFIED | Bilingual READMEs and changelog, methodology/report/evidence/limitations. Historical results preserved. |
| RR-40 | Research transparency | FIXED_VERIFIED | Raw historical outputs, corpus hashes, pinned model and environment, commands, limitations and negative results committed; no fabricated independent judgment. |
| RR-41 | Release readiness | BLOCKED | Version/tag 1.0.0 unchanged; source-head CI green but expanded corpus, untouched held-out, full neural/security/performance audit and new-head CI outstanding. No release candidate or publication. |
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
