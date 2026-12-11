"""Supported single-owner tenant API topology."""
from __future__ import annotations

import subprocess
import sys
from unittest.mock import Mock

import pytest

from ragbot.configs.settings import settings


def test_tenant_cli_rejects_multiple_workers(monkeypatch):
    from ragbot import main

    monkeypatch.setattr(settings.multi_tenant, "enabled", True)
    monkeypatch.setattr(sys, "argv", ["ragbot", "--workers", "2"])
    launch = Mock()
    monkeypatch.setattr(main.uvicorn, "run", launch)
    with pytest.raises(SystemExit) as exc:
        main.main()
    assert exc.value.code != 0
    launch.assert_not_called()


def test_single_owner_excludes_independent_process_and_releases(tmp_path, monkeypatch):
    from ragbot.api.serving_topology import serving_owner

    monkeypatch.setattr(settings.multi_tenant, "enabled", True)
    monkeypatch.setattr(settings, "data_dir", tmp_path / "data")
    monkeypatch.setattr(settings, "vector_db", "faiss")
    monkeypatch.setattr(settings.store, "store_path", str(tmp_path / "index"))
    script = """
import sys
from pathlib import Path
from ragbot.configs.settings import settings
from ragbot.api.serving_topology import serving_owner
settings.multi_tenant.enabled=True
settings.data_dir=Path(sys.argv[1])
settings.vector_db="faiss"
settings.store.store_path=sys.argv[2]
try:
    with serving_owner(settings):
        pass
except RuntimeError:
    sys.exit(12)
"""
    args = [sys.executable, "-c", script, str(settings.data_dir), settings.store.store_path]
    with serving_owner(settings):
        child = subprocess.run(args, timeout=40, capture_output=True, check=False)
        assert child.returncode == 12, child.stderr.decode(errors="replace")[-500:]
    child = subprocess.run(args, timeout=40, capture_output=True, check=False)
    assert child.returncode == 0, child.stderr.decode(errors="replace")[-500:]


def test_distinct_index_roots_do_not_conflict(tmp_path, monkeypatch):
    from ragbot.api.serving_topology import serving_owner

    monkeypatch.setattr(settings.multi_tenant, "enabled", True)
    monkeypatch.setattr(settings, "vector_db", "faiss")
    monkeypatch.setattr(settings, "data_dir", tmp_path / "data-a")
    monkeypatch.setattr(settings.store, "store_path", str(tmp_path / "index-a"))
    with serving_owner(settings), monkeypatch.context() as second:
        second.setattr(settings, "data_dir", tmp_path / "data-b")
        second.setattr(settings.store, "store_path", str(tmp_path / "index-b"))
        with serving_owner(settings):
            pass


@pytest.mark.asyncio
async def test_real_lifespan_rejects_second_owner_before_service_initialization(tmp_path, monkeypatch):
    import importlib

    from fastapi import FastAPI

    module = importlib.import_module("ragbot.api.app")
    from ragbot.api.serving_topology import serving_owner

    monkeypatch.setattr(settings.multi_tenant, "enabled", True)
    monkeypatch.setattr(settings, "data_dir", tmp_path / "data")
    monkeypatch.setattr(settings, "vector_db", "faiss")
    monkeypatch.setattr(settings.store, "store_path", str(tmp_path / "index"))
    application = FastAPI()
    initialize = Mock()
    monkeypatch.setattr(module, "get_integration_service", initialize)
    with serving_owner(settings), pytest.raises(RuntimeError, match="owner"):
        async with module.lifespan(application):
            pytest.fail("Second owner entered service lifespan")
    initialize.assert_not_called()
