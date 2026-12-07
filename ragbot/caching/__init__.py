"""Caching system components."""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .adaptive_cache import AdaptiveCache
    from .cache_manager import CacheManager, cache_manager
    from .cache_metrics import (
        CacheHealthChecker,
        CacheMetricsCollector,
        CachePerformanceAnalyzer,
    )
    from .cache_strategies import (
        CacheStrategy,
        CacheStrategyFactory,
        CacheStrategyManager,
    )
    from .semantic_cache import CacheEntry, SemanticCache

_LAZY_EXPORTS: dict[str, tuple[str, str]] = {
    "AdaptiveCache": ("ragbot.caching.adaptive_cache", "AdaptiveCache"),
    "CacheEntry": ("ragbot.caching.semantic_cache", "CacheEntry"),
    "CacheHealthChecker": ("ragbot.caching.cache_metrics", "CacheHealthChecker"),
    "CacheManager": ("ragbot.caching.cache_manager", "CacheManager"),
    "CacheMetricsCollector": ("ragbot.caching.cache_metrics", "CacheMetricsCollector"),
    "CachePerformanceAnalyzer": ("ragbot.caching.cache_metrics", "CachePerformanceAnalyzer"),
    "CacheStrategy": ("ragbot.caching.cache_strategies", "CacheStrategy"),
    "CacheStrategyFactory": ("ragbot.caching.cache_strategies", "CacheStrategyFactory"),
    "CacheStrategyManager": ("ragbot.caching.cache_strategies", "CacheStrategyManager"),
    "SemanticCache": ("ragbot.caching.semantic_cache", "SemanticCache"),
    "cache_manager": ("ragbot.caching.cache_manager", "cache_manager"),
}

__all__ = [
    "AdaptiveCache",
    "CacheEntry",
    "CacheHealthChecker",
    "CacheManager",
    "CacheMetricsCollector",
    "CachePerformanceAnalyzer",
    "CacheStrategy",
    "CacheStrategyFactory",
    "CacheStrategyManager",
    "SemanticCache",
    "cache_manager",
]


def __getattr__(name: str) -> Any:
    target = _LAZY_EXPORTS.get(name)
    if target is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    module_name, attr_name = target
    value = getattr(import_module(module_name), attr_name)
    globals()[name] = value
    return value
