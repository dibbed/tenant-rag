# V3 AI-assisted exploratory review and execution (2026-12-10)

## Provenance and review outcome

The owner requested AI review because independent human review was not available. The assistant reviewed both tenant-scoped exported packets without consulting the proposed labels during the first pass, then compared with the proposals. This is a single-model review with prior project context, not independent review, human review, or evidence of inter-rater reliability. Independent human review count: zero. No human identity was fabricated.

- 300/300 questions reviewed (Alpha 260, Beta 40), 120 source passages, 270 answerable and 30 unanswerable. Both submissions mechanically validated with zero missing IDs. Answerability agreed with the proposals on 300/300; this is agreement with the proposal, not independent agreement.
- Nine required evidence sets were narrowed (optional second passage was not necessary): see adjudication.json. Five ambiguities remain in the data but are excluded from primary summaries: attachment preview and search pagination duration start events; consent revocation UI location; regional residency error-counter classification; usage metering sandbox/experimental distinction.
- All 104 flagged question/passage pairs reviewed, including 30 cross-split flags. No full semantic duplicate identified across splits in this flagged set; two same-split partial overlaps retained. This does not establish absence of leakage or independent verification.
- Original candidate remains unchanged and pending. The separate snapshot evals/bilingual_corpus_v3_ai_reviewed_pilot declares AI_REVIEWED_EXPLORATORY_NOT_RELEASE and independent_human_review_count=0. Both candidate and pilot are rejected by the normal release corpus validator; separate experimental verification checks manifest/artifact checksums. The protocol and labels were committed before scoring at 98143666223f2c5514e1388ec2656fc7c20f6f68. Primary split sizes: 198 development (178 answerable) and 97 provisional second split (87 answerable); all five ambiguity rows are still scored separately. The second split has been evaluated and is no longer untouched. No post-result tuning.

## Retrieval

Run: python -m scripts.verification.run_v3_ai_pilot retrieval (local cached pinned multilingual E5-small, revision 614241f622f53c4eeff9890bdc4f31cfecc418b3). Four strategies, 300 queries each, 1,200 rows. Separate per-split/per-tenant indexes, 20 single-arm vs 10+10 hybrid, top 5, RRF k=60, rank-linear sparse weight 0.9. No fallback and zero observed cross-tenant candidates. Direct in-process retrieval timings; shared model/index and pooled memory, not server timings.

| Split | Strategy | nDCG@5 | Recall@5 | Complete evidence@5 | p95 ms |
|---|---|---:|---:|---:|---:|
| Dev | BM25 | .482232 | .533708 | .500000 | .2347 |
| Dev | E5 | .478428 | .514045 | .483146 | 25.6877 |
| Dev | RRF | .501664 | .556180 | .522472 | 28.1003 |
| Dev | Linear | .490269 | .550562 | .516854 | 29.5129 |
| Second | BM25 | .534415 | .568966 | .528736 | .1878 |
| Second | E5 | .615405 | .678161 | .643678 | 23.9990 |
| Second | RRF | .587739 | .666667 | .632184 | 20.8259 |
| Second | Linear | .579484 | .678161 | .643678 | 20.6756 |

Second split paired vs BM25: E5 +.080990 (cluster bootstrap CI [.025144,.105023], 3 severe losses), RRF +.053324 (CI [.016554,.089151], 2 severe losses), linear +.045069 (CI [0,.072175], 0 severe losses). Only three dependency clusters; Holm-adjusted sign-flip p=.76012 for each. Dev has six groups; all adjusted p>.39. Positive point estimates and bootstrap intervals alone are not sufficient for generalization. The earlier easier corpus's near-ceiling metrics do not generalize here. Dev quality/latency Pareto: BM25 and RRF; second split: BM25, linear, RRF, E5 (different latency-quality tradeoffs). These frontiers use nDCG and p95 only; no per-strategy resource or deployment recommendation. Two reranker entrypoints on the V3 RRF candidate trace are implemented, but not executed in this checkpoint (the earlier V1 pinned two-model experiments remain valid).

## Local generative feasibility

