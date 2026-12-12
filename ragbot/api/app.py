"""FastAPI Application factory and lifecycle management."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from typing import TYPE_CHECKING, Any

from fastapi import FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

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
from ragbot.outputs.logger import logger
from ragbot.services.integration_service import (
    get_integration_service,
    shutdown_integration_service,
)

if TYPE_CHECKING:
    from collections.abc import AsyncIterator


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

    # Requests refused after authentication get the same 429 body as the others
    app.add_exception_handler(RateLimitExceeded, rate_limit_exceeded_handler)

    # Global unhandled exception handler to prevent leaking internal tracebacks
    @app.exception_handler(Exception)
    async def unhandled_exception_handler(
        request: Request, exc: Exception
    ) -> JSONResponse:
        logger.error(
            f"Unhandled exception on {request.method} {request.url.path}: {exc}",
            exc_info=True,
        )
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={"detail": "An internal server error occurred"},
        )

    # Security (C5): report the effective authentication mode at startup.
    log_access_mode_warnings()

    # Security (C9, C10, C11): report the effective edge protection settings.
    log_edge_protection_mode(edge_config)

    # Include API routes
    app.include_router(api_router)

    return app


app = create_app()
