# Phase 6 methodology (development stage)

The research questions arose from community feedback about BM25 competitiveness. External feedback is a hypothesis, not proof.

- Source baseline: commit 0b5f945a84c85e278bc09330d513e4de6c029915, Windows 10, Python 3.12.8; exact dependency versions and corpus hashes are in artifacts/baseline-environment.json.
- Use only v1 development ranking outcomes for exploration. Held-out labels were inspected for split overlap, not scored for strategy selection. Preserve v1 byte-for-byte; future grouped splits must prevent family overlap and include multiple tenants and mixed-language queries.
- Candidate IDs must be tenant-scoped before fusion. Standard RRF uses reciprocal rank with k=60. Linear score fusion handles equal/negative/missing scores and deterministic ties. Sparse weight is explicitly defined; it differs from legacy alpha (dense weight).
- Candidate windows 5,10,20,50,100; single retriever 2*w capped at 100, hybrid w per arm. Use comparable total requested budgets; report actual unique counts and probe caps. Record stage ranks, candidate IDs, scores, missing relevant passages and failure attribution. The initial raw JSONL coarse failure field is superseded by active-source-aware attribution in the CSV and analysis JSON.
- nDCG/recall/MRR apply to answerable queries. Legacy citation and abstention metrics are evaluated separately, and extractive answers are not LLM outputs.
- Paired deltas match IDs exactly, ties tolerance 1e-8, severe nDCG loss >= .25. Cluster bootstrap and sign-flip by connected gold-document components, 2,000 repetitions seed 20261210. Holm across the 11 selected nDCG hypotheses; selection was after observing development, so exploratory only.
- Future acceptance criteria proposed here before any new held-out outcomes: improvement of at least .01 absolute nDCG@5 with paired CI excluding zero, or demonstrated lower resource use at noninferior quality (margin .01); language-specific degradation no more than .01; no increased severe losses without explicit review; zero tenant violations; passing regression/security gates; matched end-to-end p95 and resource budget reported. Freeze these rules, corpus hashes and model revisions before the future test. No production default changes until evidence meets criteria.
- Neural cross-encoder local cached snapshot only, no fallback, score each union once, no threshold. E5 runner uses explicit query/passage prefixes and normalized embeddings; model unavailable due to download timeout. No online provider query traffic.

## External references

- Cormack, Clarke, Buettcher (2009), Reciprocal Rank Fusion Outperforms Condorcet and Individual Rank Learning Methods: https://doi.org/10.1145/1571941.1572114
- Bruch, Gai, Ingber, An Analysis of Fusion Functions for Hybrid Retrieval: https://arxiv.org/abs/2210.11934
- Cross-encoder model card (Apache-2.0): https://huggingface.co/cross-encoder/mmarco-mMiniLMv2-L12-H384-v1
- E5-small model card (MIT, 384 dimensions): https://huggingface.co/intfloat/multilingual-e5-small
- Candidate alternatives, not evaluated: https://huggingface.co/BAAI/bge-m3 and https://huggingface.co/BAAI/bge-reranker-v2-m3
- Community-linked WarpSearch article was inaccessible during attempted retrieval; no claims attributed to it.
