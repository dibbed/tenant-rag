"""Common runtime provider-vector validation."""

import math

from ragbot.rag.exceptions import EmbeddingError


def validate_embedding_batch(vectors: list[list[float]], expected: int) -> None:
    """Reject missing, misaligned, nonfinite or unusable provider vectors."""
    if not isinstance(vectors, list) or len(vectors) != expected or not vectors:
        raise EmbeddingError("Embedding response count mismatch")
    dimension = len(vectors[0]) if isinstance(vectors[0], list) else 0
    if not dimension:
        raise EmbeddingError("Embedding response dimension invalid")
    for vector in vectors:
        if not isinstance(vector, list) or len(vector) != dimension:
            raise EmbeddingError("Embedding response dimension mismatch")
        try:
            valid = all(type(x) in (float, int) and math.isfinite(x) for x in vector)
            nonzero = any(x != 0 for x in vector)
        except (TypeError, OverflowError):
            valid = nonzero = False
        if not valid or not nonzero:
            raise EmbeddingError("Embedding response contains invalid values")
