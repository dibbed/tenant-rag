"""FastAPI Application factory and lifecycle management."""

from __future__ import annotations

import asyncio
import uuid
from contextlib import asynccontextmanager, suppress
from typing import TYPE_CHECKING, Any

from fastapi import FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.datastructures import MutableHeaders

from ragbot import __version__
from ragbot.api.access_mode import log_access_mode_warnings
from ragbot.api.edge.config import (
    build_rate_limiter,
    load_edge_config,
    log_edge_protection_mode,
)
from ragbot.api.edge.rate_limiter import RateLimitExceeded, rate_limit_exceeded_handler
from ragbot.api.middleware.body_size_limit import BodySizeLimitMiddleware
from ragbot.api.middleware.rate_limit import RateLimitMiddleware
from ragbot.api.middleware.trusted_proxy import TrustedProxyMiddleware
from ragbot.api.routes import router as api_router
from ragbot.outputs.logger import logger, loguru_logger
from ragbot.services.integration_service import (
    get_integration_service,
    shutdown_integration_service,
)

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

    from starlette.types import ASGIApp, Message, Receive, Scope, Send


def _route_category(path: str) -> str:
    if path == "/api/v1/query":
        return "query"
    if path == "/api/v1/documents/reset":
        return "reset"
    if path in {"/api/v1/documents/text", "/api/v1/documents/upload", "/api/v1/documents/url"}:
        return "ingest"
    if path in {"/health", "/health/live", "/api/v1/health"}:
        return "health"
    return "other"


def _record_http_outcome(path: str, status_code: int) -> None:
    with suppress(Exception):
        from ragbot.outputs.metrics import metrics_manager
        metrics_manager.record_http_response(_route_category(path), status_code)


