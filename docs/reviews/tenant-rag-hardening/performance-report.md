# TenantRAG Performance, Resilience & Optimization Report (`Phase 4.3`)

**Date:** `2026-12-07`  
**Branch:** `perf/tenant-rag-phase4-3` (base commit `b06983e`)  
**Suite Entrypoint:** `python -m benchmarks.run_benchmarks` (`benchmarks/protocol.py`, `benchmarks/suite.py`)

---

## 1. Benchmark Environment & Measurement Protocol (`PERF-01`)

All before/after measurements were captured back-to-back on the exact same machine under CPU-only deterministic settings (`CUDA_VISIBLE_DEVICES=""`, `TORCH_DEVICE="cpu"`), connected to live local services for infrastructure paths:

- **OS / Hardware:** `Windows-10-10.0.19045-SP0` (`AMD64`, `Intel64 Family 6 Model 151 Stepping 5`), `4` physical / `8` logical CPUs, `15.82 GiB` RAM (~`7.0 GiB` available), Python `3.12.8`.
- **Live Backing Services:**
  - Redis 6.0.16 (`redis://localhost:6379/15`) in isolated WSL daemon
  - PostgreSQL 17.5 (`postgresql+asyncpg://postgres@127.0.0.1:55432/tenantrag`)
- **Explicit Separation of External Calls:**
  - Embedding latency uses `DeterministicBilingualEmbedder` (`64d`) to avoid measuring third-party HTTP/GPU variance as TenantRAG core latency.
  - LLM generation is **not** called (`simulated_llm_delay_ms_excluded_from_internal = 25.0` recorded separately); query latencies report pure internal chunk/embed/FAISS/hybrid/rerank/cache work.
  - All timings are raw `time.perf_counter()` multi-sample (`count`, `min`, `mean`, `p50`, `p95`, `p99`, `max`) summaries paired with process `RSS` and Windows handle deltas.

---

## 2. Confirmed Root-Cause Bottlenecks & Applied Fixes (`PERF-07`, `PERF-08`)

1. **Eager ML Stack Import on Lightweight Entrypoints (`ragbot/__init__.py`, `ragbot/caching/__init__.py`, `ragbot/caching/semantic_cache.py`, `ragbot/rag/embeddings/__init__.py`, `ragbot/security/__init__.py`, `ragbot/cli.py`):**
   - Importing `ragbot.database.engine` (e.g., `alembic` migrations), `ragbot.configs.settings`, or `ragbot.cli._build_parser` executed package `__init__.py` top-level imports (`ragbot.rag` -> `embeddings` -> `caching` -> `sentence_transformers` -> `torch`), incurring ~9s startup and ~530 MB RSS before a single DB query or `--help` call.
   - **Fix:** Converted package-root re-exports to PEP 562 `__getattr__` lazy resolution + `TYPE_CHECKING` stubs (preserving public imports identically), deferred heavy command/service/ML imports in `ragbot/cli.py` and `SemanticCache`, and verified via `tests/unit/test_performance_benchmarks.py` that lightweight entrypoints never import `torch` or `sentence_transformers`.
2. **Unbounded Multi-Tenant Store & Retriever Caches (`ragbot/services/rag_service.py`, `ragbot/configs/settings.py`):**
   - `RAGService._tenant_vector_stores` and `_tenant_retrievers` grew linearly without eviction across tenant count (`1,000` tenants = `1,000` resident stores).
   - **Fix:** Replaced unbounded dicts with bounded `OrderedDict` LRU caches (`MultiTenantSettings.max_cached_tenant_stores`, default `64`), synchronizing paired retriever eviction on store eviction and keeping compatibility with direct test mutations.
