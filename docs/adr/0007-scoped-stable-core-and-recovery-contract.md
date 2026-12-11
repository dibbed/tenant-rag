# ADR-0007: Scoped stable core and recovery contract

Accepted target under owner-delegated technical authority on 2026-12-11T18:01:46.752248+00:00. Not an implemented/certified state.

## Decision

Retain ADR-0006 single-owner serving. Target authenticated Linux CPU FAISS/PostgreSQL forced RLS, Redis on/off, Windows local developer use, actual local model over HTTP. WSL native Linux filesystem is a local integration lane; no WSL-only production claim. Preserve current retrieval defaults. Conditional Qdrant inclusion and Chroma/unsafe extra exclusion depend on fresh Stage 02 evidence and required real tests. Never remove user data.

## Durability and trust

Require recoverable durable acknowledged mutations and a verified query revision fence; no claim of cross-system atomic transaction. Quiesced exclusive maintenance for consistent snapshots, verified restore into isolated destination and rollback to immutable pre-upgrade snapshot. Fail closed on ambiguous state. No multi-host writer guarantee.

## Gate separation

The new bounded stable core contract is distinct from Phase 6 RR-41 research adoption NO-GO (zero independent human reviewers, exposed second split). Research adoption remains blocked, distributed topology excluded pending enforcement, optional backends independently gated. Publication needs exact source and explicit approval at each release checkpoint; technical delegation does not bypass protected environment policy.

## Consequences

No runtime code, dependency or data changed at Stage 01. Require tests and evidence at later gates. See [support](../releases/phase7/SUPPORT_MATRIX.md), [threats](../releases/phase7/THREAT_MODEL.md), [acceptance](../releases/phase7/ACCEPTANCE_CONTRACT.md), [data contract](../releases/phase7/DATA_CONSISTENCY_CONTRACT.md), [traceability](../releases/phase7/requirement_traceability.json).
