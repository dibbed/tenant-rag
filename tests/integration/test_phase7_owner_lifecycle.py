"""Managed ASGI owner lifecycle regressions; disposable local roots."""
from __future__ import annotations

import contextlib
import importlib
import os
import re
import signal
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import FastAPI, HTTPException

from ragbot.configs.settings import settings


@pytest.fixture
def owner_settings(tmp_path, monkeypatch):
    monkeypatch.setattr(settings.multi_tenant, "enabled", True)
    monkeypatch.setattr(settings, "vector_db", "faiss")
    monkeypatch.setattr(settings, "data_dir", tmp_path / "data")
    monkeypatch.setattr(settings, "store_path", tmp_path / "old-config")
    monkeypatch.setattr(settings.store, "store_path", str(tmp_path / "index"))
    return settings


@pytest.mark.asyncio
async def test_failed_managed_startup_is_fatal_and_closes_under_lock(owner_settings):
    mod = importlib.import_module("ragbot.api.app")
    from ragbot.api.serving_topology import serving_owner

    service = MagicMock()
    service._initialized = False
    service.initialize = AsyncMock(side_effect=RuntimeError("synthetic startup fault"))
    async def close():
        with pytest.raises(RuntimeError, match="owner"), serving_owner(owner_settings):
            pytest.fail("Owner released before cleanup")
    service.shutdown = AsyncMock(side_effect=close)
    app = FastAPI()
    app.state.integration_service = service
    with pytest.raises(RuntimeError, match="startup"):
        async with mod.lifespan(app):
            pytest.fail("Failed managed service admitted traffic")
    service.shutdown.assert_awaited_once()
    with serving_owner(owner_settings):
        pass


@pytest.mark.asyncio
async def test_exception_during_lifespan_closes_singleton_exactly_once(owner_settings, monkeypatch):
    mod = importlib.import_module("ragbot.api.app")
    integration = importlib.import_module("ragbot.services.integration_service")
    from ragbot.api.serving_topology import serving_owner

    service = MagicMock()
    service._initialized = True
    service.get_rag_service.return_value = SimpleNamespace(plugin_manager=None)
    async def close():
        with pytest.raises(RuntimeError, match="owner"), serving_owner(owner_settings):
            pytest.fail("Owner released before shutdown")
    service.shutdown = AsyncMock(side_effect=close)
    monkeypatch.setattr(integration, "_integration_service", service)
    app = FastAPI()
    app.state.integration_service = service
    with pytest.raises(ValueError, match="body fault"):
        async with mod.lifespan(app):
            raise ValueError("body fault")
    service.shutdown.assert_awaited_once()
    assert integration._integration_service is None
    with serving_owner(owner_settings):
        pass


@pytest.mark.asyncio
async def test_managed_dependency_never_lazily_opens_unowned_service(owner_settings, monkeypatch):
    assert owner_settings.multi_tenant.enabled
    mod = importlib.import_module("ragbot.api.dependencies")
    open_service = AsyncMock()
    monkeypatch.setattr(mod, "get_integration_service", open_service)
    request = SimpleNamespace(app=FastAPI())
    with pytest.raises(HTTPException) as exc:
        await mod.get_integration_service_dep(request)
    assert exc.value.status_code == 503
    open_service.assert_not_awaited()


@pytest.mark.asyncio
async def test_managed_store_factory_uses_the_locked_root(owner_settings, monkeypatch):
    mod = importlib.import_module("ragbot.services.integration_service")
    factory = MagicMock(return_value=MagicMock())
    monkeypatch.setattr(mod.VectorStoreFactory, "create_store", factory)
    service = SimpleNamespace(settings=owner_settings, components={})
    await mod.IntegrationService._initialize_vector_store(service)
    kwargs = factory.call_args.kwargs
    assert kwargs["store_path"] == owner_settings.store.store_path
    assert kwargs["index_path"] == owner_settings.store.store_path
    assert kwargs["allow_fallback"] is False


