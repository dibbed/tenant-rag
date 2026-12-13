"""
Integration Service for RAG Bot

This service orchestrates all system components and manages their lifecycle.
It provides a unified interface for accessing all services and components.
"""

from __future__ import annotations

import asyncio
import time
from typing import TYPE_CHECKING, Any, TypeVar

from ragbot.analytics.analytics_dashboard import AnalyticsDashboard
from ragbot.caching import CacheManager
from ragbot.configs.settings import Settings
from ragbot.outputs.health import HealthChecker
from ragbot.outputs.logger import logger
from ragbot.outputs.metrics import MetricsManager
from ragbot.outputs.optimization_engine import OptimizationEngine
from ragbot.outputs.performance_dashboard import PerformanceDashboard
from ragbot.rag.chunkers import AdaptiveChunker
from ragbot.rag.embeddings import HuggingFaceEmbedder, OpenAIEmbedder, STEmbedder
from ragbot.rag.loaders import (
    AdvancedDocumentLoader,
    BaseLoader,
    HTMLLoader,
    PDFLoader,
    TextLoader,
)
from ragbot.rag.qa import QAChain
from ragbot.rag.retrieve import AdvancedRetriever
from ragbot.rag.store import VectorStoreFactory
from ragbot.services.document_service import DocumentService
from ragbot.services.graceful_degradation import graceful_degradation
from ragbot.services.rag_service import RAGService
from ragbot.utils.native_inference import current_native_gate, run_native
from ragbot.utils.runtime_admission import current_provider_gate

if TYPE_CHECKING:
    from collections.abc import Awaitable

_T = TypeVar("_T")

# Global instance
_integration_service: IntegrationService | None = None
_global_metrics_manager: MetricsManager | None = None


def get_global_metrics_manager() -> MetricsManager:
    """Get or create global metrics manager instance."""
    global _global_metrics_manager
    if _global_metrics_manager is None:
        _global_metrics_manager = MetricsManager()
    return _global_metrics_manager


