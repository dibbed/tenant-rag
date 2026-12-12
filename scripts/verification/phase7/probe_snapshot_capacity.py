"""Bounded near-1-GiB envelope transport qualification with synthetic bytes.

This does not certify PostgreSQL capture or full service RTO at this size.
Run only in an explicitly owned Linux scratch directory with ample free
space. No real data, credentials, or model weights are used or retained.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import tempfile
import time
from pathlib import Path

from ragbot import __version__
from ragbot.security.snapshot_bundle import (
    CHUNK,
    MAX_MANIFEST,
    MAX_PAYLOAD,
    SnapshotError,
    open_snapshot,
    seal_snapshot,
)


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def run(scratch: Path, revision: str) -> dict[str, object]:
    if os.name != "posix" or shutil.disk_usage(scratch).free < 12 * 1024**3:
        raise RuntimeError("Linux scratch storage with at least 12 GiB free required")
    with tempfile.TemporaryDirectory(prefix="tenantrag-capacity-", dir=scratch) as temporary:
        root = Path(temporary)
        payload = root / "payload"
        payload.mkdir(mode=0o700)
        source = payload / "database.dump"
        size = MAX_PAYLOAD - MAX_MANIFEST - CHUNK
        # A sparse, deterministic synthetic payload; the encrypted stream
        # itself contains the full byte count and is not compressed.
        with source.open("xb") as handle:
            handle.write(b"synthetic envelope capacity fixture")
            handle.truncate(size)
        initial = digest(source)
        metadata = {
            "source_revision": revision,
            "package_version": __version__,
            "schema_revision": "phase5_0005",
            "scope": "whole-deployment",
            "key_ref": "capacity-fixture",
            "model": {"dimension": 4},
            "database": {"name": "synthetic_fixture"},
            "vectors": {},
        }
        key = os.urandom(32)
        output = root / "capacity.trag"
        started = time.monotonic()
        manifest = seal_snapshot(payload, output, key, metadata)
        sealed = time.monotonic()
        output_size = output.stat().st_size
        assert MAX_PAYLOAD * 0.99 < output_size <= MAX_PAYLOAD
        envelope_hash = digest(output)
        with open_snapshot(output, key, expected_revision=revision, work_dir=root) as (restored, actual):
            assert actual == manifest
            assert (restored / "database.dump").stat().st_size == size
            assert digest(restored / "database.dump") == initial
        opened = time.monotonic()
        assert digest(source) == initial
        # An over-limit sparse input must be rejected before publication.
        oversized = payload / "sources" / "oversized.bin"
        oversized.parent.mkdir()
        with oversized.open("xb") as handle:
            handle.truncate(MAX_PAYLOAD + 1)
        rejected = root / "oversized.trag"
        try:
            seal_snapshot(payload, rejected, key, metadata)
        except SnapshotError:
            pass
        else:
            raise RuntimeError("Oversized input was accepted")
        assert not rejected.exists()
        assert digest(output) == envelope_hash
        return {
            "status": "pass",
            "source_revision": revision,
            "payload_bytes": size,
            "envelope_bytes": output_size,
            "limit_bytes": MAX_PAYLOAD,
            "envelope_sha256": envelope_hash,
            "source_and_restored_sha256_equal": True,
            "over_limit_refused": True,
            "original_envelope_unchanged": True,
            "seal_seconds_including_internal_verification": sealed - started,
            "independent_open_and_hash_seconds": opened - sealed,
            "total_transport_seconds": opened - started,
            "scope": "synthetic near-cap envelope transport only; not real DB/FAISS service RTO",
        }


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--scratch", type=Path, required=True)
    p.add_argument("--revision", required=True)
    p.add_argument("--report", type=Path, required=True)
    args = p.parse_args()
    result = run(args.scratch, args.revision)
    with args.report.open("x", encoding="utf-8") as handle:
        json.dump(result, handle, indent=2)
        handle.write("\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