class RequestCorrelationMiddleware:
    """Server-generated correlation and observed response counts, no raw path labels."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        request_id = uuid.uuid4().hex
        scope.setdefault("state", {})["request_id"] = request_id

        async def send_with_id(message: Message) -> None:
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message)["X-Request-ID"] = request_id
                scope["state"]["response_started"] = True
                _record_http_outcome(scope["path"], message["status"])
            await send(message)

        with loguru_logger.contextualize(request_id=request_id):
            await self.app(scope, receive, send_with_id)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    from ragbot.api.serving_topology import serving_owner
    from ragbot.configs.settings import settings

    # Acquire outside the service startup exception handler: a competing
    # owner is a fatal startup error, not a degraded service.
    with serving_owner(settings):
        async with _service_lifespan(app):
            yield


@asynccontextmanager
async def _service_lifespan(app: FastAPI) -> AsyncIterator[None]:
    """
    Application lifespan context manager.

    Initializes heavy services (retriever, embedder, vector store, QA chain)
    once on startup and ensures clean shutdown and resource release on exit.
    """
    from ragbot.configs.settings import settings

    logger.info("Initializing RAGBot API application lifecycle...")
    service = getattr(app.state, "integration_service", None)
    rate_limiter = getattr(app.state, "rate_limiter", None)
    try:
        try:
            if service is None:
                if settings.multi_tenant.enabled:
                    service = await get_integration_service(fresh_owner=True)
                else:
                    service = await get_integration_service()
            elif not getattr(service, "_initialized", False):
                await service.initialize()
            app.state.integration_service = service
            app.state.rag_service = service.get_rag_service()
            if settings.multi_tenant.enabled and app.state.rag_service is None:
                raise RuntimeError("Required managed RAG service missing")
            rag = app.state.rag_service
            plugins_cfg = getattr(settings, "plugins", object())
            if rag and (getattr(plugins_cfg, "enabled", False) or getattr(
                settings, "auto_load_plugins", False
            )) and hasattr(rag, "initialize_plugin_system"):
                await rag.initialize_plugin_system()
            logger.info("RAGBot application services initialized successfully")
        except Exception as exc:
            logger.error("Shared service startup failed", error_type=type(exc).__name__)
            app.state.integration_service = None
            app.state.rag_service = None
            if settings.multi_tenant.enabled:
                raise RuntimeError("Managed service startup failed") from exc

        if rate_limiter is not None:
            rate_limiter.start_background_sweep()
        yield
    finally:
        # Keep ownership held throughout every cleanup step, including when
        # cancellation arrives before or during rate limiter/plugin shutdown.
        async def cleanup_services() -> None:
            try:
                if rate_limiter is not None:
                    await rate_limiter.aclose()
            finally:
                try:
                    rag = getattr(app.state, "rag_service", None)
                    if rag and getattr(rag, "plugin_manager", None):
                        try:
                            for pid in list(rag.plugin_manager.active_plugins):
                                await rag.plugin_manager.stop_plugin(pid)
                        except Exception as exc:
                            logger.warning("Plugin shutdown failed", error_type=type(exc).__name__)
                    if service is not None:
                        await shutdown_integration_service(service)
                    logger.info("RAGBot API application shutdown complete")
                finally:
                    app.state.integration_service = None
                    app.state.rag_service = None

        cleanup = asyncio.create_task(cleanup_services())
        cancelled = False
        while not cleanup.done():
            try:
                await asyncio.shield(cleanup)
            except asyncio.CancelledError:
                cancelled = True
        cleanup.result()
        if cancelled:
            raise asyncio.CancelledError


def create_app(lifespan_context: Any = lifespan) -> FastAPI:
    """Create and configure the FastAPI application."""
    app = FastAPI(
        title="TenantRAG API",
        description="Multi-Tenant RAG Microservice for SaaS Backends",
        version=__version__,
        lifespan=lifespan_context,
    )

    # Security (C9, C10, C11): edge protection settings. An invalid trusted
    # proxy entry, an invalid origin, or SECURITY_CORS_ALLOWED_ORIGINS='*'
    # outside ENVIRONMENT=development stops startup here.
    edge_config = load_edge_config()
    rate_limiter = build_rate_limiter(edge_config)
    app.state.edge_config = edge_config
    app.state.rate_limiter = rate_limiter

    # Middleware, outermost first:
    #   TrustedProxyMiddleware   sets the Client Address (SECURITY_TRUSTED_PROXIES)
    #   CORSMiddleware           answers preflights; CORS headers on every response
    #   RateLimitMiddleware      counts requests without credentials before the body
    #   BodySizeLimitMiddleware  rejects oversized bodies before and while reading
    # Starlette runs the middleware added last first, so they are added in
    # reverse order.
    app.add_middleware(BodySizeLimitMiddleware)
    app.add_middleware(RateLimitMiddleware, limiter=rate_limiter)
    app.add_middleware(CORSMiddleware, **edge_config.cors.middleware_options())
    app.add_middleware(TrustedProxyMiddleware, trusted_proxies=edge_config.trusted_proxies)

    app.add_middleware(RequestCorrelationMiddleware)

    # Requests refused after authentication get the same 429 body as the others
    app.add_exception_handler(RateLimitExceeded, rate_limit_exceeded_handler)

    # Global unhandled exception handler to prevent leaking internal tracebacks
    @app.exception_handler(Exception)
    async def unhandled_exception_handler(
        request: Request, exc: Exception
    ) -> JSONResponse:
        logger.error(
            "Unhandled API exception",
            method=request.method,
            request_id=getattr(request.state, "request_id", None),
            error_type=type(exc).__name__,
        )
        if not getattr(request.state, "response_started", False):
            _record_http_outcome(request.url.path, 500)
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={"detail": "An internal server error occurred"},
            headers={"X-Request-ID": getattr(request.state, "request_id", uuid.uuid4().hex)},
        )

    # Security (C5): report the effective authentication mode at startup.
    log_access_mode_warnings()

    # Security (C9, C10, C11): report the effective edge protection settings.
    log_edge_protection_mode(edge_config)

    # Include API routes
    app.include_router(api_router)

    return app


app = create_app()