def test_linked_owner_lock_is_refused_without_touching_target(owner_settings, tmp_path):
    from ragbot.api.serving_topology import serving_owner

    owner_settings.data_dir.mkdir()
    target = tmp_path / "sentinel"
    target.write_bytes(b"synthetic sentinel")
    try:
        (owner_settings.data_dir / ".tenantrag-api-owner.lock").symlink_to(target)
    except OSError:
        pytest.skip("symlink support unavailable")
    with pytest.raises(RuntimeError, match="lock"), serving_owner(owner_settings):
        pytest.fail("Linked owner lock admitted")
    assert target.read_bytes() == b"synthetic sentinel"

# This child owns only disposable roots.
OWNER_CHILD = """
import sys,time
from pathlib import Path
from ragbot.configs.settings import settings
from ragbot.api.serving_topology import serving_owner
settings.multi_tenant.enabled=True
settings.vector_db="faiss"
settings.data_dir=Path(sys.argv[1])
settings.store.store_path=sys.argv[2]
with serving_owner(settings):
    Path(sys.argv[3]).touch()
    while True:
        time.sleep(0.1)
"""


@pytest.mark.skipif(os.name != "posix", reason="Linux reference SIGKILL lane")
def test_owner_process_death_alias_and_maintenance(owner_settings, tmp_path):
    from ragbot.api.serving_topology import serving_owner
    from ragbot.security.maintenance_snapshot import maintenance_fence
    from ragbot.security.snapshot_bundle import SnapshotError

    data = owner_settings.data_dir
    index = data / "index"
    index.mkdir(parents=True)
    owner_settings.store.store_path = str(index)
    alias = tmp_path / "alias"
    alias.symlink_to(data, target_is_directory=True)
    ready = tmp_path / "ready"
    env = _probe_environment()
    with subprocess.Popen(
        [sys.executable, "-c", OWNER_CHILD, str(data), str(index), str(ready)],
        cwd=tmp_path, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    ) as child:
        try:
            deadline = time.monotonic() + 60
            while not ready.exists():
                assert child.poll() is None, "Owner child exited before lock acquisition"
                assert time.monotonic() < deadline, "Owner acquisition deadline exceeded"
                time.sleep(0.05)
            owner_settings.data_dir = alias
            owner_settings.store.store_path = str(alias / "index")
            with pytest.raises(RuntimeError, match="owner"), serving_owner(owner_settings):
                pytest.fail("Canonical alias bypassed owner lock")
            with pytest.raises(SnapshotError, match="existing serving owner"), maintenance_fence(data, index):
                pytest.fail("Maintenance competed with serving owner")
        finally:
            if child.poll() is None:
                child.kill()
            child.wait(timeout=10)
        assert child.returncode == -9

    # A leftover lockfile is not an active lock.
    assert (data / ".tenantrag-api-owner.lock").is_file()
    with serving_owner(owner_settings):
        pass
    with maintenance_fence(data, index), pytest.raises(RuntimeError, match="owner"), serving_owner(owner_settings):
        pytest.fail("Serving competed with maintenance")
    owner_settings.store.store_path = str(alias)
    with serving_owner(owner_settings):
        pass


@pytest.mark.asyncio
async def test_missing_managed_service_never_starts(owner_settings):
    assert owner_settings.multi_tenant.enabled
    mod = importlib.import_module("ragbot.api.app")
    service = MagicMock()
    service._initialized = True
    service.get_rag_service.return_value = None
    service.shutdown = AsyncMock()
    app = FastAPI()
    app.state.integration_service = service
    with pytest.raises(RuntimeError, match="startup"):
        async with mod.lifespan(app):
            pytest.fail("Missing required service admitted traffic")
    service.shutdown.assert_awaited_once()

# Direct uvicorn, not a monkeypatched launch call. Only this fixture's process
# group and loopback ephemeral port are used; no model, DB or external network.
UVICORN_APP = """
import os
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from fastapi import FastAPI
from ragbot.configs.settings import settings
settings.multi_tenant.enabled=True
settings.vector_db="faiss"
settings.data_dir=Path(os.environ["OWNER_PROBE_DATA"])
settings.store.store_path=os.environ["OWNER_PROBE_INDEX"]
from ragbot.api.app import lifespan
class Service:
    _initialized=True
    def get_rag_service(self):
        return SimpleNamespace(plugin_manager=None)
    async def shutdown(self):
        with Path(os.environ["OWNER_PROBE_EVENTS"]).open("a") as f:
            f.write("shutdown\\n")
@asynccontextmanager
async def observed_lifespan(app):
    try:
        async with lifespan(app):
            yield
    except RuntimeError as exc:
        if "Another TenantRAG API owner" in str(exc):
            print(f"OWNER_CONFLICT_PID={os.getpid()}", flush=True)
        raise
app=FastAPI(lifespan=observed_lifespan)
app.state.integration_service=Service()
"""


