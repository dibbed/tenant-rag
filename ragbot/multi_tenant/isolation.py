"""Tenant identifier validation for storage partitioning.

Security fix for audit findings C1, C2 and C12 (Phase 2 hardening).

A tenant id becomes a filesystem path segment
(``<STORE_PATH>/tenants/<tenant_id>``) and part of a collection name
(``tenant_<tenant_id>``). A value such as ``../other`` could leave the tenant
partition, and a tenant reset deletes that path with ``shutil.rmtree``. Tenant
ids are therefore limited to a safe character set before any path or
collection name is built.
"""

from __future__ import annotations

import re
import unicodedata
from typing import TYPE_CHECKING

from ragbot.rag.exceptions import TenantStorageError

if TYPE_CHECKING:
    from pathlib import Path

TENANT_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
RESERVED_WINDOWS_NAMES = frozenset(
    {
        "CON",
        "PRN",
        "AUX",
        "NUL",
        *(f"COM{i}" for i in range(1, 10)),
        *(f"LPT{i}" for i in range(1, 10)),
    }
)
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f]")


def is_valid_tenant_id(tenant_id: object) -> bool:
    """Return True if ``tenant_id`` is safe to use as a partition name."""
    if not isinstance(tenant_id, str) or not tenant_id.isascii():
        return False
    if unicodedata.normalize("NFKC", tenant_id) != tenant_id:
        return False
    if TENANT_ID_PATTERN.fullmatch(tenant_id) is None:
        return False
    return tenant_id.upper() not in RESERVED_WINDOWS_NAMES


def validate_tenant_id(tenant_id: object) -> str:
    """Return ``tenant_id`` if it is valid, else raise TenantStorageError."""
    if not is_valid_tenant_id(tenant_id):
        raise TenantStorageError("Invalid tenant identifier", operation="validate")
    return tenant_id  # type: ignore[return-value]


def sanitize_upload_filename(raw_name: object, default: str = "upload.bin") -> str:
    """Sanitize a client-supplied upload filename across POSIX and Windows hosts."""
    if not isinstance(raw_name, str):
        return default
    cleaned = _CONTROL_CHARS_RE.sub("", unicodedata.normalize("NFKC", raw_name)).strip()
    if not cleaned:
        return default
    # Split on both POSIX and Windows separators so backslash payloads cannot traverse on Linux.
    parts = [part for part in re.split(r"[/\\]+", cleaned) if part and part not in {".", ".."}]
    if not parts:
        return default
    candidate = parts[-1].lstrip(".").strip()
    if not candidate or candidate in {".", ".."}:
        return default
    candidate = re.sub(r'[<>:"|?*]', "_", candidate)
    # Collapse adjacent dots after Unicode normalization and character filtering.
    candidate = re.sub(r"\.{2,}", ".", candidate)
    stem, dot, ext = candidate.partition(".")
    if not stem or stem.upper() in RESERVED_WINDOWS_NAMES:
        stem = f"_{stem}" if stem else "upload"
    ext_clean = ext.rstrip(". ")
    normalized = f"{stem}.{ext_clean}" if dot and ext_clean else stem
    return normalized[:255] or default


def safe_resolve_under(base_dir: Path, *parts: str) -> Path:
    """Resolve child path components under ``base_dir``, rejecting escapes."""
    resolved_base = base_dir.resolve()
    requested = resolved_base.joinpath(*parts)
    candidate = requested.resolve()
    if not candidate.is_relative_to(resolved_base) or not requested.is_relative_to(resolved_base):
        raise TenantStorageError("Path escapes tenant boundary", operation="resolve")
    # Containment alone is insufficient: a symlink to a sibling tenant still
    # resides inside the shared parent. The requested partition must be the
    # canonical partition, not an alias.
    if candidate.relative_to(resolved_base).parts != requested.relative_to(resolved_base).parts:
        raise TenantStorageError("Path aliases another storage partition", operation="resolve")
    current = resolved_base
    for part in requested.relative_to(resolved_base).parts:
        current = current / part
        if current.is_symlink():
            raise TenantStorageError("Symlink storage path is not allowed", operation="resolve")
    return candidate
