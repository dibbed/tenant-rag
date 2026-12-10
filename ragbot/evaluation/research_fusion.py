"""Opt-in research fusion primitives; no production defaults are changed."""

from __future__ import annotations

import math
from dataclasses import dataclass
from statistics import mean, median
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence


@dataclass(frozen=True, slots=True)
class Candidate:
    tenant_id: str
    passage_id: str
    score: float


def _unique(items: Sequence[Candidate], tenant: str) -> list[Candidate]:
    seen: set[str] = set()
    result = []
    for item in items:
        if item.tenant_id != tenant or not item.passage_id:
            raise ValueError("Invalid candidate identity or tenant scope")
        if not math.isfinite(item.score):
            raise ValueError("Non-finite candidate score")
        if item.passage_id not in seen:
            result.append(item)
            seen.add(item.passage_id)
    return result


def _normalize(items: list[Candidate], method: str) -> dict[str, float]:
    if not items:
        return {}
    if method == "rank":
        return {x.passage_id: 1 / i for i, x in enumerate(items, 1)}
    lo = min(x.score for x in items)
    hi = max(x.score for x in items)
    # Equal scores express equal evidence; missing candidates receive zero.
    if lo == hi:
        return dict.fromkeys((x.passage_id for x in items), 1.0)
    # Scale before subtraction to avoid overflow for finite extreme scores.
    scale = max(abs(lo), abs(hi))
    return {
        x.passage_id: (x.score / scale - lo / scale) / (hi / scale - lo / scale)
        for x in items
    }


def fuse(
    sparse: Sequence[Candidate],
    dense: Sequence[Candidate],
    *,
    tenant: str,
    method: str = "rrf",
    sparse_weight: float = 0.5,
    rank_constant: int = 60,
    normalization: str = "minmax",
) -> list[Candidate]:
    """Fuse pre-scoped ranked lists. Reject foreign candidates before fusion.

    RRF is conventional unweighted RRF; linear uses sparse_weight.
    Inputs must use higher-is-better scores and rank order from the retriever.
    """
    if not tenant or method not in {"rrf", "linear"}:
        raise ValueError("Invalid tenant or fusion method")
    if not 0 <= sparse_weight <= 1 or rank_constant < 1:
        raise ValueError("Invalid fusion parameter")
    if normalization not in {"minmax", "rank"}:
        raise ValueError("Invalid normalization")
    left, right = _unique(sparse, tenant), _unique(dense, tenant)
    scores: dict[str, float] = {}
    if method == "rrf":
        for items in (left, right):
            for rank, item in enumerate(items, 1):
                scores[item.passage_id] = scores.get(item.passage_id, 0) + 1 / (rank_constant + rank)
    else:
        for items, weight in ((left, sparse_weight), (right, 1 - sparse_weight)):
            if weight == 0:
                continue
            for pid, score in _normalize(items, normalization).items():
                scores[pid] = scores.get(pid, 0) + weight * score
    return [Candidate(tenant, pid, score) for pid, score in sorted(scores.items(), key=lambda x: (-x[1], x[0]))]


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
