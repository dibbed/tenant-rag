"""Durable fail-closed marker for local tenant mutations.

A marker means outcome is uncertain, not that the operation was rolled back.
Only the writer that owns the marker can complete it after all durable effects.
Recovery uses an independently verified snapshot in a fresh destination.
"""
from __future__ import annotations

import json
import os
import stat
import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING

from ragbot.multi_tenant.isolation import validate_tenant_id
from ragbot.rag.exceptions import TenantStorageError
from ragbot.rag.store.faiss_persistence import sync_directory

if TYPE_CHECKING:
    from pathlib import Path

JOURNAL_DIR = ".tenantrag-mutations"


def _failure(tenant: str | None = None) -> TenantStorageError:
    return TenantStorageError("Tenant mutation requires explicit recovery", tenant_id=tenant, operation="mutation")


def _directory(root: Path) -> Path:
    folder = root.resolve() / JOURNAL_DIR
    try:
        info = folder.lstat()
    except FileNotFoundError:
        return folder
    except OSError as exc:
        raise _failure() from exc
    if not stat.S_ISDIR(info.st_mode):
        raise _failure()
    return folder


def _path(root: Path, tenant: str) -> Path:
    validate_tenant_id(tenant)
    return _directory(root) / (tenant + ".json")


def assert_tenant_clear(root: Path, tenant: str) -> None:
    try:
        _path(root, tenant).lstat()
    except FileNotFoundError:
        return
    except OSError as exc:
        raise _failure(tenant) from exc
    raise _failure(tenant)


def assert_no_pending(root: Path) -> None:
    """Refuse any pending or unexpected marker, including malformed files."""
    try:
        next(_directory(root).iterdir())
    except (FileNotFoundError, StopIteration):
        return
    except OSError as exc:
        raise _failure() from exc
    raise _failure()


@dataclass(frozen=True)
class PendingMutation:
    path: Path
    tenant: str
    payload: bytes

    @classmethod
    def begin(cls, root: Path, tenant: str, operation: str) -> PendingMutation:
        if operation not in {"ingest", "delete", "reset"}:
            raise ValueError("Unsupported mutation operation")
        path = _path(root, tenant)
        payload = json.dumps({
            "version": 1, "tenant_id": tenant, "operation": operation,
            "mutation_id": uuid.uuid4().hex,
        }, sort_keys=True).encode("utf-8")
        try:
            # The serving owner has already created and locked the data root.
            path.parent.mkdir(mode=0o700, exist_ok=True)
            _directory(root)
            sync_directory(root.resolve())
            with path.open("xb") as handle:
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            sync_directory(path.parent)
        except OSError as exc:
            # A partially written marker remains a fence. Never clean it up
            # here, since an earlier writer or failed flush is ambiguous.
            raise _failure(tenant) from exc
        return cls(path, tenant, payload)

    def complete(self) -> None:
        try:
            info = self.path.lstat()
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or self.path.read_bytes() != self.payload:
                raise _failure(self.tenant)
            self.path.unlink()
            sync_directory(self.path.parent)
        except OSError as exc:
            raise _failure(self.tenant) from exc
