# Runtime mutation ordering qualification

**Status: LOCAL_GREEN_CI_PENDING.** P7-04-02 remains IN_PROGRESS. Source: `3f186560fdeb6c8058f09b2b0a32d3e56be254ab`, base `f2add36b35ab27876fa1429489be4d8e7adfdc02`. G04 is not passed.

## Contract

The managed local FAISS tenant writer retains the G03 durable pending receipt across all writes and cache invalidation. The writer advances a process-local revision before the first await. Concurrent same-tenant writers or new readers are rejected rather than admitted to an uncommitted generation. Existing readers check their captured revision before retrieval, before reranking and generation, after generation, before semantic cache insertion, at service return and at HTTP response construction after analytics. The HTTP construction check is synchronous; a response committed before a mutation may be delivered later. Provider context already submitted cannot be recalled.

Active query counters and writer ownership prevent LRU victim selection while a cached tenant is in use. If no inactive victim exists, admission fails closed. Global reset is quiescent against active service operations, fences new operations until completion, advances the global revision, and does not erase durable tenant data. Failed reset does not clear API route caches. Native FAISS write cancellation keeps the lock/permit until executor work has actually finished, including repeated cancellation; uncertain tenant writes remain journal-fenced without ACK.

Local semantic answers include the service revision as well as the cache epoch. Explicit local invalidation failure leaves the managed tenant dirty and denies further reads; a no-op successful clear cannot resurrect an old revision. Independent tenants retain independent revision and cache scope.

## Local verification

Nine baseline red cases reproduced (12 baseline cases passed); supplementary dirty-cache and rejected-reset negatives plus the intermediate no-op ABA failure reproduced. Final exact-source candidate: 114 passed, 0 failed, 0 skipped, 7 warnings. Security manifest collection 430/430, all prior 404 retained; Ruff, configured blocking MyPy, Bandit (zero medium/high, 94 low) pass. Exact 8 staged source/manifest SHA-256 verified; tracked secret scan 1097 files, zero findings. No paid provider calls or owner-service mutation used for the tests.

## Required scenario coverage

The following mapping records observed local tests, not cumulative or production certification. Unqualified names refer to `tests/integration/test_phase7_mutation_fence.py`.

| Scenario | Test evidence |
|---|---|
| 01 before retrieval | `test_mutation_during_cache_lookup_rejects_before_retrieval` |
| 02 before rerank | `test_mutation_after_search_prevents_reranker_from_receiving_old_candidates` |
| 03 during generation | `tests/security/test_phase2_tenant_storage_isolation.py::test_completed_tenant_reset_during_generation_discards_old_answer` |
| 04 cache lookup | `test_mutation_during_cache_lookup_rejects_before_retrieval` |
| 05 cache write | `test_mutation_during_semantic_cache_write_cannot_publish_old_entry` |
| 06 before HTTP response | `test_api_mutation_during_analytics_rejects_old_response` |
| 07 query during mutation | `test_active_writer_rejects_same_tenant_but_allows_other_tenant` |
| 08 overlapping mutations | `test_active_writer_rejects_same_tenant_but_allows_other_tenant` |
| 09 independent tenant | `test_active_writer_rejects_same_tenant_but_allows_other_tenant` |
| 10 partial failure | `test_finalize_failure_fences_committed_vector_and_restart; test_local_semantic_invalidation_failure_leaves_tenant_dirty; test_semantic_invalidation_cannot_reuse_prior_generation[dirty-fence]` |
| 11 query cancel | `test_query_cancellation_releases_reserved_usage` |
| 12 mutation cancel | `test_cancelled_ingest_keeps_dirty_marker_and_no_ack` |
| 13 native worker lifetime | `test_cancelled_faiss_save_holds_write_permit_until_thread_exits` |
| 14 store LRU pin | `test_active_query_keeps_store_and_retriever_pinned_at_capacity` |
| 15 retriever LRU pin | `test_active_query_keeps_store_and_retriever_pinned_at_capacity` |
| 16 reopen after eviction | `test_active_query_keeps_store_and_retriever_pinned_at_capacity` |
| 17 global reset | `test_global_reset_refuses_active_query_without_eviction; test_global_reset_refuses_new_work_until_completion; test_global_reset_refuses_active_writer_and_preserves_tenant_generations; test_rejected_reset_does_not_clear_route_caches` |
| 18 maintenance exclusion | `test_active_writer_rejects_same_tenant_but_allows_other_tenant; prior owner lifecycle process qualification` |

## Limitations and remaining work

- Local WSL Python 3.12.14, real FAISS files and ASGI router with synthetic model/accounting doubles; not a new real PostgreSQL/Redis or real-model qualification. Actual CI and G03 regression workflows required at current product head.
- Provider boundary is logical invocation, not transport atomicity or remote cancellation; native inference drain/admission is P7-04-04.
- Single-owner event-loop reference only. No distributed locks or multiple writers across owners. Default/global reset clears default durable store and derived caches, not tenant durable stores.
- LRU capacity rejects a new tenant store when all cached candidates are active; no unbounded pin overflow. Store eviction removes cache references rather than closing an active object.
- Local query reservation compensation covers known reservations on unsuccessful service exit; ambiguous DB transaction outcomes, repeated cancellation during DB compensation, delivery after service completion and accounting across midnight are not separately certified here.
- Local generation label does not certify complete cache key identity, Redis distributed helper semantics, cache citation shape or bounded cache cleanup; P7-04-03 remains TODO.
- No stable release, version bump, PR merge, or G04 certification.

[Machine-readable qualification](artifacts/04/mutation-ordering-3f18656/qualification.json). Cumulative CI, real crash/recovery and actual package upgrades must pass before P7-04-02 is closed; P7-04-03 remains TODO.
