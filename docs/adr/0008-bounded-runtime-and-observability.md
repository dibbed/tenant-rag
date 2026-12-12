# ADR-0008: Bounded managed runtime and truthful observability

Status: Accepted for scoped managed runtime; G04 PASSED.

Context: a caller deadline does not cancel native or remote work. Process-local tenant indexes and caches require exclusive managed ownership. Unbounded admission, arbitrary metric label values and raw exception payloads can defeat capacity and privacy boundaries.

Decision: keep the scoped single-owner topology of ADR-0006/0007. Use 8/2 managed and 4/2 remote-provider global/per-tenant limits; one native worker plus eight waiters; bounded batch worker reservations and configured ingest chunk limit. Use a 90-second cooperative managed query deadline. Reject overload rather than accumulate requests; retain native permits until actual completion. Do not retry ambiguous writes/generation. Freeze/drain managed work before closing resources and releasing ownership.

Distinguish required dependency failures from legitimate no-context outcomes and optional local degradation. Treat Docker health as liveness; use readiness aliases for traffic. Keep Redis rate-limit outage fallback explicitly per instance with one recovery probe. Generic circuit recovery admits one half-open probe; do not count authority/backpressure as outage.

Use sanitized operational logs, server-generated correlation IDs and finite runtime label vocabularies. Remove user_id from the rate-limit counter. Record internal stage events separately from observed HTTP responses; do not publish fabricated quality observations. Existing dashboards must migrate traffic counts and remove identity grouping.

Consequences: conservative policy caps, not load-qualified capacity. Noncooperative native work may delay shutdown; transport cancellation cannot stop remote compute. No distributed concurrency or shared-window guarantee. Legacy direct library calls, evaluation-specific data and arbitrary external logger sinks remain outside the managed privacy/capacity contract.

Evidence and operational contract: [Stage 04 concurrency/failures](../releases/phase7/CONCURRENCY_AND_FAILURES.md). G04 qualification is recorded at the exact tested implementation; Stage 05 eligible but not started. This does not authorize a release.
