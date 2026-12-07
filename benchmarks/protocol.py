"""Hardware/environment telemetry and percentile statistics for reproducible benchmarks."""

from __future__ import annotations

import math
import os
import platform
import subprocess
import sys
from datetime import datetime, timezone
from statistics import mean, median
from typing import Any

import psutil


def percentile_ms(samples_ms: list[float], pct: float) -> float:
    """Nearest-rank percentile in milliseconds."""
    if not samples_ms:
        return 0.0
    ordered = sorted(samples_ms)
    idx = max(0, min(len(ordered) - 1, math.ceil((pct / 100.0) * len(ordered)) - 1))
    return round(float(ordered[idx]), 4)


def summarize_latencies_ms(samples_ms: list[float]) -> dict[str, float]:
    """Compute min, mean, p50, p95, p99, and max latency summary in ms."""
    if not samples_ms:
        return {"count": 0, "min_ms": 0.0, "mean_ms": 0.0, "p50_ms": 0.0, "p95_ms": 0.0, "p99_ms": 0.0, "max_ms": 0.0}
    return {
        "count": len(samples_ms),
        "min_ms": round(float(min(samples_ms)), 4),
        "mean_ms": round(float(mean(samples_ms)), 4),
        "p50_ms": round(float(median(samples_ms)), 4),
        "p95_ms": percentile_ms(samples_ms, 95.0),
        "p99_ms": percentile_ms(samples_ms, 99.0),
        "max_ms": round(float(max(samples_ms)), 4),
    }


def _git_head_sha() -> str:
    try:
        res = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            capture_output=True,
            text=True,
            check=False,
            timeout=5,
        )
        return res.stdout.strip() or "unknown"
    except Exception:
        return "unknown"


def capture_environment_metadata() -> dict[str, Any]:
    """Capture explicit machine, OS, Python, and process context for benchmark reports."""
    vm = psutil.virtual_memory()
    return {
        "timestamp_utc": datetime.now(tz=timezone.utc).isoformat(),
        "git_sha": _git_head_sha(),
        "platform": platform.platform(),
        "machine": platform.machine(),
        "processor": platform.processor(),
        "python_version": sys.version.split()[0],
        "cpu_count_logical": os.cpu_count() or 1,
        "cpu_count_physical": psutil.cpu_count(logical=False) or 1,
        "total_ram_gb": round(vm.total / (1024**3), 2),
        "available_ram_gb": round(vm.available / (1024**3), 2),
    }