def _probe_environment():
    """Keep the parent's coverage configuration when the probe changes cwd."""
    root = Path(__file__).resolve().parents[2]
    env = dict(os.environ)
    env["PYTHONPATH"] = str(root)
    # pytest-cov uses os.pathsep for implicit config discovery. The disposable
    # probe cwd has no pyproject.toml, so that would collect statement instead
    # of branch coverage and corrupt the parent's parallel coverage combine.
    if env.get("COV_CORE_CONFIG") == os.pathsep:
        env["COV_CORE_CONFIG"] = str(root / "pyproject.toml")
    return env


def uvicorn_fixture(tmp_path, owner_settings):
    (tmp_path / "owner_probe.py").write_text(UVICORN_APP, encoding="utf-8")
    env = _probe_environment()
    env.update(OWNER_PROBE_DATA=str(owner_settings.data_dir),
               OWNER_PROBE_INDEX=owner_settings.store.store_path,
               OWNER_PROBE_EVENTS=str(tmp_path / "events.txt"))
    return [sys.executable, "-m", "uvicorn", "owner_probe:app", "--host",
            "127.0.0.1", "--port", "0", "--lifespan", "on"], env


def wait_log(process, log, needle, count=1):
    deadline = time.monotonic() + 90
    while True:
        contents = log.read_text(encoding="utf-8", errors="replace")
        if contents.count(needle) >= count:
            return contents
        assert process.poll() is None, "Direct Uvicorn exited before expected lifecycle boundary"
        assert time.monotonic() < deadline, "Direct Uvicorn lifecycle boundary timeout"
        time.sleep(0.1)


def stop_probe(process, *, conflicting_workers=False, log=None):
    if process.poll() is None:
        if conflicting_workers:
            # Uvicorn 0.30.1 supervises and respawns workers even after their
            # lifespan has failed. Stop this disposable session's workers as
            # well as its supervisor, rather than waiting on a replacement
            # still importing the app. This is not a supported serving mode.
            with contextlib.suppress(ProcessLookupError):
                os.killpg(process.pid, signal.SIGTERM)
        else:
            # Supported single-owner shutdown retains its original assertion.
            process.terminate()
        try:
            process.wait(timeout=20)
        except subprocess.TimeoutExpired:
            # The probe was launched as a new session; never signal any
            # external process group or preexisting owner.
            with contextlib.suppress(ProcessLookupError):
                os.killpg(process.pid, signal.SIGKILL)
            process.wait(timeout=10)
            diagnostic = log.read_text(encoding="utf-8", errors="replace")[-4000:] if log else ""
            pytest.fail(f"Disposable Uvicorn probe did not shut down normally: {diagnostic}")


@pytest.mark.skipif(os.name != "posix", reason="Linux reference Uvicorn process lane")
@pytest.mark.parametrize("mode", ["direct", "reload", "workers"])
def test_direct_uvicorn_conflicting_owner_fails_lifespan(owner_settings, tmp_path, mode):
    from ragbot.api.serving_topology import serving_owner

    command, env = uvicorn_fixture(tmp_path, owner_settings)
    if mode == "reload":
        command += ["--reload", "--reload-dir", str(tmp_path)]
    elif mode == "workers":
        command += ["--workers", "2"]
    log = tmp_path / "uvicorn.log"
    with serving_owner(owner_settings), log.open("wb") as stream, subprocess.Popen(
        command, cwd=tmp_path, env=env, stdout=stream, stderr=subprocess.STDOUT,
        start_new_session=True,
    ) as process:
        try:
            if mode == "direct":
                assert process.wait(timeout=90) != 0
            else:
                # One explicit marker per failed lifespan, not a count of
                # repeated exception text in a traceback or supervisor log.
                wait_log(process, log, "OWNER_CONFLICT_PID=", 2 if mode == "workers" else 1)
        finally:
            stop_probe(process, conflicting_workers=mode == "workers", log=log)
        contents = log.read_text(encoding="utf-8", errors="replace")
        conflict_pids = set(re.findall(r"^OWNER_CONFLICT_PID=(\d+)$", contents, re.MULTILINE))
        assert len(conflict_pids) >= (2 if mode == "workers" else 1)
        assert "Another TenantRAG API owner" in contents
        assert "Application startup complete." not in contents
        assert not (tmp_path / "events.txt").exists()
    with serving_owner(owner_settings):
        pass


