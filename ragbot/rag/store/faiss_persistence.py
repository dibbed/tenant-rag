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
import shutil
import uuid
from typing import TYPE_CHECKING, Any

from ragbot.rag.exceptions import VectorStoreError

if TYPE_CHECKING:
    from pathlib import Path

FILES = ("faiss.index", "documents.json", "metadata.json")
MANIFEST = "faiss-manifest.json"
PENDING = ".faiss-write-pending"
BEFORE_IMAGE = ".faiss-before-image"
RECEIPT = "receipt.json"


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
    if pending or (root / BEFORE_IMAGE).exists() or (root / BEFORE_IMAGE).is_symlink():
        raise persistence_error("FAISS interrupted write requires explicit recovery")
    if any(checked_file(root / f"{name}.tmp") for name in (*FILES, MANIFEST)):
        raise persistence_error("FAISS incomplete temporary files require explicit recovery")
    return _inspect_generation(root)


def _inspect_generation(root: Path) -> bool:
    """Check only the generation files; offline extraction may ignore markers."""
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


def _copy_verified(source: Path, destination: Path, expected: dict[str, Any]) -> None:
    if not checked_file(source) or source.stat().st_nlink != 1:
        raise persistence_error("Invalid recovery generation file")
    with source.open("rb") as src, destination.open("xb") as dst:
        shutil.copyfileobj(src, dst, length=1024 * 1024)
        dst.flush()
        os.fsync(dst.fileno())
    if file_digest(destination) != expected or file_digest(source) != expected:
        raise persistence_error("Recovery generation changed during copy")


def _prepare_before_image(root: Path, present: bool) -> dict[str, Any]:
    """Preserve the preceding committed bytes before any live file is replaced."""
    image = root / BEFORE_IMAGE
    image.mkdir(mode=0o700)
    files = {}
    if present:
        names = [*FILES] + ([MANIFEST] if (root / MANIFEST).is_file() else [])
        for name in names:
            files[name] = file_digest(root / name)
            _copy_verified(root / name, image / name, files[name])
    receipt = {"version": 1, "mutation_id": uuid.uuid4().hex, "files": files}
    with (image / RECEIPT).open("x", encoding="utf-8") as handle:
        json.dump(receipt, handle, sort_keys=True)
        handle.flush()
        os.fsync(handle.fileno())
    sync_directory(image)
    sync_directory(root)
    return receipt


def _read_before_image(root: Path) -> dict[str, Any]:
    image = root / BEFORE_IMAGE
    try:
        if image.is_symlink() or not image.is_dir() or not checked_file(image / RECEIPT):
            raise ValueError("Missing recovery image")
        if not checked_file(root / PENDING):
            raise ValueError("Missing recovery intent")
        receipt = json.loads((image / RECEIPT).read_text(encoding="utf-8"))
        marker = json.loads((root / PENDING).read_text(encoding="utf-8"))
        if (
            not isinstance(receipt, dict) or set(receipt) != {"version", "mutation_id", "files"}
            or type(receipt["version"]) is not int or receipt["version"] != 1
            or uuid.UUID(receipt["mutation_id"]).hex != receipt["mutation_id"]
            or marker != {"version": 2, "state": "pending", "mutation_id": receipt["mutation_id"]}
            or not isinstance(receipt["files"], dict)
        ):
            raise ValueError("Recovery intent mismatch")
        files = receipt["files"]
        if set(files) not in (set(), set(FILES), {*FILES, MANIFEST}):
            raise ValueError("Invalid recovery file set")
        if {path.name for path in image.iterdir()} != {*files, RECEIPT}:
            raise ValueError("Unexpected recovery image contents")
        for name, digest in files.items():
            path = image / name
            if (not checked_file(path) or path.stat().st_nlink != 1
                    or file_digest(path) != digest):
                raise ValueError("Recovery image checksum mismatch")
        if _inspect_generation(image) != bool(files):
            raise ValueError("Recovery generation mismatch")
        return dict(receipt)
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
        raise persistence_error("FAISS recovery image verification failed") from exc


def _discard_before_image(root: Path, receipt: dict[str, Any]) -> None:
    # Only transaction-owned, verified names; never recursive deletion or
    # pruning of owner snapshots. Any failure leaves the pending marker.
    image = root / BEFORE_IMAGE
    for name in receipt["files"]:
        (image / name).unlink()
    (image / RECEIPT).unlink()
    image.rmdir()
    sync_directory(root)


def begin_write(root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    # Refuse stale marker/temps or an invalid current generation. Never repair
    # or overwrite ambiguous state merely because a new write was requested.
    present = inspect_committed(root)
    receipt = _prepare_before_image(root, present)
    with (root / PENDING).open("x", encoding="utf-8") as handle:
        json.dump({"version": 2, "state": "pending",
                   "mutation_id": receipt["mutation_id"]}, handle, sort_keys=True)
        handle.flush()
        os.fsync(handle.fileno())
    sync_directory(root)
    sync_directory(root.parent)


def export_recovery_generation(root: Path, destination: Path, *, choice: str) -> dict[str, Any]:
    """Offline vector-only extraction to a new root; never repair in place.

    The caller must stop the owner and reconcile PostgreSQL and application
    state separately before activation. A verified file copy is not authority
    to select the prior versus current outcome of an unacknowledged mutation.
    """
    if root.is_symlink() or not root.is_dir():
        raise persistence_error("Invalid recovery source root")
    if not any((root / name).exists() or (root / name).is_symlink()
               for name in (PENDING, BEFORE_IMAGE)):
        raise persistence_error("Explicit recovery state required")
    source_root = root.resolve()
    target = destination.absolute()
    if (target.parent.resolve() != target.parent
            or target.is_relative_to(source_root) or source_root.is_relative_to(target)
            or target.exists() or target.is_symlink()):
        raise persistence_error("Recovery requires a fresh isolated destination")
    if choice == "prior":
        receipt = _read_before_image(source_root)
        files = receipt["files"]
        source = source_root / BEFORE_IMAGE
    elif choice == "current":
        source = source_root
        present = _inspect_generation(source)
        # A current empty result is ambiguous if files were lost. Only a
        # complete verified current generation may be selected in recovery.
        if not present or not checked_file(source / MANIFEST):
            raise persistence_error("No complete current recovery generation")
        files = {name: file_digest(source / name) for name in (*FILES, MANIFEST)}
    else:
        raise ValueError("Select prior or current explicitly")
    # Verify everything before destination creation. The destination remains
    # fenced if the export itself is interrupted.
    target.mkdir(mode=0o700)
    with (target / PENDING).open("x", encoding="utf-8") as handle:
        handle.write('{"state":"recovery-export"}')
        handle.flush()
        os.fsync(handle.fileno())
    sync_directory(target)
    sync_directory(target.parent)
    for name, digest in files.items():
        _copy_verified(source / name, target / name, digest)
    if _inspect_generation(target) != bool(files):
        raise persistence_error("Exported vector generation mismatch")
    sync_directory(target)
    (target / PENDING).unlink()
    sync_directory(target)
    return {"status": "vector-generation-exported", "choice": choice, "files": files}


def commit_write(root: Path) -> None:
    """Publish all staged files; remove pending only after durable publication."""
    receipt = _read_before_image(root)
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
    # Current generation is durable before retiring the before-image.
    # An interruption during retirement still leaves the intent marker.
    _discard_before_image(root, receipt)
    (root / PENDING).unlink()
    sync_directory(root)
