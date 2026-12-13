# Stage 05 API/CLI compatibility checkpoint

Status: P7-05-01 FIXED_VERIFIED. G04 exact-main CI 49030622659 passed 21/21 on 8611a5f. G05 remains ACTIVE. Cumulative acceptance is separate.

## Observed comparison (shared dependency preflight)

Verified published 1.0.0 and 2.0.0b1 wheel bytes, plus the exact candidate source archive. Real app factories generated schemas without starting services. Both historical wheels preserve all seven routes, all shared OpenAPI path definitions and all shared component schemas; candidate adds GET /health/live. Historical wheel CLI metadata and current pyproject agree for six aliases. All common parser commands and options are unchanged in the preflight; corpus-review and retrieval-research were added after 1.0.0. No SDK contract is claimed.

Independent installed qualification completed on ea9d37f, run 49033775684, job 150823674800. The actual downloaded artifact confirms all 18 console help invocations succeeded (six per version), all common schemas, paths, parser commands/options and entrypoints preserved. All three environments used Python 3.12.16, FastAPI 0.141.1 and Pydantic 2.13.5. See the acceptance evidence below.

## Runtime and documentation observations

- The wire schema is unchanged, but required dependency failures, admission exhaustion and query/document deadlines have new explicit 503/504 behavior.
- The query response example incorrectly used an integer for retrieved_chunks; it is a list of strings or null. Corrected example, nullable request defaults and ordinary FastAPI detail error description (not RFC 7807).
- Server-generated request correlation header; readiness can return 503 for unknown/unavailable required dependencies. Liveness is additive but currently subject to rate limiting. Review probe exemption policy in P7-05-04 without changing the prior runtime contract here.
- Reset can acknowledge a durable reset while reporting cache_cleared=false. No retry-safe write claim.
- OpenAPI does not fully declare runtime error statuses or credential alternatives; the documentation makes that limit explicit. Actual auth and RLS verification remains P7-05-02.
- Breaking deployment changes since v1: authenticated one-owner reference, Chroma excluded, local FAISS/PostgreSQL recovery with explicit migration/rollback, no distributed writer claim. Qdrant and additional model paths remain conditional/experimental. Consult SUPPORT_MATRIX.md and MIGRATION_AND_RECOVERY.md.

## Verification

Two documentation regressions failed before corrections. Six focused tests then passed with no failures or skips; Ruff passed. Synthetic HTTP tests exercise response serialization, Unicode, missing context, validation bounds, liveness/readiness and request correlation. They do not execute live auth/provider/cache backends.

Evidence: [qualification](artifacts/05/contract-preflight-8611a5f/qualification.json), [structural diff](artifacts/05/contract-preflight-8611a5f/openapi-diff.json). Independent installed comparison is complete. Cumulative G05 qualification remains pending. No version bump or release.

## Explicit 1.0.0 to 2.0 compatibility table

| Surface | Change | Client/operator action |
|---|---|---|
| API paths and JSON models | Seven original routes and common schemas identical; additive /health/live | Existing clients retain payloads; use readiness separately |
| Error/status behavior | Capacity 503 + Retry-After; deadline 504; retrieval failure 503; unknown readiness 503; sanitized error text; reset can report incomplete cache invalidation | Handle statuses and detail by contract; do not assume retry-safe mutations or parse internal exception strings |
| Authentication/config | Existing API key/session scheme preserved; managed service must initialize, anonymous access remains development opt-in only | Use authorized credentials, PostgreSQL and explicit tenant selection; no fallback to shared storage |
| Deployment | One managed serving owner per dataset; no distributed writer support | Set WORKERS=1; stop serving for coordinated recovery/maintenance; use local lock-capable storage |
| Extras/dependencies | All nine extra names preserved, but full/vectorstores no longer install Chroma. Qdrant client constrained >=1.19.1,<2 and remains conditional. orjson direct pin removed; OCR/dev/test dependency updates | Export/migrate Chroma data before upgrading; do not install unsupported backend to bypass policy; use locked supported profile |
| Data migration/rollback | New durability/recovery and bounded runtime constraints; no blind downgrade of changed data | Follow [migration and recovery](MIGRATION_AND_RECOVERY.md); quiesce, verify encrypted backup, restore old environment and compatible data to a separate destination |
| CLI / Python | Six actual installed entrypoints; common parser unchanged; two research commands added since v1; no SDK contract | Existing active commands retained; research commands are not production retrieval claims. Import smoke does not certify optional experimental behavior |

## Acceptance evidence

- Independent locked installs: actual published wheels with pinned digests, candidate non-editable install, pip check, actual factories and six console aliases per version. Run [49033775684](https://github.com/dibbed/tenant-rag/actions/runs/49033775684), success.
- 102 focused API/CLI/error/size/cache tests passed, zero skips/fails. Nine warnings (deprecations). Initial 101/102 due to empty local model cache and absent synthetic QA configuration; corrected isolated test environment, original test passed unchanged. A local network guard initially blocked Windows asyncio socketpair; restricted exception to the internal socketpair, then reran. No real API key or owner service used.
- Actual HTTP response test uses persisted FAISS fixtures, RAGService and SemanticCache, with deterministic synthetic model/retriever/accounting and auth overrides: same source IDs, citation/reference metadata across hit/miss; empty context yields zero confidence and no citations; malformed JSON rejected. Real model answer quality is Stage 06.
- Nine API JSON examples, two README JSON request examples and seven documented imports validated. Upload curl example now includes the authorized credential header.
- [Acceptance qualification](artifacts/05/contract-acceptance-ea9d37f/qualification.json), [installed structural diff](artifacts/05/contract-acceptance-ea9d37f/openapi-diff.json). This closes the task only, not G05 or stable release.
