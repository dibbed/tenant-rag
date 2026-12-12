"""Authenticated, bounded snapshot transport for a stopped Linux deployment.

This is the envelope layer, not a database recovery certificate. Callers must
capture a consistent PostgreSQL dump and validate FAISS and runtime state under
the maintenance fence. Plaintext staging requires private encrypted host storage.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import stat
import struct
import tempfile
import uuid
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Any

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

from ragbot import __version__
from ragbot.rag.store.faiss_persistence import FILES, MANIFEST, sync_directory

if TYPE_CHECKING:
    from collections.abc import Iterator
    from typing import BinaryIO

MAGIC = b"TRAGSNP1"
CHUNK = 1024 * 1024
MAX_PAYLOAD = 1024**3
MAX_MANIFEST = 4 * CHUNK
MAX_FILES = 10000
SCHEMA = "phase5_0005"
META_FIELDS = {"source_revision", "package_version", "schema_revision", "scope",
               "key_ref", "model", "database", "vectors"}
ENVELOPE_FIELDS = META_FIELDS | {"format", "generation", "created_at_utc", "files"}


class SnapshotError(RuntimeError):
    """Snapshot is unavailable or violates the supported recovery contract."""


def _check(condition: object, message: str) -> None:
    if not condition:
        raise SnapshotError(message)


def _directory(path: Path, *, private: bool = False) -> Path:
    absolute = Path(os.path.abspath(path))
    _check(absolute.is_dir() and absolute.resolve() == absolute,
           "Missing or aliased staging directory")
    if private:
        _check(absolute.stat().st_mode & 0o077 == 0, "Staging directory must be private")
    return absolute


def _regular(path: Path) -> int:
    info = path.lstat()
    _check(stat.S_ISREG(info.st_mode) and info.st_nlink == 1,
           "Snapshot input must be a regular, nonlinked file")
    return info.st_size


def _key(key: bytes) -> None:
    _check(os.name == "posix", "Only the Linux local maintenance lane is supported")
    _check(isinstance(key, bytes) and len(key) == 32, "Expected a 32-byte snapshot key")


def read_key(path: Path) -> bytes:
    """Read an independently provisioned operator key, never a command-line value."""
    _directory(path.parent)
    _check(_regular(path) == 32 and path.stat().st_mode & 0o077 == 0,
           "Snapshot key must be a private 32-byte regular file")
    return path.read_bytes()


def _metadata(value: dict[str, Any]) -> None:
    _check(set(value) == META_FIELDS, "Unexpected snapshot metadata fields")
    _check(isinstance(value["source_revision"], str)
           and re.fullmatch(r"[a-f0-9]{40}", value["source_revision"]),
           "Snapshot source revision invalid")
    _check(value["package_version"] == __version__, "Incompatible package version")
    _check(value["schema_revision"] == SCHEMA, "Incompatible database schema")
    _check(value["scope"] == "whole-deployment", "Unsupported snapshot scope")
    _check(isinstance(value["key_ref"], str)
           and re.fullmatch(r"[A-Za-z0-9_.-]{1,128}", value["key_ref"]),
           "Invalid snapshot key reference")
    for field in ("model", "database", "vectors"):
        _check(isinstance(value[field], dict), "Invalid snapshot provenance")


def _name(name: str) -> PurePosixPath:
    _check(isinstance(name, str) and 0 < len(name) <= 1024, "Invalid snapshot path")
    path = PurePosixPath(name)
    _check(not path.is_absolute() and path.as_posix() == name
           and all(part not in {".", ".."} and not any(
               ord(c) < 32 or c in "\\:" for c in part
           ) for part in path.parts), "Unsafe snapshot path")
    parts = path.parts
    allowed = (
        name == "database.dump"
        or (len(parts) >= 2 and parts[0] == "sources")
        or (len(parts) == 3 and parts[:2] == ("vectors", "shared")
            and parts[-1] in (*FILES, MANIFEST))
        or (len(parts) == 4 and parts[:2] == ("vectors", "tenants")
            and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", parts[2])
            and parts[-1] in (*FILES, MANIFEST))
    )
    _check(allowed, "Unexpected snapshot payload path")
    return path


def _digest(path: Path) -> dict[str, Any]:
    size = _regular(path)
    _check(size <= MAX_PAYLOAD, "Snapshot file exceeds size limit")
    digest = hashlib.sha256()
    read = 0
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(CHUNK), b""):
            read += len(chunk)
            _check(read <= size, "Snapshot input changed during read")
            digest.update(chunk)
    _check(read == size, "Snapshot input changed during read")
    return {"size": size, "sha256": digest.hexdigest()}


def _inventory(root: Path) -> dict[str, dict[str, Any]]:
    result: dict[str, dict[str, Any]] = {}
    total = 0
    for parent, directories, files in os.walk(root, followlinks=False):
        for directory in directories:
            p = Path(parent) / directory
            _check(not p.is_symlink() and p.is_dir(), "Linked snapshot directory")
        for file in files:
            p = Path(parent) / file
            name = p.relative_to(root).as_posix()
            _name(name)
            item = _digest(p)
            total += item["size"]
            _check(total <= MAX_PAYLOAD and len(result) < MAX_FILES,
                   "Snapshot exceeds supported size or file count")
            result[name] = item
    _check("database.dump" in result and result["database.dump"]["size"] > 0,
           "PostgreSQL dump missing or empty")
    return dict(sorted(result.items()))


def _json(value: Any) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), allow_nan=False).encode("utf-8")


def _unique_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        _check(key not in result, "Duplicate snapshot manifest key")
        result[key] = value
    return result


def _manifest(raw: bytes, expected_revision: str) -> dict[str, Any]:
    try:
        value = json.loads(raw, object_pairs_hook=_unique_pairs)
        _check(isinstance(value, dict) and set(value) == ENVELOPE_FIELDS,
               "Unexpected snapshot manifest fields")
        _check(type(value["format"]) is int and value["format"] == 1,
               "Unsupported snapshot format")
        _metadata({k: value[k] for k in META_FIELDS})
        _check(value["source_revision"] == expected_revision, "Source revision mismatch")
        _check(uuid.UUID(value["generation"]).hex == value["generation"],
               "Invalid snapshot generation")
        timestamp = datetime.fromisoformat(value["created_at_utc"])
        offset = timestamp.utcoffset()
        _check(offset is not None and offset.total_seconds() == 0,
               "Invalid snapshot time")
        files = value["files"]
        _check(isinstance(files, dict) and 0 < len(files) <= MAX_FILES
               and "database.dump" in files, "Invalid snapshot inventory")
        total = 0
        for name, item in files.items():
            _name(name)
            _check(isinstance(item, dict) and set(item) == {"size", "sha256"}
                   and type(item["size"]) is int and item["size"] >= 0
                   and isinstance(item["sha256"], str)
                   and re.fullmatch(r"[a-f0-9]{64}", item["sha256"]),
                   "Invalid snapshot file digest")
            total += item["size"]
        _check(total <= MAX_PAYLOAD and files["database.dump"]["size"] > 0,
               "Snapshot exceeds size limit or lacks database dump")
        # Reject file/directory collisions before materializing any path.
        for name in files:
            _check(not any(str(parent) in files for parent in PurePosixPath(name).parents),
                   "Conflicting snapshot paths")
        _check(_json(value) == raw, "Noncanonical snapshot manifest")
        return dict(value)
    except (ValueError, TypeError, KeyError) as exc:
        raise SnapshotError("Invalid snapshot manifest") from exc


def seal_snapshot(payload: Path, output: Path, key: bytes,
                  metadata: dict[str, Any]) -> dict[str, Any]:
    """Seal a private staged payload; atomically publish a new file, never replace."""
    _key(key)
    root = _directory(payload, private=True)
    parent = _directory(output.parent)
    output = parent / output.name
    _check(not output.is_relative_to(root), "Output cannot be inside payload")
    if output.exists() or output.is_symlink():
        raise FileExistsError("Snapshot output already exists")
    _metadata(metadata)
    files = _inventory(root)
    manifest = {**metadata, "format": 1, "generation": uuid.uuid4().hex,
                "created_at_utc": datetime.now(UTC).isoformat(),
                "files": files}
    raw = _json(manifest)
    _check(len(raw) <= MAX_MANIFEST, "Snapshot manifest too large")
    _manifest(raw, metadata["source_revision"])
    _check(shutil.disk_usage(parent).free >= sum(x["size"] for x in files.values())
           + len(raw) + CHUNK, "Insufficient snapshot output space")
    header = MAGIC + os.urandom(12)
    encryptor = Cipher(algorithms.AES(key), modes.GCM(header[len(MAGIC):])).encryptor()
    encryptor.authenticate_additional_data(header)
    with tempfile.TemporaryDirectory(prefix=".tenantrag-seal-", dir=parent) as tmp:
        staged = Path(tmp) / "snapshot"
        with staged.open("xb") as stream:
            stream.write(header)
            stream.write(encryptor.update(struct.pack(">I", len(raw)) + raw))
            for name, item in files.items():
                digest = hashlib.sha256()
                count = 0
                path = root / name
                _regular(path)
                with path.open("rb") as source:
                    for chunk in iter(lambda: source.read(CHUNK), b""):
                        count += len(chunk)
                        _check(count <= item["size"], "Snapshot source changed")
                        digest.update(chunk)
                        stream.write(encryptor.update(chunk))
                _check(count == item["size"] and digest.hexdigest() == item["sha256"],
                       "Snapshot source changed")
            _check(_inventory(root) == files, "Snapshot inventory changed")
            stream.write(encryptor.finalize())
            stream.write(encryptor.tag)
            stream.flush()
            os.fsync(stream.fileno())
        staged.chmod(0o600)
        # Authenticate the complete candidate before making it visible.
        with open_snapshot(staged, key, expected_revision=metadata["source_revision"],
                           work_dir=root.parent) as (_, verified):
            _check(verified == manifest, "Snapshot verification mismatch")
        os.link(staged, output)
        sync_directory(parent)
    return manifest


def _read_exact(stream: BinaryIO, size: int) -> bytes:
    data = stream.read(size)
    _check(len(data) == size, "Truncated snapshot payload")
    return data


@contextmanager
def open_snapshot(bundle: Path, key: bytes, *, expected_revision: str,
                  work_dir: Path | None = None) -> Iterator[tuple[Path, dict[str, Any]]]:
    """Authenticate and verify every byte before yielding a private staged payload."""
    _key(key)
    _directory(bundle.parent)
    size = _regular(bundle)
    minimum = len(MAGIC) + 12 + 16 + 4
    _check(minimum < size <= MAX_PAYLOAD + MAX_MANIFEST + minimum,
           "Invalid snapshot size")
    parent = _directory(work_dir or bundle.parent)
    _check(shutil.disk_usage(parent).free >= 2 * size + CHUNK,
           "Insufficient private restore staging space")
    with tempfile.TemporaryDirectory(prefix=".tenantrag-open-", dir=parent) as tmp:
        staging = Path(tmp)
        plain = staging / "payload.bin"
        with bundle.open("rb") as source, plain.open("xb") as stream:
            header = _read_exact(source, len(MAGIC) + 12)
            _check(header.startswith(MAGIC), "Unsupported snapshot envelope")
            source.seek(-16, os.SEEK_END)
            tag = _read_exact(source, 16)
            source.seek(len(header))
            decryptor = Cipher(algorithms.AES(key), modes.GCM(header[len(MAGIC):], tag)).decryptor()
            decryptor.authenticate_additional_data(header)
            remaining = size - len(header) - 16
            try:
                while remaining:
                    chunk = _read_exact(source, min(CHUNK, remaining))
                    remaining -= len(chunk)
                    stream.write(decryptor.update(chunk))
                stream.write(decryptor.finalize())
            except InvalidTag as exc:
                raise SnapshotError("Snapshot authentication failed") from exc
        root = staging / "verified"
        root.mkdir(mode=0o700)
        with plain.open("rb") as stream:
            length = struct.unpack(">I", _read_exact(stream, 4))[0]
            _check(0 < length <= MAX_MANIFEST, "Invalid snapshot manifest size")
            manifest = _manifest(_read_exact(stream, length), expected_revision)
            for name, item in manifest["files"].items():
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                digest = hashlib.sha256()
                remaining = item["size"]
                with path.open("xb") as output:
                    while remaining:
                        chunk = _read_exact(stream, min(CHUNK, remaining))
                        remaining -= len(chunk)
                        digest.update(chunk)
                        output.write(chunk)
                _check(digest.hexdigest() == item["sha256"], "Snapshot file digest mismatch")
            _check(not stream.read(1), "Unexpected trailing snapshot payload")
        plain.unlink()
        yield root, manifest
