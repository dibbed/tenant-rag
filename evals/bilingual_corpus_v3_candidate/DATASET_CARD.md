# Bilingual corpus v3 candidate (review pending)

**Not a release corpus and not a final held-out set.** All labels are AI-authored proposals, not independent human judgments. The existing release validator deliberately rejects pending labels. Do not change them to verified merely to run a benchmark.

120 synthetic passages (30 scenario families, 4 passages per family), 300 distinct candidate queries, two fictional tenants. Current English and Persian policies, historical distractors, conflicting tenant policies; proposed split 200 development / 100 held-out, nine dependency groups. Privacy governance, search state and scheduling groups reserved for proposed held-out. No retrieval or generation scoring has been performed on this candidate. This is a separate document collection, not an update to v1/v2.

See `candidate_integrity.json` for actual language, category, tenant and variant counts. Exact normalized duplicate checks and cross-split lexical Jaccard screening were performed; 0 pairs flagged at .8 or higher. These checks do not prove semantic independence, label correctness, or realistic difficulty. Each family follows a recurring authoring structure and shares facts across some questions; multiple paraphrases or redundant multi-document citations may survive. Hard-negative labels are proposals. Query target language and answerability must be reviewed. English/Persian documents often cover different facts, so cross-lingual evaluation is possible, but the corpus is synthetic, tenant Beta is underrepresented and some query patterns are repetitive. No external benchmarks, real customer claims or independent judgments.

## Review and freeze

Give independent reviewers the tenant-scoped documents and `BLIND_REVIEW_TEMPLATE.csv`, not the proposed labels or split assignments. Reviewers must judge alternative evidence and relevance without access to model outputs. Adjudicate disagreements, remove near-duplicate/template leakage, correct or discard low-quality questions, add realistic difficult examples if necessary, then freeze the final files, hashes, split, evaluation configurations, models and acceptance criteria before any final held-out run. Never label this candidate independent human-reviewed before that work is actually done.

All documents are fictional and do not describe actual TenantRAG service policies. AI-authored text is contributed under the repository MIT license. The previous datasets remain unchanged.
