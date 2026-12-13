"""Tenant authentication and authorization system."""

import asyncio
import hashlib
import hmac
import secrets
import time
import uuid
from datetime import UTC, datetime, timedelta
from enum import Enum
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .tenant_manager import TenantManager

from ragbot.database.mappers import (
    api_key_to_record,
    audit_to_record,
    user_from_record,
    user_to_record,
)
from ragbot.database.models import TenantSessionRecord
from ragbot.database.repositories import (
    ApiKeyRepository,
    AuditRepository,
    QuotaRepository,
    SessionRepository,
    UserRepository,
)
from ragbot.database.tenant_context import set_tenant_context
from ragbot.outputs.logger import logger

from .api_key_hashing import (
    LEGACY_API_KEY_ERROR,
    VERIFIED_KEY_CACHE_MAX_ENTRIES,
    VERIFIED_KEY_CACHE_TTL_SECONDS,
    describe_hash_scheme,
    generate_api_key,
    hash_api_key_secret,
    is_scrypt_hash,
    legacy_sha256_digest,
    parse_api_key,
    verify_api_key_secret,
)
from .authorization import AuthorizationLevel, authorization_level_for_role
from .models import (
    AuthenticatedPrincipal,
    TenantApiKey,
    TenantAuditLog,
    TenantStatus,
    TenantUser,
)


class UserRole(str, Enum):
    """نقش‌های کاربر"""

    SUPER_ADMIN = "super_admin"
    ADMIN = "admin"
    MANAGER = "manager"
    USER = "user"
    VIEWER = "viewer"


class Permission(str, Enum):
    """مجوزها"""

    # مدیریت tenant
    MANAGE_TENANT = "manage_tenant"
    VIEW_TENANT_SETTINGS = "view_tenant_settings"
    UPDATE_TENANT_SETTINGS = "update_tenant_settings"

    # مدیریت کاربران
    MANAGE_USERS = "manage_users"
    INVITE_USERS = "invite_users"
    REMOVE_USERS = "remove_users"

    # مدیریت اسناد
    UPLOAD_DOCUMENTS = "upload_documents"
    DELETE_DOCUMENTS = "delete_documents"
    VIEW_DOCUMENTS = "view_documents"

    # پرسش و پاسخ
    ASK_QUESTIONS = "ask_questions"
    VIEW_QUERY_HISTORY = "view_query_history"

    # تحلیل‌ها
    VIEW_ANALYTICS = "view_analytics"
    EXPORT_ANALYTICS = "export_analytics"

    # API
    API_ACCESS = "api_access"
    WEBHOOK_ACCESS = "webhook_access"

    # تنظیمات سیستم
    SYSTEM_SETTINGS = "system_settings"
    AUDIT_LOGS = "audit_logs"


# نقش‌ها و مجوزهای پیش‌فرض
ROLE_PERMISSIONS = {
    UserRole.SUPER_ADMIN: [
        Permission.MANAGE_TENANT,
        Permission.VIEW_TENANT_SETTINGS,
        Permission.UPDATE_TENANT_SETTINGS,
        Permission.MANAGE_USERS,
        Permission.INVITE_USERS,
        Permission.REMOVE_USERS,
        Permission.UPLOAD_DOCUMENTS,
        Permission.DELETE_DOCUMENTS,
        Permission.VIEW_DOCUMENTS,
        Permission.ASK_QUESTIONS,
        Permission.VIEW_QUERY_HISTORY,
        Permission.VIEW_ANALYTICS,
        Permission.EXPORT_ANALYTICS,
        Permission.API_ACCESS,
        Permission.WEBHOOK_ACCESS,
        Permission.SYSTEM_SETTINGS,
        Permission.AUDIT_LOGS,
    ],
    UserRole.ADMIN: [
        Permission.VIEW_TENANT_SETTINGS,
        Permission.UPDATE_TENANT_SETTINGS,
        Permission.MANAGE_USERS,
        Permission.INVITE_USERS,
        Permission.REMOVE_USERS,
        Permission.UPLOAD_DOCUMENTS,
        Permission.DELETE_DOCUMENTS,
        Permission.VIEW_DOCUMENTS,
        Permission.ASK_QUESTIONS,
        Permission.VIEW_QUERY_HISTORY,
        Permission.VIEW_ANALYTICS,
        Permission.EXPORT_ANALYTICS,
        Permission.API_ACCESS,
        Permission.WEBHOOK_ACCESS,
        Permission.AUDIT_LOGS,
    ],
    UserRole.MANAGER: [
        Permission.VIEW_TENANT_SETTINGS,
        Permission.MANAGE_USERS,
        Permission.INVITE_USERS,
        Permission.UPLOAD_DOCUMENTS,
        Permission.VIEW_DOCUMENTS,
        Permission.ASK_QUESTIONS,
        Permission.VIEW_QUERY_HISTORY,
        Permission.VIEW_ANALYTICS,
        Permission.API_ACCESS,
    ],
    UserRole.USER: [
        Permission.UPLOAD_DOCUMENTS,
        Permission.VIEW_DOCUMENTS,
        Permission.ASK_QUESTIONS,
        Permission.VIEW_QUERY_HISTORY,
    ],
    UserRole.VIEWER: [
        Permission.VIEW_DOCUMENTS,
        Permission.VIEW_QUERY_HISTORY,
    ],
}


