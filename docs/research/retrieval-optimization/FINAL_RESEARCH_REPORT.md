# Retrieval research: interim development results

Date: 2026-12-10. Base: 0b5f945a84c85e278bc09330d513e4de6c029915. This is an interim Phase 6 report, not release readiness or an independent benchmark.

## Findings

The existing hybrid implementation combines lexical/dense scores, rank and consensus bonuses; it is not standard reciprocal rank fusion. Retain the current production defaults; the new algorithms are research-only.

| Existing runner, 100 dev queries | Recall@5 | MRR | nDCG@5 | p95 ms |
|---|---:|---:|---:|---:|
| BM25 | .9944 | .9759 | .9766 | 4.65 |
| Hash dense | .9222 | .9078 | .9021 | 77.008 |
| Legacy hybrid | .9944 | .9630 | .9650 | 23.372 |
| Legacy hybrid + heuristic reranking | .9944 | .9815 | .9815 | 50.014 |

Existing-runner timing includes extractive response generation. The embedder is deterministic feature hashing, not a neural embedding model. The six baseline cache checks passed. Historical v1 held-out numbers remain historical; the separate grouped v2 pilot has its own held-out evaluation.

## Matched candidate budget, development-only

90 answerable queries; 10 unanswerable queries are preserved in traces but not given retrieval rank metrics. Single retrievers request 20 candidates, hybrid requests 10+10. Ranking metrics are calculated from reusable candidate prefixes; the experiments do not establish strategy-specific latency.

| Strategy | nDCG@5 | MRR@10 | Recall@5 | W/T/L vs BM25 (nDCG@5) | Severe losses |
|---|---:|---:|---:|---|---:|
| BM25 | .976557 | .975926 | .994444 | 0/90/0 | 0 |
| Hash dense | .902122 | .912963 | .922222 | 2/75/13 | 11 |
| Standard RRF | .956984 | .950926 | .994444 | 4/80/6 | 6 |
| Min-max linear 50% sparse | .952595 | see artifacts | see artifacts | 1/81/8 | 5 |
| Min-max linear 90% sparse | .974042 | see artifacts | see artifacts | 1/88/1 | 1 |

125 configurations, 12,500 per-query rows: windows 5, 10, 20, 50 and 100; two standalone strategies, RRF, and two score normalization methods across 11 sparse weights. The 100-window case is not strictly matched due to the probe limit. Corpus size limits the useful range; window 50 linear .9 has nDCG .977449 (1 win, 89 ties, zero losses, delta +.000892). No production weight selection based on these results.

## Genuine neural cross-encoder

Pinned cached model cross-encoder/mmarco-mMiniLMv2-L12-H384-v1, revision 1427fd652930e4ba29e8149678df786c240d8825. CPU, four Torch threads, no heuristic fallback. The rank-only experiment uses shared union scoring with candidate-specific rankings, not the production threshold filter.

| Candidate strategy | Before nDCG@5 | After nDCG@5 | Delta vs BM25 after reranking |
|---|---:|---:|---:|
| BM25 | .976557 | .973241 | -.003316 |
| Hash dense | .902122 | .974254 | -.002303 |
| RRF | .956984 | .970307 | -.006250 |
| Linear .9 | .974042 | .970307 | -.006250 |

BM25 CE: English .963099 to .948265, Persian .990014 to .998216. Union scoring p50/p95/p99 534.267/766.53/1076.91 ms, load 3836 ms, sampled peak process RSS 1,443,065,856 bytes; weights 470,592,698 bytes. These figures are not independent strategy timings or production SLA measurements.

E5-small pinned revision 614241f622f53c4eeff9890bdc4f31cfecc418b3 download timed out after 240 seconds. Offline-only runner prepared, no result claimed. No real dense-vs-BM25 superiority conclusion is justified.

## Paired statistics, language and routing

28 gold-document connected clusters; 2,000 bootstrap/sign-flip samples, seed 20261210. Unadjusted percentile confidence intervals and Holm-corrected exploratory permutation p-values are separate. No comparison in the selected family of 11 has Holm p < .05. Standard RRF delta -.019573, 95% CI [-.045051,.002429]; window-50 linear .9 delta +.000892, CI [0,.003010]. These are development-selected exploratory comparisons, not confirmatory held-out estimates.

BM25 nDCG EN .963099 / FA .990014; hash dense .855341 / .948903; RRF .944941 / .969027; linear .9 .956286 / .991798. No mixed-language v1 queries. Query-only numeric/code heuristic: 43 exact-like, 57 others; using BM25 for exact-like and linear .9 otherwise gives .977449, only one win. Using .9 for exact-like and .5 otherwise gives .959317, four severe losses. Counterfactual routing; cost and generalization not validated.

## Correctness/security

