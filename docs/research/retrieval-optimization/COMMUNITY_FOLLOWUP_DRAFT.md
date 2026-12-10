# Draft only: community follow-up

Thanks for raising the BM25 vs hybrid question. I reran TenantRAG's development corpus and added a standard RRF and normalized linear fusion comparison rather than treating the existing hybrid implementation as pure RRF.

On the existing 100-query EN/FA development set (90 answerable), BM25 scored .9766 nDCG@5 and standard RRF .9570 at matched requested candidate budgets. A 90% sparse linear blend at a larger window reached .9774, just one improved query. A real multilingual cross-encoder improved the hash-dense candidate ranking but did not improve BM25 overall. This is preliminary, not proof that lexical retrieval beats neural embeddings: the dense baseline used feature hashing and the pinned E5-small download did not complete. All 36 held-out gold documents also occur in development, so a grouped new test set is needed.

I also found and fixed a reranker cache identity bug, with regression tests. I am retaining the existing production defaults pending stronger evidence. The research artifacts and limitations are in the project research directory. Feedback on harder multilingual query families and independently judged relevance would be welcome.

Not posted; review links and current PR status before publication.
