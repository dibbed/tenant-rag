"""
Secure Backup System for RAG System

This module provides comprehensive backup and restore capabilities with
encryption, compression, and integrity verification.
"""

import hashlib
import hmac
import json
import os
import shutil
import sqlite3
import tarfile
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from pathlib import Path, PurePosixPath
from typing import Any

from ragbot.configs.settings import settings
from ragbot.multi_tenant.isolation import (
    safe_resolve_under,
    sanitize_upload_filename,
    validate_tenant_id,
)
from ragbot.outputs.logger import logger
from ragbot.security.encryption import EncryptionAlgorithm, EncryptionManager
from ragbot.security.key_manager import KeyManager, KeyType


def _extract_tar_safely(archive: tarfile.TarFile, destination: Path) -> None:
    """Extract regular files/directories without delegating paths to tarfile.

    Archive members that could escape the destination or create links/devices
    are rejected before any unsafe member is written.
    """
    root = destination.resolve()
    members = archive.getmembers()

    validated: list[tuple[tarfile.TarInfo, Path]] = []
    for member in members:
        normalized_name = member.name.replace("\\", "/")
        member_path = PurePosixPath(normalized_name)
        if (
            member_path.is_absolute()
            or ".." in member_path.parts
            or (member_path.parts and member_path.parts[0].endswith(":"))
        ):
            raise ValueError(f"Unsafe archive member path: {member.name!r}")

        target = (root / Path(*member_path.parts)).resolve()
        if target != root and root not in target.parents:
            raise ValueError(f"Archive member escapes restore directory: {member.name!r}")

        if not (member.isdir() or member.isfile()):
            raise ValueError(
                f"Unsupported archive member type for secure restore: {member.name!r}"
            )
        validated.append((member, target))

    for member, target in validated:
        if member.isdir():
            target.mkdir(parents=True, exist_ok=True)
            continue

        target.parent.mkdir(parents=True, exist_ok=True)
        source = archive.extractfile(member)
        if source is None:
            raise ValueError(f"Archive file member cannot be read: {member.name!r}")
        with source, open(target, "wb") as output:
            shutil.copyfileobj(source, output)


class BackupStatus(Enum):
    """Backup operation status"""

    CREATING = "creating"
    COMPLETED = "completed"
    FAILED = "failed"
    VERIFIED = "verified"
    CORRUPTED = "corrupted"


class BackupType(Enum):
    """Backup types"""

    FULL = "full"
    INCREMENTAL = "incremental"
    DIFFERENTIAL = "differential"
    SNAPSHOT = "snapshot"


@dataclass
class BackupResult:
    """Backup operation result"""

    backup_id: str
    backup_path: str
    status: BackupStatus
    created_at: datetime
    file_size: int
    compression_ratio: float
    encryption_key_id: str
    vector_stores_backed_up: list[str]
    errors: list[str] | None = None

    def __post_init__(self) -> None:
        if self.errors is None:
            self.errors = []


@dataclass
class RestoreResult:
    """Restore operation result"""

    restore_id: str
    status: str
    restored_stores: list[str]
    restored_documents: int
    restore_time: float
    errors: list[str] | None = None

    def __post_init__(self) -> None:
        if self.errors is None:
            self.errors = []


@dataclass
class VerificationResult:
    """Backup verification result"""

    is_valid: bool
    checksum_match: bool
    signature_valid: bool
    corruption_check: bool
    errors: list[str] | None = None

    def __post_init__(self) -> None:
        if self.errors is None:
            self.errors = []


