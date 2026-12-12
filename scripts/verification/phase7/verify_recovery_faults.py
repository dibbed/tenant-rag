"""Controlled failure drill against the disposable recovery job only."""
from __future__ import annotations

import asyncio
import errno
import json
import os
import sys
from pathlib import Path
from unittest.mock import patch

from ragbot.security.maintenance_snapshot import (
    PENDING,
    Postgres,
    backup,
    parser,
    restore,
)
from ragbot.security.snapshot_bundle import (
    META_FIELDS,
    SnapshotError,
    open_snapshot,
    read_key,
    seal_snapshot,
)


async def run(work: Path, report: Path, sha: str) -> None:
    assert os.environ.get("GITHUB_ACTIONS") == "true"
    common = ["--confirm-quiesced", "--owner-role", "upgrade_owner", "--runtime-role", "upgrade_app",
              "--key-file", str(work / "key"), "--key-ref", "disposable-drill", "--revision", sha,
              "--model", "fixture-fixed", "--model-revision", "synthetic-v1", "--dimension", "4",
              "--staging", str(work / "staging")]

    def capture(output: str):
        return parser().parse_args(["backup", *common, "--database", "snap_source",
                                    "--data-root", str(work / "source/data"), "--vector-root", str(work / "source/داده"),
                                    "--sources", str(work / "source/documents"), "--output", str(work / output)])

    def recover(database: str, dest: str, bundle: str = "snapshot.trag"):
        return parser().parse_args(["restore", *common, "--database", database,
                                    "--input", str(work / bundle), "--destination", str(work / dest)])

    pg = Postgres("upgrade_owner", "upgrade_app")
    holder = await pg.connect("snap_source")
    try:
        tx = holder.transaction()
        await tx.start()
        try:
            await holder.execute("UPDATE tenants SET name=name WHERE tenant_id='phase7-alpha'")
            try:
                await backup(capture("active-writer.trag"))
            except SnapshotError as exc:
                assert "clients" in str(exc)
            else:
                raise RuntimeError("Backup accepted active database writer")
            assert not (work / "active-writer.trag").exists()
        finally:
            await tx.rollback()
    finally:
        await holder.close()

    # Authenticated, but semantically wrong manifest. No target may be exposed.
    key = read_key(work / "key")
    with open_snapshot(work / "snapshot.trag", key, expected_revision=sha,
                       work_dir=work / "staging") as (root, manifest):
        metadata = {k: manifest[k] for k in META_FIELDS}
        metadata["database"] = {**metadata["database"], "tenants": ["../foreign"]}
        seal_snapshot(root, work / "wrong-tenant.trag", key, metadata)
    try:
        await restore(recover("snap_bad", "wrong-tenant-target", "wrong-tenant.trag"))
    except SnapshotError:
        pass
    else:
        raise RuntimeError("Invalid tenant manifest accepted")
    assert not (work / "wrong-tenant-target").exists()

    # Source and target must not be the same; even an otherwise empty DB with
    # runtime CONNECT still open must refuse before creation of destination.
    try:
        await restore(recover("snap_open", "open-db-target"))
    except SnapshotError as exc:
        assert "CONNECT" in str(exc)
    else:
        raise RuntimeError("Restore accepted reachable runtime database")
    assert not (work / "open-db-target").exists()

    # Inject ENOSPC specifically after successful actual pg_restore, at the
    # first filesystem materialization. A failed stage is never served.
    def disk_full(*_args, **_kwargs):
        raise OSError(errno.ENOSPC, "controlled synthetic disk exhaustion")

    try:
        with patch("ragbot.security.maintenance_snapshot.private_copy", disk_full):
            await restore(recover("snap_partial", "partial-target"))
    except OSError as exc:
        assert exc.errno == errno.ENOSPC
    else:
        raise RuntimeError("Fault-injected partial restore completed")
    partial = work / "partial-target"
    assert (partial / PENDING).is_file()
    assert (partial / "vectors" / PENDING).is_file()
    assert not (partial / "RECOVERY_STAGED.json").exists()
    conn = await pg.connect("snap_partial")
    try:
        assert not await pg.runtime_connect(conn)
        assert await conn.fetchval("SELECT version_num FROM alembic_version") == "phase5_0005"
    finally:
        await conn.close()
    try:
        await restore(recover("snap_partial", "partial-target"))
    except SnapshotError as exc:
        assert "already exists" in str(exc)
    else:
        raise RuntimeError("Partial target was silently overwritten")
    conn = await pg.connect("snap_bad")
    try:
        assert await conn.fetchval("SELECT count(*) FROM pg_class WHERE relnamespace='public'::regnamespace") == 0
    finally:
        await conn.close()
    (report / "negative-drill.json").write_text(json.dumps({
        "status": "pass", "source_sha": sha, "active_db_writer": "refused",
        "authenticated_wrong_tenant": "refused", "runtime_connect_open": "refused",
        "partial_restore": "controlled ENOSPC after actual PostgreSQL restore",
        "partial_pending_markers": True, "partial_runtime_connect": "disabled",
        "partial_retry": "refused", "invalid_destination_untouched": True,
    }, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    asyncio.run(run(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3]))
