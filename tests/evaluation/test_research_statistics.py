"""Clustered comparison tests."""

import pytest

from ragbot.evaluation.research_statistics import (
    clustered_paired_stats,
    document_components,
    holm_adjust,
)


def test_transitive_gold_groups() -> None:
    result = document_components({"q1": ["a"], "q2": ["a", "b"], "q3": ["b"], "q4": ["c"]})
    assert result["q1"] == result["q2"] == result["q3"]
    assert result["q4"] != result["q1"]


def test_constant_effect_and_reproducibility() -> None:
    args = ({"a": 0.1, "b": 0.1}, {"a": "x", "b": "y"})
    result = clustered_paired_stats(*args, samples=100)
    assert result["mean_ci95"] == pytest.approx([0.1, 0.1])
    assert result["effect_size_dz"] is None
    assert result == clustered_paired_stats(*args, samples=100)


def test_single_cluster_inconclusive() -> None:
    result = clustered_paired_stats({"a": 0.1, "b": -0.1}, {"a": "x", "b": "x"}, samples=100)
    assert result["mean_ci95"] is None
    assert result["permutation_p"] is None


def test_holm() -> None:
    assert holm_adjust({"x": 0.01, "y": 0.03, "z": 0.04}) == pytest.approx({"x": 0.03, "y": 0.06, "z": 0.06})
