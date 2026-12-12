# P7-04-03 cache contract checkpoint

Status: IN_PROGRESS. Base `d618e32091e706eb169ebb221a2ef0a2b6d845c5`, checkpoint base
`d97b10829bc56d7117f900a6ae21459579524091`. No G04 promotion.

## Changes and decisions

- Live answer-cache identity now includes query, tenant, corpus/index version, retrieval and generation profile, language, and citation schema. Standalone exact-query reuse only; conversational requests bypass. Semantic approximate research helper remains separate; no shared exact helper activated.
- Validate snapshot tenant, query, metadata and source/citation shape. Cache hits preserve the original source list, evidence previews and references rather than treating context as source identifiers.
- Canonical JSON key encoding and SHA-256, defensive copying on read/write, bounded embedding and adaptive bookkeeping, monotonic bounded local epochs, strict Redis JSON version type.
- CacheManager publishes only successful Redis startup, closes failed candidates and partial initialization, and closes owned cleanup resources.
- All 22 regression nodes preserved in manifest, including explicit refusal of unversioned manual entries. Existing 430 nodes retained.

## Evidence

22 new tests failed on baseline in three runs (9 + 6 + 7). Final focused 128/128 pass, 7 warnings; Ruff, MyPy and Bandit blocking gates pass; 452/452 manifest collection; 1100-file secret scan zero findings. Exact 10 staged source hashes verified. See [artifacts/04/cache-contract-d618e32/qualification.json](artifacts/04/cache-contract-d618e32/qualification.json).

## Cache inventory

Source-inspected on 2026-12-12 at `d97b108` plus this checkpoint. "Live API"
means the authenticated `/query` path in `ragbot/services/rag_service.py`;
a helper that no live caller reaches is labelled as such instead of being
counted as coverage.

| # | Cache | In live API | Owner | Key identity | Tenant scope | Corpus rev. | Model rev. | TTL | Max size | Invalidation | On failure | On cancel | Raw text in key/log | Caller-mutable result |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | `MemoryCache` (L1) | Yes, for the exact-query helper and embedding entries | `CacheManager` | Caller key: `qc::…` or `embedding:…` | Only when the key carries `tenant:<id>` | No | Only in the embedding key | `l1_ttl` 300 s | 1000 entries, oldest 10 % evicted | Per key, namespace `fnmatch`, `trim`, `clear` | Exception → log, miss | No await inside get/set | No; hashes only | No; `deepcopy` on write and read |
| 2 | `RedisCache` (L2) | Yes, same helper and embedding entries | `CacheManager` | Caller key | As above | No | Only in the embedding key | Per call (`qc` 3600 s, embedding 86400 s, chunks 3600 s) | No count cap; bounded by TTL only | `SCAN` + owned prefixes | Miss / failed write, 2 s reconnect backoff | Failed connect closes pool and client | No | No; fresh decode per read |
| 3 | Answer cache `SemanticCache` / `AdaptiveCache` | Yes, when Redis is disabled and the request is single-turn without contextualization | `RAGService.semantic_cache` | `sha256([tenant, index_version, embedding_model, prompt_version, retrieval_strategy, query, embedding])` plus tenant, TTL, version and fact-signature checks at match time | Yes | Yes (`index_version`) | Yes | `ttl_seconds` 3600 | 1000 entries, configured eviction | `clear_tenant_cache` with local epoch bump, TTL cleanup | Exception → log, miss, error counter | Publication guard re-checked after awaits | No; analytics store a digest and length | No; `deepcopy` on write and on hit |
| 4 | Exact-query helper on Redis (`get_cached_query_result`) | No live caller; used by tests and available as a helper | `CacheManager` | `sha256([exact-helper-v2, scope, question, language, provider, top_k, store_type])` | Yes | No | No | `CACHE_TTL_SECONDS` 3600 | 1000 keys, index-evicted | `clear_tenant_cache`, full `clear` | Fail closed: miss, and blocked while the tenant is in the failed-invalidation set | Lock held across write | No | Payload is a dict copy from the caller |
| 5 | Embedding cache (`cache_embedding`) | Yes, through the OpenAI and HuggingFace embedders | Embedder via `CacheManager` | `embedding:<model>:md5(text)` | No; content addressed | No | Yes | 86400 | L1 1000 entries, Redis by TTL | `clear()` owned prefixes | miss | No await inside the entry write | No; text appears only as a hash | Vector copy |
| 6 | Chunk cache (`cache_document_chunks`) | No live caller | `CacheManager` helper | `chunks:<size>:<overlap>:<md5(source)>` | No | No | No | 3600 | Redis by TTL | `clear()` owned prefixes | miss | n/a | No | Stored list only |
| 7 | Reranker cache | Yes, when reranking is enabled | `Reranker` | `sha256` of query, top-k, model identity, threshold, limits and ordered candidate ids, contents, embeddings, metadata and scores | Inherited from the caller's candidates | No | Yes (`model`, `model_name`, `id(model)`) | None | `rerank_cache_size` 50 | `invalidate_cache` bumps a generation | Any serialization error → cache bypass | Generation compared before write | No; digest key | No; `deepcopy` on hit |
| 8 | Query expansion cache (`AdvancedRetriever`, `QueryExpansion`) | Yes, when expansion is enabled | The retriever / expander | `f"{query}_{expansion_type}"` | No | No | No | None | `query_cache_size` 100, FIFO | Process restart, full clear | Not reached on error | n/a | **Yes: raw query in an in-process key** | Lists are returned directly |
| 9 | `CacheAnalytics` telemetry | Yes, on every answer-cache hit and miss | Process-global | `sha256(query)` digest, or none | n/a | n/a | n/a | n/a | 1000 events, 1000 digests, 1000 scores (this checkpoint) | Never persisted; process lifetime | n/a | n/a | No, after this checkpoint | n/a |

