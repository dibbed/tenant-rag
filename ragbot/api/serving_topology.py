"""Enforce the supported single-owner local serving topology.

OS file locks are scoped to canonical local roots, not distributed leases.
Remote shared vector stores still require an operator-enforced single replica.
"""
from __future__ import annotations

import stat
from contextlib import ExitStack, contextmanager
from pathlib import Path
from typing import TYPE_CHECKING

from filelock import FileLock, Timeout

from ragbot.configs.store_policy import require_supported_store
from ragbot.rag.exceptions import TenantStorageError
from ragbot.services.mutation_fence import assert_no_pending

if TYPE_CHECKING:
    from collections.abc import Iterator

    from ragbot.configs.settings import Settings


@contextmanager
def serving_owner(settings: Settings) -> Iterator[None]:
    """Fail before opening tenant stores if another local API owner exists."""
    provider = require_supported_store(str(settings.vector_db))
    if not settings.multi_tenant.enabled:
        yield
        return

    roots = {Path(settings.data_dir).resolve()}
    cfg = settings.store
    if provider == "faiss":
        roots.add(Path(cfg.store_path or settings.store_path).resolve())
    elif provider == "qdrant" and cfg.qdrant_path:
        roots.add(Path(cfg.qdrant_path).resolve())

    with ExitStack() as stack:
        for root in sorted(roots):
            root.mkdir(parents=True, exist_ok=True)
            lock_path = root / ".tenantrag-api-owner.lock"
            try:
                info = lock_path.lstat()
            except FileNotFoundError:
                pass
            else:
                if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                    raise RuntimeError("Invalid local owner lock file")
            lock = FileLock(str(lock_path), timeout=0)
            try:
                stack.enter_context(lock)
                try:
                    assert_no_pending(root)
                except TenantStorageError as exc:
                    raise RuntimeError("TenantRAG pending mutation requires recovery") from exc
                pending = root / ".tenantrag-recovery-pending"
                if pending.exists() or pending.is_symlink():
                    raise RuntimeError("TenantRAG recovery candidate is not ready for serving")
            except Timeout as exc:
                raise RuntimeError(
                    "Another TenantRAG API owner already holds a configured local data/index root; "
                    "stop it before starting a new process"
                ) from exc
        yield
