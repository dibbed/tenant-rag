"""Exploratory paired statistics with document-family cluster resampling."""

from __future__ import annotations

import math
import random
from collections import defaultdict
from statistics import mean, stdev
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence


def document_components(gold: Mapping[str, Sequence[str]]) -> dict[str, str]:
    """Group queries linked by any gold document, including transitive links."""
    parent = dict.fromkeys(gold, "")
    for q in gold:
        parent[q] = q

    def root(q: str) -> str:
        while parent[q] != q:
            q = parent[q]
        return q

    owners: dict[str, str] = {}
    for q, docs in sorted(gold.items()):
        for doc in docs:
            if doc in owners:
                a, b = root(q), root(owners[doc])
                parent[max(a, b)] = min(a, b)
            else:
                owners[doc] = q
    return {q: root(q) for q in sorted(gold)}


def clustered_paired_stats(
    deltas: Mapping[str, float],
    groups: Mapping[str, str],
    *,
    samples: int = 2000,
    seed: int = 20261210,
    tolerance: float = 1e-8,
) -> dict[str, Any]:
    """Bootstrap query-weighted paired mean by resampling whole groups.

    Monte Carlo sign-flips are performed at group level. This is exploratory:
    shared templates or unobserved dependence may remain between groups.
    """
    if not deltas or not set(deltas) <= set(groups) or samples < 100:
        raise ValueError("Invalid paired group data or bootstrap sample count")
    if any(not math.isfinite(x) for x in deltas.values()) or tolerance < 0:
        raise ValueError("Invalid deltas or tolerance")
    by_group: dict[str, list[float]] = defaultdict(list)
    for q in sorted(deltas):
        by_group[groups[q]].append(deltas[q])
    clusters = list(by_group.values())
    values = list(deltas.values())
    observed = mean(values)
    result: dict[str, Any] = {
        "queries": len(values), "clusters": len(clusters), "mean_delta": observed,
        "effect_size_dz": observed / stdev(values) if len(values) > 1 and stdev(values) > 0 else None,
        "seed": seed, "samples": samples,
    }
    if len(clusters) < 2:
        return {**result, "mean_ci95": None, "win_rate_ci95": None, "loss_rate_ci95": None, "permutation_p": None}
    rng = random.Random(seed)
    means, wins, losses = [], [], []
    sums = [sum(c) for c in clusters]
    extreme = 0
    for _ in range(samples):
        draw = [v for i in rng.choices(range(len(clusters)), k=len(clusters)) for v in clusters[i]]
        means.append(mean(draw))
        wins.append(sum(v > tolerance for v in draw) / len(draw))
        losses.append(sum(v < -tolerance for v in draw) / len(draw))
        permuted = sum(x * rng.choice((-1, 1)) for x in sums) / len(values)
        extreme += abs(permuted) >= abs(observed) - 1e-12

    def interval(vals: list[float]) -> list[float]:
        vals.sort()
        return [vals[int(0.025 * (samples - 1))], vals[int(0.975 * (samples - 1))]]

    return {**result, "mean_ci95": interval(means), "win_rate_ci95": interval(wins),
            "loss_rate_ci95": interval(losses), "permutation_p": (extreme + 1) / (samples + 1)}


def holm_adjust(p_values: Mapping[str, float]) -> dict[str, float]:
    """Holm step-down adjusted p-values for a specified comparison family."""
    running = 0.0
    result = {}
    for i, (name, p) in enumerate(sorted(p_values.items(), key=lambda x: (x[1], x[0]))):
        if not 0 <= p <= 1:
            raise ValueError("Invalid p-value")
        running = max(running, min(1.0, p * (len(p_values) - i)))
        result[name] = running
    return result