Item 8 keeps the raw query in an in-process dictionary key. It is bounded, never
serialized, never sent to Redis and never logged, so it is recorded as an
accepted limitation rather than changed in this task.

## Defects found and fixed in this checkpoint

1. `CacheAnalytics` grew without limit. `cache_history`, `access_patterns`,
   `similarity_scores` and `confidence_scores` appended on every hit, miss,
   eviction and TTL event for the process lifetime, and each history record
   stored the raw user query. Red: 16000 history records after 4000 queries.
   Fix: bounded collections (1000 each) and a SHA-256 digest plus query length
   instead of the text; debug logs now carry the length only. Counters and
   rates stay exact.
2. `SemanticCache.import_cache` accepted any mapping. It built a `CacheEntry`
   from untrusted fields, trusted the caller's key as storage identity, and
   imported without a capacity check. Fix: typed validation of every field,
   identity rebuilt from content, and a `ValueError` when the snapshot exceeds
   `max_size` with the cache left unchanged.
3. `RedisCache.clear()` skipped two owned prefixes. Embedding entries use
   `embedding:<model>:…` and chunk entries use `chunks:…`, so the previous
   `emb:*` prefix never matched them and a documented full clear left them
   behind. Fix: the real prefixes are cleared, and a real-Redis regression test
   asserts the entries disappear while an unrelated `ratelimit:v1:` key stays.
4. `CacheManager.clear()` left deleted keys in `_query_cache_index`. Fix: the
   bounded index is emptied under the same lock.
5. Dead code after `return` in `MemoryCache.trim` removed.
6. `docs/redis_keys.md` still described `KEYS`, pickle serialization and key
   spaces that this code does not write. It was rewritten against the actual
   implementation. `ragbot/caching/README.md` listed wrong settings names and
   unmeasured performance percentages; both were corrected.

## Verification of this checkpoint

- Red: `tests/security/test_cache_bounds_and_import.py` failed 8 of 10 on the
  unmodified product, in the four analytics bounds, the four import and clear
  cases.
- Green: 10/10 new regressions; 176 passed and 1 skipped across
  `test_semantic_cache.py`, `test_monitoring_metrics.py`,
  `test_cache_version_boundary.py`, `test_cache_bounds_and_import.py`,
  `test_phase7_mutation_fence.py`, `test_rag_eval_gate.py` and
  `test_performance_benchmarks.py`. The one skip is the pre-registered live
  Redis node that needs `TEST_REDIS_URL`.
- `ruff check`: pass. `mypy` on the five changed modules: no issues.
  `bandit` blocking: 0 high, 0 medium, 94 low. Secret scan: 1102 files, 0
  findings.
- Security manifest: 462 tests, 10 added, 0 removed.

## Remaining limitations

- P7-04-03 closes only after exact-head cumulative CI and the real Redis lane pass on the pushed SHA. Local evidence is Python 3.12.8 on Windows with SQLite and no Redis.
- No redis-server or Docker executable is on the isolated WSL path; the owner service was not used and no owner key was flushed. The real Redis matrix runs in the CI service container (`redis:7-alpine`, database 15, UUID-scoped synthetic keys).
- Shared exact-query helpers are not the live API answer path; local failed-invalidation set is not distributed fencing. No distributed stale-writer guarantee.
- Remaining audit: full live/helper cache inventory including reranker, bounded telemetry and import paths, cache invalidation observability, actual timeout/disconnect/reconnect/cross-process late-write tests.
- 128 focused tests used Python 3.12.14, SQLite, real isolated FAISS and synthetic model/accounting; no paid provider calls. Seven deprecation warnings. Manifest collection is not execution of all 452 tests.
- Bandit passes its blocking threshold, with 94 low-severity findings; not a claim of zero findings. G04 remains open; no merge or release.
