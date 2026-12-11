# Retrieval-only performance and scale

Measured on synthetic exact-SKU bilingual policy documents using actual FAISS and SimpleKeywordStore, deterministic hash embeddings, 2 tenants, 12 queries per phase, sequential. Single strategy requested 20 candidates; fusion 10+10. Rotate order; each strategy independently retrieves. No generation or reranking. All four strategies had recall@5=1 on this easy workload; zero candidate scope violations.

| Total docs | BM25 repeat p95 ms | Hash dense | RRF | Linear .9 | Pooled build s | Persisted MB | Sampled peak RSS MB |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 100 | .2248 | 1.5924 | 2.2069 | 1.7997 | .080 | .461 | 565.9 |
| 1000 | 1.3113 | 3.4169 | 3.9599 | 7.8598 | .700 | 4.616 | 591.9 |
| 10000 | 9.9013 | 2.0735 | 11.2083 | 10.7095 | 9.179 | 46.194 | 802.5 |

The 10k result is a useful counterexample to assuming BM25 is always the fastest. Dense is feature hashing + FAISS, not neural encoding. Resource readings include both indexes and process imports, not separate per-strategy peaks. Only 12 samples per phase, p95/p99 often equal maximum; not a production capacity claim. Repeated query phase is warm process, not a guaranteed cache hit. No concurrent or alternate tenant-count benchmark in this run.

Reproduction: python -m scripts.verification.benchmark_retrieval_research scale --sizes 100 1000 10000 --tenants 2 --queries 12

Full p50/p95/p99, QPS, per-query stage latency, CPU and index footprint are in artifacts/synthetic-scale.json. Neural cross-encoder shared union timing is in artifacts/neural-reranker-dev.json, not comparable to independent strategy latency. New genuine E5 development probes: BM25 p95 .209 ms, E5 dense 29.815 ms, RRF E5 estimated 30.020 ms. E5 model load 2231 ms, pooled build 783 ms, sampled peak process RSS 1,427,701,760 bytes. See NEURAL_RETRIEVAL_REPORT.md; hybrid latency is estimated, not independently timed, and no concurrent capacity claim is made.

## Direct neural and reranker runtime

The later [neural reranking and runtime report](NEURAL_RERANKING_RUNTIME_REPORT.md) supersedes estimated hybrid timing for the tested v1 dev workload: direct repeat BM25 p95 .216 ms, E5 RRF 28.636 ms, rank-linear 5+5 25.890 ms. Public CE p95 cold cache 243.612 ms, confirmed warm 24/24 hits .266 ms, widths 4/8 905.980/1883.110 ms. No HTTP capacity claim.