@pytest.mark.skipif(os.name != "posix", reason="Linux reference Uvicorn process lane")
@pytest.mark.parametrize("reload", [False, True])
def test_direct_uvicorn_normal_shutdown_and_reload(owner_settings, tmp_path, reload):
    from ragbot.api.serving_topology import serving_owner

    command, env = uvicorn_fixture(tmp_path, owner_settings)
    if reload:
        command += ["--reload", "--reload-dir", str(tmp_path)]
    log = tmp_path / "uvicorn.log"
    with log.open("wb") as stream, subprocess.Popen(
        command, cwd=tmp_path, env=env, stdout=stream, stderr=subprocess.STDOUT,
        start_new_session=True,
    ) as process:
        try:
            wait_log(process, log, "Application startup complete.")
            with pytest.raises(RuntimeError, match="owner"), serving_owner(owner_settings):
                pytest.fail("Direct Uvicorn did not hold owner")
            if reload:
                # The actual reloader should stop its old child before
                # initializing the replacement, not open two owners.
                time.sleep(1.1)  # Filesystem watcher mtime granularity only.
                with (tmp_path / "owner_probe.py").open("a", encoding="utf-8") as handle:
                    handle.write("\n# controlled reload\n")
                wait_log(process, log, "Application startup complete.", 2)
                with pytest.raises(RuntimeError, match="owner"), serving_owner(owner_settings):
                    pytest.fail("Reloaded child did not hold owner")
        finally:
            stop_probe(process)
    assert (tmp_path / "events.txt").read_text().splitlines() == ["shutdown"] * (2 if reload else 1)
    assert "Another TenantRAG API owner" not in log.read_text(encoding="utf-8", errors="replace")
    with serving_owner(owner_settings):
        pass

@pytest.mark.asyncio
async def test_managed_api_refuses_preopened_library_singleton(owner_settings, monkeypatch):
    assert owner_settings.multi_tenant.enabled
    mod = importlib.import_module("ragbot.api.app")
    integration = importlib.import_module("ragbot.services.integration_service")
    service = MagicMock()
    service._initialized = True
    service.get_rag_service.return_value = SimpleNamespace(plugin_manager=None)
    service.shutdown = AsyncMock()
    monkeypatch.setattr(integration, "_integration_service", service)
    with pytest.raises(RuntimeError, match="startup"):
        async with mod.lifespan(FastAPI()):
            pytest.fail("Preopened unowned library singleton admitted into managed API")
    # It belongs to the direct caller, not this failed ASGI lifecycle.
    service.shutdown.assert_not_awaited()
    assert integration._integration_service is service


def test_linked_maintenance_lock_is_refused_without_touching_target(owner_settings, tmp_path):
    from ragbot.security.maintenance_snapshot import maintenance_fence
    from ragbot.security.snapshot_bundle import SnapshotError

    owner_settings.data_dir.mkdir()
    index = Path(owner_settings.store.store_path)
    index.mkdir()
    target = tmp_path / "synthetic-sentinel"
    target.write_bytes(b"synthetic sentinel")
    try:
        os.link(target, owner_settings.data_dir / ".tenantrag-api-owner.lock")
    except OSError:
        pytest.skip("hardlink support unavailable")
    with pytest.raises(SnapshotError, match="lock"), maintenance_fence(owner_settings.data_dir, index):
        pytest.fail("Hardlinked maintenance lock admitted")
    assert target.read_bytes() == b"synthetic sentinel"
