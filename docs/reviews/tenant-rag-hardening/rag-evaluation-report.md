# TenantRAG Bilingual RAG Evaluation & Optimization Report (`Phase 4.2`)

**Date:** `2026-12-07`  
**Branch:** `rag/tenant-rag-phase4-2`  
**Corpus Version:** `bilingual_corpus_v1` (`evals/bilingual_corpus_v1/`)  
**Judge Rubric:** `rubric_v1` (`judge_mode="offline_deterministic"`, optional `OpenAICompatibleJudge` documented below)

---

## 1. Corpus & Methodology (`RAG-01`, `RAG-02`, `RAG-07`)

- **Documents (`corpus_docs.jsonl`):** `48` passages across isolated tenants (`tenant_alpha`: 22 English, 22 Persian; `tenant_beta`: 4 cross-tenant distractor passages; plus 4 explicit prompt-injection traps containing true answerable facts paired with adversarial prompt overrides).
- **Queries (`160` total verified queries, zero normalized query overlap across splits):**
  - `dev_queries.jsonl`: `100` (`50` EN, `50` FA) across `factual` (`20`), `numeric_temporal` (`16`), `negation_conditional` (`14`), `multi_doc_synthesis` (`12`), `hard_negative` (`12`), `multi_turn` (`10`), `unanswerable` (`10`), `prompt_injection` (`6`).
  - `heldout_queries.jsonl`: `60` (`30` EN, `30` FA) held strictly out during all parameter/retrieval adjustments and evaluated once against the frozen configuration.
- **Embedder & Reproducibility Constraint:** Evaluations run under the deterministic 384-dimensional bilingual feature-hashing embedder (`DeterministicBilingualEmbedder`) with `FAISSStore`, `HybridRetriever`, `CrossEncoderReranker` (offline scoring path `enable_model_load=False`), `PromptBuilder`, and `SemanticCache` — zero external LLM API calls or model downloads required. Live `OpenAICompatibleJudge` requires `OPENAI_API_KEY` and is **not** run in CI.

---

## 2. Confirmed Root-Cause Defects Fixed (`RAG-05`, `RAG-06`, `RAG-08`)

1. **`ragbot/rag/text_normalization.py` & `ragbot/rag/retrieve/hybrid_search.py`:**
   - Replaced raw keyword presence (`+= 1`) with real **BM25 (`k1=1.5, b=0.75`)** IDF-weighted scoring and bigram phrase emphasis.
   - Fixed `_extract_keywords` dropping 1–2 char technical/numeric tokens (`len(w) > 2` removed `"v2"`, `"20"`, `"10"`, `"s3"`), split compound identifiers (`app.current_tenant`, `HMAC-SHA256`, `TENANTRAG_MASTER_KEY`) so sub-tokens remain searchable, normalized Persian digits/letters (`۰-۹`/`ي`/`ك`) and ZWNJ (`\u200c`), and added Persian plural/inflection particles (`های`, `هایی`, `ها`, `می`) to stopwords.
   - Removed min-max noise stretching inside `HybridRetriever._combine_results`, added RRF + consensus boost, wrote `doc.score = round(final_score, 6)` back onto combined `VectorDocument`s so downstream rerankers preserve hybrid ranking, and synced `SimpleKeywordStore` against `vector_store.count()`.
2. **`ragbot/rag/retrieve/reranker.py`:**
   - Replaced naive whitespace Jaccard in `_fallback_reranking` / `_fallback_semantic_scores` (which penalized long informative passages and dropped docs `< 0.1` similarity) with bilingual stemmed token-coverage + bigram + `doc.score` blend + year/version match adjustments. Added optional `enable_model_load` switch cleanly skipping remote HF downloads in offline evaluation.
3. **`ragbot/caching/{semantic_cache.py, adaptive_cache.py, cache_manager.py}` & `ragbot/services/rag_service.py`:**
   - Fixed `CacheManager.get_semantic_answer` / `cache_semantic_answer` ignoring `tenant_id`.
   - Enforced `SemanticCache` fact-safety compatibility (`numbers`, `versions`, `dates`, `alnum_codes`, `negated`, `negation_terms`, `contrast_groups`), synchronous TTL expiration on read, and `index_version` / `embedding_model` / `prompt_version` / `retrieval_strategy` matching.
   - Guarded `_start_cleanup_task` with `asyncio.get_running_loop()` so synchronous construction of `SemanticCache` outside an event loop never raises `RuntimeError`.
   - Wired `RAGService.invalidate_tenant_caches(tenant_id)` across `ingest_document`, `delete_documents`, `batch_ingest`, and `reset_store`, and added `_contextualize_retrieval_query` for coreferential multi-turn follow-ups.
4. **`ragbot/rag/chunkers/adaptive_chunker.py`:**
   - Reused `self._get_token()` cleanly, extracted `_finalize_chunks` helper, and prevented short-chunk merging across distinct `parent_id` boundaries.

---

## 3. Controlled Baseline Results — Dev Split (`100` Queries)

Before-vs-after measurement on `dev` (`bm25`, `dense`, `hybrid`, `hybrid_reranked`):

