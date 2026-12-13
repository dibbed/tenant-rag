"""Document ingestion and store maintenance routes."""

from __future__ import annotations

import asyncio
import contextlib
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status

from ragbot.api.dependencies import (
    get_integration_service_dep,
    get_rag_service_dep,
    get_tenant_context,
    verify_reset_authorization,
)
from ragbot.api.schemas.documents import (
    IngestResponse,
    ResetResponse,
    TextIngestRequest,
    URLIngestRequest,
)
from ragbot.caching.cache_manager import cache_manager
from ragbot.configs.settings import settings
from ragbot.multi_tenant.isolation import sanitize_upload_filename
from ragbot.outputs.logger import logger
from ragbot.rag.exceptions import (
    DocumentProcessingError,
    EmbeddingError,
    TenantStorageError,
    VectorStoreError,
)
from ragbot.rag.loaders.office_archive_guard import validate_office_archive
from ragbot.rag.loaders.url_guard import UnsafeURLError, validate_url_target
from ragbot.utils.native_inference import run_native
from ragbot.utils.runtime_admission import RuntimeCapacityError

if TYPE_CHECKING:
    from ragbot.services.integration_service import IntegrationService
    from ragbot.services.rag_service import IngestResult, RAGService

router = APIRouter(prefix="/api/v1/documents", tags=["Documents"])

# Security (C11): uploads are copied to disk in chunks of this size, so an
# upload is never held in memory as a whole.
UPLOAD_CHUNK_SIZE = 1024 * 1024


