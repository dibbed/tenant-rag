# Stage 05 API/CLI compatibility checkpoint

Status: P7-05-01 IN_PROGRESS. G04 exact-main CI 49030622659 passed 21/21 on 8611a5f. G05 is ACTIVE; subsequent tasks remain TODO.

## Observed comparison (shared dependency preflight)

Verified published 1.0.0 and 2.0.0b1 wheel bytes, plus the exact candidate source archive. Real app factories generated schemas without starting services. Both historical wheels preserve all seven routes, all shared OpenAPI path definitions and all shared component schemas; candidate adds GET /health/live. Historical wheel CLI metadata and current pyproject agree for six aliases. All common parser commands and options are unchanged in the preflight; corpus-review and retrieval-research were added after 1.0.0. No SDK contract is claimed.

This does not certify historical dependency compatibility. The dedicated phase7-contract workflow independently installs each locked distribution, runs six console help entrypoints, captures exact OpenAPI and parser output and emits structural differences. Review its actual artifact before task closure.

## Runtime and documentation observations

- The wire schema is unchanged, but required dependency failures, admission exhaustion and query/document deadlines have new explicit 503/504 behavior.
- The query response example incorrectly used an integer for retrieved_chunks; it is a list of strings or null. Corrected example, nullable request defaults and ordinary FastAPI detail error description (not RFC 7807).
- Server-generated request correlation header; readiness can return 503 for unknown/unavailable required dependencies. Liveness is additive but currently subject to rate limiting. Review probe exemption policy in P7-05-04 without changing the prior runtime contract here.
- Reset can acknowledge a durable reset while reporting cache_cleared=false. No retry-safe write claim.
- OpenAPI does not fully declare runtime error statuses or credential alternatives; the documentation makes that limit explicit. Actual auth and RLS verification remains P7-05-02.
- Breaking deployment changes since v1: authenticated one-owner reference, Chroma excluded, local FAISS/PostgreSQL recovery with explicit migration/rollback, no distributed writer claim. Qdrant and additional model paths remain conditional/experimental. Consult SUPPORT_MATRIX.md and MIGRATION_AND_RECOVERY.md.

## Verification

Two documentation regressions failed before corrections. Six focused tests then passed with no failures or skips; Ruff passed. Synthetic HTTP tests exercise response serialization, Unicode, missing context, validation bounds, liveness/readiness and request correlation. They do not execute live auth/provider/cache backends.

Evidence: [qualification](artifacts/05/contract-preflight-8611a5f/qualification.json), [structural diff](artifacts/05/contract-preflight-8611a5f/openapi-diff.json). Required independently installed comparison and cumulative qualification are pending. No version bump or release.
