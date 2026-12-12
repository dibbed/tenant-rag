# P7-04-03 cache contract checkpoint

Status: IN_PROGRESS. Local product `d618e32091e706eb169ebb221a2ef0a2b6d845c5`. No G04 promotion.

## Changes and decisions

- Live answer-cache identity now includes query, tenant, corpus/index version, retrieval and generation profile, language, and citation schema. Standalone exact-query reuse only; conversational requests bypass. Semantic approximate research helper remains separate; no shared exact helper activated.
- Validate snapshot tenant, query, metadata and source/citation shape. Cache hits preserve the original source list, evidence previews and references rather than treating context as source identifiers.
- Canonical JSON key encoding and SHA-256, defensive copying on read/write, bounded embedding and adaptive bookkeeping, monotonic bounded local epochs, strict Redis JSON version type.
- CacheManager publishes only successful Redis startup, closes failed candidates and partial initialization, and closes owned cleanup resources.
- All 22 regression nodes preserved in manifest, including explicit refusal of unversioned manual entries. Existing 430 nodes retained.

## Evidence

22 new tests failed on baseline in three runs (9 + 6 + 7). Final focused 128/128 pass, 7 warnings; Ruff, MyPy and Bandit blocking gates pass; 452/452 manifest collection; 1100-file secret scan zero findings. Exact 10 staged source hashes verified. See [artifacts/04/cache-contract-d618e32/qualification.json](artifacts/04/cache-contract-d618e32/qualification.json).

## Remaining limitations

- P7-04-03 remains IN_PROGRESS; exact-head cumulative CI, actual Redis failure matrix, and remaining cache audit work are not certified.
- No redis-server or Docker executable found on the isolated WSL path; owner service was not used. Prior nine real Redis tests passed on cf6cf68, not this new code.
- Shared exact-query helpers are not the live API answer path; local failed-invalidation set is not distributed fencing. No distributed stale-writer guarantee.
- Remaining audit: full live/helper cache inventory including reranker, bounded telemetry and import paths, cache invalidation observability, actual timeout/disconnect/reconnect/cross-process late-write tests.
- 128 focused tests used Python 3.12.14, SQLite, real isolated FAISS and synthetic model/accounting; no paid provider calls. Seven deprecation warnings. Manifest collection is not execution of all 452 tests.
- Bandit passes its blocking threshold, with 94 low-severity findings; not a claim of zero findings. G04 remains open; no merge or release.