@router.post("/upload", response_model=IngestResponse)
async def upload_document(
    file: UploadFile = File(...),
    rag_service: RAGService = Depends(get_rag_service_dep),
    integration_service: IntegrationService = Depends(get_integration_service_dep),
    tenant_id: str | None = Depends(get_tenant_context),
) -> IngestResponse:
    """
    Upload and ingest a document file (PDF, DOCX, TXT, HTML, MD, etc.).

    Validates file size and format, saves to a temporary location for ingestion,
    and guarantees reliable temporary file cleanup on both success and failure.
    """
    filename = sanitize_upload_filename(file.filename)
    suffix = Path(filename).suffix.lower()
    ext = suffix.lstrip(".")

    # Validate allowed extensions
    allowed_types = getattr(
        settings.security,
        "allowed_file_types",
        ["pdf", "docx", "txt", "html", "md", "pptx", "xlsx", "png", "jpg", "jpeg", "tiff", "bmp"],
    ) or []

    if ext and allowed_types and ext not in allowed_types:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail=f"Unsupported file format '{ext}'. Allowed: {', '.join(allowed_types)}",
        )

    # Security (C11): the upload is never read into memory as a whole.
    # BodySizeLimitMiddleware has already refused request bodies above the
    # Upload Size Limit. Here the file is copied to disk in bounded chunks and
    # the exact file size limit is applied.
    max_mb = getattr(settings.security, "max_file_size_mb", 50)
    max_bytes = max_mb * 1024 * 1024
    too_large_detail = f"File exceeds maximum allowed size of {max_mb}MB"

    declared_size = getattr(file, "size", None)
    if isinstance(declared_size, int) and declared_size > max_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=too_large_detail,
        )

    # Write to temporary file with appropriate suffix
    temp_path: Path | None = None
    try:
        file_size = 0
        with tempfile.NamedTemporaryFile(suffix=suffix or ".pdf", delete=False) as tmp:
            temp_path = Path(tmp.name)
            while True:
                chunk = await file.read(UPLOAD_CHUNK_SIZE)
                if not chunk:
                    break
                file_size += len(chunk)
                if file_size > max_bytes:
                    raise HTTPException(
                        status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                        detail=too_large_detail,
                    )
                tmp.write(chunk)

        if file_size == 0:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Uploaded file is empty",
            )

        if ext in {"docx", "pptx", "xlsx"}:
            policy = settings.multi_format
            # XLSX is also an OOXML ZIP; use the existing DOCX archive limits.
            entry_limit = policy.pptx_max_zip_entries if ext == "pptx" else policy.docx_max_zip_entries
            expansion_mb = (
                policy.pptx_max_uncompressed_mb if ext == "pptx"
                else policy.docx_max_uncompressed_mb
            )
            archive_path = temp_path
            def check_archive() -> None:
                validate_office_archive(
                    archive_path, ext, max_entries=entry_limit,
                    max_bytes=expansion_mb * 1024 * 1024,
                )

            inspection = asyncio.create_task(run_native(check_archive))
            try:
                await asyncio.shield(inspection)
            except asyncio.CancelledError:
                # The native metadata inspection may still hold the file on
                # Windows. Finish it before the temporary path is unlinked.
                with contextlib.suppress(Exception):
                    await inspection
                raise

        result: IngestResult = await rag_service.ingest_document(
            source=str(temp_path),
            source_type=None,  # Auto-detect from file suffix
            metadata={
                "source": filename,
                "file_name": filename,
                "original_filename": filename,
                "file_size": file_size,
            },
            tenant_id=tenant_id,
        )

        if not result.success:
            logger.warning("Document ingestion failed")
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Document processing failed: content unprocessable or invalid",
            )

        # Record metrics best-effort (pseudonymized per-tenant; avoid logging sensitive filenames)
        try:
            await integration_service.track_user_action(
                user_id=f"tenant:{tenant_id}" if tenant_id else "api_user",
                action="upload_document",
                metadata={
                    "file_ext": ext or "unknown",
                    "chunks_created": result.chunks_created,
                    "processing_time": result.processing_time,
                    "tenant_id": tenant_id,
                },
            )
            await integration_service.record_document_type(ext or "unknown")
        except Exception:
            pass

        # Sanitize metadata to never leak server filesystem temp paths
        resp_metadata = dict(result.metadata or {})
        resp_metadata["source"] = filename
        resp_metadata.pop("temp_path", None)

        return IngestResponse(
            success=result.success,
            document_id=result.document_id,
            chunks_created=result.chunks_created,
            processing_time=result.processing_time,
            error_message=result.error_message,
            metadata=resp_metadata,
        )

    except RuntimeCapacityError:
        raise HTTPException(status_code=503, detail="Runtime capacity unavailable",
                            headers={"Retry-After": "1"}) from None
    except TimeoutError:
        raise HTTPException(status_code=504, detail="Document processing deadline exceeded") from None
    except EmbeddingError:
        raise HTTPException(status_code=503, detail="Embedding provider unavailable") from None
    except TenantStorageError:
        logger.error("Tenant storage unavailable during document upload", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Tenant storage is unavailable",
        ) from None
    except (DocumentProcessingError, ValueError) as exc:
        if isinstance(exc.__cause__, TenantStorageError):
            logger.error("Tenant storage unavailable during document upload", exc_info=True)
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Tenant storage is unavailable",
            ) from None
        logger.error("Document processing error", error_type=type(exc).__name__)
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Document processing failed: content unprocessable or invalid",
        ) from exc
    except VectorStoreError as exc:
        logger.error("Vector store ingestion error", error_type=type(exc).__name__)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Vector storage error",
        ) from exc
    except HTTPException:
        raise
    except Exception as exc:
        logger.error("Unexpected upload error", error_type=type(exc).__name__)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Unexpected error while ingesting document",
        ) from exc
    finally:
        # Guarantee temporary file is cleaned up reliably
        if temp_path and temp_path.exists():
            try:
                temp_path.unlink()
            except Exception as cleanup_err:
                logger.warning("Temporary upload cleanup failed", error_type=type(cleanup_err).__name__)


