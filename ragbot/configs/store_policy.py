"""Backend support boundary for the Phase 7 release candidate."""

from typing import Literal

CHROMA_EXCLUDED_MESSAGE = (
    "Chroma is excluded from this release because no verified safe dependency "
    "path exists. Preserve existing Chroma data; do not switch or migrate it "
    "in place. Configure a separate supported FAISS or Qdrant dataset."
)


def reject_excluded_store(value: str) -> None:
    """Reject the historical Chroma aliases, even if installed manually."""
    if value.strip().lower() in {"chroma", "chromadb"}:
        raise ValueError(CHROMA_EXCLUDED_MESSAGE)


def require_supported_store(value: str) -> Literal["faiss", "qdrant"]:
    """Validate a configured built-in backend before any access or fallback."""
    reject_excluded_store(value)
    normalized = value.strip().lower()
    if normalized == "faiss":
        return "faiss"
    if normalized in {"qdrant", "qdrant_client"}:
        return "qdrant"
    raise ValueError(f"Unsupported store type: {value!r}; use faiss or qdrant")