3. **Cross-Tenant `SemanticCache` O(N) Scan & Per-Lookup Global Metrics Sum (`ragbot/caching/semantic_cache.py`):**
   - `cProfile` before optimization showed `SemanticCache._find_best_match` (`18.083 ms` cumtime / 100 lookups over 250 entries), `builtins.sum` + 25,000 `getattr` calls in `_record_cache_metrics`, full-cache `_cleanup_expired` on every `get_similar_answer`, repeated `np.asarray`/`np.linalg.norm`, and falsy-empty `fact_signature` recomputation.
   - **Fix:** Added per-tenant bucket secondary index (`_tenant_index`, isolated `__default__` vs `t:<tenant_id>` prefix), pre-normalized unit vectors (`_unit_vectors`), `O(1)` incremental `_total_access_count`, synchronous per-candidate TTL eviction inside `_find_best_match` with throttled global sweep, and `is not None` fact-signature guard.
4. **`RedisCache` Unreachable Reconnect Stall (`ragbot/caching/redis_cache.py`):**
   - Dead Redis connections waited full default connect timeout (`4,088.98 ms` across `ping()` + `get()`) without closing failed client/pool handles or backing off briefly.
   - **Fix:** Enforced bounded `socket_connect_timeout` (`<= 0.5s`), closed failed client/pool handles, and added a short `2.0s` reconnect backoff.
5. **`FAISSStore` Search Lock Scope & Non-Blocking Disk Save + `MemoryOptimizer` Loop Guard (`ragbot/rag/store/faiss_store.py`, `ragbot/utils/memory_optimizer.py`):**
   - Extended `with self._lock:` across `FAISSStore.search` index + metadata access (previously locked only `time.time()`), offloaded blocking FAISS/JSON atomic persistence (`_save_sync`) via `asyncio.to_thread`, and guarded `MemoryOptimizer._start_optimization()` with `asyncio.get_running_loop()`.

---

## 3. Before vs. After Benchmark Summary (`PERF-02`, `PERF-03`, `PERF-04`, `PERF-05`, `PERF-06`)

### 3.1 Cold Startup Latency & Memory (`count = 3` fresh subprocesses each)

| Entrypoint | Before Mean (ms) | After Mean (ms) | Speedup | Before RSS (MB) | After RSS (MB) | RSS Change |
|---|---:|---:|---:|---:|---:|---:|
| `import ragbot.database.engine` | 9,092.16 | **320.79** | **28.3x** | 530.73 | **45.09** | **-91.5%** |
| `import ragbot.configs.settings` | 9,328.16 | **241.14** | **38.7x** | 516.25 | **33.21** | **-93.6%** |
| `ragbot.cli._build_parser()` (`--help` path) | 8,812.09 | **290.98** | **30.3x** | 536.13 | **35.87** | **-93.3%** |

### 3.2 Multi-Tenant Cardinality, Concurrency & `SemanticCache` Scaling

| Metric | Before | After | Delta / Note |
|---|---:|---:|---|
| Resident stores at `100` tenants | 100 | **64** | Bounded LRU (`max_cached_tenant_stores=64`) |
| Resident stores at `1,000` tenants | 1,000 (`+5.19 MB` RSS) | **64 (`+0.04 MB` RSS)** | **-93.6% resident stores, -99.2% RSS delta** |
| Concurrent search (`32` workers x `10` queries = `320`) | `p50=1.0148 ms`, `max=8.8961 ms`, `943.62 QPS` | `p50=1.1694 ms`, `max=2.3531 ms`, `833.76 QPS` | Thread-safe `RLock` cuts tail spike `3.8x` (`8.90 -> 2.35 ms`) |
| `SemanticCache` lookup (`1,000` tenants x `2` = `2,000` entries) | `mean=0.3027 ms`, `p95=0.3134 ms` | **`mean=0.1841 ms`, `p95=0.2176 ms`** | **-39.2% mean / -30.6% p95** (per-tenant bucket) |

### 3.3 Ingestion Throughput, Formats & Query/Cache Paths

