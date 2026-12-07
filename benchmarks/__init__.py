"""Reproducible benchmark suite and hardware protocol for TenantRAG Phase 4.3."""

from .protocol import capture_environment_metadata, summarize_latencies_ms
from .suite import run_all_benchmarks

__all__ = [
    "capture_environment_metadata",
    "run_all_benchmarks",
    "summarize_latencies_ms",
]
