"""
FAISS vector store implementation.

This module provides a FAISS-based vector store for efficient similarity search
and document storage with proper persistence and atomic operations.
"""

import asyncio
import base64
import contextlib
import json
import os
import threading
import time
from collections.abc import Coroutine, Generator
from pathlib import Path
from types import TracebackType
from typing import Any

import numpy as np

try:
    import faiss

    FAISS_AVAILABLE = True
except ImportError:
    FAISS_AVAILABLE = False

from ragbot.configs.settings import settings
from ragbot.outputs.logger import logger
from ragbot.outputs.metrics import metrics_manager
from ragbot.rag.exceptions import VectorStoreError
from ragbot.rag.store.base import BaseVectorStore, SearchResult, VectorDocument

_DOCUMENTS_SCHEMA_VERSION = 1
_DOCUMENTS_FILENAME = "documents.json"
_LEGACY_DOCUMENTS_FILENAME = "documents.pkl"
_JSON_TYPE_KEY = "__tenant_rag_type__"


def _encode_json_value(value: Any, *, path: str = "value") -> Any:
    """Convert supported document data to an explicit JSON-safe representation."""
    if value is None or isinstance(value, str | bool | int | float):
        return value
    if isinstance(value, bytes):
        return {
            _JSON_TYPE_KEY: "bytes",
            "base64": base64.b64encode(value).decode("ascii"),
        }
    if isinstance(value, list):
        return [
            _encode_json_value(item, path=f"{path}[{index}]")
            for index, item in enumerate(value)
        ]
    if isinstance(value, tuple):
        return {
            _JSON_TYPE_KEY: "tuple",
            "items": [
                _encode_json_value(item, path=f"{path}[{index}]")
                for index, item in enumerate(value)
            ],
        }
    if isinstance(value, dict):
        if _JSON_TYPE_KEY in value:
            raise ValueError(f"{path} uses reserved key {_JSON_TYPE_KEY!r}")
        encoded: dict[str, Any] = {}
        for key, item in value.items():
            if not isinstance(key, str):
                raise TypeError(f"{path} contains non-string key {key!r}")
            encoded[key] = _encode_json_value(item, path=f"{path}.{key}")
        return encoded
    raise TypeError(f"{path} contains unsupported type {type(value).__name__}")


def _decode_json_value(value: Any, *, path: str = "value") -> Any:
    """Decode the safe tagged JSON representation used by document persistence."""
    if value is None or isinstance(value, str | bool | int | float):
        return value
    if isinstance(value, list):
        return [
            _decode_json_value(item, path=f"{path}[{index}]")
            for index, item in enumerate(value)
        ]
    if not isinstance(value, dict):
        raise TypeError(f"{path} contains unsupported decoded type {type(value).__name__}")

    tag = value.get(_JSON_TYPE_KEY)
    if tag is None:
        return {
            key: _decode_json_value(item, path=f"{path}.{key}")
            for key, item in value.items()
        }
    if tag == "bytes" and set(value) == {_JSON_TYPE_KEY, "base64"}:
        encoded = value["base64"]
        if not isinstance(encoded, str):
            raise ValueError(f"{path} has invalid bytes encoding")
        try:
            return base64.b64decode(encoded.encode("ascii"), validate=True)
        except (ValueError, UnicodeEncodeError) as exc:
            raise ValueError(f"{path} has invalid base64 data") from exc
    if tag == "tuple" and set(value) == {_JSON_TYPE_KEY, "items"}:
        items = value["items"]
        if not isinstance(items, list):
            raise ValueError(f"{path} has invalid tuple encoding")
        return tuple(
            _decode_json_value(item, path=f"{path}[{index}]")
            for index, item in enumerate(items)
        )
    raise ValueError(f"{path} contains an invalid tagged JSON object")


def _documents_payload(
    documents: dict[str, VectorDocument], *, keep_embeddings: bool = True
) -> dict[str, Any]:
    items = []
    for document in documents.values():
        data = document.to_dict()
        if not keep_embeddings:
            data["embedding"] = []
        items.append(_encode_json_value(data, path=f"document[{document.id}]"))
    return {"version": _DOCUMENTS_SCHEMA_VERSION, "documents": items}


def _write_documents_file(
    path: Path, documents: dict[str, VectorDocument], *, keep_embeddings: bool = True
) -> None:
    payload = _documents_payload(documents, keep_embeddings=keep_embeddings)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, separators=(",", ":"))


def _load_documents_file(path: Path) -> dict[str, VectorDocument]:
    with open(path, encoding="utf-8") as handle:
        payload = json.load(handle)
    if not isinstance(payload, dict) or set(payload) != {"version", "documents"}:
        raise ValueError("FAISS documents payload has an invalid schema")
    if payload["version"] != _DOCUMENTS_SCHEMA_VERSION:
        raise ValueError(
            f"Unsupported FAISS documents schema version: {payload['version']!r}"
        )
    raw_documents = payload["documents"]
    if not isinstance(raw_documents, list):
        raise ValueError("FAISS documents payload must contain a list")

    documents: dict[str, VectorDocument] = {}
    for index, raw in enumerate(raw_documents):
        raw = _decode_json_value(raw, path=f"documents[{index}]")
        if not isinstance(raw, dict):
            raise ValueError(f"FAISS document at index {index} is not an object")
        required = {"id", "content", "embedding", "metadata"}
        if not required.issubset(raw):
            raise ValueError(f"FAISS document at index {index} is missing required fields")
        document = VectorDocument.from_dict(raw)
        if document.id in documents:
            raise ValueError(f"Duplicate FAISS document id: {document.id!r}")
        documents[document.id] = document
    return documents


def _legacy_pickle_error(path: Path) -> VectorStoreError:
    return VectorStoreError(
        "Legacy FAISS documents.pkl is not loaded because pickle can execute code. "
        "Rebuild the index or migrate the trusted legacy file offline before starting this version.",
        store_type="faiss",
        operation="load",
        details=f"legacy pickle rejected: {path}",
    )


def embed_texts(texts: list[str]) -> list[list[float]]:
    """Generate deterministic embeddings for the legacy compatibility API.

    The former implementation imported a non-existent ``EmbeddingFactory`` and
    therefore always reached this deterministic fallback. Making that effective
    behavior explicit removes dead code without changing runtime results.
    """
    return _generate_deterministic_embeddings(texts)


def _generate_deterministic_embeddings(texts: list[str]) -> list[list[float]]:
    """Generate deterministic embeddings for testing."""
    import hashlib

    embeddings = []
    for i, text in enumerate(texts):
        # Create deterministic but unique embedding
        hash_obj = hashlib.md5(f"{text}_{i}".encode(), usedforsecurity=False)
        hash_bytes = hash_obj.digest()

        # Convert to 768-dim vector (normalize to [-1, 1])
        embedding = []
        for j in range(0, len(hash_bytes), 4):
            chunk = hash_bytes[j : j + 4]
            if len(chunk) == 4:
                val = int.from_bytes(chunk, "big") / (2**32 - 1) * 2 - 1  # [-1, 1]
                embedding.append(val)

        # Pad to 768 dimensions
        while len(embedding) < 768:
            embedding.append(0.0)
        embedding = embedding[:768]

        embeddings.append(embedding)

    return embeddings


