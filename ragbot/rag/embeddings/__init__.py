"""Embedding generation components."""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .base import BaseEmbedder, Embedder
    from .huggingface_embedder import HuggingFaceEmbedder
    from .openai_embedder import OpenAIEmbedder
    from .st_embedder import STEmbedder

_LAZY_EXPORTS: dict[str, tuple[str, str]] = {
    "BaseEmbedder": ("ragbot.rag.embeddings.base", "BaseEmbedder"),
    "Embedder": ("ragbot.rag.embeddings.base", "Embedder"),
    "HuggingFaceEmbedder": ("ragbot.rag.embeddings.huggingface_embedder", "HuggingFaceEmbedder"),
    "OpenAIEmbedder": ("ragbot.rag.embeddings.openai_embedder", "OpenAIEmbedder"),
    "STEmbedder": ("ragbot.rag.embeddings.st_embedder", "STEmbedder"),
}

__all__ = [
    "BaseEmbedder",
    "Embedder",
    "HuggingFaceEmbedder",
    "OpenAIEmbedder",
    "STEmbedder",
]


def __getattr__(name: str) -> Any:
    target = _LAZY_EXPORTS.get(name)
    if target is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    module_name, attr_name = target
    value = getattr(import_module(module_name), attr_name)
    globals()[name] = value
    return value