class SecureBackupManager:
    """
    Comprehensive secure backup manager

    Provides encrypted backup and restore capabilities for vector stores
    with compression, integrity verification, and metadata tracking.
    """

    def __init__(self, encryption_manager: EncryptionManager | None = None):
        """
        Initialize secure backup manager

        Args:
            encryption_manager: Encryption manager instance
        """
        self.encryption_manager = encryption_manager or EncryptionManager()
        self.key_manager = KeyManager()

        self.backup_dir = Path(settings.data_dir) / "backups"
        self.backup_dir.mkdir(parents=True, exist_ok=True)

        self.temp_dir = self.backup_dir / "temp"
        self.temp_dir.mkdir(exist_ok=True)

        self.metadata_db = self.backup_dir / "backup_metadata.db"
        self._initialize_metadata_db()

        logger.info(
            f"SecureBackupManager initialized with backup dir: {self.backup_dir}"
        )

    @contextmanager
    def _get_connection(self) -> Iterator[sqlite3.Connection]:
        """Get managed SQLite connection guaranteeing close() on block exit."""
        conn = sqlite3.connect(self.metadata_db)
        try:
            yield conn
        finally:
            conn.close()

    async def create_encrypted_backup(
        self,
        vector_stores: list[Any],
        backup_name: str | None = None,
        backup_type: BackupType = BackupType.FULL,
        compression: bool = True,
        verify_after: bool = True,
        tenant_id: str | None = None,
    ) -> BackupResult:
        """
        Create encrypted backup of vector stores.

        When ``tenant_id`` is provided, the backup is validated, placed under
        the tenant's dedicated backup directory, tagged with ``tenant_id`` in
        both metadata and the encrypted archive manifest, and bound to a
        tenant-isolated encryption key.
        """
        backup_id = self._generate_backup_id()

        try:
            # The legacy format is keyed only by backend type, not tenant
            # or root identity. Refuse ambiguous archives before any export.
            store_types = [store.get_store_type() for store in vector_stores]
            if not store_types or len(store_types) != len(set(store_types)):
                raise ValueError("Backup requires unique, nonempty backend targets")
            if tenant_id is not None:
                validate_tenant_id(tenant_id)

            target_dir = (
                safe_resolve_under(self.backup_dir / "tenants", tenant_id)
                if tenant_id is not None
                else self.backup_dir
            )
            target_dir.mkdir(parents=True, exist_ok=True)

            # Create sanitized backup filename
            if backup_name:
                safe_name = sanitize_upload_filename(backup_name, default="backup")
                stem = safe_name.split(".")[0] or "backup"
                backup_filename = (
                    f"{stem}_{backup_id}.tar.gz"
                    if compression
                    else f"{stem}_{backup_id}.tar"
                )
            else:
                timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
                backup_filename = (
                    f"backup_{timestamp}_{backup_id}.tar.gz"
                    if compression
                    else f"backup_{timestamp}_{backup_id}.tar"
                )

            backup_path = safe_resolve_under(target_dir, backup_filename)

            # Tenant backups receive a dedicated key never shared across tenants.
            if tenant_id is not None:
                encryption_key = await self._get_or_create_tenant_key(tenant_id)
            else:
                encryption_key = await self.key_manager.retrieve_key("backup_key")
                if not encryption_key:
                    encryption_key = await self.key_manager.generate_key(
                        KeyType.BACKUP, algorithm="AES-256-GCM"
                    )

            # Create encrypted backup archive with embedded signed manifest
            await self._create_encrypted_backup_archive(
                vector_stores,
                backup_path,
                encryption_key,
                compression,
                backup_id=backup_id,
                tenant_id=tenant_id,
            )

            # Calculate statistics
            file_size = backup_path.stat().st_size

            # Record metadata
            b_type = backup_type.value if hasattr(backup_type, "value") else str(backup_type)
            await self._record_backup_metadata(
                backup_id,
                backup_path,
                encryption_key.key_id,
                vector_stores,
                file_size,
                backup_type=b_type,
                tenant_id=tenant_id,
            )

            # Verify backup
            if verify_after:
                verification_result = await self.verify_backup_integrity(
                    str(backup_path)
                )
                status = (
                    BackupStatus.VERIFIED
                    if verification_result.is_valid
                    else BackupStatus.FAILED
                )
            else:
                status = BackupStatus.COMPLETED

            return BackupResult(
                backup_id=backup_id,
                backup_path=str(backup_path),
                status=status,
                created_at=datetime.now(),
                file_size=file_size,
                compression_ratio=0.75,  # Estimate
                encryption_key_id=encryption_key.key_id,
                vector_stores_backed_up=[
                    store.get_store_type() for store in vector_stores
                ],
            )

        except Exception as e:
            logger.error(f"Backup creation failed: {e}")
            return BackupResult(
                backup_id=backup_id,
                backup_path="",
                status=BackupStatus.FAILED,
                created_at=datetime.now(),
                file_size=0,
                compression_ratio=0.0,
                encryption_key_id="",
                vector_stores_backed_up=[],
                errors=[str(e)],
            )

    async def _get_or_create_tenant_key(self, tenant_id: str) -> Any:
        """Return an existing active backup key for ``tenant_id`` or create a new one."""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                SELECT encryption_key_id FROM backup_metadata
                WHERE tenant_id = ?
                ORDER BY created_at DESC LIMIT 1
                """,
                (tenant_id,),
            )
            row = cursor.fetchone()
        if row and row[0]:
            existing = await self.key_manager.retrieve_key(row[0])
            if existing is not None:
                return existing
        return await self.key_manager.generate_key(
            KeyType.BACKUP, algorithm="AES-256-GCM"
        )

    async def restore_from_backup(
        self,
        backup_path: str,
        target_stores: list[Any] | None = None,
        verify_before: bool = True,
        tenant_id: str | None = None,
    ) -> RestoreResult:
        """
        Restore vector stores from encrypted backup with strict tenant & integrity checks.
        """
        start_time = time.time()
        restore_id = self._generate_restore_id()

        try:
            if not target_stores:
                raise ValueError("Restore requires explicit destination stores")
            store_types = [store.get_store_type() for store in target_stores]
            if len(store_types) != len(set(store_types)):
                raise ValueError("Restore requires unique destination backend types")
            if tenant_id is not None:
                validate_tenant_id(tenant_id)

            backup_file = Path(backup_path)
            if not backup_file.exists():
                raise FileNotFoundError(f"Backup file not found: {backup_path}")

            # Verify backup if requested
            if verify_before:
                verification_result = await self.verify_backup_integrity(backup_path)
                if not verification_result.is_valid:
                    raise ValueError(
                        f"Backup verification failed: {verification_result.errors}"
                    )

            # Exact metadata lookup (path-resolved or exact filename, never substring LIKE)
            backup_metadata = await self._get_backup_metadata(str(backup_file))
            if not backup_metadata:
                raise ValueError("Backup metadata not found")

            expected_tenant = backup_metadata.get("tenant_id")
            if expected_tenant != tenant_id:
                raise ValueError(
                    "Backup tenant mismatch: refusing cross-tenant restore"
                )

            # Get encryption key
            encryption_key = await self.key_manager.retrieve_key(
                backup_metadata["encryption_key_id"]
            )
            if not encryption_key:
                raise ValueError(
                    f"Encryption key not found: {backup_metadata['encryption_key_id']}"
                )

            # Restore from backup
            restored_stores, restored_documents = await self._restore_from_archive_with_counts(
                backup_file,
                encryption_key,
                target_stores,
                expected_backup_id=backup_metadata.get("backup_id"),
                expected_tenant_id=expected_tenant,
            )

            restore_time = time.time() - start_time

            # Log restoration
            await self._log_restore_operation(
                restore_id,
                backup_path,
                restored_stores,
                restore_time,
                backup_id=backup_metadata.get("backup_id", ""),
                tenant_id=tenant_id,
            )

            return RestoreResult(
                restore_id=restore_id,
                status="completed",
                restored_stores=restored_stores,
                restored_documents=restored_documents,
                restore_time=restore_time,
            )

        except Exception as e:
            logger.error(f"Restore operation failed: {e}")
            return RestoreResult(
                restore_id=restore_id,
                status="failed",
                restored_stores=[],
                restored_documents=0,
                restore_time=time.time() - start_time,
                errors=[str(e)],
            )

    async def verify_backup_integrity(self, backup_path: str) -> VerificationResult:
        """
        Verify backup integrity and authenticity

        Args:
            backup_path: Path to backup file

        Returns:
            Verification result with detailed status
        """
        try:
            if not backup_path:
                return VerificationResult(
                    is_valid=False,
                    checksum_match=False,
                    signature_valid=False,
                    corruption_check=False,
                    errors=["Backup path is empty"],
                )
            backup_file = Path(backup_path)
            if not backup_file.exists() or not backup_file.is_file():
                return VerificationResult(
                    is_valid=False,
                    checksum_match=False,
                    signature_valid=False,
                    corruption_check=False,
                    errors=["Backup file not found"],
                )

            # Calculate checksum
            calculated_checksum = await self._calculate_file_checksum(backup_file)

            # Get stored checksum from metadata
            backup_metadata = await self._get_backup_metadata(backup_file.name)
            stored_checksum = (
                backup_metadata.get("checksum") if backup_metadata else None
            )

            # Verify checksum
            checksum_match = calculated_checksum == stored_checksum

            # Check for corruption (basic file structure check)
            corruption_check = await self._check_backup_corruption(backup_file)

            # Signature verification using encryption manager
            signature_valid = await self._verify_backup_signature(backup_file)

            is_valid = checksum_match and corruption_check and signature_valid

            return VerificationResult(
                is_valid=is_valid,
                checksum_match=checksum_match,
                signature_valid=signature_valid,
                corruption_check=corruption_check,
                errors=[] if is_valid else ["Backup verification failed"],
            )

        except Exception as e:
            logger.error(f"Backup verification failed: {e}")
            return VerificationResult(
                is_valid=False,
                checksum_match=False,
                signature_valid=False,
                corruption_check=False,
                errors=[str(e)],
            )

    async def list_backups(
        self, limit: int = 50, tenant_id: str | None = None
    ) -> list[dict[str, Any]]:
        """List available backups, optionally filtered to a single ``tenant_id``."""
        if tenant_id is not None:
            validate_tenant_id(tenant_id)
        with self._get_connection() as conn:
            cursor = conn.cursor()
            if tenant_id is not None:
                cursor.execute(
                    """
                    SELECT * FROM backup_metadata
                    WHERE tenant_id = ?
                    ORDER BY created_at DESC
                    LIMIT ?
                """,
                    (tenant_id, limit),
                )
            else:
                cursor.execute(
                    """
                    SELECT * FROM backup_metadata
                    ORDER BY created_at DESC
                    LIMIT ?
                """,
                    (limit,),
                )

            rows = cursor.fetchall()
            columns = [description[0] for description in cursor.description]

            backups = []
            for row in rows:
                backup_dict = dict(zip(columns, row, strict=False))
                # Add file existence check
                backup_path = Path(backup_dict["backup_path"])
                backup_dict["file_exists"] = backup_path.exists()
                backup_dict["file_size"] = (
                    backup_path.stat().st_size if backup_path.exists() else 0
                )
                backups.append(backup_dict)

            return backups

    async def delete_backup(self, backup_id: str) -> bool:
        """
        Delete backup and its metadata

        Args:
            backup_id: Backup identifier

        Returns:
            True if successful, False otherwise
        """
        try:
            # Get backup metadata
            backup_metadata = await self._get_backup_metadata_by_id(backup_id)
            if not backup_metadata:
                return False

            # Delete backup file
            backup_path = Path(backup_metadata["backup_path"])
            if backup_path.exists():
                backup_path.unlink()

            # Delete metadata
            with self._get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute(
                    "DELETE FROM backup_metadata WHERE backup_id = ?", (backup_id,)
                )
                conn.commit()

            logger.info(f"Backup {backup_id} deleted successfully")
            return True

        except Exception as e:
            logger.error(f"Failed to delete backup {backup_id}: {e}")
            return False

    async def _create_encrypted_backup_archive(
        self,
        vector_stores: list[Any],
        backup_path: Path,
        encryption_key: Any,
        compression: bool,
        *,
        backup_id: str = "",
        tenant_id: str | None = None,
    ) -> None:
        """Create encrypted backup archive"""
        temp_backup_dir = self.temp_dir / f"backup_{uuid.uuid4().hex}"
        temp_backup_dir.mkdir(parents=True, exist_ok=True)

        try:
            document_counts: dict[str, int] = {}
            # Export data from each vector store
            for store in vector_stores:
                store_type = store.get_store_type()
                store_backup_dir = safe_resolve_under(temp_backup_dir, store_type)
                store_backup_dir.mkdir(exist_ok=True)

                # Export documents
                documents = await store.get_all_documents()
                documents_file = store_backup_dir / "documents.json"

                with open(documents_file, "w", encoding="utf-8") as f:
                    json.dump([doc.to_dict() for doc in documents], f, indent=2)

                document_counts[store_type] = len(documents)
                # Export metadata
                metadata = {
                    "store_type": store_type,
                    "document_count": len(documents),
                    "tenant_id": tenant_id,
                    "exported_at": datetime.now().isoformat(),
                }

                metadata_file = store_backup_dir / "metadata.json"
                with open(metadata_file, "w", encoding="utf-8") as f:
                    json.dump(metadata, f, indent=2)

            manifest = {
                "backup_id": backup_id,
                "tenant_id": tenant_id,
                "encryption_key_id": getattr(encryption_key, "key_id", ""),
                "vector_stores": list(document_counts.keys()),
                "document_counts": document_counts,
                "created_at": datetime.now().isoformat(),
            }
            manifest_file = temp_backup_dir / "manifest.json"
            with open(manifest_file, "w", encoding="utf-8") as f:
                json.dump(manifest, f, indent=2)

            # Create archive
            mode = "w:gz" if compression else "w"
            with tarfile.open(backup_path, mode) as tar:
                tar.add(temp_backup_dir, arcname="backup")

            # Encrypt the archive
            await self._encrypt_backup_file(backup_path, encryption_key)

        finally:
            # Cleanup temp directory
            if temp_backup_dir.exists():
                shutil.rmtree(temp_backup_dir)

    async def _restore_from_archive(
        self,
        backup_file: Path,
        encryption_key: Any,
        target_stores: list[Any] | None,
    ) -> list[str]:
        """Restore from backup archive (backward-compatible wrapper)."""
        stores, _count = await self._restore_from_archive_with_counts(
            backup_file, encryption_key, target_stores
        )
        return stores

    async def _restore_from_archive_with_counts(
        self,
        backup_file: Path,
        encryption_key: Any,
        target_stores: list[Any] | None,
        *,
        expected_backup_id: str | None = None,
        expected_tenant_id: str | None = None,
    ) -> tuple[list[str], int]:
        """Restore from backup archive with manifest validation and document counts."""
        # Decrypt backup file (always enforces HMAC signature before decrypting)
        decrypted_backup = await self._decrypt_backup_file(backup_file, encryption_key)

        temp_restore_dir = self.temp_dir / f"restore_{uuid.uuid4().hex}"
        temp_restore_dir.mkdir(parents=True, exist_ok=True)

        try:
            # Extract only validated regular files/directories. Links, devices,
            # absolute paths and traversal components fail closed.
            with tarfile.open(decrypted_backup, "r:*") as tar:
                _extract_tar_safely(tar, temp_restore_dir)

            restored_stores: list[str] = []
            restored_documents = 0
            backup_dir = temp_restore_dir / "backup"

            manifest_path = backup_dir / "manifest.json"
            if not manifest_path.is_file():
                raise ValueError("Backup manifest missing")
            with open(manifest_path, encoding="utf-8") as f:
                manifest = json.load(f)
            if (
                expected_tenant_id is not None
                and manifest.get("tenant_id") != expected_tenant_id
            ) or (
                manifest.get("tenant_id") is not None
                and expected_tenant_id != manifest.get("tenant_id")
            ):
                raise ValueError(
                    "Backup manifest tenant mismatch: refusing cross-tenant restore"
                )
            if (
                expected_backup_id
                and manifest.get("backup_id")
                and manifest.get("backup_id") != expected_backup_id
            ):
                raise ValueError("Backup manifest ID mismatch")

            expected_types = manifest.get("vector_stores")
            counts = manifest.get("document_counts")
            targets = {
                store.get_store_type(): store for store in (target_stores or [])
            }
            if (
                not isinstance(expected_types, list)
                or not expected_types
                or len(expected_types) != len(set(expected_types))
                or not isinstance(counts, dict)
                or set(counts) != set(expected_types)
                or set(targets) != set(expected_types)
                or len(targets) != len(target_stores or [])
            ):
                raise ValueError("Backup and destination backend sets differ")
            actual_types = {entry.name for entry in backup_dir.iterdir() if entry.is_dir()}
            if actual_types != set(expected_types):
                raise ValueError("Backup store directories do not match manifest")
            # Validate every document payload before mutating any store.
            from ragbot.rag.store.base import VectorDocument

            batches: dict[str, list[VectorDocument]] = {}
            for store_type in expected_types:
                store_dir = safe_resolve_under(backup_dir, store_type)
                with (store_dir / "documents.json").open(encoding="utf-8") as handle:
                    payload = json.load(handle)
                if (
                    not isinstance(payload, list)
                    or type(counts[store_type]) is not int
                    or counts[store_type] != len(payload)
                ):
                    raise ValueError("Backup document count mismatch")
                documents = [VectorDocument.from_dict(item) for item in payload]
                if len({document.id for document in documents}) != len(documents):
                    raise ValueError("Duplicate document IDs in backup")
                batches[store_type] = documents

            for store_type, documents in batches.items():
                await targets[store_type].add_documents(documents)
                restored_stores.append(store_type)
                restored_documents += len(documents)

            return restored_stores, restored_documents

        finally:
            if temp_restore_dir.exists():
                shutil.rmtree(temp_restore_dir)
            if decrypted_backup.exists():
                decrypted_backup.unlink()

    async def _encrypt_backup_file(self, backup_path: Path, encryption_key: Any) -> None:
        """Encrypt backup file and append HMAC signature"""
        import hmac

        # Read backup file
        with open(backup_path, "rb") as f:
            backup_data = f.read()

        # Encrypt data
        encrypted_data = await self.encryption_manager._encrypt_data(
            backup_data, encryption_key
        )
        if encrypted_data.get("iv") and encrypted_data.get("tag"):
            payload = encrypted_data["iv"] + encrypted_data["tag"] + encrypted_data["data"]
        else:
            payload = encrypted_data["data"]

        # Append HMAC signature (32 bytes)
        signature = hmac.new(encryption_key.key_data, payload, hashlib.sha256).digest()

        # Write encrypted backup + signature
        encrypted_backup_path = backup_path.with_suffix(".encrypted")
        with open(encrypted_backup_path, "wb") as f:
            f.write(payload + signature)

        # Replace original with encrypted version
        backup_path.unlink()
        encrypted_backup_path.rename(backup_path)

    async def _decrypt_backup_file(
        self, backup_path: Path, encryption_key: Any
    ) -> Path:
        """Verify HMAC signature unconditionally and decrypt backup file."""
        with open(backup_path, "rb") as f:
            full_data = f.read()

        if len(full_data) <= 32:
            raise ValueError("Backup file is corrupted or missing HMAC signature")

        payload = full_data[:-32]
        signature = full_data[-32:]
        expected_mac = hmac.new(
            encryption_key.key_data, payload, hashlib.sha256
        ).digest()
        if not hmac.compare_digest(expected_mac, signature):
            raise ValueError("Backup HMAC verification failed")

        # Decrypt data
        is_aes_gcm = (
            getattr(encryption_key, "algorithm", None) == EncryptionAlgorithm.AES_256_GCM
            or getattr(getattr(encryption_key, "algorithm", None), "value", None) == "aes_256_gcm"
        )
        if is_aes_gcm and len(payload) >= 28:
            iv = payload[:12]
            tag = payload[12:28]
            ciphertext = payload[28:]
            decrypted_data = await self.encryption_manager._decrypt_data(
                ciphertext, encryption_key, iv=iv, tag=tag
            )
        else:
            decrypted_data = await self.encryption_manager._decrypt_data(
                payload, encryption_key
            )

        # Write decrypted backup to unique temp filename
        decrypted_backup_path = (
            self.temp_dir / f"decrypted_{uuid.uuid4().hex}_{backup_path.name}"
        )
        with open(decrypted_backup_path, "wb") as f:
            f.write(decrypted_data)

        return decrypted_backup_path

    async def _calculate_file_checksum(self, file_path: Path) -> str:
        """Calculate SHA-256 checksum of file"""
        sha256_hash = hashlib.sha256()
        with open(file_path, "rb") as f:
            for chunk in iter(lambda: f.read(4096), b""):
                sha256_hash.update(chunk)
        return sha256_hash.hexdigest()

    async def _check_backup_corruption(self, backup_path: Path) -> bool:
        """Check for backup file corruption"""
        try:
            if not backup_path.exists():
                return False
            return backup_path.stat().st_size >= 32
        except Exception:
            return False

    def _generate_backup_id(self) -> str:
        """Generate unique backup identifier"""
        timestamp = str(int(time.time()))
        random_bytes = os.urandom(4)
        return hashlib.sha256(timestamp.encode() + random_bytes).hexdigest()[:12]

    def _generate_restore_id(self) -> str:
        """Generate unique restore identifier"""
        timestamp = str(int(time.time()))
        random_bytes = os.urandom(4)
        return hashlib.sha256(timestamp.encode() + random_bytes).hexdigest()[:12]

    def _initialize_metadata_db(self) -> None:
        """Initialize backup metadata database"""
        with self._get_connection() as conn:
            cursor = conn.cursor()

            # Backup metadata table
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS backup_metadata (
                    backup_id TEXT PRIMARY KEY,
                    backup_name TEXT,
                    backup_path TEXT NOT NULL,
                    backup_type TEXT NOT NULL,
                    encryption_key_id TEXT NOT NULL,
                    file_size INTEGER,
                    checksum TEXT,
                    compression_ratio REAL,
                    vector_stores TEXT,
                    tenant_id TEXT,
                    created_at TEXT NOT NULL,
                    status TEXT DEFAULT 'completed'
                )
            """)

            # Restore operations table
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS restore_operations (
                    restore_id TEXT PRIMARY KEY,
                    backup_id TEXT NOT NULL,
                    backup_path TEXT NOT NULL,
                    restored_stores TEXT,
                    restore_time REAL,
                    tenant_id TEXT,
                    created_at TEXT NOT NULL,
                    status TEXT DEFAULT 'completed'
                )
            """)

            for table_name in ("backup_metadata", "restore_operations"):
                cursor.execute(f"PRAGMA table_info({table_name})")
                cols = {row[1] for row in cursor.fetchall()}
                if "tenant_id" not in cols:
                    cursor.execute(f"ALTER TABLE {table_name} ADD COLUMN tenant_id TEXT")

            conn.commit()

    async def _record_backup_metadata(
        self,
        backup_id: str,
        backup_path: Path,
        encryption_key_id: str,
        vector_stores: list[Any],
        file_size: int,
        backup_type: str = "full",
        tenant_id: str | None = None,
    ) -> None:
        """Record backup metadata in database"""
        # Calculate checksum
        checksum = await self._calculate_file_checksum(backup_path)

        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                INSERT INTO backup_metadata (
                    backup_id, backup_path, backup_type, encryption_key_id, file_size,
                    checksum, vector_stores, tenant_id, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
                (
                    backup_id,
                    str(backup_path),
                    backup_type,
                    encryption_key_id,
                    file_size,
                    checksum,
                    json.dumps([store.get_store_type() for store in vector_stores]),
                    tenant_id,
                    datetime.now().isoformat(),
                ),
            )
            conn.commit()

    async def _get_backup_metadata(
        self, backup_filename_or_path: str
    ) -> dict[str, Any] | None:
        """Get backup metadata by exact resolved path or exact filename."""
        target = Path(backup_filename_or_path)
        target_name = target.name
        target_resolved = (
            str(target.resolve()) if target.exists() else str(target)
        )
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                SELECT * FROM backup_metadata
                WHERE backup_path = ? OR backup_path = ?
                ORDER BY created_at DESC LIMIT 1
                """,
                (str(target), target_resolved),
            )
            row = cursor.fetchone()
            columns = [description[0] for description in cursor.description]
            if row:
                return dict(zip(columns, row, strict=False))

            # Fallback: exact basename match across recorded backups (avoids LIKE wildcard/suffix collision)
            cursor.execute("SELECT * FROM backup_metadata ORDER BY created_at DESC")
            for candidate_row in cursor.fetchall():
                record = dict(zip(columns, candidate_row, strict=False))
                if Path(record["backup_path"]).name == target_name:
                    return record
            return None

    async def _get_backup_metadata_by_id(
        self, backup_id: str
    ) -> dict[str, Any] | None:
        """Get backup metadata by ID"""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                SELECT * FROM backup_metadata WHERE backup_id = ?
            """,
                (backup_id,),
            )

            row = cursor.fetchone()
            if not row:
                return None

            columns = [description[0] for description in cursor.description]
            return dict(zip(columns, row, strict=False))

    async def _log_restore_operation(
        self,
        restore_id: str,
        backup_path: str,
        restored_stores: list[str],
        restore_time: float,
        backup_id: str = "",
        tenant_id: str | None = None,
    ) -> None:
        """Log restore operation in database"""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                INSERT INTO restore_operations (
                    restore_id, backup_id, backup_path, restored_stores,
                    restore_time, tenant_id, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
                (
                    restore_id,
                    backup_id,
                    backup_path,
                    json.dumps(restored_stores),
                    restore_time,
                    tenant_id,
                    datetime.now().isoformat(),
                ),
            )
            conn.commit()

    async def _verify_backup_signature(self, backup_file: Path) -> bool:
        """
        Verify backup signature using encryption manager.

        Args:
            backup_file: Path to backup file

        Returns:
            True if signature is valid, False otherwise
        """
        try:
            # Get backup metadata by full path first (exact match), then exact filename
            backup_metadata = await self._get_backup_metadata(str(backup_file))
            if not backup_metadata:
                logger.warning(f"No metadata found for backup {backup_file.name}")
                return False

            encryption_key_id = backup_metadata.get("encryption_key_id")
            if not encryption_key_id:
                logger.warning(
                    f"No encryption key ID found for backup {backup_file.name}"
                )
                return False

            # Retrieve encryption key
            encryption_key = await self.key_manager.retrieve_key(encryption_key_id)
            if not encryption_key:
                logger.error(f"Encryption key {encryption_key_id} not found")
                return False

            # Read backup file
            with open(backup_file, "rb") as f:
                backup_data = f.read()

            # Extract signature from backup data (last 32 bytes)
            if len(backup_data) < 32:
                logger.error("Backup file too small to contain signature")
                return False

            signature = backup_data[-32:]
            data_without_signature = backup_data[:-32]

            # Verify signature using encryption manager
            try:
                # Use encryption manager to verify signature
                verification_result = await self.encryption_manager.verify_signature(
                    data_without_signature, signature, encryption_key.key_data
                )
                return verification_result
            except Exception as e:
                logger.error(f"Signature verification failed: {e}")
                return False

        except Exception as e:
            logger.error(f"Error verifying backup signature: {e}")
            return False