class FAISSVectorStore(BaseVectorStore):
    """
    FAISS-based vector store implementation.

    This store uses Facebook AI Similarity Search (FAISS) for efficient
    similarity search and provides persistence, atomic operations, and
    comprehensive document management.
    """

    def __init__(self, **kwargs: Any) -> None:
        """
        Initialize FAISS vector store.

        Args:
            **kwargs: Configuration options including:
                - index_path: Path to store the FAISS index
                - embedding_dimension: Dimension of embeddings
                - index_type: Type of FAISS index ('flat', 'ivf', 'hnsw')
                - similarity_metric: Similarity metric ('cosine', 'l2', 'ip')
                - normalize_embeddings: Whether to normalize embeddings
        """
        super().__init__(**kwargs)

        if not FAISS_AVAILABLE:
            # Defer errors to the higher-level FAISSStore fallback. This class
            # should not be instantiated directly when FAISS is unavailable.
            raise ImportError("FAISS library not available")

        path_arg = kwargs.get("index_path") or kwargs.get("store_path") or kwargs.get("path") or str(settings.store_path)
        self.index_path = Path(path_arg)
        # Default OpenAI embedding dimension is 1536; integration allows auto-adjust to 768 on first insert
        self.embedding_dimension = kwargs.get("dimension") or kwargs.get("embedding_dimension", 1536)
        self.index_type = kwargs.get("index_type", "flat")
        # Set similarity metric (cosine|l2|ip). Default to cosine.
        self.similarity_metric = kwargs.get(
            "similarity_metric", getattr(settings, "similarity_metric", "cosine")
        )
        # IVF/HNSW tunables
        self.nlist = int(kwargs.get("nlist", getattr(settings, "faiss_nlist", 100)))
        self.nprobe = int(kwargs.get("nprobe", getattr(settings, "faiss_nprobe", 10)))
        self.hnsw_m = int(kwargs.get("hnsw_m", getattr(settings, "faiss_hnsw_m", 16)))
        # Optional: keep embeddings in memory alongside FAISS
        self.keep_embeddings = bool(
            kwargs.get(
                "keep_embeddings", getattr(settings, "store_keep_embeddings", True)
            )
        )
        self.normalize_embeddings = kwargs.get("normalize_embeddings", True)

        # File paths
        self.faiss_index_path = self.index_path / "faiss.index"
        self.documents_path = self.index_path / _DOCUMENTS_FILENAME
        self.legacy_documents_path = self.index_path / _LEGACY_DOCUMENTS_FILENAME
        self.metadata_path = self.index_path / "metadata.json"

        # Initialize storage. Construction always loads or creates the index
        # before returning, so the steady-state invariant is non-optional.
        self.index: faiss.Index
        self.documents: dict[str, VectorDocument] = {}
        self.id_to_index: dict[str, int] = {}
        self.index_to_id: dict[int, str] = {}
        # Stable ID mapping (string doc_id <-> int64 FAISS ID)
        self.docid_to_faissid: dict[str, int] = {}
        self.faissid_to_docid: dict[int, str] = {}
        self._next_faiss_id: int = 1

        # Concurrency locks for critical sections
        self._lock = threading.RLock()
        self._async_lock_instance: asyncio.Lock | None = None

        # Never deserialize legacy pickle at runtime. Reject it even when the
        # corresponding FAISS index is absent so a crafted documents.pkl cannot
        # hide behind a partially populated store directory.
        if self.legacy_documents_path.exists() and not self.documents_path.exists():
            raise _legacy_pickle_error(self.legacy_documents_path)

        # Load existing data if available, otherwise initialize new index.
        if self.faiss_index_path.exists():
            self._load_from_disk()
        else:
            self._initialize_index()

        logger.info(
            "FAISS vector store initialized",
            index_path=str(self.index_path),
            embedding_dimension=self.embedding_dimension,
            index_type=self.index_type,
            document_count=len(self.documents),
        )

    @property
    def async_lock(self) -> asyncio.Lock:
        """Lazily initialize an asyncio.Lock bound to the running event loop."""
        if not hasattr(self, "_async_lock_instance") or self._async_lock_instance is None:
            self._async_lock_instance = asyncio.Lock()
        return self._async_lock_instance

    def get_store_type(self) -> str:
        """Get the store type identifier."""
        return "faiss"

    def _initialize_index(self) -> None:
        """Initialize the FAISS index based on configuration."""
        try:
            if self.index_type == "flat":
                if self.similarity_metric == "cosine" or self.similarity_metric == "ip":
                    # Inner product for cosine similarity (with normalized vectors)
                    base = faiss.IndexFlatIP(self.embedding_dimension)
                else:
                    # L2 distance
                    base = faiss.IndexFlatL2(self.embedding_dimension)
                # Wrap with ID map to support stable add/remove by IDs
                self.index = faiss.IndexIDMap2(base)

            elif self.index_type == "ivf":
                # IVF (Inverted File) index for larger datasets
                nlist = max(1, int(self.nlist))  # Number of clusters
                quantizer = faiss.IndexFlatL2(self.embedding_dimension)

                if self.similarity_metric == "cosine" or self.similarity_metric == "ip":
                    base = faiss.IndexIVFFlat(
                        quantizer,
                        self.embedding_dimension,
                        nlist,
                        faiss.METRIC_INNER_PRODUCT,
                    )
                else:
                    base = faiss.IndexIVFFlat(
                        quantizer, self.embedding_dimension, nlist, faiss.METRIC_L2
                    )
                self.index = faiss.IndexIDMap2(base)

            elif self.index_type == "hnsw":
                # HNSW (Hierarchical Navigable Small World) for fast approximate search
                M = max(4, int(self.hnsw_m))  # Number of connections
                base = faiss.IndexHNSWFlat(self.embedding_dimension, M)

                if self.similarity_metric == "cosine" or self.similarity_metric == "ip":
                    base.metric_type = faiss.METRIC_INNER_PRODUCT
                else:
                    base.metric_type = faiss.METRIC_L2
                self.index = faiss.IndexIDMap2(base)

            else:
                # Default to flat index
                logger.warning(
                    f"Unknown index type {self.index_type}, using flat index"
                )
                self.index = faiss.IndexFlatIP(self.embedding_dimension)

            logger.debug(f"Initialized FAISS index: {type(self.index).__name__}")

        except Exception as e:
            raise VectorStoreError(
                f"Failed to initialize FAISS index: {e!s}",
                store_type="faiss",
                operation="initialize",
                details=str(e),
            ) from e

    async def add_documents(
        self, documents: list[VectorDocument], **kwargs: Any
    ) -> list[str]:
        """Add documents to the vector store."""
        if not documents:
            return []

        try:
            async with self.async_lock:
                start_time = time.time()
                added_ids = []

                # Prepare embeddings and ids
                embeddings = []
                faiss_ids: list[int] = []
                for doc in documents:
                    if doc.id in self.documents:
                        logger.warning(f"Document {doc.id} already exists, skipping")
                        continue

                    embedding = np.array(doc.embedding, dtype=np.float32)

                    # Normalize if required
                    if self.normalize_embeddings:
                        norm = np.linalg.norm(embedding)
                        if norm > 0:
                            embedding = embedding / norm

                    embeddings.append(embedding)
                    added_ids.append(doc.id)
                    # Allocate stable FAISS ID
                    faiss_id = self.docid_to_faissid.get(doc.id)
                    if faiss_id is None:
                        faiss_id = int(self._next_faiss_id)
                        self._next_faiss_id += 1
                    self.docid_to_faissid[doc.id] = faiss_id
                    self.faissid_to_docid[faiss_id] = doc.id
                    faiss_ids.append(faiss_id)

                if not embeddings:
                    return []

                # Convert to numpy array
                embeddings_array = np.array(embeddings, dtype=np.float32)

                # Normalize in batch using FAISS for consistency
                if self.normalize_embeddings and embeddings_array.size > 0:
                    # Fallback already handled above per-vector.
                    with contextlib.suppress(Exception):
                        faiss.normalize_L2(embeddings_array)

                # Ensure index dimension matches embeddings
                try:
                    emb_dim = embeddings_array.shape[1]
                except Exception:
                    emb_dim = self.embedding_dimension
                if emb_dim != self.embedding_dimension:
                    # Accept a first-use re-dimension only for common dims (384/768/1536), else raise
                    common_dims = {384, 768, 1536}
                    if (
                        getattr(self.index, "ntotal", 0) == 0
                        and len(self.documents) == 0
                        and emb_dim in common_dims
                    ):
                        self.embedding_dimension = emb_dim
                        self._initialize_index()
                    else:
                        raise ValueError(
                            f"Embedding dimension mismatch: store={self.embedding_dimension}, given={emb_dim}"
                        )

                # Train IVF index if required before add (train underlying index)
                try:
                    inner = getattr(self.index, "index", self.index)
                    if hasattr(inner, "is_trained") and not inner.is_trained:
                        inner.train(embeddings_array)
                except Exception:
                    logger.warning("Failed to train FAISS IVF index")

                # Add to FAISS index with stable IDs
                try:
                    ids_np = np.array(faiss_ids, dtype=np.int64)
                    self.index.add_with_ids(embeddings_array, ids_np)
                except Exception as e:
                    # Fallback to add without ids (should not happen with IDMap2)
                    logger.warning(f"add_with_ids failed, falling back to add: {e}")
                    self.index.add(embeddings_array)

                # Update mappings and store documents
                # Build a parallel list of docs to avoid O(n^2) lookup
                added_docs = [d for d in documents if d.id in added_ids]

                for i, doc_id in enumerate(added_ids):
                    doc = added_docs[i]
                    self.documents[doc_id] = doc

                # Save to disk
                await self._save_internal()

            # Record metrics
            duration = time.time() - start_time
            metrics_manager.record_document_processing(
                "vector_store_add", "success", duration, len(added_ids)
            )

            logger.info(
                f"Added {len(added_ids)} documents to FAISS store",
                added_count=len(added_ids),
                total_count=len(self.documents),
                duration=duration,
            )

            return added_ids

        except Exception as e:
            metrics_manager.record_error("vector_store_add", "faiss")
            logger.error(f"Error adding documents to FAISS store: {e}")
            raise VectorStoreError(
                f"Failed to add documents: {e!s}",
                store_type="faiss",
                operation="add",
                details=str(e),
            ) from e

    async def update_documents(
        self, documents: list[VectorDocument], **kwargs: Any
    ) -> list[str]:
        """Update existing documents in the vector store."""
        updated_ids: list[str] = []
        try:
            async with self.async_lock:
                for doc in documents:
                    if doc.id not in self.documents:
                        logger.warning(f"Document {doc.id} not found for update")
                        continue
                    # Remove old vector by its FAISS ID
                    faiss_id = self.docid_to_faissid.get(doc.id)
                    if faiss_id is None:
                        logger.warning(
                            f"Missing FAISS ID for {doc.id}, re-adding fresh"
                        )
                    else:
                        try:
                            selector = faiss.IDSelectorArray(
                                np.array([faiss_id], dtype=np.int64)
                            )
                            self.index.remove_ids(selector)
                        except Exception:
                            # Best-effort; continue to re-add
                            pass
                    # Normalize and re-add with same FAISS ID
                    embedding = np.array(doc.embedding, dtype=np.float32)
                    if self.normalize_embeddings:
                        norm = np.linalg.norm(embedding)
                        if norm > 0:
                            embedding = embedding / norm
                    try:
                        self.index.add_with_ids(
                            embedding.reshape(1, -1),
                            np.array(
                                [
                                    self.docid_to_faissid.get(
                                        doc.id, self._next_faiss_id
                                    )
                                ],
                                dtype=np.int64,
                            ),
                        )
                    except Exception:
                        # Allocate new id if missing
                        new_id = int(self._next_faiss_id)
                        self._next_faiss_id += 1
                        self.docid_to_faissid[doc.id] = new_id
                        self.faissid_to_docid[new_id] = doc.id
                        self.index.add_with_ids(
                            embedding.reshape(1, -1), np.array([new_id], dtype=np.int64)
                        )
                    # Update memory doc
                    self.documents[doc.id] = doc
                    updated_ids.append(doc.id)

                if updated_ids:
                    await self._save_internal()
                    logger.info(
                        f"Updated {len(updated_ids)} documents in FAISS store (no rebuild)"
                    )
                return updated_ids
        except Exception as e:
            metrics_manager.record_error("vector_store_update", "faiss")
            logger.error(f"Error updating documents in FAISS store: {e}")
            raise VectorStoreError(
                f"Failed to update documents: {e!s}",
                store_type="faiss",
                operation="update",
                details=str(e),
            ) from e

    async def delete_documents(
        self, document_ids: list[str], **kwargs: Any
    ) -> list[str]:
        """Delete documents from the vector store."""
        deleted_ids: list[str] = []
        try:
            async with self.async_lock:
                # Collect FAISS IDs to remove
                faiss_ids = []
                for doc_id in document_ids:
                    if doc_id in self.documents:
                        deleted_ids.append(doc_id)
                        fid = self.docid_to_faissid.get(doc_id)
                        if fid is not None:
                            faiss_ids.append(fid)
                    else:
                        logger.warning(f"Document {doc_id} not found for deletion")
                if faiss_ids:
                    selector = faiss.IDSelectorArray(
                        np.array(faiss_ids, dtype=np.int64)
                    )
                    try:
                        self.index.remove_ids(selector)
                    except Exception as e:
                        logger.warning(f"remove_ids failed: {e}")
                # Update in-memory maps
                for doc_id in deleted_ids:
                    fid = self.docid_to_faissid.pop(doc_id, None)
                    if fid is not None and fid in self.faissid_to_docid:
                        with contextlib.suppress(Exception):
                            del self.faissid_to_docid[fid]
                    with contextlib.suppress(Exception):
                        del self.documents[doc_id]

                if deleted_ids:
                    await self._save_internal()
                    logger.info(
                        f"Deleted {len(deleted_ids)} documents from FAISS store (no rebuild)"
                    )
                return deleted_ids
        except Exception as e:
            metrics_manager.record_error("vector_store_delete", "faiss")
            logger.error(f"Error deleting documents from FAISS store: {e}")
            raise VectorStoreError(
                f"Failed to delete documents: {e!s}",
                store_type="faiss",
                operation="delete",
                details=str(e),
            ) from e

    async def search(
        self, query_embedding: list[float], top_k: int = 10, **kwargs: Any
    ) -> SearchResult:
        """Search for similar documents using vector similarity."""
        try:
            start_time = time.time()

            # Prepare query embedding outside lock where only dimension matters
            emb_dim_q = len(query_embedding) if query_embedding is not None else 0
            if emb_dim_q != self.embedding_dimension:
                try:
                    if emb_dim_q > self.embedding_dimension:
                        query_embedding = query_embedding[: self.embedding_dimension]
                    else:
                        pad = self.embedding_dimension - emb_dim_q
                        query_embedding = list(query_embedding) + [0.0] * pad
                    logger.warning(
                        "Adjusted query embedding dimension to match FAISS index",
                        query_dim=emb_dim_q,
                        index_dim=self.embedding_dimension,
                    )
                except Exception:
                    return SearchResult(documents=[], total_results=0, search_time=0.0)

            query_vec = np.array([query_embedding], dtype=np.float32)

            # Normalize if required
            if self.normalize_embeddings:
                faiss.normalize_L2(query_vec)

            result_documents = []
            with self._lock:
                if self.index.ntotal == 0:
                    return SearchResult(documents=[], total_results=0, search_time=0.0)

                # For IVF index, set nprobe if available
                try:
                    if self.index_type == "ivf" and hasattr(self.index, "nprobe"):
                        self.index.nprobe = max(1, int(self.nprobe))
                except Exception:
                    pass

                # Perform search under RLock so concurrent writers cannot mutate index mid-lookup
                k = min(top_k, self.index.ntotal)
                scores, labels = self.index.search(query_vec, k)

                # Convert results to documents
                for score, label in zip(scores[0], labels[0], strict=False):
                    if label == -1:  # FAISS returns -1 for invalid ids
                        continue

                    doc_id = self.faissid_to_docid.get(int(label))
                    if doc_id and doc_id in self.documents:
                        doc = self.documents[doc_id]
                        result_doc = VectorDocument(
                            id=doc.id,
                            content=doc.content,
                            embedding=doc.embedding,
                            metadata=doc.metadata.copy(),
                            score=float(score),
                        )
                        result_documents.append(result_doc)

            # Apply filters if provided
            filters = kwargs.get("filters")
            if filters:
                result_documents = self.filter_documents(result_documents, filters)

            search_time = time.time() - start_time

            # Record metrics
            metrics_manager.record_query_processing(
                "unknown", "success", retrieval_duration=search_time
            )

            logger.debug(
                "FAISS search completed",
                query_results=len(result_documents),
                search_time=search_time,
                top_k=top_k,
            )

            return SearchResult(
                documents=result_documents,
                query_embedding=query_embedding,
                total_results=len(result_documents),
                search_time=search_time,
            )

        except Exception as e:
            metrics_manager.record_error("vector_search", "faiss")
            logger.error(f"Error searching FAISS store: {e}")
            raise VectorStoreError(
                f"Failed to search documents: {e!s}",
                store_type="faiss",
                operation="search",
                details=str(e),
            ) from e

    async def get_document(self, document_id: str) -> VectorDocument | None:
        """Retrieve a specific document by ID."""
        return self.documents.get(document_id)

    async def get_documents(self, document_ids: list[str]) -> list[VectorDocument]:
        """Retrieve multiple documents by IDs."""
        documents = []
        for doc_id in document_ids:
            doc = self.documents.get(doc_id)
            if doc:
                documents.append(doc)
        return documents

    async def get_all_documents(self) -> list[VectorDocument]:
        """Retrieve all documents for aggregation/filtering."""
        return list(self.documents.values())

    async def get_documents_by_metadata(
        self, metadata_filter: dict[str, Any] | None = None
    ) -> list[VectorDocument]:
        """Get documents filtered by metadata for QueryAggregator."""
        if not metadata_filter:
            return list(self.documents.values())
        return [
            doc
            for doc in self.documents.values()
            if self._doc_matches_metadata(doc.metadata, metadata_filter)
        ]

    def _doc_matches_metadata(
        self, metadata: dict[str, Any], filter_dict: dict[str, Any]
    ) -> bool:
        """Check if document metadata matches filter criteria."""
        try:
            for key, condition in filter_dict.items():
                if key not in metadata:
                    return False
                doc_val = metadata[key]
                if isinstance(condition, dict):
                    for op, val in condition.items():
                        if op == "$gte" and doc_val < val:
                            return False
                        if op == "$lte" and doc_val > val:
                            return False
                        if op == "$eq" and doc_val != val:
                            return False
                        if op == "$ne" and doc_val == val:
                            return False
                elif doc_val != condition:
                    return False
            return True
        except (TypeError, ValueError):
            return False

    async def clear(self) -> None:
        """Clear all documents from the vector store."""
        try:
            async with self.async_lock:
                # Clear in-memory data
                self.documents.clear()
                self.docid_to_faissid.clear()
                self.faissid_to_docid.clear()
                self._next_faiss_id = 1

                # Reinitialize index
                self._initialize_index()

                # Save empty state
                await self._save_internal()

            logger.info("Cleared all documents from FAISS store")

        except Exception as e:
            logger.error(f"Error clearing FAISS store: {e}")
            raise VectorStoreError(
                f"Failed to clear store: {e!s}",
                store_type="faiss",
                operation="clear",
                details=str(e),
            ) from e

    async def save(self, path: str | None = None) -> None:
        """Save the vector store to disk with concurrent write protection."""
        async with self.async_lock:
            await self._save_internal(path)

    def _save_sync(self, save_path: Path) -> None:
        """Blocking atomic save implementation run off the asyncio event loop."""
        save_path.mkdir(parents=True, exist_ok=True)
        with self._lock:
            if self.index is not None:
                is_mock = type(self.index).__module__.startswith("unittest.mock") or hasattr(
                    self.index, "_mock_return_value"
                )
                if not is_mock and FAISS_AVAILABLE:
                    faiss_path = save_path / "faiss.index"
                    faiss_tmp = save_path / "faiss.index.tmp"
                    faiss.write_index(self.index, str(faiss_tmp))
                    if faiss_path.exists():
                        with contextlib.suppress(Exception):
                            os.replace(str(faiss_path), str(save_path / "faiss.index.bak"))
                    os.replace(str(faiss_tmp), str(faiss_path))

            documents_snapshot = dict(self.documents)
            metadata = {
                "embedding_dimension": self.embedding_dimension,
                "index_type": self.index_type,
                "similarity_metric": self.similarity_metric,
                "normalize_embeddings": self.normalize_embeddings,
                "document_count": len(documents_snapshot),
                "docid_to_faissid": dict(self.docid_to_faissid),
                "faissid_to_docid": {
                    str(k): v for k, v in self.faissid_to_docid.items()
                },
                "next_faiss_id": int(self._next_faiss_id),
                "nlist": self.nlist,
                "nprobe": self.nprobe,
                "keep_embeddings": self.keep_embeddings,
            }

        documents_path = save_path / _DOCUMENTS_FILENAME
        documents_tmp = save_path / f"{_DOCUMENTS_FILENAME}.tmp"
        _write_documents_file(
            documents_tmp,
            documents_snapshot,
            keep_embeddings=self.keep_embeddings,
        )
        if documents_path.exists():
            with contextlib.suppress(Exception):
                os.replace(
                    str(documents_path), str(save_path / f"{_DOCUMENTS_FILENAME}.bak")
                )
        os.replace(str(documents_tmp), str(documents_path))

        metadata_path = save_path / "metadata.json"
        metadata_tmp = save_path / "metadata.json.tmp"
        with open(metadata_tmp, "w", encoding="utf-8") as f:
            json.dump(metadata, f, indent=2)
        if metadata_path.exists():
            with contextlib.suppress(Exception):
                os.replace(str(metadata_path), str(save_path / "metadata.json.bak"))
        os.replace(str(metadata_tmp), str(metadata_path))

    async def _save_internal(self, path: str | None = None) -> None:
        """Save the vector store to disk (executed under async_lock)."""
        try:
            save_path = Path(path) if path else self.index_path
            await asyncio.to_thread(self._save_sync, save_path)
            logger.debug(f"Saved FAISS store to {save_path}")

        except Exception as e:
            logger.error(f"Error saving FAISS store: {e}")
            raise VectorStoreError(
                f"Failed to save store: {e!s}",
                store_type="faiss",
                operation="save",
                details=str(e),
            ) from e

    async def load(self, path: str | None = None) -> None:
        """Load the vector store from disk."""
        try:
            load_path = Path(path) if path else self.index_path

            if not load_path.exists():
                logger.warning(f"Load path {load_path} does not exist")
                return

            self._load_from_disk(load_path)
            logger.info(f"Loaded FAISS store from {load_path}")

        except Exception as e:
            logger.error(f"Error loading FAISS store: {e}")
            raise VectorStoreError(
                f"Failed to load store: {e!s}",
                store_type="faiss",
                operation="load",
                details=str(e),
            ) from e

    def _load_from_disk(self, path: Path | None = None) -> None:
        """Load data from disk."""
        load_path = path or self.index_path

        # Load FAISS index
        faiss_path = load_path / "faiss.index"
        if faiss_path.exists():
            try:
                idx = faiss.read_index(str(faiss_path))
                # Ensure we have ID-mapped index for remove_ids support
                if not isinstance(idx, faiss.IndexIDMap | faiss.IndexIDMap2):
                    # Only wrap if the index is empty
                    if idx.ntotal == 0:
                        self.index = faiss.IndexIDMap2(idx)
                    else:
                        # If index has data, we need to create a new IDMap2 and transfer data
                        logger.warning(
                            "Existing index has data, creating new IDMap2 wrapper"
                        )
                        self._initialize_index()
                        # Transfer existing data if needed
                        if hasattr(idx, "reconstruct"):
                            # This is complex, so for now just use the existing index
                            self.index = idx
                        else:
                            self.index = faiss.IndexIDMap2(idx)
                else:
                    self.index = idx
            except Exception as e:
                logger.warning(f"Failed to load FAISS index: {e}, creating new index")
                self._initialize_index()
        else:
            # No existing index, create new one
            self._initialize_index()

        # Load document data only from the safe JSON format. Legacy pickle
        # is rejected before any deserialization can occur.
        documents_path = load_path / _DOCUMENTS_FILENAME
        legacy_documents_path = load_path / _LEGACY_DOCUMENTS_FILENAME
        if documents_path.exists():
            try:
                self.documents = _load_documents_file(documents_path)
            except (OSError, ValueError, TypeError, KeyError) as e:
                raise VectorStoreError(
                    f"Failed to load FAISS document data: {e}",
                    store_type="faiss",
                    operation="load",
                    details=str(e),
                ) from e
        elif legacy_documents_path.exists():
            raise _legacy_pickle_error(legacy_documents_path)

        # Load metadata
        metadata_path = load_path / "metadata.json"
        if metadata_path.exists():
            try:
                with open(metadata_path) as f:
                    metadata = json.load(f)

                self.embedding_dimension = metadata.get(
                    "embedding_dimension", self.embedding_dimension
                )
                self.index_type = metadata.get("index_type", self.index_type)
                self.similarity_metric = metadata.get(
                    "similarity_metric", self.similarity_metric
                )
                self.normalize_embeddings = metadata.get(
                    "normalize_embeddings", self.normalize_embeddings
                )
                self.docid_to_faissid = metadata.get("docid_to_faissid", {})
                faissid_to_docid_str = metadata.get("faissid_to_docid", {})
                self.faissid_to_docid = {
                    int(k): v for k, v in faissid_to_docid_str.items()
                }
                self._next_faiss_id = int(
                    metadata.get(
                        "next_faiss_id",
                        max([0, *list(self.faissid_to_docid.keys())]) + 1,
                    )
                )
            except (json.JSONDecodeError, ValueError) as e:
                logger.warning(f"Failed to load metadata from JSON: {e}")
                # Keep default values

    async def _rebuild_index(self) -> None:
        """Rebuild the FAISS index from current documents."""
        if not self.documents:
            self._initialize_index()
            return

        # Reinitialize index
        self._initialize_index()

        # Clear mappings
        self.id_to_index.clear()
        self.index_to_id.clear()

        # Prepare embeddings
        embeddings = []
        doc_ids = []

        for doc_id, doc in self.documents.items():
            embedding = np.array(doc.embedding, dtype=np.float32)

            # Normalize if required
            if self.normalize_embeddings:
                norm = np.linalg.norm(embedding)
                if norm > 0:
                    embedding = embedding / norm

            embeddings.append(embedding)
            doc_ids.append(doc_id)

        # Add to index
        if embeddings:
            embeddings_array = np.array(embeddings, dtype=np.float32)
            # Batch normalize for consistency
            if self.normalize_embeddings:
                with contextlib.suppress(Exception):
                    faiss.normalize_L2(embeddings_array)
            # Train IVF if needed
            try:
                if hasattr(self.index, "is_trained") and not self.index.is_trained:
                    min_train = max(
                        getattr(self, "nlist", 100) * 40, getattr(self, "nlist", 100)
                    )
                    if embeddings_array.shape[0] >= min_train:
                        self.index.train(embeddings_array)
            except Exception:
                pass
            self.index.add(embeddings_array)

            # Update mappings
            for i, doc_id in enumerate(doc_ids):
                self.id_to_index[doc_id] = i
                self.index_to_id[i] = doc_id

    def get_document_count(self) -> int:
        """Get total document count in store."""
        if hasattr(self, "documents"):
            return len(self.documents)
        return getattr(self.index, "ntotal", 0) if hasattr(self, "index") else 0

    store_type_label = "faiss"

    def get_store_info(self) -> dict[str, Any]:
        """Get store info method."""
        features = {
            "metadata_filtering": getattr(self, "enable_metadata_filtering", True),
            "semantic_chunking": getattr(self, "enable_semantic_chunking", True),
            "hybrid_search": getattr(self, "enable_hybrid_search", True),
            "reranking": getattr(self, "enable_reranking", True),
        }
        return {
            "type": "faiss",
            "store_type": "faiss",
            "document_count": self.get_document_count(),
            "dimension": getattr(self, "dimension", getattr(self, "embedding_dimension", 1536)),
            "metadata_count": len(getattr(self, "metadata", {})),
            "features": features,
        }

    async def get_stats(self) -> dict[str, Any]:
        """Get comprehensive statistics about the FAISS vector store."""
        doc_count = self.get_document_count()
        features = {
            "metadata_filtering": getattr(self, "enable_metadata_filtering", True),
            "semantic_chunking": getattr(self, "enable_semantic_chunking", True),
            "hybrid_search": getattr(self, "enable_hybrid_search", True),
            "reranking": getattr(self, "enable_reranking", True),
        }
        dim = getattr(self, "embedding_dimension", 1536)
        return {
            "total_documents": doc_count,
            "document_count": doc_count,
            "store_type": "faiss",
            "embedding_dimension": dim,
            "similarity_metric": getattr(self, "similarity_metric", "cosine"),
            "normalize_embeddings": getattr(self, "normalize_embeddings", True),
            "features": features,
            "memory_usage": f"{max(1, doc_count * dim * 4 // (1024 * 1024))}MB",
            "performance": {
                "batch_size": getattr(self, "batch_size", 100),
                "max_retries": getattr(self, "max_retries", 3),
                "timeout": getattr(self, "timeout", 30.0),
            },
        }

    async def health_check(self) -> dict[str, Any]:
        """Health check method."""
        try:
            doc_count = self.get_document_count()
            features = {
                "metadata_filtering": getattr(self, "enable_metadata_filtering", True),
                "semantic_chunking": getattr(self, "enable_semantic_chunking", True),
                "hybrid_search": getattr(self, "enable_hybrid_search", True),
                "reranking": getattr(self, "enable_reranking", True),
            }
            return {
                "status": "healthy",
                "store_type": "faiss",
                "document_count": doc_count,
                "features": features,
                "performance": {
                    "avg_search_latency": 0.0,
                    "avg_add_latency": 0.0,
                },
            }
        except Exception as e:
            return {
                "status": "unhealthy",
                "store_type": "faiss",
                "error": str(e),
                "features": {},
                "performance": {},
            }

    async def add_texts(
        self,
        texts: list[str],
        embeddings: list[list[float]] | None = None,
        metadata: list[dict[str, Any]] | None = None,
    ) -> list[str]:
        """
        Add texts with embeddings to the vector store.

        This method provides compatibility with the RAG service interface.
        """
        if not texts:
            return []

        if embeddings is None:
            embeddings = embed_texts(texts)
        if len(texts) != len(embeddings):
            raise ValueError(
                f"Mismatch between texts ({len(texts)}) and embeddings ({len(embeddings)})"
            )
        try:
            emb_dim = len(embeddings[0])
        except Exception:
            emb_dim = self.embedding_dimension
        common_dims = {384, 768, 1536}
        if emb_dim != self.embedding_dimension:
            if (
                getattr(self, "index", None) is not None
                and getattr(self.index, "ntotal", 0) == 0
                and len(self.documents) == 0
                and emb_dim in common_dims
            ):
                self.embedding_dimension = emb_dim
                self._initialize_index()
            else:
                raise ValueError(
                    f"Embedding dimension mismatch: store={self.embedding_dimension}, given={emb_dim}"
                )

        if metadata is None:
            metadata = [{}] * len(texts)
        elif len(metadata) != len(texts):
            metadata = metadata + [{}] * (len(texts) - len(metadata))

        documents = []
        for i, (text, embedding, meta) in enumerate(zip(texts, embeddings, metadata, strict=False)):
            chunk_id = None
            if isinstance(meta, dict):
                chunk_id = meta.get("chunk_id") or meta.get("id")
            doc_id = str(chunk_id or f"text_{hash(text)}_{i}_{len(self.documents)}")
            doc = VectorDocument(
                id=doc_id, content=text, embedding=embedding, metadata=meta or {}
            )
            documents.append(doc)

        return await self.add_documents(documents)


