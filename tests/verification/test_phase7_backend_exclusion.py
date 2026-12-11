"""Phase 7: excluded backends must fail before imports, fallback or data access."""
from __future__ import annotations

import os
import subprocess
import sys
import tomllib
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from ragbot.configs.settings import Settings, VectorStoreConfig, settings
from ragbot.rag.store.factory import VectorStoreFactory
from ragbot.services.rag_service import RAGService
from ragbot.utils.vector_store_migration import VectorStoreMigrator


@pytest.mark.parametrize("backend", ["chroma", "chromadb", " ChromaDB "])
@pytest.mark.parametrize("allow_fallback", [True, False])
def test_excluded_factory_alias_never_imports_or_falls_back(
    monkeypatch, backend, allow_fallback
):
    dependency = MagicMock(return_value=False)
    fallback = MagicMock()
    monkeypatch.setattr(VectorStoreFactory, "_check_dependencies", dependency)
    monkeypatch.setattr(VectorStoreFactory, "_create_fallback_store", fallback)
    with pytest.raises(ValueError, match="(?i)chroma.*(unsupported|excluded|disabled)"):
        VectorStoreFactory.create_store(backend, allow_fallback=allow_fallback)
    dependency.assert_not_called()
    fallback.assert_not_called()


@pytest.mark.parametrize("backend", ["chroma", "chromadb", "unknown"])
def test_settings_reject_unsupported_backend(backend):
    with pytest.raises(ValueError):
        Settings(vector_db=backend, _env_file=None)
    with pytest.raises(ValueError):
        VectorStoreConfig(default_store=backend, _env_file=None)


def test_excluded_backend_not_advertised():
    assert "chroma" not in VectorStoreFactory.get_available_stores()
    assert "chromadb" not in VectorStoreFactory.get_available_stores()
    assert not VectorStoreFactory.validate_store_config("chroma", {})["valid"]
    meta = tomllib.loads(Path("pyproject.toml").read_text(encoding="utf-8"))
    all_requirements = meta["project"]["dependencies"] + [
        req
        for group in meta["project"]["optional-dependencies"].values()
        for req in group
    ]
    assert not any(
        req.lower().startswith(("chromadb", "orjson")) for req in all_requirements
    )


@pytest.mark.parametrize("backend", ["chroma", "chromadb", "unknown"])
def test_default_service_rejects_before_factory(monkeypatch, backend):
    monkeypatch.setattr(settings, "vector_db", backend)
    factory = MagicMock()
    monkeypatch.setattr(VectorStoreFactory, "create_store", factory)
    service = object.__new__(RAGService)
    with pytest.raises(ValueError):
        service._initialize_default_vector_store()
    factory.assert_not_called()


@pytest.mark.parametrize("backend", ["chroma", "chromadb", "unknown"])
def test_cached_tenant_store_not_returned_for_excluded_config(monkeypatch, backend):
    monkeypatch.setattr(settings, "vector_db", backend)
    service = object.__new__(RAGService)
    service.vector_store = MagicMock()
    service._tenant_vector_stores = {"tenant_a": MagicMock()}
    with pytest.raises(ValueError):
        service.get_vector_store("tenant_a")


@pytest.mark.asyncio
async def test_migration_rejects_excluded_target_before_source_open(monkeypatch):
    factory = MagicMock()
    monkeypatch.setattr(VectorStoreFactory, "create_store", factory)
    with pytest.raises(ValueError):
        migrator = VectorStoreMigrator("faiss", "chromadb")
        await migrator.initialize_stores()
    factory.assert_not_called()


def test_no_chroma_import_even_if_present():
    code = """
import importlib.abc
import sys
attempts = []
class Probe(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname == "chromadb" or fullname.startswith("chromadb."):
            attempts.append(fullname)
            raise ImportError("synthetic blocked module")
sys.meta_path.insert(0, Probe())
import ragbot.rag.store
from ragbot.rag.store.chroma_store import ChromaVectorStore
assert not attempts, attempts
try:
    ChromaVectorStore()
except ValueError as exc:
    assert "chroma" in str(exc).lower()
else:
    raise AssertionError("excluded adapter initialized")
assert not attempts, attempts
"""
    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=Path.cwd(),
        env=dict(os.environ),
        capture_output=True,
        text=True,
        timeout=90,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize("name", ["VECTOR_DB", "VECTOR_STORE_DEFAULT_STORE"])
def test_startup_rejects_legacy_chroma_env(monkeypatch, name):
    monkeypatch.setenv("TESTING", "false")
    monkeypatch.delenv("VECTOR_DB", raising=False)
    monkeypatch.delenv("VECTOR_STORE_DEFAULT_STORE", raising=False)
    monkeypatch.setenv(name, "chromadb")
    result = subprocess.run(
        [sys.executable, "-c", "from ragbot.configs.settings import settings"],
        cwd=Path.cwd(),
        env=dict(os.environ),
        capture_output=True,
        text=True,
        timeout=90,
        check=False,
    )
    assert result.returncode != 0
    assert "chroma" in (result.stdout + result.stderr).lower()

@pytest.mark.asyncio
async def test_legacy_migration_rejects_excluded_target_before_source_open(monkeypatch):
    from ragbot.utils.migration import migrate_stores, verify_migration

    factory = MagicMock()
    monkeypatch.setattr(VectorStoreFactory, "create_store", factory)
    for operation in (migrate_stores, verify_migration):
        with pytest.raises(ValueError):
            await operation("faiss", "chromadb")
    factory.assert_not_called()


def test_excluded_registration_cannot_restore_alias():
    with pytest.raises(ValueError):
        VectorStoreFactory.register_store(
            "chromadb", "ChromaVectorStore", "ragbot.rag.store.chroma_store",
            ["chromadb"], {}, "excluded", "none",
        )


@pytest.mark.parametrize("backend", ["chroma", "chromadb", "unknown"])
def test_serving_owner_rejects_before_creating_roots(monkeypatch, tmp_path, backend):
    from ragbot.api.serving_topology import serving_owner

    monkeypatch.setattr(settings, "vector_db", backend)
    monkeypatch.setattr(settings, "data_dir", tmp_path / "must-not-exist")
    monkeypatch.setattr(settings.multi_tenant, "enabled", True)
    with pytest.raises(ValueError), serving_owner(settings):
        pytest.fail("excluded backend reached serving owner")
    assert not (tmp_path / "must-not-exist").exists()


@pytest.mark.asyncio
async def test_health_rejects_excluded_store_without_check(monkeypatch, tmp_path):
    from ragbot.outputs.health import HealthChecker, HealthStatus

    monkeypatch.setattr(settings, "vector_db", "chromadb")
    monkeypatch.setattr(settings, "store_path", tmp_path / "must-not-exist")
    checker = HealthChecker()
    result = await checker.check_vector_store()
    assert result.status == HealthStatus.UNHEALTHY
    assert "chroma" in result.error_message.lower()
    assert not settings.store_path.exists()
