# Synthetic grouped corpus v2 pilot

96 deterministic queries (64 dev, 32 held-out) and 48 bilingual policy records, split by 12 distinct policy families (8 dev, 4 held-out). Two tenants have same policy identifiers and different values; archive/current documents have conflicting numeric facts. Query cases cover English, Persian, mixed-language, exact identifiers, dates/versions, hard negatives and unanswerable ownership queries. No external content or customer data. MIT license under the repository license.

All labels are generated from authored synthetic policy facts and checked by the corpus integrity test. "verified" means mechanical fixture consistency only; no human relevance annotation or independent review occurred. Query templates include tenant name, family identifier and version, so this is not a robust semantic paraphrase or spelling-variation benchmark. More diverse natural queries, independent review, graded relevance and prompt-injection cases remain necessary before claiming a 300-600 query evaluation corpus.

Build: python -m scripts.verification.build_retrieval_corpus_pilot
Verify: python -m pytest tests/evaluation/test_research_corpus_pilot.py -q --no-cov

Frozen initial experiment: BM25, hash dense, standard RRF (k=60), linear min-max .9 sparse weight, 20 single or 10+10 hybrid candidates. Evaluate the dev/held-out families in disjoint tenant indexes. No tuning on this pilot's held-out results; it is a synthetic supplementary check, not external confirmation. See docs/research/retrieval-optimization/METHODOLOGY.md.