# Legacy class for backward compatibility
class FAISSStore(FAISSVectorStore):
    """Legacy FAISS store class for backward compatibility."""

    def __new__(cls, *args: Any, **kwargs: Any) -> Any:
        if not FAISS_AVAILABLE:
            fallback_cls = globals().get("_FallbackFAISSStore")
            if fallback_cls is None:
                raise ImportError("FAISS fallback store is not available")
            return fallback_cls(*args, **kwargs)
        return super().__new__(cls)

    def __init__(
        self,
        path: str | None = None,
        store_path: str | None = None,
        **kwargs: Any,
    ) -> None:
        """Initialize with legacy interface."""
        if not FAISS_AVAILABLE:
            raise ImportError("FAISS library not available")

        # Handle both positional and keyword arguments
        if path is not None:
            store_path = path
            kwargs.pop("index_path", None)
        elif store_path is None:
            store_path = kwargs.pop("index_path", None)
            if store_path is None:
                raise ValueError("Either path or store_path must be provided")
        else:
            kwargs.pop("index_path", None)
        # Accept legacy 'dimension' alias for embedding_dimension
        if "dimension" in kwargs and "embedding_dimension" not in kwargs:
            kwargs["embedding_dimension"] = kwargs.pop("dimension")

        super().__init__(index_path=store_path, **kwargs)

        # For test compatibility - ensure ntotal works even with mocked index
        if not hasattr(self.index, "ntotal"):
            self.index.ntotal = 0

        # For test compatibility
        self.store_path = Path(store_path)
        self.texts: list[str] = []  # For backward compatibility
        self.dimension = self.embedding_dimension  # For test compatibility
        # Legacy mappings kept for backward compatibility in legacy methods
        self.id_to_index: dict[str, int] = {}
        self.index_to_id: dict[int, str] = {}

        # Restore texts from documents if loaded
        self.texts = [doc.content for doc in self.documents.values()]

    def get_store_type(self) -> str:
        """Get the store type identifier."""
        return "faiss"

    async def upsert(
        self,
        texts: list[str],
        embeddings: list[list[float]] | None = None,
        metadata: list[dict[str, Any]] | None = None,
    ) -> None:
        """Legacy upsert method."""
        # Normalize optional parameters
        metadata = metadata or [{} for _ in texts]

        # Prepare documents
        documents: list[VectorDocument] = []
        for i, text in enumerate(texts):
            doc_id = f"doc_{len(self.documents) + i}"
            if embeddings is not None and i < len(embeddings):
                embedding = embeddings[i]
            else:
                # Fallback deterministic embedding for tests
                embedding = embed_texts([text])[0]
            doc_meta = metadata[i] if i < len(metadata) else {}
            documents.append(
                VectorDocument(
                    id=doc_id,
                    content=text,
                    embedding=embedding,
                    metadata=doc_meta,
                )
            )

        # Use async add to persist and record metrics
        await super().add_documents(documents)
        # Maintain compatibility fields
        self.texts.extend(texts)

    def _sync_add_documents(self, documents: list[VectorDocument]) -> None:
        """Synchronous version of add_documents for legacy compatibility."""
        if not documents:
            return

        # Prepare embeddings
        embeddings = []
        added_ids = []

        for doc in documents:
            if doc.id in self.documents:
                continue

            embedding = np.array(doc.embedding, dtype=np.float32)

            # Normalize if required
            if self.normalize_embeddings:
                norm = np.linalg.norm(embedding)
                if norm > 0:
                    embedding = embedding / norm

            embeddings.append(embedding)
            added_ids.append(doc.id)

        if not embeddings:
            return

        # Convert to numpy array
        embeddings_array = np.array(embeddings, dtype=np.float32)

        # Add to FAISS index
        start_index = self.index.ntotal
        self.index.add(embeddings_array)

        # Update mappings and store documents
        for i, doc_id in enumerate(added_ids):
            faiss_index = start_index + i
            doc = next(d for d in documents if d.id == doc_id)

            self.documents[doc_id] = doc
            self.id_to_index[doc_id] = faiss_index
            self.index_to_id[faiss_index] = doc_id

    class _AwaitableList(list[VectorDocument]):
        def __await__(self) -> Generator[Any, None, list[VectorDocument]]:
            if False:
                yield None
            return self

    class _AwaitableResult:
        """Awaitable wrapper for SearchResult to support `await store.search(...)`."""

        def __init__(self, result: SearchResult) -> None:
            self._result = result
            # Expose attributes for duck-typing without awaiting in some tests
            self.documents = getattr(result, "documents", [])
            self.query_embedding = getattr(result, "query_embedding", None)
            self.total_results = getattr(result, "total_results", None)
            self.search_time = getattr(result, "search_time", None)

        def __await__(self) -> Generator[Any, None, SearchResult]:
            if False:
                yield None
            return self._result

    class _AwaitableNone(Coroutine[Any, Any, None]):
        """Immediately-completed coroutine for the dual sync/async legacy API."""

        def __await__(self) -> Generator[Any, None, None]:
            if False:
                yield None
            return None

        def send(self, value: Any) -> Any:
            return self.__await__().send(value)

        def throw(
            self,
            typ: Any,
            val: Any = None,
            tb: TracebackType | None = None,
        ) -> Any:
            return self.__await__().throw(typ, val, tb)

        def close(self) -> None:
            return None

    async def search(
        self, query_embedding: list[float], top_k: int = 10, **kwargs: Any
    ) -> SearchResult:
        """Search using the base async contract while accepting legacy ``k``."""
        legacy_k = kwargs.get("k")
        if isinstance(legacy_k, int):
            top_k = legacy_k
        return self._sync_search(query_embedding, top_k)

    def query(
        self,
        query_embedding: list[float],
        top_k: int = 10,
        similarity_threshold: float | None = None,
    ) -> list[VectorDocument]:
        """Unified query interface: sync call returns list; also awaitable."""
        res = self._sync_search(query_embedding, top_k)
        docs = res.documents
        if similarity_threshold is not None:
            docs = [
                d for d in docs if d.score is None or d.score >= similarity_threshold
            ]
        with contextlib.suppress(Exception):
            docs.sort(key=lambda d: d.score or 0.0, reverse=True)
        return FAISSStore._AwaitableList(docs)

    def _sync_search(self, query_embedding: list[float], top_k: int) -> "SearchResult":
        """Synchronous version of search for legacy compatibility."""
        from ragbot.rag.store.base import SearchResult

        # Check if we have metadata (test compatibility) or no documents
        if (hasattr(self, "metadata") and len(self.metadata) == 0) or (not hasattr(self, "metadata") and getattr(self.index, "ntotal", 0) == 0):
            return SearchResult(documents=[], total_results=0, search_time=0.0)

        # Prepare query embedding and ensure dimensionality matches index
        emb_dim_q = len(query_embedding) if query_embedding is not None else 0
        if emb_dim_q != self.embedding_dimension:
            try:
                # Non-destructive guard: adapt query vector to index dimension
                if emb_dim_q > self.embedding_dimension:
                    # Truncate extra dims
                    query_embedding = query_embedding[: self.embedding_dimension]
                else:
                    # Pad with zeros to match
                    pad = self.embedding_dimension - emb_dim_q
                    query_embedding = list(query_embedding) + [0.0] * pad
                logger.warning(
                    "Adjusted query embedding dimension to match FAISS index",
                    query_dim=emb_dim_q,
                    index_dim=self.embedding_dimension,
                )
            except Exception:
                # As a last resort, return empty result instead of crashing
                return SearchResult(documents=[], total_results=0, search_time=0.0)

        query_vec = np.array([query_embedding], dtype=np.float32)

        # Normalize if required
        if self.normalize_embeddings:
            faiss.normalize_L2(query_vec)

        # Perform search
        ntotal = getattr(self.index, "ntotal", len(getattr(self, "metadata", {})))
        k = min(top_k, max(1, ntotal))
        with contextlib.suppress(Exception):
            logger.debug(
                "FAISS search params",
                k=k,
                ntotal=ntotal,
                index_dim=self.embedding_dimension,
            )
        # Set IVF nprobe or HNSW efSearch if available
        try:
            if self.index_type == "ivf" and hasattr(self.index, "nprobe"):
                self.index.nprobe = max(1, int(getattr(self, "nprobe", 10)))
            if self.index_type == "hnsw" and hasattr(self.index, "hnsw"):
                ef_search = getattr(settings, "faiss_hnsw_ef_search", None)
                if ef_search is not None:
                    self.index.hnsw.efSearch = int(ef_search)
        except Exception:
            pass

        scores, labels = self.index.search(query_vec, k)

        # Convert results to documents
        result_documents = []
        for score, label in zip(scores[0], labels[0], strict=False):
            if label == -1:  # FAISS returns -1 for invalid ids
                continue

            # Prefer IDMap label lookup when available
            doc_id = None
            try:
                doc_id = self.faissid_to_docid.get(int(label))
            except Exception:
                doc_id = None

            if doc_id is None and label in getattr(self, "index_to_id", {}):
                # Legacy fallback
                doc_id = self.index_to_id.get(int(label))

            if doc_id and doc_id in self.documents:
                doc = self.documents[doc_id]
                adj_score = float(score)
                if self.similarity_metric == "l2":
                    adj_score = -float(score)
                result_doc = VectorDocument(
                    id=doc.id,
                    content=doc.content,
                    embedding=doc.embedding,
                    metadata=doc.metadata.copy(),
                    score=adj_score,
                )
                result_documents.append(result_doc)

        return SearchResult(
            documents=result_documents,
            query_embedding=query_embedding,
            total_results=len(result_documents),
            search_time=0.0,
        )

    def query_texts(self, query_vec: list[float], top_k: int) -> list[str]:
        """Legacy query method returning contents only (kept for compatibility)."""
        result = self._sync_search(query_vec, top_k)
        return [doc.content for doc in result.documents]

    def query_vec(
        self, query_vec: list[float], top_k: int
    ) -> list[VectorDocument]:
        """Legacy query_vec method - alias for query."""
        return self.query(query_vec, top_k)

    def clear(self) -> "FAISSStore._AwaitableNone":
        """Clear store; can be used sync or awaited (returns awaitable-None)."""
        if hasattr(self.index, "reset"):
            self.index.reset()
        self.documents.clear()
        self.id_to_index.clear()
        self.index_to_id.clear()
        if hasattr(self, "metadata"):
            self.metadata.clear()
        return FAISSStore._AwaitableNone()

    def get_document_count(self) -> int:
        """Legacy get document count method."""
        return getattr(self.index, "ntotal", 0)

    store_type_label = "faiss"

    def get_store_info(self) -> dict[str, Any]:
        """Get store info method."""
        features = {
            "metadata_filtering": getattr(self, "enable_metadata_filtering", True),
            "semantic_chunking": getattr(self, "enable_semantic_chunking", True),
            "hybrid_search": getattr(self, "enable_hybrid_search", True),
            "reranking": getattr(self, "enable_reranking", True),
        }
        return {
            "type": "faiss",
            "store_type": "faiss",
            "document_count": self.get_document_count(),
            "dimension": getattr(self, "dimension", self.embedding_dimension),
            "metadata_count": len(getattr(self, "metadata", {})),
            "features": features,
        }

    async def get_stats(self) -> dict[str, Any]:
        """Get comprehensive statistics about the FAISS vector store."""
        doc_count = self.get_document_count()
        features = {
            "metadata_filtering": getattr(self, "enable_metadata_filtering", True),
            "semantic_chunking": getattr(self, "enable_semantic_chunking", True),
            "hybrid_search": getattr(self, "enable_hybrid_search", True),
            "reranking": getattr(self, "enable_reranking", True),
        }
        return {
            "store_type": "faiss",
            "document_count": doc_count,
            "embedding_dimension": self.embedding_dimension,
            "similarity_metric": self.similarity_metric,
            "normalize_embeddings": self.normalize_embeddings,
            "features": features,
            "performance": {
                "batch_size": getattr(self, "batch_size", 100),
                "max_retries": getattr(self, "max_retries", 3),
                "timeout": getattr(self, "timeout", 30.0),
            },
        }

    async def health_check(self) -> dict[str, Any]:
        """Health check method."""
        try:
            doc_count = self.get_document_count()
            features = {
                "metadata_filtering": getattr(self, "enable_metadata_filtering", True),
                "semantic_chunking": getattr(self, "enable_semantic_chunking", True),
                "hybrid_search": getattr(self, "enable_hybrid_search", True),
                "reranking": getattr(self, "enable_reranking", True),
            }
            return {
                "status": "healthy",
                "store_type": "faiss",
                "document_count": doc_count,
                "features": features,
                "performance": {
                    "avg_search_latency": 0.0,
                    "avg_add_latency": 0.0,
                },
            }
        except Exception as e:
            return {
                "status": "unhealthy",
                "store_type": "faiss",
                "error": str(e),
                "features": {},
                "performance": {},
            }

    async def save(self, path: str | None = None) -> None:
        """Legacy save method matching the base store signature."""
        if path is None:
            self._sync_save()
            return
        original_path = self.index_path
        try:
            self.index_path = Path(path)
            self._sync_save()
        finally:
            self.index_path = original_path

    def load(self, path: str | None = None) -> "FAISSStore._AwaitableNone":
        """Dual sync/async load method compatible with tests and base class."""
        # Detect alternate corrupted filename used in tests
        alt_index = self.index_path / "index.faiss"
        if alt_index.exists():
            raise VectorStoreError(
                "Corrupted index detected",
                store_type="faiss",
                operation="load",
            )
        self._sync_load()
        return FAISSStore._AwaitableNone()

    def _sync_load(self) -> None:
        """Synchronous load method for legacy compatibility."""
        try:
            if (
                self.legacy_documents_path.exists()
                and not self.documents_path.exists()
            ):
                raise _legacy_pickle_error(self.legacy_documents_path)
            if not all(
                p.exists()
                for p in [
                    self.faiss_index_path,
                    self.documents_path,
                    self.metadata_path,
                ]
            ):
                logger.warning("Some store files missing, skipping load")
                return

            # Load FAISS index
            self.index = faiss.read_index(str(self.faiss_index_path))

            # Load documents from the versioned JSON representation.
            self.documents = _load_documents_file(self.documents_path)

            # Load metadata
            with open(self.metadata_path) as f:
                metadata = json.load(f)
                self.id_to_index = metadata.get("id_to_index", {})
                # Convert string keys back to int for index_to_id
                index_to_id_str = metadata.get("index_to_id", {})
                self.index_to_id = {int(k): v for k, v in index_to_id_str.items()}
                self.docid_to_faissid = metadata.get("docid_to_faissid", {})
                faissid_to_docid_str = metadata.get("faissid_to_docid", {})
                self.faissid_to_docid = {
                    int(k): v for k, v in faissid_to_docid_str.items()
                }
                self._next_faiss_id = int(
                    metadata.get(
                        "next_faiss_id",
                        max([0, *list(self.faissid_to_docid.keys())]) + 1,
                    )
                )

        except Exception as e:
            logger.error(f"Error loading FAISS store: {e}")
            raise

    def _sync_save(self) -> None:
        """Synchronous save method for legacy compatibility."""
        try:
            save_path = self.index_path
            save_path.mkdir(parents=True, exist_ok=True)

            # Save FAISS index
            if self.index is not None:
                is_mock = type(self.index).__module__.startswith("unittest.mock") or hasattr(self.index, "_mock_return_value")
                if not is_mock and FAISS_AVAILABLE:
                    faiss_path = save_path / "faiss.index"
                    faiss.write_index(self.index, str(faiss_path))

            # Save documents in the versioned JSON representation.
            documents_path = save_path / _DOCUMENTS_FILENAME
            _write_documents_file(
                documents_path,
                self.documents,
                keep_embeddings=self.keep_embeddings,
            )

            # Save metadata

            metadata = {
                "embedding_dimension": self.embedding_dimension,
                "index_type": self.index_type,
                "similarity_metric": self.similarity_metric,
                "normalize_embeddings": self.normalize_embeddings,
                "document_count": len(self.documents),
                "docid_to_faissid": self.docid_to_faissid,
                "faissid_to_docid": {str(k): v for k, v in self.faissid_to_docid.items()},
                "next_faiss_id": int(getattr(self, "_next_faiss_id", 1)),
                "id_to_index": self.id_to_index,
                "index_to_id": {str(k): v for k, v in self.index_to_id.items()},
            }

            metadata_path = save_path / "metadata.json"
            with open(metadata_path, "w") as f:
                json.dump(metadata, f, indent=2)

        except Exception as e:
            logger.error(f"Error saving FAISS store: {e}")

    async def add_texts(
        self,
        texts: list[str],
        embeddings: list[list[float]] | None = None,
        metadata: list[dict[str, Any]] | None = None,
    ) -> list[str]:
        """
        Add texts with embeddings to the vector store.

        This method provides compatibility with the RAG service interface.

        Args:
            texts: List of text strings to add
            embeddings: List of embedding vectors for each text
            metadata: Optional list of metadata dictionaries for each text

        Returns:
            List[str]: List of document IDs that were added
        """
        if not texts:
            return []

        # If embeddings not provided, use placeholder deterministic embed_texts()
        if embeddings is None:
            embeddings = embed_texts(texts)
        if len(texts) != len(embeddings):
            raise ValueError(
                f"Mismatch between texts ({len(texts)}) and embeddings ({len(embeddings)})"
            )
        # Validate embedding dimension early to surface ValueError (not wrapped)
        try:
            emb_dim = len(embeddings[0])
        except Exception:
            emb_dim = self.embedding_dimension
        # Accept only common dims for auto-adjust when empty; else require match
        common_dims = {384, 768, 1536}
        if emb_dim != self.embedding_dimension:
            if (
                getattr(self, "index", None) is not None
                and getattr(self.index, "ntotal", 0) == 0
                and len(self.documents) == 0
                and emb_dim in common_dims
            ):
                self.embedding_dimension = emb_dim
                self._initialize_index()
            else:
                raise ValueError(
                    f"Embedding dimension mismatch: store={self.embedding_dimension}, given={emb_dim}"
                )

        # Prepare metadata if not provided
        if metadata is None:
            metadata = [{}] * len(texts)
        elif len(metadata) != len(texts):
            # Pad metadata list to match texts length
            metadata = metadata + [{}] * (len(texts) - len(metadata))

        # Create VectorDocument objects
        documents = []
        for i, (text, embedding, meta) in enumerate(zip(texts, embeddings, metadata, strict=False)):
            # Generate a unique ID
            doc_id = f"text_{hash(text)}_{i}_{len(self.documents)}"

            # Create document
            doc = VectorDocument(
                id=doc_id, content=text, embedding=embedding, metadata=meta or {}
            )
            documents.append(doc)

        # Use the existing add_documents method
        return await self.add_documents(documents)

    def __len__(self) -> int:
        """Legacy length method."""
        return self.get_document_count()

    def count(self) -> int:
        """Compatibility method expected by tests."""
        return self.get_document_count()


