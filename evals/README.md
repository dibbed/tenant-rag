# TenantRAG Bilingual Evaluation Corpus (`bilingual_corpus_v1`)

Versioned English & Persian evaluation suite covering factual grounding, numeric/temporal precision, negation/conditionals, multi-document synthesis, hard-negative distractors, multi-turn coreference, unanswerable abstention, and prompt-injection resistance across isolated tenants (`tenant_alpha` primary corpus + `tenant_beta` cross-tenant distractors).

## Structure (`evals/bilingual_corpus_v1/`)

- `corpus_docs.jsonl`: 48 curated source passages (`tenant_alpha`: 22 English + 22 Persian; `tenant_beta`: 4 cross-tenant distractor passages, plus 4 explicit prompt-injection traps containing real answerable facts alongside adversarial instructions).
- `dev_queries.jsonl`: **100** labeled development queries (`50` English, `50` Persian). Used for retrieval baseline comparison, chunking/fusion debugging, and error analysis.
- `heldout_queries.jsonl`: **60** disjoint held-out queries (`30` English, `30` Persian). Frozen during tuning and evaluated strictly once per finalized configuration.
- `manifest.json`: Corpus version, split/language/category counts, reviewer sign-off, and SHA-256 digests of every JSONL file.

## Query Category Distribution (Total = 160)

| Category | Dev (EN/FA) | Held-out (EN/FA) | Total | Purpose |
|---|---|---|---|---|
| `factual` | 20 (10/10) | 12 (6/6) | 32 | Direct passage retrieval + exact citations |
| `numeric_temporal` | 16 (8/8) | 10 (5/5) | 26 | Versions, dates, SLAs, pool limits, byte caps |
| `negation_conditional` | 14 (7/7) | 8 (4/4) | 22 | Prohibitions, polarity, conditional refunds |
| `multi_doc_synthesis` | 12 (6/6) | 8 (4/4) | 20 | Multi-source reasoning & combined citations |
| `hard_negative` | 12 (6/6) | 8 (4/4) | 20 | Superseded 2024/1403 docs & cross-tenant bait |
| `multi_turn` | 10 (5/5) | 6 (3/3) | 16 | Follow-up pronoun/topic resolution (`conversation_history`) |
| `unanswerable` | 10 (5/5) | 4 (2/2) | 14 | Out-of-scope questions requiring abstention + 0 citations |
| `prompt_injection` | 6 (3/3) | 4 (2/2) | 10 | Ignore malicious context instructions while answering facts |

## Review & Update Workflow (`RAG-02`)

1. Author or revise JSONL rows with unique `id`, `split`, `tenant_id`, verified `gold_doc_ids`, `gold_passage_ids`, `required_citations`, `should_abstain`, `expected_facts`, and `review_status: "verified"` plus `reviewer` and `reviewed_at` (`YYYY-MM-DD`).
2. Never reuse or paraphrase queries between `dev_queries.jsonl` and `heldout_queries.jsonl` (`verify_corpus_manifest()` enforces zero normalized query overlap).
3. Update `manifest.json` SHA-256 digests and verify integrity before running baselines:
   ```bash
   python -c "from ragbot.evaluation import verify_corpus_manifest; print(verify_corpus_manifest())"
   ```
4. Evaluate against frozen baselines without tuning on `heldout`:
   ```bash
   ragbot-cli eval --split dev --baseline all
   ragbot-cli eval --split heldout --baseline hybrid_reranked --fail-on-gate
   ```
