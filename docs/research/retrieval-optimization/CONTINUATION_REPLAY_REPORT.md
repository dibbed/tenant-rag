# Phase 6 continuation: independent evidence replay and CI checkpoint

Source commit: `cc74439eca9486388d5ef284a32f30e0b3b17389`. ComputerPilot tunnel unavailable (server health returned client not seen for 300 seconds). No access to local Windows repository or model cache; no new model inference or held-out scoring. The independently executable replay consumed the exact committed E5 artifact and development query/corpus blobs listed in its output.

## Verification

- [Verification Pipeline](https://github.com/dibbed/tenant-rag/actions/runs/48601334165) and [package verification](https://github.com/dibbed/tenant-rag/actions/runs/48601334689) completed successfully for the source commit.
- Full suites: 1206 passed, 34 skipped per Python 3.11 and 3.12; coverage 53% on both. Security: 391 passed, 0 skipped per version. Real PostgreSQL RLS/auth: 23 passed. Blocking Ruff, MyPy, Bandit, dependency, container and verification summary passed. Optional-extra jobs are report-only. Packaging build and four clean install smoke tests passed; release-gate and publish skipped. Counts overlap; do not sum them.
- No proof of new-head full CI until a new run completes. Branch-protection administrative read previously returned 403.

## Independent artifact audit

Recomputed all five stored ranking metrics across 90 answerable queries and four strategies (1800 checks); exact match within 1e-10. Reconstructed both original fusion strategies' top-10 lists for all 100 queries (200 exact ranking matches). Checked 3663 candidate references against their tenant-scoped corpus records, zero violations. This checks stored evidence, not the live API.

## Exploratory neural fusion replay

132 configurations: two per-arm windows (5,10), eleven sparse weights, weighted RRF at four rank constants (10,30,60,100), reciprocal-rank normalized linear and min-max linear. 11880 answerable configuration/query combinations. No tuning on held-out data.

| Method | Window | Sparse weight | k | nDCG@5 | W/T/L vs BM25 | Severe losses |
|---|---:|---:|---:|---:|---:|---:|
| BM25 original | 20 requested | - | - | .976557 | - | - |
| Standard RRF original | 10 | .5 | 60 | .989542 | 7/81/2 | 1 |
| Best weighted RRF | 10 | 0.3 | 100 | 0.989542 | 8/79/3 | 2 |
| Best min-max linear | 10 | 0.4 | - | 0.988979 | 7/82/1 | 1 |
| Best rank-normalized linear | 5 | 0.6 | - | 0.990014 | 7/83/0 | 0 |

The best rank-normalized configuration has EN 0.988230, FA 0.991798, recall@5 1, mean unique union 6.922222 and candidate recall 1. Its mean gain over original RRF is 0.000472 (W/T/L 3/84/3). It is a development-selected candidate, not an accepted default. Weighted RRF did not exceed the original RRF aggregate nDCG. All results are replayed from stored prefixes, no independent timing or new model calls; actual candidate counts differ. The high-ceiling corpus and selection over 132 configurations preclude a confirmatory claim. Freeze candidates and comparison family before a genuinely new evaluation.

Gold rank diagnostics show the original RRF severe loss on dev_en_033 (hard negative; correct billing passage rank 1 in BM25, rank 2 in E5 and RRF); dev_fa_027 multi-document synthesis also regressed. Several English multi-document queries improved, including dev_en_030 where BM25 omitted one gold passage from its probe and E5 found it. These are observed rank changes, not claims about semantic causation. The replay artifact preserves deltas, language slices and actual candidate counts.

Reproduce from repository root with optional Node.js 18+ (no npm packages). Archive the existing replay output first or choose a separate checkout: the script refuses to overwrite an existing output.

```sh
node scripts/verification/replay_neural_fusion.mjs
```

## Corpus integrity fix

Independent audit of both existing corpora: 256 queries, no foreign gold document/citation IDs and no gold-passage/document inconsistencies found. The original validator did not scope gold document and required citation IDs by tenant, and accepted missing checksums for required files. Five regressions failed before the patch; after patch, seven focused tests passed. The tested original Python source matched Git blob e9aa1a87ed037e135e035faa8d3a9530a4acc845; the patched blob matches 7bce0dbcf3cc56ee1b4969669a419d2d284a375c, test blob 4fe2d98f8b23d22ecae012101dee0559fda82aee. Isolated Python 3.13 environment used the exact corpus module and the relevant normalization dependency slice, not a full installation. No API data leak established. Both existing corpora are unchanged.

```sh
python -m pytest tests/evaluation/test_corpus_scope.py -q --no-cov
```

Fresh full suite, Ruff/MyPy/Bandit, model inference, production concurrency and expanded corpus/independent review remain outstanding. No production retrieval default, version, tag, or protected branch changes.

## Subsequent CI finding and candidate corpus

CI at a158c1b2: package workflow passed, Verification Pipeline failed because Python 3.12 Hypothesis found sanitize_upload_filename('0..0') retains consecutive dots. 1212 passed, 1 failed, 34 skipped. Python 3.11 full tests and blocking static/security/dependency/container/PostgreSQL jobs passed; no gate weakened. The exact original isolation.py Git blob 6063431cb30d6a4cdad067df4c8619c553d5c313 was reproduced in an isolated Python environment. Five of nine deterministic cases failed before, nine passed after collapsing adjacent dots following NFKC and filtering; ordinary names and multi-extension names preserved. Seed 20261210, 50000 random cases over selected ASCII/control/Unicode characters passed original filename invariants. Combined corpus and filename tests: 16 passed. Hypothesis unavailable in sandbox; the existing repository property test now includes deterministic examples without changing the suite manifest. Patched blob 5c892a491f32fd1a672a3ae996078f5b983aff8b. No actual path traversal or cross-tenant exposure demonstrated. Fresh CI necessary.

V3 candidate corpus under `evals/bilingual_corpus_v3_candidate/`: 300 proposed queries, 120 passages, 30 families, nine dependency groups, two tenants, proposed 200/100 split. Mechanically checked identity, tenant scope, exact duplicate and lexical overlap, with SHA256 manifest and blind review packet. All 300 labels pending; no retrieval scores, independent judgments, semantic duplicate review or final freeze. Do not use the release validator to certify these proposed labels. No changes to v1/v2 or production retrieval defaults.
