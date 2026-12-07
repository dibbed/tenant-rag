# ADR-0002: PostgreSQL Forced Row-Level Security & Narrow SECURITY DEFINER Functions

- **Status:** Accepted
- **Scope:** `ragbot/database/engine.py`, `ragbot/database/tenant_context.py`, `ragbot/multi_tenant/tenant_manager.py`, `alembic/` (`phase5_0005`)

## Context

Process-local dictionaries and embedded SQLite databases created split-brain tenant state across worker processes, broke revocation immediacy across workers, and left tenant isolation entirely in Python callers.

## Decision

1. **PostgreSQL as sole multi-tenant metadata authority:** `TenantManager` requires PostgreSQL via async SQLAlchemy/asyncpg (`DatabaseRuntime` rejects non-PostgreSQL URLs at initialization). Schema evolution is strictly managed via Alembic (`phase5_0005`), never runtime `create_all()`.
2. **Forced RLS on all seven tenant tables:** Normal queries call transaction-local `set_tenant_context()` (`set_config(..., is_local=true)`).
3. **Non-owner `NOBYPASSRLS` runtime role:** Application workers connect as `tenantrag_app` (`NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOBYPASSRLS`). Even if `SET LOCAL app.is_system_admin = 'true'` is executed, RLS checks `current_user` ownership and rejects escalation.
4. **Five narrow `SECURITY DEFINER` RPCs:** Authentication bootstrap (`lookup_api_key_auth`, `lookup_session_auth`) and system maintenance (`list_tenant_ids_admin`, `deactivate_expired_api_keys_admin`, `delete_expired_sessions_admin`) expose tightly scoped signatures with fixed `search_path` and `PUBLIC` execution revoked.

## Consequences

- Deployments require PostgreSQL and a distinct migration-owner vs runtime role workflow.
- Multi-worker key/session revocations take effect immediately in PostgreSQL (`tests/postgres/test_phase5_postgres.py`).