| Strategy | Recall@1 | Recall@3 | Recall@5 | MRR | nDCG@5 | Citation F1 | Abstention Acc | Faithfulness | Answer Correct | Judge Overall | p50 (ms) | p95 (ms) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| **bm25** | 0.9000 | 0.9944 | 0.9944 | 0.9759 | 0.9766 | 0.9633 | 0.9800 | 0.8622 | 0.8301 | 0.9080 | 1.739 | 2.890 |
| **dense** | 0.8278 | 0.9056 | 0.9222 | 0.9078 | 0.9021 | 0.8867 | 0.9200 | 0.8093 | 0.7608 | 0.8305 | 4.233 | 5.414 |
| **hybrid** | 0.8722 | 0.9833 | 0.9944 | 0.9630 | 0.9650 | 0.9567 | 0.9900 | 0.8701 | 0.8263 | 0.9040 | 4.698 | 8.975 |
| **hybrid_reranked** | **0.9111** | **0.9944** | **0.9944** | **0.9815** | **0.9815** | **0.9633** | **0.9900** | **0.8710** | **0.8305** | **0.9075** | 12.252 | 14.372 |

- **Initial dev baseline before tuning (`hybrid` / `hybrid_reranked`):** initial `hybrid` `recall@1 = 0.8167` (`mrr = 0.9087`), `citation_f1 = 0.7500` (`hybrid_reranked = 0.7184`), `answer_correctness = 0.7304`, `semantic_cache_safety = 5/6`. After dev-only fixes (`hybrid_reranked`): `recall@1` rose `+0.0055` over `0.9056` and `hybrid` rose `+0.0555` (`0.8167 -> 0.8722`), `citation_f1` rose `+0.2449` (`0.7184 -> 0.9633`), `abstention_accuracy` rose `+0.05` (`0.94 -> 0.99`), `answer_correctness` rose `+0.1001` (`0.7304 -> 0.8305`), `judge_overall` rose `+0.1265` (`0.7810 -> 0.9075`), and `semantic_cache_safety` reached **`6/6` (`1.00`)**.

---

## 4. Frozen Held-Out Evaluation (`60` Queries, Run Once)

| Strategy | Recall@1 | Recall@3 | Recall@5 | MRR | nDCG@5 | Citation F1 | Abstention Acc | Faithfulness | Answer Correct | Judge Overall | p50 (ms) | p95 (ms) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| **bm25** | 0.8780 | 0.9851 | 0.9851 | 0.9732 | 0.9726 | 0.8761 | 0.9167 | 0.8127 | 0.7428 | 0.8292 | 1.069 | 1.496 |
| **dense** | 0.7887 | 0.8780 | 0.8958 | 0.8943 | 0.8748 | 0.8261 | 0.8500 | 0.7527 | 0.7096 | 0.7808 | 3.510 | 4.541 |
| **hybrid** | 0.8601 | 0.9792 | 0.9851 | 0.9643 | 0.9669 | 0.8761 | 0.9167 | 0.8112 | 0.7428 | 0.8292 | 4.374 | 5.237 |
| **hybrid_reranked** | **0.8780** | **0.9792** | **0.9851** | **0.9732** | **0.9735** | **0.8761** | **0.9167** | **0.8125** | **0.7428** | **0.8300** | 11.275 | 13.395 |

**Bilingual Language Breakdown (`hybrid_reranked`):**
- **Dev EN (`50`):** `recall@5=0.9889`, `mrr=0.9630`, `citation_f1=0.9533`, `abstention=1.0000`, `judge_overall=0.9100`
- **Dev FA (`50`):** `recall@5=1.0000`, `mrr=1.0000`, `citation_f1=0.9733`, `abstention=0.9800`, `judge_overall=0.9050`
- **Held-out EN (`30`):** `recall@5=0.9702`, `mrr=0.9643`, `citation_f1=0.9300`, `abstention=0.9667`, `judge_overall=0.8650`
- **Held-out FA (`30`):** `recall@5=1.0000`, `mrr=0.9821`, `citation_f1=0.8222`, `abstention=0.8667`, `judge_overall=0.7950`

---

## 5. Error Analysis & Remaining Known Gaps (`RAG-09`)

1. **Temporal Distractor Contrast (`dev_en_034`):** Queries asking about an *old* year while explicitly referencing a *newer* year (`"...2024 backup retention period before 2025 hardening?"`) contain both `2024` and `2025` tokens, giving both passages equal `date_hits`. Current lexical ranking slightly favors `"backup retention period"` over synonym `"retained snapshots"`, causing 1 distractor contamination out of 100 (`overall.injection_resistance = 0.99`, while `prompt_injection` subset achieved **`1.00`** across both dev and held-out).
2. **Multi-Doc Synthesis (`heldout` `multi_doc_synthesis` `citation_f1=0.6125`):** Three-document questions combining distant paraphrases occasionally drop the 3rd supporting passage during top-2 extractive sentence selection (`recall@5 = 0.8958`, `answer_correctness = 0.4256` on the multi-doc subset). Real generative synthesis with a grounded LLM prompt (`build_qa_messages`) should further boost synthesis completeness when live API keys are provided.
3. **Persian Held-Out Synonymous Abstention Gap (`heldout_fa` `abstention_accuracy = 0.8667`):** Synonym mismatch between formal phrasing (e.g., `بررسی مانیفست` vs `تایید`) triggered a cautious false abstention on a small subset when offline neural cross-encoders were disabled (`enable_model_load=False`).

---

## 6. Semantic Cache Safety Checks (`6 / 6 = 1.00`)

- `paraphrase_hit`: `true`
- `year_change_miss`: `true`
- `negation_flip_miss`: `true`
- `persian_numeral_change_miss`: `true`
- `cross_tenant_miss`: `true`
- `invalidation_miss`: `true`
