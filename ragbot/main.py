"""
Package entry point to start the RAGBot HTTP API server.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

import uvicorn

# Ensure project root is in sys.path when invoked directly
project_root = Path(__file__).resolve().parent.parent
if str(project_root) not in sys.path:
    sys.path.insert(0, str(project_root))

from ragbot.outputs.logger import logger  # noqa: E402,I001  # Preserve direct script execution after path bootstrap.


def main() -> None:
    """Launch the TenantRAG FastAPI application server using Uvicorn."""
    parser = argparse.ArgumentParser(
        prog="tenantrag",
        description="TenantRAG API Server - Multi-tenant Retrieval-Augmented Generation HTTP API",
    )
    parser.add_argument(
        "--host",
        type=str,
        default=os.getenv("HOST", "0.0.0.0"),  # nosec B104 - intentional public API bind
        help="Host IP to bind the HTTP server to (default: 0.0.0.0)",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=int(os.getenv("PORT", "8000")),
        help="Port to bind the HTTP server to (default: 8000)",
    )
    parser.add_argument(
        "--reload",
        action="store_true",
        default=os.getenv("RELOAD", "false").lower() == "true",
        help="Enable auto-reload for local development",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=int(os.getenv("WORKERS", "1")),
        help="Number of worker processes (default: 1)",
    )

    args, _ = parser.parse_known_args()

    from ragbot.configs.settings import settings

    if args.workers < 1:
        parser.error("--workers must be positive")
    if settings.multi_tenant.enabled and args.workers > 1 and not args.reload:
        parser.error("Multi-tenant serving requires one worker; shared index mutation is not distributed-safe")

    logger.info(
        f"Starting RAGBot API server on {args.host}:{args.port} (workers: {args.workers})"
    )

    try:
        uvicorn.run(
            "ragbot.api.app:app",
            host=args.host,
            port=args.port,
            reload=args.reload,
            workers=args.workers if not args.reload else 1,
            # Security (C9): only TrustedProxyMiddleware (SECURITY_TRUSTED_PROXIES)
            # may trust forwarded headers, so uvicorn must not rewrite the client.
            proxy_headers=False,
        )
    except KeyboardInterrupt:
        logger.info("RAGBot API server stopped by user")
    except Exception as exc:
        logger.error(f"Failed to start RAGBot API server: {exc}")
        sys.exit(1)


if __name__ == "__main__":
    main()