@router.post("/text", response_model=IngestResponse)
async def ingest_text(
    payload: TextIngestRequest,
    rag_service: RAGService = Depends(get_rag_service_dep),
    integration_service: IntegrationService = Depends(get_integration_service_dep),
    tenant_id: str | None = Depends(get_tenant_context),
) -> IngestResponse:
    """Ingest raw text content into the RAG knowledge base."""
    text = payload.text.strip()
    if not text:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Text content cannot be empty",
        )

    # Validate maximum text payload size to prevent memory exhaustion DoS.
    # Security (C11): the limit counts UTF-8 bytes, not characters.
    # BodySizeLimitMiddleware has already applied it to the request body.
    max_mb = getattr(settings.security, "max_file_size_mb", 50)
    max_bytes = max_mb * 1024 * 1024
    if len(text.encode("utf-8")) > max_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"Text content exceeds maximum allowed size of {max_mb}MB",
        )

    title = payload.title or "direct_text"
    meta = dict(payload.metadata or {})
    meta["title"] = title
    meta["source"] = title
    meta["file_name"] = f"{title}.txt" if not title.endswith(".txt") else title

    temp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".txt", encoding="utf-8", delete=False
        ) as tmp:
            tmp.write(text)
            temp_path = Path(tmp.name)

        result: IngestResult = await rag_service.ingest_document(
            source=str(temp_path),
            source_type="text",
            metadata=meta,
            tenant_id=tenant_id,
        )

        if not result.success:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Text processing failed: invalid or unprocessable content",
            )

        try:
            await integration_service.track_user_action(
                user_id=f"tenant:{tenant_id}" if tenant_id else "api_user",
                action="ingest_text",
                metadata={
                    "text_length": len(text),
                    "chunks_created": result.chunks_created,
                    "tenant_id": tenant_id,
                },
            )
            await integration_service.record_document_type("text")
        except Exception:
            pass

        resp_metadata = dict(result.metadata or {})
        resp_metadata["source"] = title
        resp_metadata.pop("temp_path", None)

        return IngestResponse(
            success=result.success,
            document_id=result.document_id,
            chunks_created=result.chunks_created,
            processing_time=result.processing_time,
            error_message=result.error_message,
            metadata=resp_metadata,
        )

    except RuntimeCapacityError:
        raise HTTPException(status_code=503, detail="Runtime capacity unavailable",
                            headers={"Retry-After": "1"}) from None
    except TimeoutError:
        raise HTTPException(status_code=504, detail="Document processing deadline exceeded") from None
    except EmbeddingError:
        raise HTTPException(status_code=503, detail="Embedding provider unavailable") from None
    except TenantStorageError:
        logger.error("Tenant storage unavailable during text ingestion", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Tenant storage is unavailable",
        ) from None
    except DocumentProcessingError as exc:
        if isinstance(exc.__cause__, TenantStorageError):
            logger.error("Tenant storage unavailable during text ingestion", exc_info=True)
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Tenant storage is unavailable",
            ) from None
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Text processing failed: invalid or unprocessable content",
        ) from exc
    except HTTPException:
        raise
    except Exception as exc:
        logger.error("Unexpected text ingestion error", error_type=type(exc).__name__)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Unexpected error while ingesting text",
        ) from exc
    finally:
        if temp_path and temp_path.exists():
            try:
                temp_path.unlink()
            except Exception as cleanup_err:
                logger.warning("Temporary text cleanup failed", error_type=type(cleanup_err).__name__)


