# Phase 6: genuine multilingual dense retrieval (development)

## Recovery and provenance

Checkpoint: 36b728fcc3d44bdbfb97458f753900e25f67b5f5. The previous timeout is historical. The pinned snapshot of [multilingual-e5-small](https://huggingface.co/intfloat/multilingual-e5-small), revision 614241f622f53c4eeff9890bdc4f31cfecc418b3, was downloaded successfully using the existing Hugging Face cache, two workers, explicit safe-weight/tokenizer/config allowlist and HF_HUB_DISABLE_XET=1 (TLS verification unchanged). The first offline load attempt failed with IncompleteSnapshotError because the installed Hub required all repository files unless allow_patterns was supplied. The corrected runner explicitly checks the nine required files and loads locally. No token, remote inference, or heuristic fallback was used.

Model: MIT; 384 dimensions, maximum 512 tokens, mean pooling and normalized embeddings; query/passage prefixes follow the official model card. Safe weights: 470,641,600 bytes. Local smoke test and the runner both verified four English, Persian, mixed-language and passage vectors with finite unit-normalized values. Exact model revision, runner hash, corpus hashes and installed dependencies are in the raw artifact. Windows 10, Python 3.12.8, 8 logical processors, 4 Torch threads, CPU only, about 16 GB physical RAM. No GPU inference. No held-out query outcomes were evaluated.

## Results

Same v1 development corpus and 100 queries (90 answerable; 45 EN, 45 FA). 20 requested candidates for each single retriever; fusion uses 10 per arm. All four strategies used the same actual BM25 and tenant-scoped FAISS indexes. Unanswerable rows remain in the artifact without ranking metrics. No answer generation.

| Strategy | nDCG@5 | EN | FA | Recall@5 | MRR@10 | p95 ms |
|---|---:|---:|---:|---:|---:|---:|
| BM25 | .976557 | .963099 | .990014 | .994444 | .975926 | .209 |
| E5 dense | .978057 | .966252 | .989862 | 1 | .973148 | 29.815 |
| E5 RRF | .989542 | .989070 | .990014 | 1 | .988889 | 30.020 |
| E5 linear .9 sparse | .983531 | .975263 | .991798 | 1 | .975926 | 30.007 |

BM25 reproduced its prior retrieval-stage nDCG@5. Historical hash dense .902122 and hash RRF .956984 are different model configurations, not simultaneous timing measurements. Neural RRF changes the direction of the observed quality comparison; this does not establish a general advantage.

Model load 2231 ms, pooled index construction 783 ms, sampled peak process RSS 1,427,701,760 bytes. BM25 p50/p95/p99 .148/.209/.253 ms; E5 dense 17.533/29.815/50.816 ms; RRF 17.719/30.020/50.948 ms. Single retrieval probe timings include query processing/encoding; hybrid timings are sums of single 20-candidate probes plus fusion, not independently timed 10+10 paths. RSS is pooled, not per-strategy. No concurrent API throughput or live LLM quality claim.

## Paired exploratory inference

90 matched answerable query IDs; 28 gold-document connected clusters; seed 20261210, 2,000 cluster bootstrap/sign-flip samples. Holm correction across the three neural-strategy comparisons against BM25; separate unadjusted CIs.

| Strategy | Delta nDCG@5 | 95% CI | W/T/L | Severe losses | Holm p |
|---|---:|---|---|---:|---:|
| E5 dense | +.001500 | [-.031801,.031721] | 8/77/5 | 4 | .9320 |
| E5 RRF | +.012986 | [-.003662,.032499] | 7/81/2 | 1 | .4048 |
| E5 linear .9 | +.006974 | [.000882,.017431] | 4/86/0 | 0 | .4048 |

RRF exceeds the numerical .01 gain criterion but its CI includes zero and it has a severe regression. Linear's unadjusted CI excludes zero but its mean gain is below .01 and the Holm test is not significant. Dense does not establish noninferiority. The prior v1 corpus is small, high-ceiling, and has document-family overlap; none of these are confirmatory held-out claims. No strategy meets the full production acceptance gate. Retain defaults.

## Reproduction

From the repository root in the locked/development environment with the pinned snapshot cached:

```powershell
$env:HF_HUB_OFFLINE = '1'
$env:TRANSFORMERS_OFFLINE = '1'
python -m scripts.verification.run_neural_dense_research
python -m scripts.verification.analyze_neural_dense_research
```

The runner overwrites its output on rerun; archive old output before rerunning. Evidence:
- artifacts/neural-dense-dev.json (400 per-query strategy records; SHA256 37e7adc4e0eccf6f7e4a9eaa289e9769b94a7757e98807bca7713b735fc1e52e at this checkpoint).
- artifacts/neural-dense-analysis-dev.json (paired results, language/category slices and adjusted tests).
- artifacts/neural-dense-per-query-dev.csv (readable 400-row export).

Outstanding: expanded and independently assessed corpus; untouched held-out evaluation; real neural reranking of E5 candidates; independent matched candidate timing, resource profiling, concurrent workloads, additional feasible model comparison and production validation. No new release or merge authorized.
