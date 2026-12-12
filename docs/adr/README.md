# Architecture Decision Records (ADRs)

This directory documents key architectural and security boundaries established in TenantRAG.

| ADR | Title | Status |
|---|---|---|
| [0001](0001-role-and-identity-separation.md) | Identity Derivation, Role Precedence, and Fail-Closed Anonymous Policy | Accepted |
| [0002](0002-postgresql-forced-rls-and-security-definer.md) | PostgreSQL Forced Row-Level Security & Narrow SECURITY DEFINER Functions | Accepted |
| [0003](0003-per-tenant-vector-partitioning-and-bounded-lru.md) | Per-Tenant Vector Store Partitioning with Bounded LRU Eviction | Accepted |
| [0004](0004-tenant-indexed-semantic-cache-invalidation.md) | Tenant-Indexed Semantic Cache with Synchronous Version Invalidation | Accepted |
| [0005](0005-python311-lockfile-and-oidc-release-gates.md) | Python 3.11+ Baseline, Lockfile Parity, and Gated OIDC Release Pipeline | Accepted |
| [0006](0006-single-owner-tenant-serving.md) | Single-owner tenant serving boundary | Accepted for scoped serving |
| [0007](0007-scoped-stable-core-and-recovery-contract.md) | Scoped stable core and recovery contract | Accepted target, verification pending |
| [0008](0008-bounded-runtime-and-observability.md) | Bounded managed runtime and truthful observability | Accepted for scoped managed runtime (G04 passed) |
