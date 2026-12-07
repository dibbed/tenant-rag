# ADR-0001: Identity Derivation, Role Precedence, and Fail-Closed Anonymous Policy

- **Status:** Accepted
- **Scope:** `ragbot/api/access_mode.py`, `ragbot/api/dependencies.py`, `ragbot/multi_tenant/authorization.py`, `ragbot/multi_tenant/api_key_hashing.py`

## Context

Earlier code paths allowed three high-severity bypasses: (1) single-tenant deployments permitted unauthenticated requests silently when no credentials were configured, (2) API keys granted `"manage_tenant"` permission were elevated to `system_admin` and allowed to supply arbitrary `X-Tenant-ID` headers, and (3) API keys/sessions stored unsalted SHA-256 digests directly matched against presented credentials.

## Decision

1. **Derive identity from verified credentials only:** Multi-tenant API requests authenticate via `X-API-Key` (`rgb_<key_id>_<secret>`) or `Authorization: Bearer`, resolved against salted `scrypt` hashes in PostgreSQL (keys) or SHA-256 session tokens (`tenant_sessions`). Legacy unsalted keys are rejected with a migration error.
2. **Strict role-vs-permission separation:** `AuthorizationLevel.SYSTEM_ADMIN` (`is_system_admin`) derives exclusively from `UserRole.SUPER_ADMIN`. Arbitrary API key `permissions` cannot grant cross-tenant `super_admin` privileges. Cross-tenant `X-Tenant-ID` headers from non-`super_admin` principals return `HTTP 403`. Knowledge base reset requires `admin` role plus `delete_documents` permission (not `manager`).
3. **Fail-closed anonymous mode:** Single-tenant anonymous requests are denied with `HTTP 401` unless both `ENVIRONMENT=development` and `ALLOW_ANONYMOUS=true` are set; `MULTI_TENANT_ENABLED=true` overrides `ALLOW_ANONYMOUS` to `false`.

## Consequences

- Operators must run explicitly in `development` mode with `ALLOW_ANONYMOUS=true` for unauthenticated local experiments.
- Zero ambient privilege escalation path exists from API key scopes to cross-tenant access.