- **Ingestion Matrix (After / Verified):**
  - `txt_small_2kb` (`2.05 KB`, `3` chunks): `14.63 ms` (`205.09 chunks/s`, `140.20 KB/s`)
  - `markdown_medium_25kb` (`22.22 KB`, `701` chunks via `AdaptiveChunker`): `114.62 ms` (`6,116.13 chunks/s`, `193.84 KB/s`)
  - `html_structured_30kb` (`25.78 KB`, `91` chunks): `48.34 ms` (`1,882.62 chunks/s`, `533.37 KB/s`)
  - `persian_bilingual_20kb` (`18.46 KB`, `77` chunks): `59.69 ms` (`1,289.92 chunks/s`, `309.20 KB/s`)
  - **File Loaders (`available=True`):** `TXT` (`161.37 ms` before / `261.61 ms` after cold worker), `Markdown` (`96.90 ms` / `152.81 ms`), `HTML` (`44.26 ms` / `62.71 ms`), `DOCX` (`26.27 ms` / `44.35 ms`), malformed PDF rejected in `2.55 ms` (`rejected=True`).
- **Query & Live Redis L2 (`After`):**
  - Cold internal hybrid retrieval + offline rerank: `p50=4.450 ms`, `p95=9.090 ms`
  - Warm `SemanticCache` hit: `p50=0.1219 ms`, `p95=0.1985 ms`
  - Live WSL Redis L2 (`30` ops each): `SET p50=0.2723 ms`, `GET p50=0.2948 ms`, `SCAN` invalidate `30` keys in `0.843 ms`.

### 3.4 Fault Injection, Recovery & Memory Soak (`PERF-05`, `PERF-06`)

| Probe | Before | After | Verified Behavior |
|---|---:|---:|---|
| `CircuitBreaker` (`failure_threshold=2`) | `open=0.0039 ms`, `recovery=0.6668 ms` | `open=0.0058 ms`, `recovery=0.9701 ms` | Short-circuits immediately while OPEN; closes on HALF_OPEN success |
| `RedisCache` unreachable port `6399` (`ping` + `get`) | `4,088.98 ms` | **`502.99 ms`** (**8.1x faster**) | Fails cleanly (`connected=False`, `get=None`) with backoff |
| PostgreSQL 17 pool fault rollback & recovery | `fault=23.66 ms`, `recovery=1.36 ms` | `fault=32.36 ms`, `recovery=1.83 ms` | `SELECT` error rolled back; subsequent `SELECT 1` succeeds cleanly |
| `80`-cycle multi-tenant soak (`tracemalloc` & handles) | Peak `0.65 MB`, RSS `+0.34 MB`, handles `+1` | Peak `0.70 MB`, RSS `+0.40 MB`, handles `+1` | Stable bounded allocations, no FD/handle runaway across create/evict/reset |

---

## 4. Module Complexity Telemetry & Explicit Limitations (`PERF-07`, `PERF-09`)

Observed `ast` module complexity telemetry after Phase 4.3 (`module_complexity`):

| Module | Lines | Functions | Branch Nodes | Notes |
|---|---:|---:|---:|---|
| `ragbot/services/rag_service.py` | 3,308 | 70 | 383 | Monolithic orchestrator; deferred structural split beyond bounded LRU scope |
| `ragbot/configs/settings.py` | 2,468 | 40 | 151 | Large configuration model |
| `ragbot/rag/store/faiss_store.py` | 2,231 | 84 | 299 | Thread-safe search lock & offloaded save applied; larger split deferred |
| `ragbot/caching/semantic_cache.py` | 717 | 23 | 57 | Remaining `cProfile` time dominated by `_sync_index_if_needed` (`1.21 ms` / 100 calls) and `extract_fact_signature` (`9.76 ms` / 100 calls) |

- **Limitations & Tradeoffs:**
  - Single-machine Windows benchmark (`1` host); does not measure distributed Redis cluster failover or live remote OpenAI API / GPU cross-encoder inference throughput (intentionally isolated for reproducibility).
  - LRU cache capacity defaults to `64` resident tenant stores (`MULTI_TENANT_MAX_CACHED_TENANT_STORES`), trading cold disk reload latency for bounded steady-state RAM when tenant count exceeds `64`.
