# Dataset cards

V1: repository bilingual_corpus_v1, 48 records, 160 queries (100 dev, 60 historical held-out). Engineering-review labels are not independently judged. All query tenants are tenant_alpha; 36 held-out gold documents overlap the development gold documents. No mixed-language queries. Exact normalized query separation alone does not ensure grouped independence.

V2 pilot: [synthetic grouped fixture](../../../evals/bilingual_corpus_v2_pilot/DATASET_CARD.md), 96 queries, 48 records, 12 policy families, 2 tenants, mixed-language queries. Mechanically checked, MIT, not human reviewed. Neither corpus is representative of real customer workloads. Expanded 300-600 diverse, independently assessed queries remain outstanding.
