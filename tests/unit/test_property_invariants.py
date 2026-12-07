"""Hypothesis property-based security and serialization invariant tests (CI-01)."""

from __future__ import annotations

import math
from types import SimpleNamespace
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from ragbot.multi_tenant.authorization import (
    AuthorizationLevel,
    authorization_level,
    authorization_level_for_role,
    can_access_tenant,
    can_manage_tenant,
    can_reset_tenant_store,
)
from ragbot.multi_tenant.isolation import (
    RESERVED_WINDOWS_NAMES,
    is_valid_tenant_id,
    safe_resolve_under,
    sanitize_upload_filename,
    validate_tenant_id,
)
from ragbot.rag.exceptions import TenantStorageError

VALID_TENANT_IDS = st.from_regex(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,31}$", fullmatch=True).filter(
    lambda s: s.upper() not in RESERVED_WINDOWS_NAMES
)


def test_tenant_isolation_boundary_edge_cases() -> None:
    """Explicit boundary checks for length, NFKC, Windows device names, control chars, and non-strings."""
    assert is_valid_tenant_id(None) is False
    assert is_valid_tenant_id(123) is False
    assert is_valid_tenant_id("") is False
    assert is_valid_tenant_id("_leading") is False
    assert is_valid_tenant_id("t" * 64) is True
    assert is_valid_tenant_id("t" * 65) is False
    assert is_valid_tenant_id("تست") is False
    assert is_valid_tenant_id("\uff41\uff42\uff43") is False
    for reserved in ("CON", "prn", "Aux", "NUL", "COM1", "LPT9"):
        assert is_valid_tenant_id(reserved) is False

    assert sanitize_upload_filename(None) == "upload.bin"
    assert sanitize_upload_filename("") == "upload.bin"
    assert sanitize_upload_filename("...") == "upload.bin"
    assert sanitize_upload_filename("CON.txt") == "_CON.txt"
    assert sanitize_upload_filename("../../etc/passwd\x00.txt") == "passwd.txt"
    assert sanitize_upload_filename('bad<>:"|?*.pdf') == "bad_______.pdf"
    assert sanitize_upload_filename("dir/report.pdf/") == "report.pdf"
    assert sanitize_upload_filename("///") == "upload.bin"
    assert sanitize_upload_filename("report.") == "report"

    assert authorization_level_for_role("super_admin") is AuthorizationLevel.SYSTEM_ADMIN
    assert authorization_level_for_role("admin") is AuthorizationLevel.TENANT_ADMIN
    assert authorization_level_for_role("tenant_admin") is AuthorizationLevel.TENANT_ADMIN
    assert authorization_level_for_role("manager") is AuthorizationLevel.USER
    assert authorization_level_for_role("user") is AuthorizationLevel.USER

    assert authorization_level(None) is AuthorizationLevel.USER
    assert authorization_level(SimpleNamespace(role="user", is_super_admin=False)) is AuthorizationLevel.USER
    assert authorization_level(SimpleNamespace(role="super_admin", is_super_admin=True)) is AuthorizationLevel.SYSTEM_ADMIN
    # Missing is_super_admin attribute must default to False (not True).
    assert authorization_level(SimpleNamespace(role="super_admin")) is AuthorizationLevel.TENANT_ADMIN

    assert can_access_tenant(None, "tenant_a") is False
    assert can_access_tenant(None, None) is False
    assert can_access_tenant(SimpleNamespace(role="super_admin", is_super_admin=True, tenant_id="sys"), "") is False
    assert can_access_tenant(SimpleNamespace(role="admin", is_super_admin=False, tenant_id="t1"), "") is False
    forged = SimpleNamespace(role="super_admin", is_super_admin=False, tenant_id="t1", permissions=[])
    assert authorization_level(forged) is AuthorizationLevel.TENANT_ADMIN
    assert can_access_tenant(forged, "t2") is False


@given(tenant_id=VALID_TENANT_IDS)
@settings(max_examples=80, deadline=None)
def test_property_valid_tenant_ids_roundtrip(tenant_id: str) -> None:
    """Valid ASCII non-reserved tenant identifiers always pass validation."""
    assert is_valid_tenant_id(tenant_id) is True
    assert validate_tenant_id(tenant_id) == tenant_id


@given(
    prefix=st.sampled_from(["../", "..\\", "/", "\\", "./", "tenant/", "dir\\"]),
    suffix=st.text(alphabet=st.characters(min_codepoint=32, max_codepoint=126), min_size=1, max_size=24),
)
@settings(max_examples=80, deadline=None)
def test_property_traversal_and_separator_tenant_ids_rejected(prefix: str, suffix: str) -> None:
    """Any tenant ID containing path separators or traversal prefixes is rejected."""
    candidate = f"{prefix}{suffix}"
    assert is_valid_tenant_id(candidate) is False
    with pytest.raises(TenantStorageError):
        validate_tenant_id(candidate)


