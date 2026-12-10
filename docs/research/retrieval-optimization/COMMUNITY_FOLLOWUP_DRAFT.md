# Draft only: community follow-up

Thanks for raising the BM25 vs hybrid question. I reran TenantRAG's development corpus and added a standard RRF and normalized linear fusion comparison rather than treating the existing hybrid implementation as pure RRF.

On the existing 100-query EN/FA development set (90 answerable), BM25 scored .9766 nDCG@5 and standard RRF .9570 at matched requested candidate budgets. A 90% sparse linear blend at a larger window reached .9774, just one improved query. A real multilingual cross-encoder improved the hash-dense candidate ranking but did not improve BM25 overall. This is preliminary, not proof that lexical retrieval beats neural embeddings: the dense baseline used feature hashing and the pinned E5-small download did not complete. All 36 held-out gold documents also occur in development, so a grouped new test set is needed.

I also found and fixed a reranker cache identity bug, with regression tests. I am retaining the existing production defaults pending stronger evidence. The research artifacts and limitations are in the project research directory. Feedback on harder multilingual query families and independently judged relevance would be welcome.

Update: We subsequently recovered the pinned multilingual E5-small snapshot and completed a genuine local neural baseline on the same development queries. BM25 nDCG@5 .9766; E5 dense .9781; E5+RRF .9895; E5+linear (.9 sparse) .9835. The RRF gain was .0130 but its clustered 95% confidence interval included zero; the adjusted test was not significant. Linear fusion had four wins and no losses but a smaller gain. The neural probes are substantially slower and hybrid timing is still estimated. The small, high-ceiling corpus cannot establish a universal winner. I am the project maintainer; these are not independently reviewed results.

Not posted; review links and current PR status before publication.
