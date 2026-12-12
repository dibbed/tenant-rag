# Stage 04: Concurrency and failures

**Gate status: PASSED (G04), all five tasks FIXED_VERIFIED.** This document describes the implemented contract and observed evidence, not a stable release or measured capacity guarantee. Scope: the single-owner managed multi-tenant HTTP API with local tenant stores defined in ADR-0006 and ADR-0007.

## 1. Ownership and lifecycle

One cooperating process owns the canonical configured data and index roots before opening stores; the supported CLI rejects multiple workers in tenant mode. Lifespan freezes new admissions, waits admitted operations/probes and native worker completion, closes owned clients once, then releases the owner. Direct-library callers, distinct overlapping roots, custom or disabled lifespan, remote shared datasets and independent processes on separate hosts require operator-enforced exclusivity. These locks are not a distributed lease or fencing token. An OS lockfile remaining on disk does not indicate a live owner. See the qualified owner lifecycle evidence in the ledger.

## 2. Mutation and cache consistency

Index revision fences cover retrieval, generation, cache publication and final response validation. Active stores are pinned against eviction; an all-pinned bounded LRU rejects excess work. Mutations invalidate relevant entries, do not claim clean success after ambiguous writes, and require recovery when durable state is uncertain. Native writes retain permits until actual completion. Global resets reject active operations. A completed local mutation fences late local results; it cannot recall data already sent to a remote provider.

Managed semantic-answer identity includes tenant, permission scope, corpus/index version, query and relevant retrieval, language, model and prompt/citation context. Cache results are validated and copied defensively. Redis shared exact-helper behavior is not a distributed stale-writer fence; it is not the managed semantic-answer path. Failed invalidation is observable and blocks unsafe cache reuse. Use only scoped namespace deletion, never a global flush on the owner's instance. Real Redis evidence includes 15 tests per full/security CI lane, including faults, reconnect and explicit unsupported cross-process late writer behavior. PostgreSQL matrix includes 23 tests.

## 3. Admission, deadlines, and shutdown

| Boundary | Implemented limit / behavior |
| --- | --- |
| Managed query, ingest, reset, delete | 8 concurrent operations globally, 2 per tenant, immediate rejection before opening new resources |
| Remote providers | 4 admitted calls globally, 2 per tenant in the supported serving loop |
| Native models | 1 running worker and 8 admitted waiters per loop; actual executor future owns its permit |
| Legacy AsyncProcessor | At most 16 configured workers; waiters bounded by worker count per instance |
| bounded_map | At most 16 workers per invocation, 32 reserved worker slots per loop, 10,000 items per invocation |
| ST local embedding cache | 1,024 entries, SHA-256 identity and defensive copies |
| Document ingest | Configured chunk limit enforced before embedding; not a byte-size bound on upstream allocation |
| Query | One 90-second elapsed cooperative deadline including managed operation |
| Native/provider work | Finite per-operation deadline, configured provider transport timeouts; no automatic retry of ambiguous generation/write |
| Readiness | Single admitted managed probe, 10-second cooperative elapsed budget |
| Legacy circuit breaker | 4 closed-state callers, one half-open probe, bounded native execution for synchronous callbacks |

Local store reads make one bounded attempt; safe embedding retries use a bounded elapsed budget with explicit transient classification/backoff. A caller timeout/cancellation does not terminate a native thread or remote provider compute. Admission and native shutdown retain actual ownership; cleanup/compensation may extend elapsed response time. Native code that never returns requires operator intervention. No guarantee of cross-process scheduling or byte-level memory cap is implied. Capacity values are conservative engineering caps, not measured safe throughput.

Repeated cancellation evidence: 25 active callers and 100 queued callers cancelled, 25 excess calls rejected, one peak simultaneous native worker, zero residual admitted work or tasks after drain (see runtime-acceptance-8d72cb1).

## 4. Failure classification and degradation