@given(raw_name=st.text(min_size=0, max_size=120))
@settings(max_examples=100, deadline=None)
def test_property_sanitized_upload_filename_always_safe(raw_name: str) -> None:
    """Sanitized filenames never contain path separators, control chars, or dot-only traversal names."""
    sanitized = sanitize_upload_filename(raw_name)
    assert sanitized
    assert sanitized not in {".", ".."}
    assert "/" not in sanitized and "\\" not in sanitized
    assert len(sanitized) <= 255
    stem = sanitized.partition(".")[0]
    assert stem.upper() not in RESERVED_WINDOWS_NAMES


def test_property_safe_resolve_under_containment(tmp_path: Any) -> None:
    """safe_resolve_under permits nested safe components and blocks escapes."""
    @given(segment=VALID_TENANT_IDS)
    @settings(max_examples=40, deadline=None)
    def _inner(segment: str) -> None:
        resolved = safe_resolve_under(tmp_path, "tenants", segment)
        assert resolved.is_relative_to(tmp_path.resolve())

    _inner()
    with pytest.raises(TenantStorageError):
        safe_resolve_under(tmp_path, "..", "outside")


@given(
    role=st.sampled_from(["super_admin", "system_admin", "admin", "tenant_admin", "manager", "user", "viewer", "api_user"]),
    is_super_admin=st.booleans(),
    own_tenant=VALID_TENANT_IDS,
    other_tenant=VALID_TENANT_IDS,
    perms=st.lists(st.sampled_from(["read", "write", "manage_tenant", "delete_documents"]), unique=True),
)
@settings(max_examples=120, deadline=None)
def test_property_authorization_and_reset_boundaries(
    role: str,
    is_super_admin: bool,
    own_tenant: str,
    other_tenant: str,
    perms: list[str],
) -> None:
    """Role, flag, cross-tenant, and reset permission boundaries obey invariants."""
    principal = SimpleNamespace(
        role=role,
        is_super_admin=is_super_admin,
        tenant_id=own_tenant,
        permissions=perms,
    )
    level = authorization_level(principal)

    if level is AuthorizationLevel.SYSTEM_ADMIN:
        assert is_super_admin is True
        assert role in {"super_admin", "system_admin"}
        assert can_access_tenant(principal, other_tenant) is True
        assert can_manage_tenant(principal, other_tenant) is True
        assert can_reset_tenant_store(principal, other_tenant) is True
    else:
        assert can_access_tenant(principal, own_tenant) is True
        if other_tenant != own_tenant:
            assert can_access_tenant(principal, other_tenant) is False
            assert can_manage_tenant(principal, other_tenant) is False
            assert can_reset_tenant_store(principal, other_tenant) is False

        if level is AuthorizationLevel.TENANT_ADMIN:
            assert can_manage_tenant(principal, own_tenant) is True
            assert can_reset_tenant_store(principal, own_tenant) is True
        else:
            assert can_manage_tenant(principal, own_tenant) is False
            expected_reset = "delete_documents" in perms
            assert can_reset_tenant_store(principal, own_tenant) is expected_reset


@given(
    payload=st.recursive(
        st.none() | st.booleans() | st.integers(min_value=-1_000_000, max_value=1_000_000) | st.text(max_size=40),
        lambda children: st.lists(children, max_size=5) | st.dictionaries(st.text(min_size=1, max_size=12), children, max_size=5),
        max_leaves=15,
    )
)
@settings(max_examples=80, deadline=None)
def test_property_redis_json_serialization_roundtrip(payload: Any) -> None:
    """Safe JSON payloads round-trip cleanly while non-finite floats are rejected."""
    from ragbot.caching.redis_cache import RedisCache

    cache = RedisCache(redis_url="redis://127.0.0.1:6399/15")
    encoded = cache._serialize(payload)
    assert cache._deserialize(encoded) == payload


@given(bad=st.sampled_from([math.nan, math.inf, -math.inf]))
@settings(max_examples=10, deadline=None)
def test_property_redis_json_rejects_non_finite_floats(bad: float) -> None:
    """Non-finite floats fail closed during serialization."""
    from ragbot.caching.redis_cache import RedisCache

    cache = RedisCache(redis_url="redis://127.0.0.1:6399/15")
    with pytest.raises(ValueError):
        cache._validate_json_value({"metric": bad})
