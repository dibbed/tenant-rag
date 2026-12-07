"""Security and encryption components for RAG system."""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .encryption import (
        EncryptedDocument,
        EncryptionAlgorithm,
        EncryptionKey,
        EncryptionManager,
        EncryptionMode,
        KeyRotationResult,
    )
    from .key_manager import (
        KeyManager,
        KeyPolicy,
        KeyStatus,
        KeyType,
    )
    from .secure_backup import (
        BackupResult,
        BackupStatus,
        BackupType,
        RestoreResult,
        SecureBackupManager,
        VerificationResult,
    )

_LAZY_EXPORTS: dict[str, tuple[str, str]] = {
    "EncryptedDocument": ("ragbot.security.encryption", "EncryptedDocument"),
    "EncryptionAlgorithm": ("ragbot.security.encryption", "EncryptionAlgorithm"),
    "EncryptionKey": ("ragbot.security.encryption", "EncryptionKey"),
    "EncryptionManager": ("ragbot.security.encryption", "EncryptionManager"),
    "EncryptionMode": ("ragbot.security.encryption", "EncryptionMode"),
    "KeyRotationResult": ("ragbot.security.encryption", "KeyRotationResult"),
    "KeyManager": ("ragbot.security.key_manager", "KeyManager"),
    "KeyPolicy": ("ragbot.security.key_manager", "KeyPolicy"),
    "KeyStatus": ("ragbot.security.key_manager", "KeyStatus"),
    "KeyType": ("ragbot.security.key_manager", "KeyType"),
    "BackupResult": ("ragbot.security.secure_backup", "BackupResult"),
    "BackupStatus": ("ragbot.security.secure_backup", "BackupStatus"),
    "BackupType": ("ragbot.security.secure_backup", "BackupType"),
    "RestoreResult": ("ragbot.security.secure_backup", "RestoreResult"),
    "SecureBackupManager": ("ragbot.security.secure_backup", "SecureBackupManager"),
    "VerificationResult": ("ragbot.security.secure_backup", "VerificationResult"),
}

__all__ = [
    "BackupResult",
    "BackupStatus",
    "BackupType",
    "EncryptedDocument",
    "EncryptionAlgorithm",
    "EncryptionKey",
    # Encryption
    "EncryptionManager",
    "EncryptionMode",
    # Key Management
    "KeyManager",
    "KeyPolicy",
    "KeyRotationResult",
    "KeyStatus",
    "KeyType",
    "RestoreResult",
    # Secure Backup
    "SecureBackupManager",
    "VerificationResult",
]


def __getattr__(name: str) -> Any:
    target = _LAZY_EXPORTS.get(name)
    if target is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    module_name, attr_name = target
    value = getattr(import_module(module_name), attr_name)
    globals()[name] = value
    return value