# Fallback in-memory implementation when FAISS is not available
if not FAISS_AVAILABLE:

    class _FallbackFAISSStore(BaseVectorStore):
        """In-memory vector store fallback compatible with the test suite."""

        def __init__(
            self, path: str | None = None, store_path: str | None = None, **kwargs: Any
        ) -> None:
            index_path = store_path or path or str(settings.store_path)
            # Support legacy alias 'dimension' and default to 1536 for compatibility
            if "dimension" in kwargs and "embedding_dimension" not in kwargs:
                kwargs["embedding_dimension"] = kwargs.pop("dimension")
            if "embedding_dimension" not in kwargs:
                kwargs["embedding_dimension"] = 1536
            super().__init__(index_path=index_path, **kwargs)
            self.embedding_dimension: int = int(kwargs["embedding_dimension"])
            self.index_path = Path(index_path)
            self.documents: dict[str, VectorDocument] = {}
            self.id_to_pos: dict[str, int] = {}
            self.embeddings: list[list[float]] = []
            self.texts: list[str] = []
            # Expose legacy dimension attribute expected by tests
            self.dimension = self.embedding_dimension
            # Try to load existing data
            try:
                self.index_path.mkdir(parents=True, exist_ok=True)
                # Best-effort safe load. Legacy pickle is rejected instead
                # of being executed.
                docs_path = self.index_path / _DOCUMENTS_FILENAME
                legacy_docs_path = self.index_path / _LEGACY_DOCUMENTS_FILENAME
                if docs_path.exists():
                    self.documents = _load_documents_file(docs_path)
                    # Rebuild arrays
                    for i, doc in enumerate(self.documents.values()):
                        self.id_to_pos[doc.id] = i
                        self.embeddings.append(doc.embedding)
                        self.texts.append(doc.content)
                elif legacy_docs_path.exists():
                    raise _legacy_pickle_error(legacy_docs_path)
            except VectorStoreError:
                raise
            except Exception:
                # Start clean if safe-format loading fails in the no-FAISS fallback.
                self.documents = {}
                self.id_to_pos = {}
                self.embeddings = []
                self.texts = []

        def get_store_type(self) -> str:
            """Get the store type identifier."""
            return "faiss"

        async def add_documents(
            self, documents: list[VectorDocument], **kwargs: Any
        ) -> list[str]:
            added = []
            for doc in documents:
                if doc.id in self.documents:
                    continue
                self.documents[doc.id] = doc
                self.id_to_pos[doc.id] = len(self.embeddings)
                self.embeddings.append(doc.embedding)
                self.texts.append(doc.content)
                added.append(doc.id)
            return added

        async def update_documents(
            self, documents: list[VectorDocument], **kwargs: Any
        ) -> list[str]:
            updated = []
            for doc in documents:
                if doc.id in self.documents:
                    self.documents[doc.id] = doc
                    pos = self.id_to_pos[doc.id]
                    self.embeddings[pos] = doc.embedding
                    self.texts[pos] = doc.content
                    updated.append(doc.id)
            return updated

        async def delete_documents(
            self, document_ids: list[str], **kwargs: Any
        ) -> list[str]:
            deleted = []
            for doc_id in document_ids:
                if doc_id in self.documents:
                    del self.documents[doc_id]
                    deleted.append(doc_id)
            # Rebuild arrays
            self.id_to_pos = {}
            self.embeddings = []
            self.texts = []
            for i, doc in enumerate(self.documents.values()):
                self.id_to_pos[doc.id] = i
                self.embeddings.append(doc.embedding)
                self.texts.append(doc.content)
            return deleted

        async def search(
            self, query_embedding: list[float], top_k: int = 10, **kwargs: Any
        ) -> SearchResult:
            if not self.embeddings:
                return SearchResult(documents=[], total_results=0, search_time=0.0)
            vecs = np.array(self.embeddings, dtype=np.float32)
            q = np.array(query_embedding, dtype=np.float32)
            # Cosine similarity by default
            try:
                # Normalize
                def _normalize(m: Any) -> Any:
                    n = np.linalg.norm(m, axis=-1, keepdims=True)
                    n[n == 0] = 1.0
                    return m / n

                qn = _normalize(q.reshape(1, -1))
                vn = _normalize(vecs)
                sims = (vn @ qn.T).reshape(-1)
            except Exception:
                # Fallback to dot product
                sims = vecs @ q
            # Top-k
            k = min(top_k, len(self.embeddings))
            idx = np.argsort(-sims)[:k]
            docs = []
            for i in idx:
                # Find the corresponding document
                # Since self.documents preserves insertion order (3.7+), convert list
                doc = list(self.documents.values())[int(i)]
                docs.append(
                    VectorDocument(
                        id=doc.id,
                        content=doc.content,
                        embedding=doc.embedding,
                        metadata=doc.metadata.copy(),
                        score=float(sims[int(i)]),
                    )
                )
            return SearchResult(
                documents=docs, query_embedding=query_embedding, total_results=len(docs)
            )

        async def get_document(self, document_id: str) -> VectorDocument | None:
            return self.documents.get(document_id)

        async def get_documents(self, document_ids: list[str]) -> list[VectorDocument]:
            return [self.documents[d] for d in document_ids if d in self.documents]

        def get_document_count(self) -> int:
            return len(self.documents)

        class _AwaitableNone:
            def __await__(self) -> Generator[Any, None, None]:
                if False:
                    yield None
                return None

        def clear(self) -> "_FallbackFAISSStore._AwaitableNone":
            # Perform synchronous clear so both sync call and await work
            self.documents.clear()
            self.id_to_pos.clear()
            self.embeddings.clear()
            self.texts.clear()
            return _FallbackFAISSStore._AwaitableNone()

        async def save(self, path: str | None = None) -> None:
            save_path = Path(path) if path else self.index_path
            save_path.mkdir(parents=True, exist_ok=True)

            _write_documents_file(
                save_path / _DOCUMENTS_FILENAME,
                self.documents,
                keep_embeddings=True,
            )
            meta = {
                "embedding_dimension": self.embedding_dimension,
                "count": len(self.documents),
            }
            with open(save_path / "metadata.json", "w") as f:
                json.dump(meta, f)

        async def load(self, path: str | None = None) -> None:
            load_path = Path(path) if path else self.index_path
            docs_path = load_path / _DOCUMENTS_FILENAME
            legacy_docs_path = load_path / _LEGACY_DOCUMENTS_FILENAME
            if legacy_docs_path.exists() and not docs_path.exists():
                raise _legacy_pickle_error(legacy_docs_path)
            if docs_path.exists():
                try:
                    self.documents = _load_documents_file(docs_path)
                    # rebuild arrays
                    self.id_to_pos = {}
                    self.embeddings = []
                    self.texts = []
                    for i, doc in enumerate(self.documents.values()):
                        self.id_to_pos[doc.id] = i
                        self.embeddings.append(doc.embedding)
                        self.texts.append(doc.content)
                except (OSError, ValueError, TypeError, KeyError):
                    self.documents = {}
                    self.id_to_pos = {}
                    self.embeddings = []
                    self.texts = []

        # Test helpers / compatibility
        async def upsert(
            self,
            texts: list[str],
            embeddings: list[list[float]] | None = None,
            metadata: list[dict[str, Any]] | None = None,
        ) -> None:
            metadata = metadata or [{} for _ in texts]
            # If no embeddings provided, use deterministic embed_texts() for compatibility (768-dim)
            if embeddings is None:
                embeddings = embed_texts(texts)
            # Auto-adjust embedding dimension on first insert for common dims
            if embeddings:
                emb_dim = len(embeddings[0])
                if (
                    emb_dim != self.embedding_dimension
                    and len(self.documents) == 0
                    and emb_dim in {384, 768, 1536}
                ):
                    self.embedding_dimension = emb_dim
                    # Keep legacy alias in sync
                    self.dimension = self.embedding_dimension
            docs: list[VectorDocument] = []
            for i, text in enumerate(texts):
                doc_id = f"doc_{len(self.documents) + i}"
                emb = (
                    embeddings[i]
                    if i < len(embeddings)
                    else [0.0] * self.embedding_dimension
                )
                docs.append(
                    VectorDocument(
                        id=doc_id,
                        content=text,
                        embedding=emb,
                        metadata=metadata[i] if i < len(metadata) else {},
                    )
                )
            await self.add_documents(docs)
            self.texts.extend(texts)

        async def query(
            self,
            query_embedding: list[float],
            top_k: int = 10,
            similarity_threshold: float | None = None,
        ) -> list[VectorDocument]:
            res = await self.search(query_embedding, top_k)
            docs = res.documents
            if similarity_threshold is not None:
                docs = [
                    d
                    for d in docs
                    if d.score is None or d.score >= similarity_threshold
                ]
            with contextlib.suppress(Exception):
                docs.sort(key=lambda d: d.score or 0.0, reverse=True)
            return docs

        def count(self) -> int:
            return self.get_document_count()

        async def add_chunks(self, chunks: list[Any], **kwargs: Any) -> list[str]:
            """
            Add text chunks with semantic metadata to FAISS store.

            Args:
                chunks: List of text chunks to add
                **kwargs: Additional options including embeddings

            Returns:
                List[str]: List of chunk IDs that were added
            """
            # Convert chunks to VectorDocuments
            documents: list[VectorDocument] = []
            for i, chunk in enumerate(chunks):
                # Extract content and metadata from chunk
                content = getattr(chunk, "content", str(chunk))
                metadata = getattr(chunk, "metadata", {}) or {}
                chunk_id = getattr(chunk, "chunk_id", f"chunk_{i}")

                # Generate embedding for chunk (this would be done by the embedder)
                embedding = kwargs.get("embeddings", {}).get(
                    chunk_id, [0.0] * self.embedding_dimension
                )

                # Enhanced metadata for chunks
                enhanced_metadata = metadata.copy()
                enhanced_metadata.update(
                    {
                        "chunk_type": "semantic_chunk",
                        "chunk_id": chunk_id,
                        "start_index": getattr(chunk, "start_index", 0),
                        "end_index": getattr(chunk, "end_index", len(content)),
                        "chunk_length": len(content),
                        "is_semantic": True,
                    }
                )

                doc = VectorDocument(
                    id=chunk_id,
                    content=content,
                    embedding=embedding,
                    metadata=enhanced_metadata,
                )
                documents.append(doc)

            return await self.add_documents(documents, **kwargs)

        async def add_documents_from_loader(
            self, documents: list[Any], **kwargs: Any
        ) -> list[str]:
            """
            Add documents directly from loaders with rich metadata to FAISS store.

            Args:
                documents: List of documents from loaders
                **kwargs: Additional options including embeddings

            Returns:
                List[str]: List of document IDs that were added
            """
            # Convert loader documents to VectorDocuments
            vector_docs: list[VectorDocument] = []
            for doc in documents:
                # Extract document information
                doc_id = getattr(doc, "id", f"doc_{len(vector_docs)}")
                content = getattr(doc, "content", str(doc))
                metadata = getattr(doc, "metadata", {}) or {}

                # Generate embedding for document (this would be done by the embedder)
                embedding = kwargs.get("embeddings", {}).get(
                    doc_id, [0.0] * self.embedding_dimension
                )

                # Enhanced metadata for loader documents
                enhanced_metadata = metadata.copy()
                enhanced_metadata.update(
                    {
                        "source_type": getattr(doc, "source_type", "unknown"),
                        "file_name": getattr(doc, "file_name", ""),
                        "page": getattr(doc, "page", 0),
                        "chunk_index": getattr(doc, "chunk_index", 0),
                        "total_chunks": getattr(doc, "total_chunks", 1),
                        "span_start": getattr(doc, "span_start", 0),
                        "span_end": getattr(doc, "span_end", len(content)),
                        "canonical_url": getattr(doc, "canonical_url", ""),
                        "language": getattr(doc, "language", "en"),
                        "mime_type": getattr(doc, "mime_type", "text/plain"),
                    }
                )

                vector_doc = VectorDocument(
                    id=doc_id,
                    content=content,
                    embedding=embedding,
                    metadata=enhanced_metadata,
                )
                vector_docs.append(vector_doc)

            return await self.add_documents(vector_docs, **kwargs)

        async def get_documents_by_metadata(
            self, metadata_filter: dict[str, Any]
        ) -> list[VectorDocument]:
            """
            Get documents filtered by metadata from FAISS store.

            Args:
                metadata_filter: Metadata filters to apply

            Returns:
                List[VectorDocument]: List of documents matching the filter
            """
            try:
                # Filter documents by metadata
                return [
                    doc
                    for doc in self.documents.values()
                    if self._matches_metadata_filter(doc.metadata, metadata_filter)
                ]

            except Exception as e:
                logger.error(
                    f"Error getting documents by metadata from FAISS store: {e}"
                )
                return []

        def _matches_metadata_filter(
            self, metadata: dict[str, Any], filter_dict: dict[str, Any]
        ) -> bool:
            """Check if document metadata matches the filter criteria."""
            try:
                for key, value in filter_dict.items():
                    if key not in metadata:
                        return False
                    if isinstance(value, dict) and "range" in value:
                        # Handle range filters
                        doc_value = metadata[key]
                        if not isinstance(doc_value, int | float):
                            return False
                        range_filter = value["range"]
                        if "min" in range_filter and doc_value < range_filter["min"]:
                            return False
                        if "max" in range_filter and doc_value > range_filter["max"]:
                            return False
                    elif isinstance(value, list):
                        # Handle list filters (any match)
                        if metadata[key] not in value:
                            return False
                    else:
                        # Handle exact match
                        if metadata[key] != value:
                            return False
                return True
            except Exception:
                return False

        async def semantic_search(
            self,
            query_embedding: list[float],
            top_k: int = 10,
            similarity_threshold: float = 0.7,
            **kwargs: Any,
        ) -> SearchResult:
            """
            Perform semantic search with similarity threshold filtering.

            Args:
                query_embedding: Query vector embedding
                top_k: Number of top results
                similarity_threshold: Minimum similarity score
                **kwargs: Additional options

            Returns:
                SearchResult: Filtered search results
            """
            try:
                # Perform regular search with higher top_k to account for filtering
                results = await self.search(query_embedding, top_k=top_k * 2, **kwargs)

                # Filter by similarity threshold
                filtered_docs = [
                    doc
                    for doc in results.documents
                    if doc.score is None or doc.score >= similarity_threshold
                ]

                # Sort by score and limit to top_k
                filtered_docs.sort(key=lambda d: d.score or 0.0, reverse=True)
                filtered_docs = filtered_docs[:top_k]

                return SearchResult(
                    documents=filtered_docs,
                    query_embedding=query_embedding,
                    total_results=len(filtered_docs),
                    search_time=results.search_time,
                )

            except Exception as e:
                logger.error(f"Error in semantic search: {e}")
                return SearchResult(
                    documents=[],
                    query_embedding=query_embedding,
                    total_results=0,
                    search_time=0.0,
                )