@router.post("/url", response_model=IngestResponse)
async def ingest_url(
    payload: URLIngestRequest,
    rag_service: RAGService = Depends(get_rag_service_dep),
    integration_service: IntegrationService = Depends(get_integration_service_dep),
    tenant_id: str | None = Depends(get_tenant_context),
) -> IngestResponse:
    """Fetch and ingest content from a specified URL."""
    url = payload.url.strip()
    if not url.startswith(("http://", "https://")):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="URL must start with http:// or https://",
        )

    # Security (C6): reject internal and metadata targets before any fetch. The
    # loader repeats the check for every redirect hop and at DNS resolution time.
    try:
        validate_url_target(url)
    except UnsafeURLError as exc:
        logger.warning("Blocked URL ingestion target")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="URL target is not allowed",
        ) from exc

    try:
        result: IngestResult = await rag_service.ingest_document(
            source=url,
            source_type="url",
            metadata=payload.metadata,
            tenant_id=tenant_id,
        )

        if not result.success:
            logger.warning("URL ingestion failed")
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="URL document processing failed",
            )

        try:
            from urllib.parse import urlsplit

            await integration_service.track_user_action(
                user_id=f"tenant:{tenant_id}" if tenant_id else "api_user",
                action="ingest_url",
                metadata={
                    "url_host": urlsplit(url).hostname,
                    "chunks_created": result.chunks_created,
                    "tenant_id": tenant_id,
                },
            )
            await integration_service.record_document_type("url")
        except Exception:
            pass

        return IngestResponse(
            success=result.success,
            document_id=result.document_id,
            chunks_created=result.chunks_created,
            processing_time=result.processing_time,
            error_message=result.error_message,
            metadata=result.metadata,
        )

    except RuntimeCapacityError:
        raise HTTPException(status_code=503, detail="Runtime capacity unavailable",
                            headers={"Retry-After": "1"}) from None
    except TimeoutError:
        raise HTTPException(status_code=504, detail="Document processing deadline exceeded") from None
    except EmbeddingError:
        raise HTTPException(status_code=503, detail="Embedding provider unavailable") from None
    except TenantStorageError:
        logger.error("Tenant storage unavailable during URL ingestion", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Tenant storage is unavailable",
        ) from None
    except DocumentProcessingError as exc:
        if isinstance(exc.__cause__, TenantStorageError):
            logger.error("Tenant storage unavailable during URL ingestion", exc_info=True)
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Tenant storage is unavailable",
            ) from None
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="URL document processing failed",
        ) from exc
    except HTTPException:
        raise
    except Exception as exc:
        logger.error("Unexpected URL ingestion error", error_type=type(exc).__name__)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Unexpected error while ingesting URL",
        ) from exc


@router.post("/reset", response_model=ResetResponse)
async def reset_store(
    rag_service: RAGService = Depends(get_rag_service_dep),
    integration_service: IntegrationService = Depends(get_integration_service_dep),
    tenant_id: str | None = Depends(get_tenant_context),
    _auth: None = Depends(verify_reset_authorization),
) -> ResetResponse:
    """
    Clear all documents from the vector store and invalidate all cache layers.

    Resets the repository knowledge base (or specific tenant) to a zero state.
    """
    try:
        success = await rag_service.reset_store(tenant_id=tenant_id)

        if not success:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Failed to reset vector store",
            )

        cache_cleared = True
        int_cache = getattr(integration_service, "components", {}).get("cache")
        # A durable reset can succeed while an optional cache invalidation fails.
        # Report that distinction truthfully and attempt each distinct cache.
        caches = [cache_manager]
        if int_cache is not None and int_cache is not cache_manager:
            caches.append(int_cache)
        for cache in caches:
            try:
                if tenant_id:
                    cleared = await cache.clear_tenant_cache(tenant_id)
                else:
                    cleared = await cache.clear()
                cache_cleared = bool(cleared) and cache_cleared
            except Exception as cache_err:
                logger.warning("Cache clear during reset incomplete", error_type=type(cache_err).__name__)
                cache_cleared = False

        return ResetResponse(
            success=True,
            message=(
                "Vector store and cache successfully reset" if cache_cleared
                else "Vector store reset; cache invalidation incomplete"
            ),
            cache_cleared=cache_cleared,
        )

    except HTTPException:
        raise
    except RuntimeCapacityError:
        raise HTTPException(status_code=503, detail="Runtime capacity unavailable",
                            headers={"Retry-After": "1"}) from None
    except Exception as exc:
        logger.error("Unexpected reset error", error_type=type(exc).__name__)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Reset operation failed due to an internal error",
        ) from exc
