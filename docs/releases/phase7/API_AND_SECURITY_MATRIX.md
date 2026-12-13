# Stage 05 API and security matrix

Status: task-level acceptance complete; G05 remains ACTIVE pending exact candidate cumulative CI. Version 2.0.0b2. Narrow stable target: authenticated single-owner Linux CPU PostgreSQL/FAISS, Redis optional. No real-model or distributed-writer claim.

| Boundary | Actual evidence | Decision |
|---|---|---|
| API and CLI | Independent installed v1/b1/candidate; 18 CLI help invocations, 102 focused tests | Compatible common schema; documented status/deployment changes |
| PostgreSQL authority | PG17.12 prior Linux CI; local PG17.5 independent app/migration/owner roles, 7 forced-RLS tables, 5 definer ACLs, 28 auth cases, 23 tests, 11 actual outage/recovery statuses, 127 targeted tests | No auth fallback; readiness/auth 503 when DB unavailable |
| FAISS | Actual persisted same-ID tenant stores, mutation, reset, reopen, cache and recovery regressions | Required backend, local matrix pass |
| Redis | Prior Linux Redis7 lanes on unchanged cache contracts; local Redis5 separate instance 51 backend/Redis tests and full local security | Developer test only for Redis5; exact Redis7 cumulative required |
| Qdrant | Official verified 1.19.2, actual embedded and WSL network, two server starts, durable same-ID/filter/count/delete/reset, failure refused and readiness false | Experimental/non-reference; no server-auth or distributed-writer promotion |
| Chroma | Runtime/install exclusions and refusal tests; historical skips retained | Excluded |
| Edge/ingest | 222 focused tests; proxy, CORS, size, multipart cleanup, local SSRF fixtures; ZIP metadata cap/reject, liveness exemption; plugin disabled enforcement | No untrusted plugin sandbox claim; OCR experimental; parser deadlines cooperative |
| Concurrent HTTP | 65 requests per mode, actual loopback TCP, real PostgreSQL auth/FAISS, deterministic generator/embedder; measured 1/4/8/16 HTTP in-flight, max 4 generators, 2 per tenant | 130 responses, 714 logs inspected, zero observed foreign context/response/citation/log disclosure; overload, revocation, mutation and rate limits fail closed |
| Security suite | 584 manifest nodes, +12 / 0 removed from G04; Windows 583 passed, 1 symlink permission skip; Ruff/MyPy/Bandit blocking pass | Cumulative Linux required: zero failures/skips in security lanes; all required service checks |

## Evidence

- [API compatibility](API_COMPATIBILITY_CHECKPOINT.md)
- [PostgreSQL](artifacts/05/postgres-local-acceptance.json)
- [Backend and Qdrant](artifacts/05/local-backend-matrix.json)
- [Edge](artifacts/05/local-edge-acceptance.json)
- [Concurrent traffic](artifacts/05/local-concurrent-http-acceptance.json)
- [Local qualification](artifacts/05/g05-local-qualification.json)
- [Skip register](SKIP_REGISTER.md)

No original PostgreSQL/Redis data, credentials, or user document content used. Temporary services stopped. Network Qdrant verification does not promote it to the reference profile. Synthetic generator validates isolation rather than model quality; prompt filtering is not absolute defense. Actual unsupported paths remain excluded. Full G05 CI and main integration are not replaced by the local evidence.