Pinned Qwen/Qwen2.5-0.5B-Instruct at 7ae557604adf67be50417f59c2c2f167def9a775, safe local snapshot, CPU, native BF16, deterministic decoding, 64 new tokens, no provider or fallback. FP32 initial loading failed MemoryError; full BF16 probe cancelled after three calls (no durable rows). Reduced to a purposive six-query subset of the 12 frozen dev IDs before inspecting answers. Command: python -m scripts.verification.run_v3_ai_local_generation --feasibility-only. All 18 calls completed; durable journal and summary. Peak sampled process RSS 2,517,598,208 bytes. Actual retrieval replay matches the frozen trace; oracle uses gold evidence only. No server/concurrent serving.

| Mode | Mean lexical correctness | Abstention accuracy | Citation F1 | p95 end-to-end ms | Possibly truncated |
|---|---:|---:|---:|---:|---:|
| BM25 | .36805 | 4/6 | .166667 | 26495.6653 | 1/6 |
| RRF | .253467 | 4/6 | .166667 | 25646.9756 | 3/6 |
| Oracle | .388883 | 5/6 | .166667 | 14836.6553 | 2/6 |

Lexical correctness is not independent semantic grading. Citation F1 can award credit for an empty citation set on an unanswerable query even when the answer hallucinates, and citation parsing only counts the specified bracket form. Inspect answers jointly with evidence. Examples: sso_provisioning_02 misses the gold passage under both retrievers and returns incorrect answers even with oracle evidence (also wrong response language); audit_export_09 is unanswerable and the two retrieval contexts provoke unsupported RSA/SHA-256 claims while oracle abstains; invoice_proration_06 misses the second required passage in both retrieval contexts and all three completions hit the token limit; api_idempotency_05 abstains in all three modes despite sufficient gold evidence. These separate retrieval and generator failure modes but do not estimate their population rates. No claims of injection safety from the small lexical marker check.

## Regressions and verification

- Metadata rerank short batches bypassed the asynchronous validated inference path; timeout failed to bound the caller, NaN/Inf or misaligned/non-scalar scores could be consumed. Route through existing serialized off-loop inference, validate and fallback; metadata caller now has bounded timeout and returns original order when timed out.
- Advanced content dedup used a hash of only the first 100 characters; now full text equality preserves distinct policy text with common prefixes while dropping exact duplicate content.
- New test file tests/evaluation/test_metadata_reranking_boundary.py: six failures before patch, six pass after; focused rerank suite 14 passes; broader affected suite 51 passes, four dependency warnings. Snapshot review/validation targeted suite 25 passes before these fixes. Whole-tree Ruff passes; changed-file Bandit medium/high passes. Remaining error logging and full serving/backend concurrency audit not claimed closed.
- Prior exact source 66b8e7a465748e58e6cb7546df9bdb9b126fa85b: Verification Pipeline run 48627663174 all 20 jobs success, full 1252 pass/34 skip on both Python versions, 400 security pass/no skips each, PostgreSQL 23 pass. Package run 48627663197 build + four clean wheel/sdist smoke jobs successful, installed CLI corpus audit/export/retrieval verified. Release/publish skipped. New head requires fresh CI.
- No production defaults, main, release or tag changes. RR-08's AI alternative complete but independent review requirement remains unmet; RR-33 installed CLI scoped verification complete. Full real LLM sample, V3 rerank replay, independent held-out evidence, live multi-tenant/backend serving performance, broader audit and release remain open.

## Evidence

- artifacts/v3-ai-review-alpha.json, v3-ai-review-beta.json, v3-ai-pair-adjudication.json; frozen manifest includes hashes.
- artifacts/v3-ai-pilot-retrieval.json (1,200 rows and matched statistics).
- artifacts/v3-ai-pilot-local-generation-sample6.json and .jsonl (18 rows and raw generated answers; synthetic corpus, not customer data).
- scripts/verification/build_v3_ai_review_snapshot.py, run_v3_ai_pilot.py, run_v3_ai_local_generation.py; tests/evaluation/test_v3_ai_snapshot.py.
