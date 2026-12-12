"""Durable fail-closed marker for local tenant mutations.

A marker means outcome is uncertain, not that the operation was rolled back.
Only the writer that owns the marker can complete it after all durable effects.
Recovery uses an independently verified snapshot in a fresh destination.
"""
from __future__ import annotations

import json
import math
import os
import stat
import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from ragbot.multi_tenant.isolation import validate_tenant_id
from ragbot.rag.exceptions import TenantStorageError
from ragbot.rag.store.faiss_persistence import (
    FILES,
    MANIFEST,
    _copy_verified,
    file_digest,
    inspect_committed,
    sync_directory,
)

if TYPE_CHECKING:
    from datetime import date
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
    path = _path(root, tenant)
    for candidate in (path, path.with_suffix(".prior"), path.with_suffix(".json.tmp")):
        try:
            candidate.lstat()
        except FileNotFoundError:
            continue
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


@dataclass
class PendingMutation:
    path: Path
    tenant: str
    payload: bytes
    vector_root: Path | None = None

    @classmethod
    def begin(cls, root: Path, tenant: str, operation: str) -> PendingMutation:
        if operation not in {"ingest", "delete", "reset"}:
            raise ValueError("Unsupported mutation operation")
        assert_tenant_clear(root, tenant)
        path = _path(root, tenant)
        payload = json.dumps({
            "version": 2, "tenant_id": tenant, "operation": operation, "phase": "created",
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

    def _verify_owner(self) -> None:
        info = self.path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or self.path.read_bytes() != self.payload:
            raise _failure(self.tenant)

    def _record(self, **fields: Any) -> None:
        """Publish durable intent before any external side effect it describes."""
        try:
            self._verify_owner()
            payload = json.dumps({**json.loads(self.payload), **fields},
                                 sort_keys=True, allow_nan=False).encode("utf-8")
            temporary = self.path.with_suffix(".json.tmp")
            with temporary.open("xb") as handle:
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, self.path)
            self.payload = payload
            sync_directory(self.path.parent)
        except (OSError, ValueError, TypeError) as exc:
            raise _failure(self.tenant) from exc

    def prepare(self, vector_root: Path) -> None:
        """Preserve the previous generation through the service commit boundary."""
        self.vector_root = vector_root
        try:
            self._verify_owner()
            files = generation_files(vector_root)
            prior = self.path.with_suffix(".prior")
            prior.mkdir(mode=0o700)
            for name, digest in files.items():
                _copy_verified(vector_root / name, prior / name, digest)
            sync_directory(prior)
            sync_directory(prior.parent)
            self._record(phase="prepared", prior={"files": files})
        except (OSError, ValueError) as exc:
            raise _failure(self.tenant) from exc

    def record_usage(self, day: date, documents: int, storage: float) -> None:
        if documents < 0 or not math.isfinite(storage) or storage < 0:
            raise _failure(self.tenant)
        self._record(usage_before={"date": day.isoformat(), "documents": documents, "storage": storage})

    def record_ingest_bytes(self, size: int) -> None:
        if size < 0:
            raise _failure(self.tenant)
        self._record(ingest_bytes=size)

    def complete(self) -> None:
        try:
            self._verify_owner()
            receipt = json.loads(self.payload)
            # If interrupted while retiring scratch, the committed receipt
            # selects current, not the now partially removed prior generation.
            if self.vector_root is not None:
                self._record(phase="committed", current={"files": generation_files(self.vector_root)})
            prior = self.path.with_suffix(".prior")
            if "prior" in receipt:
                if prior.is_symlink() or not prior.is_dir():
                    raise _failure(self.tenant)
                for name in receipt["prior"]["files"]:
                    (prior / name).unlink()
                prior.rmdir()
                sync_directory(self.path.parent)
            self.path.unlink()
            sync_directory(self.path.parent)
        except OSError as exc:
            raise _failure(self.tenant) from exc


def generation_files(root: Path) -> dict[str, Any]:
    if not inspect_committed(root):
        return {}
    names = [*FILES] + ([MANIFEST] if (root / MANIFEST).is_file() else [])
    return {name: file_digest(root / name) for name in names}