class IntegrationService:
    """
    Main integration service that wires all components together
    """

    def __init__(self, config: Settings | None = None):
        """Initialize integration service with all components"""
        if config is not None:
            self.settings = config
        else:
            try:
                self.settings = Settings()
            except Exception:
                from ragbot.configs.settings import settings as global_settings

                self.settings = global_settings

        # Validate critical settings before initialization
        self._validate_settings()

        self.components: dict[str, Any] = {}
        self.health_checker = HealthChecker()
        # Use global metrics manager to prevent duplicate initialization
        self.metrics = get_global_metrics_manager()

        self.performance_dashboard = PerformanceDashboard(self.settings)
        self.analytics_dashboard = AnalyticsDashboard(self.settings)
        self._initialized = False
        self.optimization_engine: OptimizationEngine | None = None

    def _validate_settings(self) -> None:
        """Validate critical settings before initialization."""
        logger.info("Validating critical settings...")

        validation_errors = []
        validation_warnings = []

        # Required settings validation (provider-aware for API keys)
        # Always require data_dir
        if not getattr(self.settings, "data_dir", None):
            validation_errors.append(
                "Data directory is required for vector store and cache"
            )

        # LLM provider specific API keys
        try:
            llm_provider = getattr(
                getattr(self.settings, "llm", object()), "provider", "openai"
            )
        except Exception:
            llm_provider = "openai"
        if llm_provider == "openai":
            if not getattr(
                getattr(self.settings, "llm", object()), "platform", None
            ) and not getattr(
                getattr(self.settings, "llm", object()), "provider", None
            ):
                try:
                    import openai

                    if not openai.api_key:
                        validation_warnings.append("OpenAI API key not configured")
                except ImportError:
                    validation_warnings.append("OpenAI not available")
        elif llm_provider == "anthropic" and not getattr(
            self.settings, "anthropic_api_key", None
        ):
            validation_warnings.append("Anthropic API key not configured")


        # Log validation results
        if validation_errors:
            for error in validation_errors:
                logger.error(f"Validation error: {error}")
            logger.error("Critical validation errors found - fixing required")

        if validation_warnings:
            for warning in validation_warnings:
                logger.warning(f"Validation warning: {warning}")

        if not validation_errors:
            logger.success("Settings validation completed successfully")

    def _get_api_key_for_provider(self) -> str | None:
        """Get API key for the current provider."""
        try:
            llm_provider = getattr(self.settings.llm, "provider", "openai")

            if llm_provider == "openai":
                return getattr(self.settings, "openai_api_key", None)
            elif llm_provider == "anthropic":
                return getattr(self.settings, "anthropic_api_key", None)
            elif llm_provider == "openrouter":
                return getattr(self.settings, "openrouter_api_key", None)
            else:
                # Default to OpenAI
                return getattr(self.settings, "openai_api_key", None)
        except Exception:
            return None

    async def initialize(self) -> None:
        """Initialize all system components"""
        self._native_gate = current_native_gate()
        self._native_gate.reopen()
        self._provider_gate = current_provider_gate()
        if self._provider_gate.active:
            raise RuntimeError("Cannot initialize while providers are active")
        self._provider_gate.closing = False
        self._shutdown_complete = False
        self._closing = False
        try:
            trace_id = f"init-{id(self)}"
            logger.info("Initializing RAG system components...", trace_id=trace_id)

            # Initialize core components
            async def _timed(name: str, coro: Awaitable[_T]) -> _T:
                import time as _t

                t0 = _t.time()
                res = await coro
                dt = _t.time() - t0
                logger.info(
                    "Component initialized",
                    component=name,
                    duration=f"{dt:.2f}s",
                    trace_id=trace_id,
                )
                return res

            await _timed("loaders", self._initialize_loaders())
            await _timed("chunker", self._initialize_chunker())
            await _timed("embedder", self._initialize_embedder())
            await _timed("vector_store", self._initialize_vector_store())
            await _timed("qa_chain", self._initialize_qa_chain())
            await _timed("cache", self._initialize_cache())
            await _timed("rag_service", self._initialize_rag_service())
            await _timed("plugin_system", self._initialize_plugin_system())
            await _timed(
                "performance_dashboard", self._initialize_performance_dashboard()
            )
            await _timed("analytics_dashboard", self._initialize_analytics_dashboard())

            # Start optimization engine
            await _timed("optimization_engine", self._initialize_optimization_engine())

            # Verify all components
            await _timed("verify_components", self._verify_components())
            if self.settings.multi_tenant.enabled:
                required = ("rag_service", "vector_store", "embedder", "qa_chain")
                if any(self.components.get(name) is None for name in required):
                    raise RuntimeError("Required managed component missing")

            # Health check optional loaders
            await _timed("health_check_loaders", self._health_check_optional_loaders())

            self._initialized = True
            logger.success(
                "All system components initialized successfully", trace_id=trace_id
            )

            # Log graceful degradation metrics summary
            await self._log_graceful_degradation_summary(trace_id)

        except Exception as e:
            logger.error("Failed to initialize integration service", error_type=type(e).__name__)
            raise

    async def _initialize_loaders(self) -> None:
        """Initialize document loaders"""
        try:
            # Initialize advanced loaders
            self.components["loaders"] = AdvancedDocumentLoader()

            # Add specific loader types
            self.components["pdf_loader"] = PDFLoader()
            self.components["text_loader"] = TextLoader()
            self.components["html_loader"] = HTMLLoader()

            logger.success("Document loaders initialized")
        except Exception as e:
            await graceful_degradation.handle_component_failure(
                "loaders", e, "Document loaders initialization failed"
            )

    async def _initialize_chunker(self) -> None:
        """Initialize text chunker"""
        try:
            self.components["chunker"] = AdaptiveChunker(
                **self.settings.advanced_chunking.__dict__
            )
            logger.success("Text chunker initialized")
        except Exception as e:
            await graceful_degradation.handle_component_failure(
                "chunker", e, "Text chunker initialization failed"
            )

    async def _initialize_embedder(self) -> None:
        """Initialize embedding service"""
        try:
            provider = self.settings.embedding.provider

            if provider == "openai":
                self.components["embedder"] = OpenAIEmbedder(
                    api_key=self._get_api_key_for_provider(),
                    **self.settings.embedding.__dict__,
                )
            elif provider == "huggingface":
                self.components["embedder"] = await run_native(
                    lambda: HuggingFaceEmbedder(**self.settings.embedding.__dict__),
                    timeout=float(self.settings.embedding.timeout),
                )
            elif provider == "sentence_transformers":
                self.components["embedder"] = STEmbedder(
                    model_name=self.settings.embedding.model,
                    **self.settings.embedding.__dict__,
                )
            else:
                # Default to OpenAI
                self.components["embedder"] = OpenAIEmbedder(
                    api_key=self._get_api_key_for_provider(),
                    **self.settings.embedding.__dict__,
                )

            logger.success("Embedding service initialized")
        except Exception as e:
            await graceful_degradation.handle_component_failure(
                "embedder", e, "Embedding service initialization failed"
            )

    async def _initialize_vector_store(self) -> None:
        """Initialize vector store"""
        try:
            vector_store_config = dict(self.settings.store.__dict__)
            # Managed shared and tenant FAISS stores must use the same root
            # that the ASGI owner and maintenance protocol lock.
            store_path = str(self.settings.store_path)
            if self.settings.multi_tenant.enabled and self.settings.vector_db == "faiss":
                store_path = self.settings.store.store_path or store_path
            if store_path:
                vector_store_config["store_path"] = str(store_path)
                vector_store_config["index_path"] = str(store_path)
            if self.settings.multi_tenant.enabled:
                vector_store_config["allow_fallback"] = False

            # Align vector store embedding dimension with configured embedder
            provider = getattr(self.settings.embedding, "provider", "sentence_transformers")
            if provider in ("sentence_transformers", "huggingface"):
                vector_store_config.setdefault("embedding_dimension", 384)
                vector_store_config.setdefault("dimension", 384)
            elif provider == "openai":
                vector_store_config.setdefault("embedding_dimension", 1536)
                vector_store_config.setdefault("dimension", 1536)
            elif hasattr(self.settings.vector_store, "embedding_dimension"):
                vector_store_config.setdefault(
                    "embedding_dimension", self.settings.vector_store.embedding_dimension
                )
                vector_store_config.setdefault(
                    "dimension", self.settings.vector_store.embedding_dimension
                )

            self.components["vector_store"] = VectorStoreFactory.create_store(
                self.settings.vector_db, **vector_store_config
            )
            logger.success("Vector store initialized")
        except Exception as e:
            if self.settings.multi_tenant.enabled:
                raise RuntimeError("Required managed vector store initialization failed") from e
            await graceful_degradation.handle_component_failure(
                "vector_store", e, "Vector store initialization failed"
            )

    async def _initialize_qa_chain(self) -> None:
        """Initialize QA chain"""
        try:
            # Get LLM provider and model from settings
            llm_provider = getattr(self.settings.llm, "provider", "hf_local")
            model_name = getattr(
                self.settings.llm, "model", "microsoft/DialoGPT-medium"
            )
            max_tokens = getattr(self.settings.llm, "max_tokens", None)
            temperature = getattr(self.settings.llm, "temperature", 0.3)
            api_key = self._get_api_key_for_provider()

            # Pass retriever to QAChain if available
            retriever = self.components.get("advanced_retriever")

            self.components["qa_chain"] = QAChain(
                llm_provider=llm_provider,
                model_name=model_name,
                max_tokens=max_tokens,
                temperature=temperature,
                api_key=api_key,
                retriever=retriever,
            )
            logger.success("QA chain initialized")
        except Exception as e:
            await graceful_degradation.handle_component_failure(
                "qa_chain", e, "QA chain initialization failed"
            )

    async def _initialize_cache(self) -> None:
        """Initialize cache"""
        try:
            self.components["cache"] = CacheManager()
            await self.components["cache"].initialize()
            logger.success("Cache initialized")
        except Exception as e:
            await graceful_degradation.handle_component_failure(
                "cache", e, "Cache initialization failed"
            )

    async def _initialize_advanced_retriever(self) -> None:
        """Initialize advanced retriever"""
        try:
            retriever_config = self.settings.advanced_retrieval.__dict__
            self.components["advanced_retriever"] = AdvancedRetriever(
                vector_store=self.components["vector_store"], **retriever_config
            )
            logger.success("Advanced retriever initialized")
        except Exception as e:
            await graceful_degradation.handle_component_failure(
                "advanced_retriever", e, "Advanced retriever initialization failed"
            )

    async def _initialize_rag_service(self) -> None:
        """Initialize main RAG service"""
        try:
            advanced_retriever = self.components.get("advanced_retriever")
            performance_monitor = getattr(self, "metrics", None)

            # RAG expects loaders dict: {"text": TextLoader(), "pdf": PDFLoader(), ...}
            rag_loaders: dict[str, BaseLoader] = {}
            for loader_name, component_name in (
                ("text", "text_loader"),
                ("pdf", "pdf_loader"),
                ("html", "html_loader"),
            ):
                loader = self.components.get(component_name)
                if isinstance(loader, BaseLoader):
                    rag_loaders[loader_name] = loader

            # Initialize Document Service
            self.components["document_service"] = DocumentService(
                loaders=self.components.get("loaders"),
                chunker=self.components.get("chunker"),
                embedder=self.components.get("embedder"),
                vector_store=self.components.get("vector_store"),
                cache=self.components.get("cache"),
            )

            self.components["rag_service"] = RAGService(
                loaders=rag_loaders if rag_loaders else None,
                chunker=self.components.get("chunker"),
                embedder=self.components.get("embedder"),
                vector_store=self.components.get("vector_store"),
                qa_chain=self.components.get("qa_chain"),
                cache=self.components.get("cache"),
                advanced_retriever=advanced_retriever,
                performance_monitor=performance_monitor,
            )

            logger.success("RAG service initialized")
        except Exception as e:
            await graceful_degradation.handle_component_failure(
                "rag_service", e, "RAG service initialization failed"
            )

    async def _initialize_plugin_system(self) -> None:
        """Initialize plugin system"""
        try:
            rag_service = self.components.get("rag_service")
            if not rag_service:
                logger.error("RAG service not available for plugin initialization")
                return

            # Initialize plugin system
            success = await rag_service.initialize_plugin_system()
            if success:
                logger.success("Plugin system initialized successfully")
            else:
                logger.warning("Plugin system initialization attempted but failed")

        except Exception as e:
            logger.error("Error initializing plugin system", error_type=type(e).__name__)

    async def _initialize_performance_dashboard(self) -> None:
        """Initialize performance dashboard"""
        try:
            await self.performance_dashboard.initialize()
            logger.success("Performance dashboard initialized")
        except Exception as e:
            await graceful_degradation.handle_component_failure(
                "performance_dashboard",
                e,
                "Performance dashboard initialization failed",
            )

    async def _initialize_analytics_dashboard(self) -> None:
        """Initialize analytics dashboard"""
        try:
            await self.analytics_dashboard.initialize()
            logger.success("Analytics dashboard initialized")
        except Exception as e:
            await graceful_degradation.handle_component_failure(
                "analytics_dashboard", e, "Analytics dashboard initialization failed"
            )

    async def _initialize_optimization_engine(self) -> None:
        """Initialize optimization engine"""
        try:
            self.optimization_engine = OptimizationEngine()
            await self.optimization_engine.start()
            logger.success("Optimization engine initialized")
        except Exception as e:
            await graceful_degradation.handle_component_failure(
                "optimization_engine", e, "Optimization engine initialization failed"
            )

    async def _verify_components(self) -> None:
        """Verify all components are working"""
        logger.info("Verifying component health...")

        for component_name, component in self.components.items():
            try:
                if hasattr(component, "health_check"):
                    health = await component.health_check()
                    if health:
                        logger.info(f"✅ {component_name} - Healthy")
                    else:
                        logger.warning(f"⚠️ {component_name} - Degraded")
                else:
                    logger.info(f"✅ {component_name} - No health check available")
            except Exception as e:
                logger.warning("Component operation failed", error_type=type(e).__name__)

    async def _health_check_optional_loaders(self) -> None:
        """Health check for optional loaders"""
        optional_loaders = ["pdf_loader", "html_loader"]

        for loader_name in optional_loaders:
            loader = self.components.get(loader_name)
            if loader:
                try:
                    if hasattr(loader, "health_check"):
                        await loader.health_check()
                        logger.info(f"✅ {loader_name} health check passed")
                except Exception as e:
                    logger.warning("Component operation failed", error_type=type(e).__name__)

    async def _log_graceful_degradation_summary(self, trace_id: str) -> None:
        """Log graceful degradation metrics summary"""
        degraded_components = graceful_degradation.get_failed_components()
        if degraded_components:
            logger.warning(
                "Graceful degradation summary",
                degraded_components=degraded_components,
                trace_id=trace_id,
            )
        else:
            logger.info(
                "All components initialized successfully",
                trace_id=trace_id,
            )

    async def shutdown(self) -> None:
        """Drain managed operations before releasing their owned dependencies."""
        lock = getattr(self, "_shutdown_lock", None)
        if lock is None:
            lock = self._shutdown_lock = asyncio.Lock()
        async with lock:
            if getattr(self, "_shutdown_complete", False):
                return
            self._closing = True
            rag = self.components.get("rag_service")
            if isinstance(rag, RAGService):
                rag._admission().closing = True
            # A probe may be using the same store or providers. Reject new
            # probes and wait for the already admitted one before closing them.
            probe_idle = getattr(self, "_health_probe_idle", None)
            if probe_idle is not None:
                await probe_idle.wait()
            logger.info("Shutting down integration service")
            # Stop producers first. Critical operation and native drains must
            # never be abandoned merely because a two-second timer elapsed.
            for component in (self.optimization_engine, self.performance_dashboard,
                              self.analytics_dashboard):
                if component is not None and hasattr(component, "shutdown"):
                    try:
                        await component.shutdown()
                    except Exception as error:
                        logger.warning("Background component shutdown failed",
                                       error_type=type(error).__name__)
            if rag is not None:
                await rag.shutdown()
            native_gate = getattr(self, "_native_gate", None) or current_native_gate()
            provider_gate = getattr(self, "_provider_gate", None) or current_provider_gate()
            await native_gate.close()
            await provider_gate.close()
            closed = {id(rag)}
            errors = []
            for name, owned_component in reversed(list(self.components.items())):
                if id(owned_component) in closed:
                    continue
                closed.add(id(owned_component))
                try:
                    if hasattr(owned_component, "shutdown"):
                        await owned_component.shutdown()
                    elif hasattr(owned_component, "cleanup"):
                        await owned_component.cleanup()
                    elif hasattr(owned_component, "close"):
                        await owned_component.close()
                except Exception as error:
                    errors.append(name)
                    logger.warning("Component shutdown failed", component=name,
                                   error_type=type(error).__name__)
            self._initialized = False
            self._shutdown_complete = True
            if errors:
                raise RuntimeError("Integration shutdown incomplete")
            logger.info("Integration service shutdown completed")

    async def health_check(self) -> dict[str, Any]:
        """Readiness is not liveness: required probe failure prevents readiness."""
        result: dict[str, Any] = {
            "status": "unhealthy",
            "timestamp": time.time(),
            "components": {},
            "issues": [],
        }
        if (not self._initialized or getattr(self, "_shutdown_complete", False)
                or getattr(self, "_closing", False)):
            result["issues"].append("Service not initialized")
            return result
        if getattr(self, "_health_probe_running", False):
            result["issues"].append("Readiness probe busy")
            return result
        self._health_probe_running = True
        probe_idle = getattr(self, "_health_probe_idle", None)
        if probe_idle is None:
            probe_idle = self._health_probe_idle = asyncio.Event()
        probe_idle.clear()
        try:
            required = {
                name: self.components.get(name)
                for name in ("rag_service", "vector_store", "embedder", "qa_chain")
            }
            multi_tenant = getattr(getattr(self, "settings", None), "multi_tenant", None)
            if getattr(multi_tenant, "enabled", False):
                required["postgresql"] = getattr(required["rag_service"], "tenant_manager", None)
            async with asyncio.timeout(10.0):
                for name, component in required.items():
                    observed = "missing"
                    if component is not None:
                        if not hasattr(component, "health_check"):
                            observed = "unknown"
                        else:
                            try:
                                health = await component.health_check()
                                value = health.get("status", "unknown")
                                if isinstance(value, str) and value in {
                                    "healthy", "degraded", "unhealthy", "unknown",
                                }:
                                    observed = value
                                else:
                                    observed = "unknown"
                                if health.get("test_successful") is False:
                                    observed = "unhealthy"
                            except Exception:
                                observed = "unhealthy"
                    # Only publish fixed categories; never nested probe payloads.
                    result["components"][name] = {"status": observed}
                    if observed != "healthy":
                        result["issues"].append(f"{name}: {observed}")
            if getattr(self, "_closing", False):
                result["issues"].append("Service shutting down")
            if not result["issues"]:
                result["status"] = "healthy"
            return result
        except TimeoutError:
            result["issues"].append("Readiness probe deadline exceeded")
            return result
        finally:
            self._health_probe_running = False
            probe_idle.set()

    def get_component(self, name: str) -> Any | None:
        """Get a component by name"""
        return self.components.get(name)

    def get_rag_service(self) -> RAGService | None:
        """Get the RAG service"""
        return self.components.get("rag_service")

    async def get_performance_summary(self) -> dict[str, Any]:
        """Get performance summary from the performance dashboard."""
        return await self.performance_dashboard.get_performance_summary()

    async def get_resource_summary(self) -> dict[str, Any]:
        """Get resource summary from the performance dashboard."""
        return await self.performance_dashboard.get_resource_summary()

    async def get_metrics_summary(self) -> dict[str, Any]:
        """Get metrics summary from all components"""
        summary: dict[str, Any] = {
            "timestamp": time.time(),
            "system": {},
            "components": {},
        }

        # System-level metrics
        if hasattr(self.metrics, "get_metrics_summary"):
            summary["system"] = self.metrics.get_metrics_summary()

        # Component-level metrics
        for component_name, component in self.components.items():
            try:
                if hasattr(component, "get_metrics_summary"):
                    summary["components"][
                        component_name
                    ] = await component.get_metrics_summary()
            except Exception as e:
                logger.warning("Error getting metrics for", error_type=type(e).__name__)

        return summary

    async def record_document_type(self, doc_type: str) -> None:
        """Record an ingested document type in analytics."""
        await self.analytics_dashboard.record_document_type(doc_type)

    async def track_user_action(
        self, user_id: str, action: str, metadata: dict[str, Any] | None = None
    ) -> None:
        """Track user action in analytics dashboard"""
        if self.analytics_dashboard:
            await self.analytics_dashboard.track_user_action(user_id, action, metadata)

    async def record_satisfaction_feedback(
        self,
        user_id: str,
        query: str,
        answer: str,
        rating: int,
        feedback_text: str | None = None,
    ) -> None:
        """Record user satisfaction feedback"""
        if self.analytics_dashboard:
            await self.analytics_dashboard.record_satisfaction_feedback(
                user_id, query, answer, rating, feedback_text
            )

    async def get_user_analytics(self, user_id: str) -> dict[str, Any]:
        """Get analytics for specific user"""
        if self.analytics_dashboard:
            return await self.analytics_dashboard.get_user_analytics(user_id)
        return {"user_id": user_id, "behavior_insights": {}, "satisfaction_profile": {}}

    async def get_analytics_report(self, days: int = 30) -> dict[str, Any]:
        """Get analytics report"""
        if self.analytics_dashboard:
            return await self.analytics_dashboard.get_analytics_report(days=days)
        return {}

    async def get_analytics_dashboard(self) -> Any:
        """Get analytics dashboard instance"""
        return self.analytics_dashboard


async def get_integration_service(*, fresh_owner: bool = False) -> IntegrationService:
    """Get singleton; a managed ASGI owner must not adopt a preopened instance."""
    global _integration_service
    if fresh_owner and _integration_service is not None:
        raise RuntimeError("Managed API requires a freshly initialized service")
    if _integration_service is None:
        candidate = IntegrationService()
        try:
            await candidate.initialize()
        except BaseException:
            await candidate.shutdown()
            raise
        _integration_service = candidate
    return _integration_service


async def shutdown_integration_service(service: IntegrationService | None = None) -> None:
    """Close the specified lifespan-owned service once, or the legacy singleton."""
    global _integration_service
    target = service if service is not None else _integration_service
    if target is not None:
        try:
            await target.shutdown()
        finally:
            if target is _integration_service:
                _integration_service = None
