"""Local FAISS persistence protocol for a trusted, exclusively owned root.

The manifest binds a complete index/document/metadata generation. The pending
marker is written and flushed before any committed file can be replaced. A
failed or interrupted write is deliberately unavailable, never an empty store.
Recovery requires an explicitly verified snapshot; this is not a distributed
transaction, a power-loss guarantee, or an authentication mechanism.
"""
from __future__ import annotations

import hashlib
import json
import os
from typing import TYPE_CHECKING, Any

from ragbot.rag.exceptions import VectorStoreError

if TYPE_CHECKING:
    from pathlib import Path

FILES = ("faiss.index", "documents.json", "metadata.json")
MANIFEST = "faiss-manifest.json"
PENDING = ".faiss-write-pending"


def persistence_error(message: str) -> VectorStoreError:
    return VectorStoreError(
        message, operation="load", store_type="faiss"
    )


def sync_file(path: Path) -> None:
    with path.open("r+b") as handle:
        os.fsync(handle.fileno())


def sync_directory(path: Path) -> None:
    # Directory fsync is supported on the reference POSIX local filesystem.
    # Windows is a development lane; this does not assert NTFS power durability.
    if os.name == "posix":
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def file_digest(path: Path) -> dict[str, Any]:
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            size += len(chunk)
            digest.update(chunk)
    return {"size": size, "sha256": digest.hexdigest()}


def checked_file(path: Path) -> bool:
    """Never follow a persisted file symlink or accept nonregular files."""
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise persistence_error("FAISS store contains an invalid persisted file")
    return path.is_file()


def inspect_committed(root: Path) -> bool:
    """Return whether a complete legacy/current generation is present.

    Legacy JSON triples are accepted only after the caller validates the actual
    index, mappings and documents. The manifest is mandatory for new writes.
    Historical backups are not an automatic recovery authority.
    """
    if root.is_symlink() or (root.exists() and not root.is_dir()):
        raise persistence_error("Invalid FAISS store root")
    pending = checked_file(root / PENDING)
    if pending:
        raise persistence_error("FAISS interrupted write requires explicit recovery")
    if any(checked_file(root / f"{name}.tmp") for name in (*FILES, MANIFEST)):
        raise persistence_error("FAISS incomplete temporary files require explicit recovery")
    present = [checked_file(root / name) for name in FILES]
    manifest_exists = checked_file(root / MANIFEST)
    if not any(present) and not manifest_exists:
        if any(checked_file(root / f"{name}.bak") for name in FILES):
            raise persistence_error("FAISS backup files exist without a committed store")
        return False
    if not all(present):
        raise persistence_error("FAISS store is incomplete; explicit recovery required")
    if manifest_exists:
        try:
            data = json.loads((root / MANIFEST).read_text(encoding="utf-8"))
            if (
                not isinstance(data, dict)
                or set(data) != {"version", "files"}
                or type(data["version"]) is not int
                or data["version"] != 1
                or not isinstance(data["files"], dict)
                or set(data["files"]) != set(FILES)
                or any(data["files"][name] != file_digest(root / name) for name in FILES)
            ):
                raise ValueError("Invalid manifest or digest")
        except (OSError, ValueError, TypeError) as exc:
            raise persistence_error("FAISS manifest verification failed") from exc
    else:
        try:
            metadata = json.loads((root / "metadata.json").read_text(encoding="utf-8"))
            if not isinstance(metadata, dict) or "persistence_version" in metadata:
                raise ValueError("Current generation requires its manifest")
        except (OSError, ValueError, TypeError) as exc:
            raise persistence_error("FAISS legacy metadata or manifest is invalid") from exc
    return True


def begin_write(root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    # Refuse stale marker/temps or an invalid current generation. Never repair
    # or overwrite ambiguous state merely because a new write was requested.
    inspect_committed(root)
    with (root / PENDING).open("x", encoding="utf-8") as handle:
        handle.write('{"version":1,"state":"pending"}\n')
        handle.flush()
        os.fsync(handle.fileno())
    sync_directory(root)
    sync_directory(root.parent)


def commit_write(root: Path) -> None:
    """Publish all staged files; remove pending only after durable publication."""
    files = {}
    for name in FILES:
        path = root / f"{name}.tmp"
        if not checked_file(path):
            raise OSError("Missing staged FAISS file")
        sync_file(path)
        files[name] = file_digest(path)
    manifest_tmp = root / f"{MANIFEST}.tmp"
    with manifest_tmp.open("x", encoding="utf-8") as handle:
        json.dump({"version": 1, "files": files}, handle, sort_keys=True)
        handle.write("\n")
        handle.flush()
        os.fsync(handle.fileno())
    for name in FILES:
        os.replace(root / f"{name}.tmp", root / name)
    os.replace(manifest_tmp, root / MANIFEST)
    sync_directory(root)
    (root / PENDING).unlink()
    sync_directory(root)
