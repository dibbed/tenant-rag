"""
TenantRAG

Multi-Tenant Retrieval-Augmented Generation (RAG) Microservice
for SaaS Backends.
"""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING, Any

__version__ = "2.0.0b2"
__author__ = "TenantRAG Contributors"

if TYPE_CHECKING:
    from ragbot.rag import (
        AdvancedFilter,
        BaseVectorStore,
        CustomScorer,
        QueryAggregator,
        QueryOptimizer,
        VectorDocument,
        VectorStoreFactory,
    )
    from ragbot.security import EncryptionManager, KeyManager, SecureBackupManager

_LAZY_EXPORTS: dict[str, tuple[str, str]] = {
    "AdvancedFilter": ("ragbot.rag", "AdvancedFilter"),
    "BaseVectorStore": ("ragbot.rag", "BaseVectorStore"),
    "CustomScorer": ("ragbot.rag", "CustomScorer"),
    "QueryAggregator": ("ragbot.rag", "QueryAggregator"),
    "QueryOptimizer": ("ragbot.rag", "QueryOptimizer"),
    "VectorDocument": ("ragbot.rag", "VectorDocument"),
    "VectorStoreFactory": ("ragbot.rag", "VectorStoreFactory"),
    "EncryptionManager": ("ragbot.security", "EncryptionManager"),
    "KeyManager": ("ragbot.security", "KeyManager"),
    "SecureBackupManager": ("ragbot.security", "SecureBackupManager"),
}

__all__ = [
    "AdvancedFilter",
    "BaseVectorStore",
    "CustomScorer",
    # Security components
    "EncryptionManager",
    "KeyManager",
    # Query features
    "QueryAggregator",
    "QueryOptimizer",
    "SecureBackupManager",
    "VectorDocument",
    # Store components
    "VectorStoreFactory",
    "__author__",
    # Version info
    "__version__",
]


def __getattr__(name: str) -> Any:
    target = _LAZY_EXPORTS.get(name)
    if target is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    module_name, attr_name = target
    value = getattr(import_module(module_name), attr_name)
    globals()[name] = value
    return value