| Observed condition | Managed behavior |
| --- | --- |
| Invalid request/content | Existing request validation / 422 contract |
| Missing/invalid credential or denied tenant | Existing 401/403 boundary; no cross-tenant fallback |
| Runtime admission exhausted / shutdown | 503; query includes Retry-After 1 |
| Model or query deadline | 504 |
| Embedding, generation or retrieval dependency unavailable | 503, sanitized detail |
| Tenant store unavailable or fenced | 503, no shared fallback |
| Other vector store/internal query failure | 500, sanitized detail |
| Real empty authorized result | Normal abstention/no-context path, not provider error |
| Optional local keyword index failure | Actual dense results, degraded reason; retry index construction on later request |
| Cache invalidation unavailable | No unsafe cache publication; explicit incomplete invalidation |
| Shared rate limiter unavailable | Explicit per-instance counting, no uncounted bypass; one recovery probe, cooldown |

The generic graceful-degradation helper is not the authoritative managed query path. Required model/storage faults cannot become a successful generic answer or empty result. Authority/overload faults do not open a circuit. Do not equate transport cancellation with remote compute termination. Shared rate limiting during outage is per instance, not a distributed exact window.

Managed liveness /health/live is cheap and independent of readiness. /health and /api/v1/health require healthy required dependencies; unconfigured credentials or unknown status must not report ready. Credential-free Docker smoke verifies liveness 200, readiness 503 with healthy core storage/orchestrator and explicitly unavailable model components, auth 401 and non-root process. Docker HEALTHCHECK measures liveness; route traffic using readiness. Coordinated recovery fixture probes exercise deterministic model output; this is not real-model quality qualification.

## 5. Observability

Text and JSON log sinks sanitize known secret patterns and sensitive structured payloads, including exception values/tracebacks. Managed retrieval logs counts/lengths rather than private source content/metadata. Server-generated X-Request-ID is independent of untrusted inbound values. No raw route, tenant/user identifier or query text is used as a runtime metric label. Rate-limit counter no longer has user_id dimension. New ragbot_http_requests_total uses a fixed route category and HTTP status class; ragbot_runtime_stage_total and ragbot_runtime_stage_duration_seconds record observed component outcomes/durations separately. Legacy queries_total explicit query helper no longer receives the internal stage events. Evaluation quality metrics remain benchmark-only; do not infer judged relevance from observed model confidence. Metrics schema change requires dashboards to stop grouping rate-limit hits by user_id and use HTTP request totals for traffic. Legacy arbitrary third-party messages and externally configured sinks are not guaranteed safe; do not log untrusted free-form text.

## 6. Evidence and gate decision

G04 PASSED on qualified head `1693552fdb67dd6fc810c0bedc723539ab98ecb5` (tested merge tree `98059913bbd0da314bafd07a94e0847d8c83cff9`). All five required workflows succeeded: 21 verification jobs, 1,569 full tests and 36 skips on each Python version, 572 security tests per version with no failures or skips, 15 actual Redis regressions per full/security lane, 23 PostgreSQL tests, real container smoke, package build and four install smokes, three upgrade checks, mutation crash and both coordinated recovery scenarios. The archived cancellation probe lint failure and both observability full-suite regressions were corrected and requalified. Existing security manifest nodes were retained.

See [exact acceptance evidence](artifacts/04/acceptance-1693552/qualification.json) and the ledger, execution log and evidence index. The former candidate report is retained byte-for-byte at [CONCURRENCY_AND_FAILURES.pre-acceptance.md](artifacts/04/acceptance-1693552/CONCURRENCY_AND_FAILURES.pre-acceptance.md). Unknown store labels intentionally aggregate in the bounded other bucket; health preserves the fixed safe Chroma exclusion explanation without arbitrary backend exception text.

All P7-04 tasks are FIXED_VERIFIED. Stage 05 is eligible and remains NOT_STARTED. No version bump, publication or stable-release authorization. Engineering capacity limits and real-model quality/soak remain outside this gate.
