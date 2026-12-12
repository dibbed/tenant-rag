"""Actual subprocess interruption and filesystem permission checks for snapshots.

Synthetic local payloads only: PostgreSQL capture/restore has a separate CI
drill. The real SIGKILL happens only to the subprocess created by this test.
"""
from __future__ import annotations

import hashlib
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from ragbot import __version__
from ragbot.security.snapshot_bundle import open_snapshot, seal_snapshot

pytestmark = pytest.mark.skipif(os.name != "posix", reason="Linux maintenance lane")


@pytest.fixture
def payload(tmp_path):
    root = tmp_path / "source"
    root.mkdir(mode=0o700)
    (root / "database.dump").write_bytes(b"synthetic-database")
    (root / "sources").mkdir()
    (root / "sources" / "test.txt").write_bytes(b"synthetic source")
    metadata = {
        "source_revision": "a" * 40,
        "package_version": __version__,
        "schema_revision": "phase5_0005",
        "scope": "whole-deployment",
        "key_ref": "synthetic",
        "model": {"dimension": 4},
        "database": {"name": "fixture"},
        "vectors": {},
    }
    return root, metadata


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_killed_before_publish_preserves_previous_snapshot(tmp_path, payload):
    root, metadata = payload
    key = os.urandom(32)
    previous = tmp_path / "previous.trag"
    seal_snapshot(root, previous, key, metadata)
    before = digest(previous)
    source_hash = digest(root / "database.dump")
    ready = tmp_path / "ready"
    output = tmp_path / "interrupted.trag"
    # Synthetic key in a private file, not in command line or output.
    key_path = tmp_path / "key"
    key_path.touch(mode=0o600)
    key_path.write_bytes(key)
    child = """
import json, pathlib, sys, time
from ragbot.security import snapshot_bundle as snapshot
root, output, ready, key_path = map(pathlib.Path, sys.argv[1:5])
metadata = json.loads(sys.argv[5])
def stop_before_link(_source, _destination):
    ready.touch()
    while True:
        time.sleep(0.1)
snapshot.os.link = stop_before_link
snapshot.seal_snapshot(root, output, key_path.read_bytes(), metadata)
"""
    import json

    env = dict(os.environ)
    env["PYTHONPATH"] = str(Path(__file__).resolve().parents[2])
    with subprocess.Popen(
        [sys.executable, "-c", child, str(root), str(output), str(ready),
         str(key_path), json.dumps(metadata)],
        env=env, cwd=tmp_path, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    ) as process:
        deadline = time.monotonic() + 60
        try:
            while not ready.exists():
                assert process.poll() is None, "snapshot child exited before publication boundary"
                assert time.monotonic() < deadline, "snapshot publication barrier timed out"
                time.sleep(0.05)
        finally:
            if process.poll() is None:
                process.kill()
            process.wait(timeout=10)
        assert process.returncode == -9
    assert not output.exists()
    assert digest(previous) == before
    assert digest(root / "database.dump") == source_hash
    # Interrupted staging is not a published snapshot. Retry uses a new
    # exclusive name and leaves the abandoned staging for scoped cleanup.
    retry = tmp_path / "retry.trag"
    seal_snapshot(root, retry, key, metadata)
    with open_snapshot(retry, key, expected_revision=metadata["source_revision"]) as (verified, _):
        assert digest(verified / "database.dump") == source_hash
    assert digest(previous) == before


def test_real_output_permission_denial_preserves_source(tmp_path, payload):
    if os.geteuid() == 0:
        pytest.skip("actual filesystem denial requires unprivileged user")
    root, metadata = payload
    key = os.urandom(32)
    output_dir = tmp_path / "readonly"
    output_dir.mkdir(mode=0o700)
    previous = output_dir / "previous.trag"
    seal_snapshot(root, previous, key, metadata)
    before = digest(previous)
    source_hash = digest(root / "database.dump")
    output_dir.chmod(0o500)
    try:
        with pytest.raises(PermissionError):
            seal_snapshot(root, output_dir / "new.trag", key, metadata)
        assert not (output_dir / "new.trag").exists()
        assert digest(previous) == before
        assert digest(root / "database.dump") == source_hash
    finally:
        output_dir.chmod(0o700)
