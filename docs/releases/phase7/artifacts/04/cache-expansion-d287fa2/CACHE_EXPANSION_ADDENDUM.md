# Cache contract supplement: query expansion and actual Redis evidence

P7-04-03 remains IN_PROGRESS. The immutable earlier cache audit and
requalification checkpoint are retained; this supplement corrects their
query-expansion inventory and records the actual CI outcome.

## Actual cache transport evidence at head 000ce47

- PR merge SHA d9bf4db23f34d56f09f75d4fc990649c6fa3a00b; its tree and the
  head tree both equal 67a82a44ed60b26ab24d3c0e465c5bc2fbfc6b6b.
- CI 48991012598: both dedicated security lanes executed all 491 nodes
  without skips or failures. All 15 live Redis cases also passed in both
  full-suite lanes, including real TCP disconnect/timeout/reconnect,
  failed namespace invalidation and retry, cancellation during startup,
  actual write/clear ordering, TTL and malformed envelopes, and the
  independent-process late-writer characterization.
- Cross-process exact-query helpers do not implement distributed fencing;
  the old-writer test deliberately proves this unsupported behavior.
  The supported Redis-enabled managed live answer path bypasses this helper.
- Full Python 3.11 passed; full Python 3.12 failed one owner-probe cleanup
  test, not a Redis test. Therefore cumulative verification did not pass.

## Corrected expansion cache inventory

| Layer | Scope | Identity | Bounds | Failure and copy policy |
|---|---|---|---|---|
| QueryExpander | Local instance, corpus-independent query transformation | SHA-256 canonical profile of query, expansion kind, model name/instance/revision, AI flag, expansion limit and minimum length | Configured FIFO capacity; nonpositive disables cache; shrink on access | List copied on write/hit, unexpanded fallback not cached, profile rechecked before publish |
| AdvancedRetriever | Local retriever and tenant | SHA-256 of tenant, actual expander identity and retriever expansion limit | Configured FIFO capacity; nonpositive disables cache | Copies cached expansion, does not cache unexpanded fallback, profile rechecked before publish |

The previous audit incorrectly stated that raw query text was not logged.
The new canary tests reproduce raw text in cache-hit, short-query and
completion logs and provider exception payloads. These are now redacted
to lengths, fixed categories and error types. No raw text in these keys.
The values are intentionally query strings in process memory, not persisted
or sent to Redis. No guarantee of secret-proof hashing or external cache
import is made. AI-to-rule fallback with a valid expanded list may still
be cached; unexpanded fallback is not cached. Native AI expansion scheduling
and timeouts remain P7-04-04.

## Owner probe CI regression

The prior full CI Python 3.12 failed the unsupported multiprocess conflict
probe during supervisor teardown (20-second wait), not a demonstrated
owner lock bypass. The same original test passed locally under coverage.
The locked Uvicorn 0.30.1 supervisor respawns failed workers and joins
children; the observed CI timeout is consistent with a teardown race but
the precise runner scheduling was not reproduced locally.

The updated probe wraps the real lifespan and requires two distinct PID
markers for two actual owner-conflict failures rather than counting repeated
exception strings. It sends SIGTERM to the disposable test session only
for conflicting workers and retains the original bounded wait/fail behavior.
The supported normal single-owner shutdown and reload tests retain their
shutdown assertions. All 14 owner lifecycle tests passed under branch coverage.
No production owner enforcement code or acceptance threshold changed.

New-head cumulative CI remains required; no release or G04 promotion.
