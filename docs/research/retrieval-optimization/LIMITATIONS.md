# Outstanding limits and release decision

- Historical E5-small download timeout resolved. One real E5 neural dense model now measured on v1 development; other dense and reranker models, E5 candidate cross-encoder reranking, and held-out neural results remain unmeasured. See NEURAL_RETRIEVAL_REPORT.md.
- V1 is small, high-ceiling, and has document-family overlap. V2 pilot is synthetic and templated, with a similarly high ceiling; no independent labels, not the requested full 300-600 query corpus.
- Adaptive and query-dependent routing were counterfactual on stored development lists, not deployed. Production strategy settings and defaults remain unchanged.
- Performance is local sequential synthetic scaling, not concurrent live-service throughput; per-strategy cold neural memory, failure rates, and cache-hit comparisons are incomplete.
- Full pytest was cancelled after passing the 17% progress marker; final outcome unknown. MyPy broad attempt timed out with missing local dependencies/type stubs; a reduced-scope check of two new pure modules passed. Ruff repository-wide and Bandit medium/high passed. No final release candidate or publication is authorized by this incomplete evidence.
- The community-linked external article could not be opened; references elsewhere are methodological context, not project measurements.
- Remaining work is tracked in RETRIEVAL_RESEARCH_PROGRESS.md. Do not treat this interim report as the full definition of done.

The reconnected neural experiment and runtime benchmark are development-only, use v1 synthetic data and one CE model; V3 pending labels and proposed held-out were not scored. Thread offload cannot interrupt native inference, and the per-instance lock does not bound global model concurrency. No production default or release claim. See NEURAL_RERANKING_RUNTIME_REPORT.md.
