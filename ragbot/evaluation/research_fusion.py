"""Research fusion API and matched per-query statistics."""
from __future__ import annotations

import math
from statistics import mean, median
from typing import TYPE_CHECKING, Any

from ragbot.rag.retrieve.fusion import Candidate as Candidate
from ragbot.rag.retrieve.fusion import fuse as fuse

if TYPE_CHECKING:
    from collections.abc import Mapping


def paired_deltas(
    baseline: Mapping[str, float],
    alternative: Mapping[str, float],
    *,
    tolerance: float = 1e-8,
    severe_threshold: float = 0.25,
) -> dict[str, Any]:
    """Compare matched query IDs only; positive differences favor alternative."""
    if baseline.keys() != alternative.keys() or not baseline:
        raise ValueError("Paired comparisons require identical nonempty query IDs")
    if not math.isfinite(tolerance) or not math.isfinite(severe_threshold) or tolerance < 0 or severe_threshold <= tolerance:
        raise ValueError("Invalid comparison thresholds")
    delta = {q: alternative[q] - baseline[q] for q in sorted(baseline)}
    if not all(math.isfinite(x) for x in delta.values()):
        raise ValueError("Non-finite metric difference")
    n = len(delta)
    wins = sum(d > tolerance for d in delta.values())
    losses = sum(d < -tolerance for d in delta.values())
    return {
        "count": n, "wins": wins, "ties": n - wins - losses, "losses": losses,
        "win_rate": wins / n, "loss_rate": losses / n,
        "mean_delta": mean(delta.values()), "median_delta": median(delta.values()),
        "severe_losses": sum(d <= -severe_threshold for d in delta.values()),
        "tolerance": tolerance, "severe_threshold": severe_threshold,
        "deltas": delta,
        "largest_regressions": sorted(delta, key=lambda q: (delta[q], q))[:5],
        "largest_improvements": sorted(delta, key=lambda q: (-delta[q], q))[:5],
    }
