"""Regression cases for legacy vector-only archive safety (not full snapshot recovery)."""
from unittest.mock import patch

import pytest

from ragbot.rag.store.base import VectorDocument
from ragbot.rag.store.faiss_store import FAISSVectorStore
from ragbot.security.secure_backup import BackupStatus, SecureBackupManager


@pytest.fixture
def manager(tmp_path):
    with (
        patch("ragbot.security.key_manager.settings") as key_settings,
        patch("ragbot.security.secure_backup.settings") as backup_settings,
    ):
        key_settings.data_dir = tmp_path / "key-state"
        backup_settings.data_dir = tmp_path / "archive-state"
        yield SecureBackupManager()


async def _store(tmp_path, name):
    store = FAISSVectorStore(index_path=str(tmp_path / name), embedding_dimension=2)
    await store.add_documents([
        VectorDocument(id="same", content=name, embedding=[1.0, 0.0], metadata={})
    ])
    return store


@pytest.mark.asyncio
async def test_duplicate_backend_archive_refused(manager, tmp_path):
    alpha = await _store(tmp_path, "alpha")
    beta = await _store(tmp_path, "beta")
    result = await manager.create_encrypted_backup([alpha, beta])
    assert result.status == BackupStatus.FAILED


@pytest.mark.asyncio
async def test_restore_without_destination_refused(manager, tmp_path):
    source = await _store(tmp_path, "source")
    backup = await manager.create_encrypted_backup([source])
    assert backup.status == BackupStatus.VERIFIED
    result = await manager.restore_from_backup(backup.backup_path)
    assert result.status == "failed"


@pytest.mark.asyncio
async def test_restore_duplicate_destination_backend_refused(manager, tmp_path):
    source = await _store(tmp_path, "source")
    alpha = FAISSVectorStore(index_path=str(tmp_path / "alpha"), embedding_dimension=2)
    beta = FAISSVectorStore(index_path=str(tmp_path / "beta"), embedding_dimension=2)
    backup = await manager.create_encrypted_backup([source])
    assert backup.status == BackupStatus.VERIFIED
    result = await manager.restore_from_backup(backup.backup_path, target_stores=[alpha, beta])
    assert result.status == "failed"
    assert not await alpha.get_all_documents()
    assert not await beta.get_all_documents()