class TenantAuth:
    """سیستم احراز هویت و مجوزدهی tenant"""

    def __init__(self, tenant_manager: "TenantManager | None" = None) -> None:
        self.tenant_manager = tenant_manager
        self.user_sessions: dict[str, dict[str, Any]] = {}
        # Key metadata keyed by key_id. Used only when the tenant manager has no
        # persistent key store. Security (C3): it never holds raw keys.
        self.api_keys: dict[str, dict[str, Any]] = {}
        # key_id -> (SHA-256 of the verified raw key, monotonic expiry time).
        # Memory only, never persisted. It avoids running scrypt on every
        # request; revocation and expiry are still checked on every request.
        self._verified_key_cache: dict[str, tuple[str, float]] = {}

        logger.info("TenantAuth initialized")

    def _require_tenant_manager(self) -> "TenantManager":
        """Return the configured tenant manager for manager-backed operations."""
        manager = self.tenant_manager
        if manager is None:
            raise RuntimeError("Tenant manager is required for this operation")
        return manager


    @property
    def _uses_postgres(self) -> bool:
        manager = self.tenant_manager
        return bool(manager is not None and getattr(manager, "uses_postgres", False))

    def _begin_postgres(self) -> Any:
        manager = self._require_tenant_manager()
        begin = getattr(manager, "_begin_postgres", None)
        if begin is None:
            raise RuntimeError("PostgreSQL transaction boundary is unavailable")
        return begin()

    async def _pg_create_user(
        self,
        *,
        tenant_id: str,
        username: str,
        email: str,
        password_hash: str,
        role: UserRole,
        created_by: str | None,
    ) -> tuple[bool, TenantUser | None, str | None]:
        now = datetime.now(UTC)
        async with self._begin_postgres() as session:
            await set_tenant_context(session, tenant_id)
            quota = await QuotaRepository(session).get_for_update(tenant_id)
            if quota is None:
                return False, None, "Tenant not found"

            users = UserRepository(session)
            if await users.count_for_tenant(tenant_id) >= quota.max_users:
                return False, None, "User limit exceeded"
            if await users.find_by_username(tenant_id, username) is not None:
                return False, None, "Username already exists"
            if await users.find_by_email(tenant_id, email) is not None:
                return False, None, "Email already exists"

            user = TenantUser(
                user_id=str(uuid.uuid4()),
                tenant_id=tenant_id,
                username=username,
                email=email,
                password_hash=password_hash,
                role=role.value,
                permissions=[
                    permission.value for permission in ROLE_PERMISSIONS.get(role, [])
                ],
                is_active=True,
                created_at=now,
            )
            await users.add(user_to_record(user))
            await AuditRepository(session).add(
                audit_to_record(
                    TenantAuditLog(
                        tenant_id=tenant_id,
                        user_id=created_by,
                        action="user_created",
                        resource="user",
                        details={
                            "user_id": user.user_id,
                            "username": username,
                            "role": role.value,
                        },
                        timestamp=now,
                    )
                )
            )
        return True, user, None

    async def _pg_find_user_by_username(
        self, tenant_id: str, username: str
    ) -> TenantUser | None:
        async with self._begin_postgres() as session:
            await set_tenant_context(session, tenant_id)
            record = await UserRepository(session).find_by_username(tenant_id, username)
            if record is None or not record.is_active:
                return None
            return user_from_record(record)

    async def _pg_create_user_session(
        self,
        user: TenantUser,
        ip_address: str | None,
        user_agent: str | None,
        *,
        session: Any | None = None,
    ) -> str:
        raw_token = secrets.token_urlsafe(32)
        token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
        now = datetime.now(UTC)
        record = TenantSessionRecord(
            session_id=str(uuid.uuid4()),
            tenant_id=user.tenant_id,
            user_id=user.user_id,
            token_hash=token_hash,
            created_at=now,
            expires_at=now + timedelta(hours=24),
            last_used_at=now,
            ip_address=ip_address,
            user_agent=user_agent,
        )
        if session is not None:
            await SessionRepository(session).add(record)
            return raw_token

        async with self._begin_postgres() as own_session:
            await set_tenant_context(own_session, user.tenant_id)
            await SessionRepository(own_session).add(record)
        return raw_token

    async def _pg_validate_session(
        self, session_token: str
    ) -> tuple[bool, TenantUser | None]:
        token_hash = hashlib.sha256(session_token.encode("utf-8")).hexdigest()
        now = datetime.now(UTC)
        async with self._begin_postgres() as session:
            sessions = SessionRepository(session)
            record = await sessions.lookup_auth(token_hash)
            if record is None or record.get("revoked_at") is not None:
                return False, None

            expires_at = record.get("expires_at")
            if expires_at is None or now >= expires_at:
                return False, None

            tenant_id = record.get("tenant_id")
            user_id = record.get("user_id")
            if not isinstance(tenant_id, str) or not isinstance(user_id, str):
                return False, None

            await set_tenant_context(session, tenant_id)
            user_record = await UserRepository(session).get(user_id)
            if user_record is None or not user_record.is_active:
                return False, None

            await sessions.touch(record["session_id"], now)
            return True, user_from_record(user_record)

    async def _pg_logout_user(self, session_token: str) -> bool:
        token_hash = hashlib.sha256(session_token.encode("utf-8")).hexdigest()
        now = datetime.now(UTC)
        async with self._begin_postgres() as session:
            sessions = SessionRepository(session)
            record = await sessions.lookup_auth(token_hash)
            if record is None or record.get("revoked_at") is not None:
                return False

            tenant_id = record.get("tenant_id")
            if not isinstance(tenant_id, str):
                return False
            await set_tenant_context(session, tenant_id)
            return bool(await sessions.revoke(record["session_id"], now))


    async def _pg_load_api_key_record(self, key_id: str) -> dict[str, Any] | None:
        async with self._begin_postgres() as session:
            record = await ApiKeyRepository(session).lookup_auth(key_id)
            if record is not None:
                record["persistent"] = True
            return dict(record) if record is not None else None

    async def _pg_create_api_key(
        self,
        *,
        tenant_id: str,
        user_id: str | None,
        name: str,
        expires_days: int,
        permissions: list[str] | None,
    ) -> tuple[bool, str | None, str | None]:
        key_id, raw_key = generate_api_key()
        key_hash = await asyncio.to_thread(hash_api_key_secret, raw_key)
        key_prefix = raw_key[:12]
        now = datetime.now(UTC)
        expires_at = now + timedelta(days=expires_days)

        async with self._begin_postgres() as session:
            await set_tenant_context(session, tenant_id)
            users = UserRepository(session)
            owner: TenantUser | None = None

            if user_id:
                record = await users.get(user_id)
                if (
                    record is None
                    or record.tenant_id != tenant_id
                    or not record.is_active
                ):
                    return False, None, "User not found"
                owner = user_from_record(record)
            else:
                records = await users.list_for_tenant(tenant_id)
                owner_record = next(
                    (
                        record
                        for record in records
                        if record.is_active
                        and authorization_level_for_role(record.role)
                        is not AuthorizationLevel.SYSTEM_ADMIN
                    ),
                    None,
                )
                if owner_record is not None:
                    owner = user_from_record(owner_record)
                    user_id = owner.user_id
                else:
                    user_id = f"usr_{uuid.uuid4().hex[:8]}"
                    owner = TenantUser(
                        user_id=user_id,
                        tenant_id=tenant_id,
                        username=f"api_{name}",
                        email=f"{name}@{tenant_id}.local",
                        role=UserRole.ADMIN.value if not records else UserRole.USER.value,
                        permissions=permissions
                        or [
                            Permission.API_ACCESS.value,
                            Permission.VIEW_DOCUMENTS.value,
                            Permission.UPLOAD_DOCUMENTS.value,
                            Permission.ASK_QUESTIONS.value,
                        ],
                        is_active=True,
                        created_at=now,
                    )
                    await users.add(user_to_record(owner))
                    await session.flush()

            assert owner is not None
            if (
                not await self.has_permission(owner, Permission.API_ACCESS)
                and Permission.API_ACCESS.value
                not in (permissions or owner.permissions or [])
            ):
                return False, None, "API access not permitted"

            key_permissions = list(permissions or owner.permissions or [])
            if Permission.API_ACCESS.value not in key_permissions:
                key_permissions.append(Permission.API_ACCESS.value)

            key = TenantApiKey(
                key_id=key_id,
                tenant_id=tenant_id,
                user_id=user_id,
                name=name,
                key_hash=key_hash,
                key_prefix=key_prefix,
                permissions=key_permissions,
                created_at=now,
                expires_at=expires_at,
                is_active=True,
            )
            await ApiKeyRepository(session).add(api_key_to_record(key))
            await AuditRepository(session).add(
                audit_to_record(
                    TenantAuditLog(
                        tenant_id=tenant_id,
                        user_id=user_id,
                        action="api_key_created",
                        resource="api_key",
                        details={
                            "name": name,
                            "key_id": key_id,
                            "expires_at": expires_at.isoformat(),
                        },
                        timestamp=now,
                    )
                )
            )

        self._verified_key_cache[key_id] = (
            self._cache_digest(raw_key, key_hash),
            time.monotonic() + VERIFIED_KEY_CACHE_TTL_SECONDS,
        )
        return True, raw_key, None

    async def _pg_key_user_and_touch(
        self, record: dict[str, Any]
    ) -> TenantUser | None:
        tenant_id = record.get("tenant_id")
        user_id = record.get("user_id")
        if not isinstance(tenant_id, str) or not isinstance(user_id, str):
            return None

        async with self._begin_postgres() as session:
            await set_tenant_context(session, tenant_id)
            user_record = await UserRepository(session).get(user_id)
            if user_record is None or not user_record.is_active:
                return None
            await ApiKeyRepository(session).update_last_used(
                record["key_id"], datetime.now(UTC)
            )
            return user_from_record(user_record)

    async def _pg_revoke_api_key(
        self,
        *,
        tenant_id: str,
        key_id: str,
        revoked_by: str,
    ) -> bool:
        now = datetime.now(UTC)
        async with self._begin_postgres() as session:
            bootstrap = await ApiKeyRepository(session).lookup_auth(key_id)
            if bootstrap is None or bootstrap.get("tenant_id") != tenant_id:
                return False
            await set_tenant_context(session, tenant_id)
            key = await ApiKeyRepository(session).get(key_id, tenant_id)
            if key is None:
                return False
            revoked = await ApiKeyRepository(session).revoke(key_id, tenant_id)
            if not revoked:
                return False
            await AuditRepository(session).add(
                audit_to_record(
                    TenantAuditLog(
                        tenant_id=tenant_id,
                        user_id=revoked_by,
                        action="api_key_revoked",
                        resource="api_key",
                        details={"api_key_name": key.name, "key_id": key_id},
                        timestamp=now,
                    )
                )
            )
        self._verified_key_cache.pop(key_id, None)
        return True

    async def _pg_list_api_keys(self, tenant_id: str) -> list[dict[str, Any]]:
        async with self._begin_postgres() as session:
            await set_tenant_context(session, tenant_id)
            keys = await ApiKeyRepository(session).list_for_tenant(tenant_id)
        return [
            {
                "key_id": key.key_id,
                "tenant_id": key.tenant_id,
                "user_id": key.user_id,
                "name": key.name,
                "key_prefix": key.key_prefix,
                "created_at": key.created_at.isoformat(),
                "expires_at": key.expires_at.isoformat() if key.expires_at else None,
                "last_used_at": (
                    key.last_used_at.isoformat() if key.last_used_at else None
                ),
                "permissions": list(key.permissions or []),
                "is_active": key.is_active,
                "hash_scheme": describe_hash_scheme(key.key_hash),
            }
            for key in keys
        ]


    async def _pg_update_user_role(
        self,
        *,
        tenant_id: str,
        user_id: str,
        new_role: UserRole,
        updated_by: str,
    ) -> bool:
        now = datetime.now(UTC)
        async with self._begin_postgres() as session:
            await set_tenant_context(session, tenant_id)
            record = await UserRepository(session).get(user_id)
            if record is None or record.tenant_id != tenant_id:
                return False
            old_role = record.role
            try:
                old_role_enum = UserRole(old_role)
                old_role_perms = {
                    permission.value for permission in ROLE_PERMISSIONS.get(old_role_enum, [])
                }
            except ValueError:
                old_role_perms = set()
            new_role_perms = [
                permission.value for permission in ROLE_PERMISSIONS.get(new_role, [])
            ]
            record.role = new_role.value
            record.permissions = new_role_perms
            dropped_perms = old_role_perms - set(new_role_perms)
            role_now = datetime.now(UTC)
            await SessionRepository(session).revoke_for_user(tenant_id, user_id, role_now)
            if dropped_perms:
                user_keys = await ApiKeyRepository(session).list_for_user(tenant_id, user_id)
                for key_record in user_keys:
                    if key_record.is_active and key_record.permissions:
                        key_record.permissions = [
                            perm
                            for perm in key_record.permissions
                            if perm not in dropped_perms
                        ]
            await AuditRepository(session).add(
                audit_to_record(
                    TenantAuditLog(
                        tenant_id=tenant_id,
                        user_id=updated_by,
                        action="user_role_updated",
                        resource="user",
                        details={
                            "user_id": user_id,
                            "old_role": old_role,
                            "new_role": new_role.value,
                        },
                        timestamp=now,
                    )
                )
            )
        return True

    async def _pg_deactivate_user(
        self,
        *,
        tenant_id: str,
        user_id: str,
        deactivated_by: str,
    ) -> bool:
        now = datetime.now(UTC)
        async with self._begin_postgres() as session:
            await set_tenant_context(session, tenant_id)
            record = await UserRepository(session).get(user_id)
            if record is None or record.tenant_id != tenant_id:
                return False
            record.is_active = False
            await SessionRepository(session).revoke_for_user(
                tenant_id, user_id, now
            )
            revoked_key_ids = await ApiKeyRepository(session).revoke_for_user(
                tenant_id, user_id
            )
            for key_id in revoked_key_ids:
                self._verified_key_cache.pop(key_id, None)
            await AuditRepository(session).add(
                audit_to_record(
                    TenantAuditLog(
                        tenant_id=tenant_id,
                        user_id=deactivated_by,
                        action="user_deactivated",
                        resource="user",
                        details={"user_id": user_id, "username": record.username},
                        timestamp=now,
                    )
                )
            )
        return True

    async def _pg_complete_login(
        self,
        user: TenantUser,
        ip_address: str | None,
        user_agent: str | None,
    ) -> str:
        now = datetime.now(UTC)
        async with self._begin_postgres() as session:
            await set_tenant_context(session, user.tenant_id)
            record = await UserRepository(session).get(user.user_id)
            if record is None or not record.is_active:
                raise RuntimeError("User no longer active")
            token = await self._pg_create_user_session(
                user,
                ip_address,
                user_agent,
                session=session,
            )
            record.last_login = now
            await AuditRepository(session).add(
                audit_to_record(
                    TenantAuditLog(
                        tenant_id=user.tenant_id,
                        action="auth_attempt",
                        resource="authentication",
                        details={
                            "username": user.username,
                            "result": "success",
                            "ip_address": ip_address,
                            "user_agent": user_agent,
                        },
                        success=True,
                        timestamp=now,
                    )
                )
            )
        user.last_login = now
        return token

    async def authenticate_user(
        self,
        tenant_id: str,
        username: str,
        password: str,
        ip_address: str | None = None,
        user_agent: str | None = None,
    ) -> tuple[bool, TenantUser | None, str | None]:
        """احراز هویت کاربر"""
        try:
            manager = self._require_tenant_manager()
            # بررسی وجود tenant
            tenant = await manager.get_tenant(tenant_id)
            if not tenant or tenant.status != TenantStatus.ACTIVE:
                await self._log_auth_attempt(
                    tenant_id,
                    username,
                    "tenant_inactive",
                    False,
                    ip_address,
                    user_agent,
                )
                return False, None, "Tenant is not active"

            # بررسی کاربر
            if self._uses_postgres:
                user = await self._pg_find_user_by_username(tenant_id, username)
            else:
                tenant_users = getattr(manager, "tenant_users", {}).get(tenant_id, [])
                user = None
                for u in tenant_users:
                    if u.username == username and u.is_active:
                        user = u
                        break

            if not user:
                await self._log_auth_attempt(
                    tenant_id, username, "user_not_found", False, ip_address, user_agent
                )
                return False, None, "User not found"

            # بررسی رمز عبور
            if not await self._verify_password(password, user):
                await self._log_auth_attempt(
                    tenant_id,
                    username,
                    "invalid_password",
                    False,
                    ip_address,
                    user_agent,
                )
                return False, None, "Invalid password"

            # ایجاد session
            if self._uses_postgres:
                session_token = await self._pg_complete_login(
                    user, ip_address, user_agent
                )
            else:
                session_token = await self._create_user_session(
                    user, ip_address, user_agent
                )

                # به‌روزرسانی آخرین ورود
                user.last_login = datetime.now()

                await self._log_auth_attempt(
                    tenant_id, username, "success", True, ip_address, user_agent
                )

            logger.info(f"User authenticated: {username} in tenant {tenant_id}")
            return True, user, session_token

        except Exception as e:
            logger.error(f"Error authenticating user: {e}")
            return False, None, str(e)

    async def authenticate_api_key(
        self,
        api_key: str,
        tenant_id: str | None = None,
    ) -> tuple[bool, TenantUser | None, str | None]:
        """Authenticate an API key.

        Security (C3):
        - The key id in ``rgb_<key_id>_<secret>`` selects one stored record. The
          full key is then verified against its salted scrypt hash in constant
          time.
        - The stored hash is never accepted as a credential, and there is no
          lookup by the raw presented value.
        - Legacy keys stored as unsalted SHA-256 digests are rejected with
          ``LEGACY_API_KEY_ERROR``; they must be re-issued (see SECURITY.md).
        - Revocation and expiry are read from storage on every call, so a key
          revoked by another process stops working at once.
        """
        ok, user, _record, error = await self._resolve_api_key(api_key, tenant_id)
        return ok, user, error

    def _load_api_key_record(self, key_id: str) -> dict[str, Any] | None:
        """Load key metadata by key id: persistent storage first, else memory."""
        manager = self.tenant_manager
        if manager is not None and hasattr(manager, "get_api_key_by_id"):
            key_obj = manager.get_api_key_by_id(key_id)
            if key_obj is None:
                return None
            return {
                "key_id": key_obj.key_id,
                "tenant_id": key_obj.tenant_id,
                "user_id": key_obj.user_id,
                "name": key_obj.name,
                "key_hash": key_obj.key_hash,
                "permissions": list(key_obj.permissions or []),
                "expires_at": key_obj.expires_at,
                "is_active": bool(key_obj.is_active),
                "persistent": True,
            }
        info = self.api_keys.get(key_id)
        if info is None:
            return None
        return {
            "key_id": key_id,
            "tenant_id": info.get("tenant_id"),
            "user_id": info.get("user_id"),
            "name": info.get("name", "api_user"),
            "key_hash": info.get("key_hash"),
            "permissions": list(info.get("permissions") or []),
            "expires_at": info.get("expires_at"),
            "is_active": bool(info.get("is_active", True)),
            "persistent": False,
        }

    def _is_legacy_api_key(self, raw_key: str) -> bool:
        """Return True if ``raw_key`` is an active legacy SHA-256 key.

        Used only to return a clear migration error. It never authenticates.
        """
        manager = self.tenant_manager
        if manager is None or not hasattr(manager, "get_api_key_by_hash"):
            return False
        try:
            return manager.get_api_key_by_hash(legacy_sha256_digest(raw_key)) is not None
        except Exception:
            return False

    @staticmethod
    def _cache_digest(raw_key: str, stored_hash: str) -> str:
        """Bind cached scrypt verification to both the raw key and stored hash."""
        return hashlib.sha256(f"{raw_key}\n{stored_hash}".encode()).hexdigest()

    async def _verify_key_secret(
        self, key_id: str, raw_key: str, stored_hash: str
    ) -> bool:
        """Verify a raw key against its scrypt hash, with a short-lived cache."""
        digest = self._cache_digest(raw_key, stored_hash)
        now = time.monotonic()
        cached = self._verified_key_cache.get(key_id)
        if (
            cached is not None
            and cached[1] > now
            and hmac.compare_digest(cached[0], digest)
        ):
            return True
        verified = bool(
            await asyncio.to_thread(verify_api_key_secret, raw_key, stored_hash)
        )
        if verified:
            if len(self._verified_key_cache) >= VERIFIED_KEY_CACHE_MAX_ENTRIES:
                self._verified_key_cache.clear()
            self._verified_key_cache[key_id] = (
                digest,
                now + VERIFIED_KEY_CACHE_TTL_SECONDS,
            )
        else:
            self._verified_key_cache.pop(key_id, None)
        return verified

    async def _resolve_api_key(
        self,
        api_key: str,
        tenant_id: str | None = None,
    ) -> tuple[bool, TenantUser | None, dict[str, Any] | None, str | None]:
        """Resolve an API key to ``(ok, user, key_record, error)``."""
        try:
            if not api_key or not isinstance(api_key, str):
                return False, None, None, "Invalid API key"

            raw_key = api_key.strip()
            parsed = parse_api_key(raw_key)
            if parsed is None:
                if self._is_legacy_api_key(raw_key):
                    logger.warning(
                        "Rejected a legacy SHA-256 API key; it must be re-issued"
                    )
                    return False, None, None, LEGACY_API_KEY_ERROR
                return False, None, None, "Invalid API key"

            record = (
                await self._pg_load_api_key_record(parsed.key_id)
                if self._uses_postgres
                else self._load_api_key_record(parsed.key_id)
            )
            if record is None:
                self._verified_key_cache.pop(parsed.key_id, None)
                return False, None, None, "Invalid API key"

            stored_hash = record.get("key_hash")
            if not isinstance(stored_hash, str) or not is_scrypt_hash(stored_hash):
                self._verified_key_cache.pop(parsed.key_id, None)
                # The stored record still uses the legacy scheme.
                return False, None, None, LEGACY_API_KEY_ERROR

            # Verify the secret before revealing anything about the key.
            if not await self._verify_key_secret(parsed.key_id, raw_key, stored_hash):
                return False, None, None, "Invalid API key"

            if not record.get("is_active", False):
                self._verified_key_cache.pop(parsed.key_id, None)
                return False, None, None, "API key has been revoked"

            expires_at = record.get("expires_at")
            if expires_at:
                now = datetime.now(expires_at.tzinfo) if expires_at.tzinfo else datetime.now()
                if now >= expires_at:
                    self._verified_key_cache.pop(parsed.key_id, None)
                    return False, None, None, "API key expired"

            actual_tenant_id = record.get("tenant_id")
            if not isinstance(actual_tenant_id, str):
                self._verified_key_cache.pop(parsed.key_id, None)
                return False, None, None, "Invalid API key"
            if tenant_id and actual_tenant_id != tenant_id:
                return False, None, None, "API key not valid for this tenant"

            if self.tenant_manager and hasattr(self.tenant_manager, "get_tenant"):
                t_cfg = await self.tenant_manager.get_tenant(actual_tenant_id)
                if not t_cfg:
                    self._verified_key_cache.pop(parsed.key_id, None)
                    return False, None, None, "Tenant does not exist"

            key_permissions = list(record.get("permissions") or [])
            user: TenantUser | None
            if self._uses_postgres:
                user = await self._pg_key_user_and_touch(record)
                if user is None:
                    self._verified_key_cache.pop(parsed.key_id, None)
                    return False, None, None, "User account is inactive or not found"
            else:
                tenant_users_map = (
                    getattr(self.tenant_manager, "tenant_users", None)
                    if self.tenant_manager is not None
                    else None
                )
                has_user_store = isinstance(tenant_users_map, dict)
                tenant_users = (
                    tenant_users_map.get(actual_tenant_id, [])
                    if isinstance(tenant_users_map, dict)
                    else []
                )
                matched_user = next(
                    (u for u in tenant_users if u.user_id == record.get("user_id")),
                    None,
                )
                if matched_user is not None:
                    if not matched_user.is_active:
                        self._verified_key_cache.pop(parsed.key_id, None)
                        return False, None, None, "User account is inactive"
                    user = matched_user
                elif (
                    has_user_store
                    and record.get("user_id")
                    and hasattr(self.tenant_manager, "save_user")
                ):
                    self._verified_key_cache.pop(parsed.key_id, None)
                    return False, None, None, "User account not found"
                else:
                    key_name = record.get("name") or "api"
                    user = TenantUser(
                        user_id=record.get("user_id") or f"usr_{parsed.key_id[:8]}",
                        tenant_id=actual_tenant_id,
                        username=f"api_{key_name}",
                        email=f"{key_name}@{actual_tenant_id}.local",
                        role="api_user",
                        permissions=key_permissions,
                        is_active=True,
                    )

            assert user is not None

            if (
                not await self.has_permission(user, Permission.API_ACCESS)
                and Permission.API_ACCESS.value not in key_permissions
            ):
                return False, None, None, "API access not permitted"

            manager = self.tenant_manager
            if (
                not self._uses_postgres
                and record.get("persistent")
                and manager is not None
                and hasattr(manager, "update_api_key_last_used")
            ):
                manager.update_api_key_last_used(record["key_id"])

            logger.info(f"API key authenticated for tenant {actual_tenant_id}")
            return True, user, record, None

        except Exception as e:
            logger.error("Error authenticating API key", error_type=type(e).__name__)
            return False, None, None, "Authentication service error"

    async def create_user(
        self,
        tenant_id: str,
        username: str,
        email: str,
        password: str,
        role: UserRole = UserRole.USER,
        created_by: str | None = None,
    ) -> tuple[bool, TenantUser | None, str | None]:
        """ایجاد کاربر جدید"""
        try:
            manager = self._require_tenant_manager()
            # بررسی وجود tenant
            tenant = await manager.get_tenant(tenant_id)
            if not tenant:
                return False, None, "Tenant not found"

            if self._uses_postgres:
                hashed_password = await self._hash_password(password)
                return await self._pg_create_user(
                    tenant_id=tenant_id,
                    username=username,
                    email=email,
                    password_hash=hashed_password,
                    role=role,
                    created_by=created_by,
                )

            # بررسی محدودیت کاربران
            legacy_users: dict[str, list[TenantUser]] = getattr(manager, "tenant_users", {})
            current_users = len(legacy_users.get(tenant_id, []))
            if current_users >= tenant.limits.max_users:
                return False, None, "User limit exceeded"

            # بررسی تکراری بودن username
            existing_users = legacy_users.get(tenant_id, [])
            if any(u.username == username for u in existing_users):
                return False, None, "Username already exists"

            # بررسی تکراری بودن email
            if any(u.email == email for u in existing_users):
                return False, None, "Email already exists"

            # ایجاد کاربر
            user_id = str(uuid.uuid4())
            hashed_password = await self._hash_password(password)

            user = TenantUser(
                user_id=user_id,
                tenant_id=tenant_id,
                username=username,
                email=email,
                password_hash=hashed_password,
                role=role.value,
                permissions=[
                    permission.value for permission in ROLE_PERMISSIONS.get(role, [])
                ],
                is_active=True,
            )

            # ذخیره کاربر
            if hasattr(manager, "save_user"):
                manager.save_user(user)
            else:
                users_map = getattr(manager, "tenant_users", None)
                if users_map is not None:
                    if tenant_id not in users_map:
                        users_map[tenant_id] = []
                    users_map[tenant_id].append(user)

            # ثبت audit log
            await manager._log_audit(
                tenant_id=tenant_id,
                action="user_created",
                resource="user",
                details={
                    "user_id": user_id,
                    "username": username,
                    "role": role.value,
                },
                user_id=created_by,
            )

            logger.info(f"User created: {username} in tenant {tenant_id}")
            return True, user, None

        except Exception as e:
            logger.error(f"Error creating user: {e}")
            return False, None, str(e)

    async def update_user_role(
        self,
        tenant_id: str,
        user_id: str,
        new_role: UserRole,
        updated_by: str,
    ) -> bool:
        """به‌روزرسانی نقش کاربر"""
        try:
            manager = self._require_tenant_manager()
            if self._uses_postgres:
                return await self._pg_update_user_role(
                    tenant_id=tenant_id,
                    user_id=user_id,
                    new_role=new_role,
                    updated_by=updated_by,
                )
            tenant_users = getattr(manager, "tenant_users", {}).get(tenant_id, [])
            user = None
            for u in tenant_users:
                if u.user_id == user_id:
                    user = u
                    break

            if not user:
                return False

            old_role = user.role
            try:
                old_role_enum = UserRole(old_role)
                old_role_perms = {
                    permission.value for permission in ROLE_PERMISSIONS.get(old_role_enum, [])
                }
            except ValueError:
                old_role_perms = set()
            new_role_perms = [
                permission.value for permission in ROLE_PERMISSIONS.get(new_role, [])
            ]
            user.role = new_role.value
            user.permissions = new_role_perms
            if hasattr(manager, "save_user"):
                manager.save_user(user)

            # Revoke active sessions and prune dropped permissions from user API keys
            await self._revoke_user_sessions(user_id)
            dropped_perms = old_role_perms - set(new_role_perms)
            if dropped_perms:
                if hasattr(manager, "list_api_keys") and hasattr(manager, "save_api_key"):
                    for key_obj in manager.list_api_keys(tenant_id):
                        if (
                            key_obj.user_id == user_id
                            and key_obj.is_active
                            and key_obj.permissions
                        ):
                            key_obj.permissions = [
                                perm
                                for perm in key_obj.permissions
                                if perm not in dropped_perms
                            ]
                            manager.save_api_key(key_obj)
                for info in self.api_keys.values():
                    if (
                        info.get("tenant_id") == tenant_id
                        and info.get("user_id") == user_id
                        and info.get("permissions")
                    ):
                        info["permissions"] = [
                            perm
                            for perm in info["permissions"]
                            if perm not in dropped_perms
                        ]

            # ثبت audit log
            await manager._log_audit(
                tenant_id=tenant_id,
                action="user_role_updated",
                resource="user",
                details={
                    "user_id": user_id,
                    "old_role": old_role,
                    "new_role": new_role.value,
                },
                user_id=updated_by,
            )

            logger.info(
                f"User role updated: {user.username} from {old_role} to {new_role.value}"
            )
            return True

        except Exception as e:
            logger.error(f"Error updating user role: {e}")
            return False

    async def deactivate_user(
        self,
        tenant_id: str,
        user_id: str,
        deactivated_by: str,
    ) -> bool:
        """غیرفعال کردن کاربر"""
        try:
            manager = self._require_tenant_manager()
            if self._uses_postgres:
                return await self._pg_deactivate_user(
                    tenant_id=tenant_id,
                    user_id=user_id,
                    deactivated_by=deactivated_by,
                )
            tenant_users = getattr(manager, "tenant_users", {}).get(tenant_id, [])
            user = None
            for u in tenant_users:
                if u.user_id == user_id:
                    user = u
                    break

            if not user:
                return False

            user.is_active = False
            if hasattr(manager, "save_user"):
                manager.save_user(user)

            # حذف session های فعال
            await self._revoke_user_sessions(user_id)

            # Revoke active API keys belonging to the deactivated user
            if hasattr(manager, "list_api_keys") and hasattr(manager, "revoke_api_key"):
                for key_obj in manager.list_api_keys(tenant_id):
                    if key_obj.user_id == user_id and key_obj.is_active:
                        manager.revoke_api_key(key_obj.key_id, tenant_id=tenant_id)
                        self._verified_key_cache.pop(key_obj.key_id, None)
            for key_id, info in list(self.api_keys.items()):
                if info.get("tenant_id") == tenant_id and info.get("user_id") == user_id:
                    info["is_active"] = False
                    self._verified_key_cache.pop(key_id, None)

            # ثبت audit log
            await manager._log_audit(
                tenant_id=tenant_id,
                action="user_deactivated",
                resource="user",
                details={"user_id": user_id, "username": user.username},
                user_id=deactivated_by,
            )

            logger.info(f"User deactivated: {user.username} in tenant {tenant_id}")
            return True

        except Exception as e:
            logger.error(f"Error deactivating user: {e}")
            return False

    async def has_permission(self, user: TenantUser, permission: Permission) -> bool:
        """بررسی مجوز کاربر"""
        try:
            return permission.value in user.permissions
        except Exception as e:
            logger.error(f"Error checking permission: {e}")
            return False

    async def check_resource_access(
        self,
        user: TenantUser,
        resource: str,
        action: str,
    ) -> bool:
        """بررسی دسترسی به منبع"""
        try:
            # نقش‌های مختلف دسترسی‌های مختلف دارند
            if user.role == UserRole.SUPER_ADMIN.value:
                return True

            # بررسی مجوزهای خاص
            if action == "read":
                return await self.has_permission(user, Permission.VIEW_DOCUMENTS)
            elif action == "write":
                return await self.has_permission(user, Permission.UPLOAD_DOCUMENTS)
            elif action == "delete":
                return await self.has_permission(user, Permission.DELETE_DOCUMENTS)
            elif action == "query":
                return await self.has_permission(user, Permission.ASK_QUESTIONS)

            return False

        except Exception as e:
            logger.error(f"Error checking resource access: {e}")
            return False

    async def create_api_key(
        self,
        tenant_id: str,
        user_id: str | None = None,
        name: str = "default",
        expires_days: int = 365,
        permissions: list[str] | None = None,
    ) -> tuple[bool, str | None, str | None]:
        """Create an API key and store only its salted scrypt hash.

        Security (C3): the raw key ``rgb_<key_id>_<secret>`` is returned once. It
        is never stored, logged or kept in memory.
        Security (C4): a key created without ``user_id`` is never bound to a
        system_admin user, and key permissions never grant system_admin rights.
        """
        try:
            # 1. The tenant must exist.
            if self.tenant_manager and hasattr(self.tenant_manager, "get_tenant"):
                tenant = await self.tenant_manager.get_tenant(tenant_id)
                if not tenant:
                    return False, None, "Tenant not found"

            if self._uses_postgres:
                return await self._pg_create_api_key(
                    tenant_id=tenant_id,
                    user_id=user_id,
                    name=name,
                    expires_days=expires_days,
                    permissions=permissions,
                )

            # 2. Resolve the user that owns the key.
            tenant_users = (
                getattr(self.tenant_manager, "tenant_users", {}).get(tenant_id, [])
                if self.tenant_manager
                else []
            )
            user = None
            if user_id:
                for u in tenant_users:
                    if u.user_id == user_id and u.is_active:
                        user = u
                        break
                if not user:
                    return False, None, "User not found"
            else:
                user = next(
                    (
                        u
                        for u in tenant_users
                        if u.is_active
                        and authorization_level_for_role(u.role)
                        is not AuthorizationLevel.SYSTEM_ADMIN
                    ),
                    None,
                )
                if not user:
                    user_id = f"usr_{uuid.uuid4().hex[:8]}"
                    user = TenantUser(
                        user_id=user_id,
                        tenant_id=tenant_id,
                        username=f"api_{name}",
                        email=f"{name}@{tenant_id}.local",
                        role=UserRole.ADMIN if not tenant_users else UserRole.USER,
                        permissions=permissions
                        or [
                            Permission.API_ACCESS.value,
                            Permission.VIEW_DOCUMENTS.value,
                            Permission.UPLOAD_DOCUMENTS.value,
                            Permission.ASK_QUESTIONS.value,
                        ],
                        is_active=True,
                    )
                    if self.tenant_manager and hasattr(self.tenant_manager, "save_user"):
                        self.tenant_manager.save_user(user)
                else:
                    user_id = user.user_id

            assert user_id is not None

            # 3. The key must allow API access.
            if (
                not await self.has_permission(user, Permission.API_ACCESS)
                and Permission.API_ACCESS.value
                not in (permissions or user.permissions or [])
            ):
                return False, None, "API access not permitted"

            # 4. Generate the key and store only its scrypt hash.
            key_id, raw_key = generate_api_key()
            key_hash = await asyncio.to_thread(hash_api_key_secret, raw_key)
            key_prefix = raw_key[:12]
            expires_at = datetime.now() + timedelta(days=expires_days)

            key_permissions = list(permissions or user.permissions or [])
            if Permission.API_ACCESS.value not in key_permissions:
                key_permissions.append(Permission.API_ACCESS.value)

            key_obj = TenantApiKey(
                key_id=key_id,
                tenant_id=tenant_id,
                user_id=user_id,
                name=name,
                key_hash=key_hash,
                key_prefix=key_prefix,
                permissions=key_permissions,
                created_at=datetime.now(),
                expires_at=expires_at,
                is_active=True,
            )

            persisted = False
            if self.tenant_manager and hasattr(self.tenant_manager, "save_api_key"):
                self.tenant_manager.save_api_key(key_obj)
                persisted = True

            if not persisted:
                # No persistent store: keep metadata (never the raw key) in memory.
                self.api_keys[key_id] = {
                    "key_id": key_id,
                    "tenant_id": tenant_id,
                    "user_id": user_id,
                    "name": name,
                    "key_hash": key_hash,
                    "key_prefix": key_prefix,
                    "created_at": key_obj.created_at,
                    "expires_at": expires_at,
                    "permissions": key_permissions,
                    "is_active": True,
                    "last_used": None,
                }

            # The key was just hashed; skip a second scrypt run on first use.
            self._verified_key_cache[key_id] = (
                self._cache_digest(raw_key, key_hash),
                time.monotonic() + VERIFIED_KEY_CACHE_TTL_SECONDS,
            )

            if self.tenant_manager and hasattr(self.tenant_manager, "_log_audit"):
                await self.tenant_manager._log_audit(
                    tenant_id=tenant_id,
                    action="api_key_created",
                    resource="api_key",
                    details={
                        "name": name,
                        "key_id": key_id,
                        "expires_at": expires_at.isoformat(),
                    },
                    user_id=user_id,
                )

            logger.info(f"API key created for user {user.username} in tenant {tenant_id}")
            return True, raw_key, None

        except Exception as e:
            logger.error(f"Error creating API key: {e}")
            return False, None, str(e)

    async def revoke_api_key(
        self,
        tenant_id: str,
        api_key_or_id: str,
        revoked_by: str | None = None,
    ) -> bool:
        """Revoke an API key immediately, given the raw key or its key id.

        Security (C3): the key id is parsed from a current-format raw key. A
        legacy raw key (``rgb_<token>``) is found by its SHA-256 digest only so
        that it can be revoked. Revocation is always scoped to ``tenant_id``.
        """
        try:
            identifier = (api_key_or_id or "").strip()
            if not identifier:
                return False
            parsed = parse_api_key(identifier)
            key_id = parsed.key_id if parsed else identifier
            key_name = "Unknown"
            effective_revoked_by = revoked_by or "system"
            if self._uses_postgres:
                return await self._pg_revoke_api_key(
                    tenant_id=tenant_id,
                    key_id=key_id,
                    revoked_by=effective_revoked_by,
                )
            revoked_in_db = False

            manager = self.tenant_manager
            if manager is not None and hasattr(manager, "revoke_api_key"):
                key_obj = None
                if hasattr(manager, "get_api_key_by_id"):
                    key_obj = manager.get_api_key_by_id(key_id)
                if (
                    key_obj is None
                    and parsed is None
                    and hasattr(manager, "get_api_key_by_hash")
                ):
                    key_obj = manager.get_api_key_by_hash(legacy_sha256_digest(identifier))
                if key_obj is not None:
                    key_id = key_obj.key_id
                    key_name = key_obj.name
                revoked_in_db = bool(manager.revoke_api_key(key_id, tenant_id=tenant_id))

            revoked_in_mem = False
            info = self.api_keys.get(key_id)
            if info is not None and info.get("tenant_id") == tenant_id:
                key_name = info.get("name", key_name)
                del self.api_keys[key_id]
                revoked_in_mem = True

            self._verified_key_cache.pop(key_id, None)

            if not revoked_in_db and not revoked_in_mem:
                return False

            if manager is not None and hasattr(manager, "_log_audit"):
                await manager._log_audit(
                    tenant_id=tenant_id,
                    action="api_key_revoked",
                    resource="api_key",
                    details={"api_key_name": key_name, "key_id": key_id},
                    user_id=effective_revoked_by,
                )

            logger.info(f"API key revoked in tenant {tenant_id}")
            return True

        except Exception as e:
            logger.error(f"Error revoking API key: {e}")
            return False

    async def list_api_keys(self, tenant_id: str) -> list[dict[str, Any]]:
        """List a tenant's API keys without secrets or hashes.

        Each entry has ``hash_scheme`` (``scrypt`` or ``legacy-sha256``) so that
        operators can find keys that must be re-issued (see SECURITY.md).
        """

        def _iso(value: Any) -> str | None:
            if value is None:
                return None
            return value.isoformat() if hasattr(value, "isoformat") else str(value)

        try:
            if self._uses_postgres:
                return await self._pg_list_api_keys(tenant_id)
            if self.tenant_manager and hasattr(self.tenant_manager, "list_api_keys"):
                keys = self.tenant_manager.list_api_keys(tenant_id)
                return [
                    {
                        "key_id": k.key_id,
                        "tenant_id": k.tenant_id,
                        "user_id": k.user_id,
                        "name": k.name,
                        "key_prefix": k.key_prefix,
                        "permissions": k.permissions,
                        "created_at": _iso(k.created_at),
                        "expires_at": _iso(k.expires_at),
                        "last_used_at": _iso(k.last_used_at),
                        "is_active": k.is_active,
                        "hash_scheme": describe_hash_scheme(k.key_hash),
                    }
                    for k in keys
                ]

            results = []
            for key_id, info in self.api_keys.items():
                if info.get("tenant_id") == tenant_id:
                    results.append(
                        {
                            "key_id": key_id,
                            "tenant_id": tenant_id,
                            "user_id": info.get("user_id", ""),
                            "name": info.get("name", ""),
                            "key_prefix": info.get("key_prefix", ""),
                            "permissions": info.get("permissions", []),
                            "created_at": _iso(info.get("created_at")),
                            "expires_at": _iso(info.get("expires_at")),
                            "last_used_at": _iso(info.get("last_used")),
                            "is_active": bool(info.get("is_active", True)),
                            "hash_scheme": describe_hash_scheme(info.get("key_hash")),
                        }
                    )
            return results
        except Exception as e:
            logger.error(f"Error listing API keys for tenant {tenant_id}: {e}")
            return []

    async def authenticate_principal(
        self,
        credential: str,
        tenant_id: str | None = None,
    ) -> tuple[bool, AuthenticatedPrincipal | None, str | None]:
        """Authenticate a session token or an API key and return the principal.

        Security (C4): ``is_super_admin`` (system_admin) comes from the user's
        role only. Key permissions such as ``manage_tenant`` never grant
        cross-tenant access.
        """
        try:
            if not credential or not isinstance(credential, str) or not credential.strip():
                return False, None, "Missing authentication credential"

            token = credential.strip()

            # 1. A valid user session token
            # At the HTTP principal boundary, a PostgreSQL failure is
            # unavailable authority, not proof that the credential is invalid.
            if self._uses_postgres:
                is_valid_session, session_user = await self._pg_validate_session(token)
            else:
                is_valid_session, session_user = await self.validate_session(token)
            if is_valid_session and session_user:
                if tenant_id and session_user.tenant_id != tenant_id:
                    return False, None, "Session token not valid for requested tenant"

                principal = AuthenticatedPrincipal(
                    principal_id=session_user.user_id,
                    identity_type="user_session",
                    tenant_id=session_user.tenant_id,
                    username=session_user.username,
                    role=session_user.role,
                    permissions=session_user.permissions,
                    is_super_admin=authorization_level_for_role(session_user.role)
                    is AuthorizationLevel.SYSTEM_ADMIN,
                )
                return True, principal, None

            # 2. An API key
            auth_ok, api_user, record, err_msg = await self._resolve_api_key(
                token, tenant_id=tenant_id
            )
            if auth_ok and api_user and record:
                permissions = list(record.get("permissions") or []) or list(
                    api_user.permissions or []
                )
                principal = AuthenticatedPrincipal(
                    principal_id=record["key_id"],
                    identity_type="api_key",
                    tenant_id=api_user.tenant_id,
                    username=api_user.username,
                    role=api_user.role,
                    permissions=permissions,
                    is_super_admin=authorization_level_for_role(api_user.role)
                    is AuthorizationLevel.SYSTEM_ADMIN,
                )
                return True, principal, None

            return False, None, err_msg or "Invalid authentication credential"

        except Exception as e:
            logger.error("Error authenticating principal", error_type=type(e).__name__)
            return False, None, "Authentication service error"

    async def validate_session(
        self, session_token: str
    ) -> tuple[bool, TenantUser | None]:
        """اعتبارسنجی session"""
        try:
            manager = self._require_tenant_manager()
            if self._uses_postgres:
                return await self._pg_validate_session(session_token)
            if session_token not in self.user_sessions:
                return False, None

            session_info = self.user_sessions[session_token]

            # بررسی انقضا
            expires_at = session_info.get("expires_at")
            if expires_at is not None:
                now = datetime.now(expires_at.tzinfo) if expires_at.tzinfo else datetime.now()
                if now >= expires_at:
                    del self.user_sessions[session_token]
                    return False, None

            # دریافت کاربر
            tenant_id = session_info["tenant_id"]
            tenant_users = getattr(manager, "tenant_users", {}).get(tenant_id, [])
            user = None
            for u in tenant_users:
                if u.user_id == session_info["user_id"] and u.is_active:
                    user = u
                    break

            if not user:
                del self.user_sessions[session_token]
                return False, None

            # به‌روزرسانی آخرین استفاده
            session_info["last_used"] = datetime.now()

            return True, user

        except Exception as e:
            logger.error(f"Error validating session: {e}")
            return False, None

    async def logout_user(self, session_token: str) -> bool:
        """خروج کاربر"""
        try:
            if self._uses_postgres:
                return await self._pg_logout_user(session_token)
            if session_token in self.user_sessions:
                del self.user_sessions[session_token]
                logger.info("User logged out")
                return True
            return False

        except Exception as e:
            logger.error(f"Error logging out user: {e}")
            return False

    async def _hash_password(self, password: str) -> str:
        """هش کردن رمز عبور"""
        salt = secrets.token_hex(16)
        password_hash = await asyncio.to_thread(
            hashlib.pbkdf2_hmac,
            "sha256",
            password.encode("utf-8"),
            salt.encode("utf-8"),
            100000,
        )
        return f"{salt}:{password_hash.hex()}"

    async def _verify_password(self, password: str, user: TenantUser) -> bool:
        """Verify a user password with constant-time comparison.

        Security: a user without a stored password hash (for example a user that
        was created automatically for an API key) can never log in with a
        password. The previous code accepted the fixed password "password123" for
        such users.
        """
        try:
            stored = getattr(user, "password_hash", None)
            if not stored or ":" not in stored:
                return False

            salt, stored_hash = stored.split(":", 1)
            candidate_bytes = await asyncio.to_thread(
                hashlib.pbkdf2_hmac,
                "sha256",
                password.encode("utf-8"),
                salt.encode("utf-8"),
                100000,
            )
            return hmac.compare_digest(candidate_bytes.hex(), stored_hash)

        except Exception as e:
            logger.error(f"Error verifying password: {e}")
            return False

    async def _create_user_session(
        self,
        user: TenantUser,
        ip_address: str | None = None,
        user_agent: str | None = None,
    ) -> str:
        """ایجاد session کاربر"""
        if self._uses_postgres:
            return await self._pg_create_user_session(user, ip_address, user_agent)

        session_token = secrets.token_urlsafe(32)
        expires_at = datetime.now() + timedelta(hours=24)

        self.user_sessions[session_token] = {
            "tenant_id": user.tenant_id,
            "user_id": user.user_id,
            "created_at": datetime.now(),
            "expires_at": expires_at,
            "last_used": datetime.now(),
            "ip_address": ip_address,
            "user_agent": user_agent,
        }

        return session_token

    async def _revoke_user_sessions(self, user_id: str) -> None:
        """لغو تمام session های کاربر"""
        sessions_to_remove = []
        for session_token, session_info in self.user_sessions.items():
            if session_info["user_id"] == user_id:
                sessions_to_remove.append(session_token)

        for session_token in sessions_to_remove:
            del self.user_sessions[session_token]

    async def _log_auth_attempt(
        self,
        tenant_id: str,
        username: str,
        result: str,
        success: bool,
        ip_address: str | None = None,
        user_agent: str | None = None,
    ) -> None:
        """ثبت تلاش احراز هویت"""
        manager = self._require_tenant_manager()
        await manager._log_audit(
            tenant_id=tenant_id,
            action="auth_attempt",
            resource="authentication",
            details={
                "username": username,
                "result": result,
                "ip_address": ip_address,
                "user_agent": user_agent,
            },
            success=success,
        )

    async def cleanup_expired_sessions(self) -> int:
        """پاکسازی session های منقضی شده"""
        if self._uses_postgres:
            async with self._begin_postgres() as session:
                return int(
                    await SessionRepository(session).delete_expired_admin(
                        datetime.now(UTC)
                    )
                )

        try:
            expired_count = 0
            current_time = datetime.now()

            sessions_to_remove = []
            for session_token, session_info in self.user_sessions.items():
                if (
                    session_info.get("expires_at")
                    and current_time > session_info["expires_at"]
                ):
                    sessions_to_remove.append(session_token)

            for session_token in sessions_to_remove:
                del self.user_sessions[session_token]
                expired_count += 1

            logger.info(f"Cleaned up {expired_count} expired sessions")
            return expired_count

        except Exception as e:
            logger.error(f"Error cleaning up expired sessions: {e}")
            return 0

    async def cleanup_expired_api_keys(self) -> int:
        """پاکسازی API key های منقضی شده"""
        if self._uses_postgres:
            async with self._begin_postgres() as session:
                return int(
                    await ApiKeyRepository(session).deactivate_expired_admin(
                        datetime.now(UTC)
                    )
                )

        try:
            expired_count = 0
            current_time = datetime.now()

            keys_to_remove = []
            for api_key, key_info in self.api_keys.items():
                if key_info.get("expires_at") and current_time > key_info["expires_at"]:
                    keys_to_remove.append(api_key)

            for api_key in keys_to_remove:
                del self.api_keys[api_key]
                expired_count += 1

            logger.info(f"Cleaned up {expired_count} expired API keys")
            return expired_count

        except Exception as e:
            logger.error(f"Error cleaning up expired API keys: {e}")
            return 0
