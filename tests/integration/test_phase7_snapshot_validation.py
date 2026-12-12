"""Authenticated snapshot envelope: strict staging, refusal and no overwrite."""
from __future__ import annotations

import hashlib
import os
from typing import TYPE_CHECKING

import pytest

from ragbot import __version__
from ragbot.security.snapshot_bundle import (
    SnapshotError,
    open_snapshot,
    seal_snapshot,
)

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.skipif(os.name != "posix", reason="Linux maintenance lane")


@pytest.fixture
def fixture(tmp_path):
    payload = tmp_path / "payload"
    payload.mkdir(mode=0o700)
    (payload / "database.dump").write_bytes(b"synthetic-database")
    (payload / "sources").mkdir()
    (payload / "sources" / "سند.txt").write_text("synthetic original", encoding="utf-8")
    key = os.urandom(32)
    metadata = {
        "source_revision": "a" * 40,
        "package_version": __version__,
        "schema_revision": "phase5_0005",
        "scope": "whole-deployment",
        "key_ref": "fixture-key",
        "model": {"name": "fixture", "revision": "b" * 40},
        "database": {"name": "source_fixture"},
        "vectors": {},
    }
    return payload, key, metadata


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_authenticated_roundtrip_and_existing_destination(fixture, tmp_path):
    payload, key, metadata = fixture
    bundle = tmp_path / "backup.trag"
    manifest = seal_snapshot(payload, bundle, key, metadata)
    original = digest(bundle)
    assert b"synthetic original" not in bundle.read_bytes()
    target = tmp_path / "restored"
    with open_snapshot(bundle, key, expected_revision=metadata["source_revision"]) as (root, restored):
        assert restored == manifest
        assert (root / "database.dump").read_bytes() == b"synthetic-database"
        assert (root / "sources" / "سند.txt").read_text(encoding="utf-8") == "synthetic original"
        assert not target.exists()
        assert root.stat().st_mode & 0o077 == 0
    assert not root.exists()
    with pytest.raises((SnapshotError, FileExistsError)):
        seal_snapshot(payload, bundle, key, metadata)
    assert digest(bundle) == original


@pytest.mark.parametrize("damage", ["wrong-key", "truncate", "flip", "revision"])
def test_corrupt_or_incompatible_refused_before_yield(fixture, tmp_path, damage):
    payload, key, metadata = fixture
    bundle = tmp_path / "backup.trag"
    seal_snapshot(payload, bundle, key, metadata)
    raw = bundle.read_bytes()
    revision = metadata["source_revision"]
    if damage == "wrong-key":
        key = os.urandom(32)
    elif damage == "truncate":
        bundle.write_bytes(raw[:-19])
    elif damage == "flip":
        bundle.write_bytes(raw[:40] + bytes([raw[40] ^ 1]) + raw[41:])
    else:
        revision = "c" * 40
    with pytest.raises(SnapshotError), open_snapshot(bundle, key, expected_revision=revision):
        pytest.fail("unverified payload was exposed")
    assert not any(tmp_path.glob(".tenantrag-open-*"))


def test_reject_symlink_and_unexpected_payload(fixture, tmp_path):
    payload, key, metadata = fixture
    bundle = tmp_path / "backup.trag"
    (payload / "sources" / "link").symlink_to(tmp_path / "outside")
    with pytest.raises(SnapshotError):
        seal_snapshot(payload, bundle, key, metadata)
    assert not bundle.exists()
    (payload / "sources" / "link").unlink()
    (payload / "redis-cache.json").write_text("stale", encoding="utf-8")
    with pytest.raises(SnapshotError):
        seal_snapshot(payload, bundle, key, metadata)
    assert not bundle.exists()


def test_failure_never_publishes_bundle(fixture, tmp_path, monkeypatch):
    payload, key, metadata = fixture
    bundle = tmp_path / "backup.trag"

    def fail(*_args, **_kwargs):
        raise OSError("injected disk failure")

    monkeypatch.setattr("ragbot.security.snapshot_bundle.os.link", fail)
    with pytest.raises(OSError):
        seal_snapshot(payload, bundle, key, metadata)
    assert not bundle.exists()
    assert not list(tmp_path.glob(".tenantrag-seal-*"))


@pytest.mark.parametrize("field,value", [
    ("schema_revision", "future"),
    ("scope", "tenant"),
    ("source_revision", "../bad"),
    ("package_version", "99.0"),
])
def test_bad_provenance_refused(fixture, tmp_path, field, value):
    payload, key, metadata = fixture
    metadata[field] = value
    with pytest.raises(SnapshotError):
        seal_snapshot(payload, tmp_path / "backup.trag", key, metadata)
