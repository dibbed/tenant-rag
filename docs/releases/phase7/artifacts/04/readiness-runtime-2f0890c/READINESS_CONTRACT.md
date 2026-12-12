# Credential-free container and managed readiness contract

This is a P7-04-04 checkpoint, not a G04 decision or provider qualification.

## Decision and reason

The default image deliberately runs without model credentials. Earlier container acceptance confused process startup with the ability to serve model-dependent RAG requests. On candidate 123268b, the more truthful readiness check made the previous HTTP-200 assertion fail. Changing the smoke check is an explicit contract correction, not a relaxation of model readiness.

- GET /health/live: HTTP 200 and status alive for a responsive ASGI process, independently of model readiness.
- GET /health and /api/v1/health: HTTP 200 only for ready required dependencies (existing route still accepts a degraded status from an injected service); HTTP 503 for required failure or unknown health. Public payloads from the actual integration service have fixed component status categories, not provider error payloads.
- Docker HEALTHCHECK: process liveness, not provider readiness. Deployment traffic routing must use the readiness aliases. The default-image smoke check requires a healthy RAG orchestrator and vector store, explicitly unavailable embedder and QA chain, HTTP 503 on both readiness aliases, healthy Docker liveness, unchanged anonymous HTTP 401 and non-root process UID. A false healthy report, unspecific HTTP 503, or broken storage fails the smoke check.
- Real coordinated recovery remains subject to HTTP 200 and healthy status for all four required components, plus existing tenant, citation and authentication assertions. Only deterministic model doubles are used; their health methods actually exercise embedding and QA outputs. These doubles do not prove real model readiness.
- Shutdown freezes managed admission and new health probes before dependency closure. It waits for the admitted probe, drains native work, and rejects new work. It does not claim to interrupt noncooperative native or remote compute.
- Stable local store reads make one bounded attempt; no blind retry of a failed storage fence. Legacy AsyncProcessor worker and waiter capacities are each bounded by the initial configured worker count (max 16), with permits retained until actual completion. This is per instance, not a cross-process guarantee.
- Ingest provider unavailability and elapsed timeout become HTTP 503/504 after existing mutation compensation; ambiguous durable writes still require explicit recovery. Managed service validates embedding count, consistent nonempty dimension, finite real numeric values and nonzero vectors before ingest/basic retrieval. Advanced provider paths are not all covered by that validation.

## Evidence boundary

The previous CI 49006133795 failed its actual container readiness step and both recovery jobs in 49006129378 failed the old readiness expectation. Local tests on the new candidate verify the corrected contract with a real ASGI lifespan, deterministic test doubles and isolated SQLite/offline settings. No Docker or coordinated PostgreSQL recovery was run locally. Re-run both real CI checks on the exact new head. This change does not qualify provider performance, real-model generation, load/soak, or G04.
