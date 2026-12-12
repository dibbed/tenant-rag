# Redis keys and cache contract

This document describes the Redis keys that the current code actually writes,
how each value is encoded, and what happens when Redis fails. It replaces an
older draft that listed keys and helper code the project does not use.

## Serialization

Every value written by `ragbot.caching.redis_cache.RedisCache` is a versioned
JSON envelope over UTF-8 bytes:

```json
{"version": 1, "value": <payload>}
```

- `decode_responses=False` is set on the connection pool, because the cache
  encodes and decodes the bytes itself.
- `allow_nan=False`, so non-finite floats are rejected before they reach Redis.
- The payload must be JSON data: `null`, string, bool, finite number, list, or
  an object with string keys. Other types raise instead of being stored.
- Any other envelope (wrong version type, extra keys, unreadable bytes, legacy
  pickle bytes) is refused and treated as a cache miss. Pickle is never
  deserialized.

## Key spaces

| Key pattern | Owner | TTL | Scope | Notes |
| --- | --- | --- | --- | --- |
| `qc::tenant:<tenant_id>:<sha256>` | `CacheManager` exact-query helper | `CACHE_TTL_SECONDS` (default 3600) | Tenant | Identity covers tenant, question, language, provider, top-k, store type |
| `qc::global:<sha256>` | `CacheManager` exact-query helper | `CACHE_TTL_SECONDS` | Global | Used only when no tenant is given |
| `embedding:<model>:<md5(text)>` | `CacheKey.embedding` via `cache_embedding` | 86400 | Global, keyed by text hash | Value is the vector only; no text is stored |
| `chunks:<size>:<overlap>:<md5(source)>` | `CacheKey.document_chunks` | 3600 | Global, keyed by source hash | Value holds the chunk list |
| `ratelimit:v1:<digest>` | `ragbot.api.edge.rate_limit_store` | Request window | Subject digest | Separate fixed-window store, not part of the cache |

The tenant part of a `qc::` key is validated with
`ragbot.multi_tenant.isolation.validate_tenant_id` before the key is built.

## Invalidation

- Namespace invalidation uses `SCAN` with `COUNT 200` and deletes in batches of
  200. The blocking `KEYS` command is not used anywhere in `ragbot`.
- `CacheManager.clear_tenant_cache(tenant_id)` removes
  `qc::tenant:<tenant_id>:*` from Redis and the tenant's semantic entries, and
  discards the tenant from the local failed-invalidation set on success.
- `CacheManager.clear()` clears L1, the enabled semantic cache and exact-query
  bookkeeping under the same manager lock used by exact-query reads and writes.
  In Redis it clears every owned prefix: `embedding:*`, `chunks:*`, `query:*`, `qc::*`,
  `ragbot:*`, `semantic:*`, `tenant:*`. Keys outside those prefixes, such as
  rate-limit keys, are preserved.
- `RedisCache.clear(flush_all=True)` exists for an operator-approved disposable
  server only. It runs `FLUSHDB` on the configured database. Do not use it on a
  shared or owner service.

## Failure behaviour

- A failed connection attempt sets a short backoff (2 s) so a dead Redis is not
  hammered. The pool and client created by the failed attempt are closed.
- If the startup `PING` fails, L2 stays disabled. The manager never falls back
  to a stale local tenant answer; tenant lookups return a miss.
- A Redis error during `get` is a miss; during `set` it is a failed write. The
  caller keeps working without the shared cache.
- A failed tenant invalidation leaves the tenant in a local
  `_failed_tenant_invalidations` set, which forces misses for that tenant until
  an invalidation succeeds. The set is bounded by the configured exact-query
  capacity. Saturation blocks all exact-query helpers instead of forgetting a
  failed tenant. A failed full clear also blocks all exact-query helpers.
  Only a successful full clear removes that global fence; a tenant retry may
  remove just that tenant's fence. Explicit invalidation retries failed Redis
  startup; restored connectivity alone does not validate stale entries.
- A full clear reports failure if the configured Redis backend is unavailable.
  The HTTP reset response distinguishes durable reset success from incomplete
  cache invalidation with `cache_cleared=false`.

## Scope limitation

The exact-query helper is a shared cache, not a distributed consistency
protocol. The supported deployment is a single owner process (ADR 0006). The
local failed-invalidation set and the local semantic-cache epochs are
per-process; a second writer process is outside the supported contract.