Three failing-before-fix tests reproduced cache collision across distinct candidate sets with same query/count, including direct reuse of a reranker instance across tenants, and mutable cached documents. New fingerprint includes ordered document identities/content/metadata/embedding/score and model inputs; defensive copying and invalidation generation guard prevent stale insertion after invalidation. Tenant service invalidates reranker cache along with keyword cache on document mutation. The normal service partitions retrievers by tenant; an API cross-tenant leak was not established. Fusion explicitly rejects foreign candidate tenants rather than filtering silently. Final combined evaluation, security and multi-tenant integration suite passed 309 tests locally (8 warnings). This is not a proof of all backend or live-service isolation. Full pipeline and release gates remain pending.

## Corpus and decision

V1 has 48 passages/doc records and 160 queries (100 dev/60 held-out), EN/FA balanced. All evaluation queries are for tenant_alpha. All 36 unique held-out gold documents are in the 38 development gold documents. Exact normalized query disjointness is not document-family independence. The manifest's engineering review is not independent annotation. New held-out outcomes were not used for tuning. Do not interpret historical held-out numbers as fresh confirmation.

## Grouped pilot and scaling

The new v2 synthetic pilot has 96 queries, 48 records, 12 disjoint policy families, two tenants, and EN/FA/mixed queries. The four fixed configurations were selected before the pilot held-out run. Dev nDCG@5: BM25 1, hash dense .992311, RRF .992311, linear .9 1; held-out: BM25 1, hash dense .984622, RRF .984622, linear .9 1 (24 answerable held-out queries). No foreign candidate passed the scope guard in the 384 strategy/query combinations. This high ceiling and templated structure make it unsuitable as independent generalization evidence. See [dataset card](DATASET_CARD.md).

At window 10, hash dense did not outperform BM25 on any aggregate v1 query category; both tied in numeric/temporal and negation/conditional. Larger deficits occur in prompt injection, multi-document synthesis and hard negatives. Individual wins and losses remain available in artifacts. These observations cannot establish which semantic query categories benefit from neural embeddings.

Synthetic sequential scale to 10,000 total docs was completed. Repeat p95 at 100 docs: BM25 .2248 ms, hash dense 1.5924 ms; at 10,000: BM25 9.9013, hash dense 2.0735, RRF 11.2083, linear 10.7095 ms. All recall@5=1 on this exact-ID workload. Small-corpus BM25 has a good observed quality/latency tradeoff; at larger sizes vector search can be faster. No universal Pareto winner for real semantic workloads, Persian-heavy deployments or concurrent service traffic is established. See [performance report](PERFORMANCE_REPORT.md).

## Continuation: genuine neural dense retrieval

The previous E5 download blocker was resolved on the same research branch. See [neural retrieval report](NEURAL_RETRIEVAL_REPORT.md) for the actual pinned offline E5 experiment, artifact hashes and paired statistics. E5 dense .978057, RRF E5 .989542, linear E5 .983531, against reproduced BM25 .976557 nDCG@5 (90 answerable development queries). RRF delta +.012986; clustered 95% CI [-.003662,.032499], Holm p .4048 and one severe loss. Linear delta +.006974 with no losses, below the .01 threshold. No new held-out or production-quality inference.

Two additional component-level reranker defects were reproduced: fresh scoring was reported as a cache hit and actual hits were unrecorded; a transient neural failure cached heuristic results, preventing a recovered model from being retried on identical inputs. The fix records actual cache status and bypasses cache insertion for transient neural fallback. Two new red-to-green regressions plus the existing evaluation suite passed (29 tests). No API-level cross-tenant leak was established.

Previous remote HEAD 36b728f: Verification Pipeline and packaging checks succeeded, including full 3.11/3.12 test runs (1204 passed, 34 skipped each), real PostgreSQL (23 passed), blocking mypy/Ruff/Bandit and dependency gate. These are historical remote results at that exact commit, not proof for later changes.

Decision: keep production retrieval strategy and model defaults unchanged. Keep experimental code opt-in/offline. Do not publish a release or claim better generalization. See [methodology](METHODOLOGY.md), [evidence index](EVIDENCE_INDEX.md), and the [42-task ledger](../../../RETRIEVAL_RESEARCH_PROGRESS.md) for incomplete work.

## Independent replay continuation

See [continuation report](CONTINUATION_REPLAY_REPORT.md). All 1800 stored ranking metric checks and 200 ranking reproductions match. E5 fusion grid: 132 development-only configurations; best rank-normalized linear .990014, seven wins/no losses against BM25 on v1 dev. No new held-out or production latency claim. Source-head CI succeeded, but new-head verification and local tunnel remain outstanding. No defaults changed.

## Reconnected neural continuation

See [neural reranking and runtime report](NEURAL_RERANKING_RUNTIME_REPORT.md): real E5 candidate CE rank-only declines across all four strategies, threshold .7 substantially regresses, direct matched E5 retrieval timings and public CE cache/concurrency measurements recorded. No production retrieval default change.
