"""Deterministic, tenant-scoped fusion research regression tests."""
import math

import pytest

from ragbot.evaluation.research_fusion import Candidate, fuse, paired_deltas


def c(pid: str, score: float, tenant: str = "a") -> Candidate:
    return Candidate(tenant, pid, score)


def test_rrf_demotes_sparse_first_when_other_candidate_has_consensus() -> None:
    result = fuse([c("a", 9), c("b", 1)], [c("b", 0.9)], tenant="a", method="rrf")
    assert [x.passage_id for x in result] == ["b", "a"]
    assert result[0].score == pytest.approx(1 / 62 + 1 / 61)


def test_linear_handles_negative_constant_and_missing_scores() -> None:
    result = fuse([c("a", 10), c("b", 1)], [c("b", -2), c("c", -2)],
                  tenant="a", method="linear", sparse_weight=0.8)
    assert [x.passage_id for x in result] == ["a", "b", "c"]
    assert [x.score for x in result] == pytest.approx([0.8, 0.2, 0.2])


def test_duplicates_are_not_double_counted_and_ties_are_stable() -> None:
    result = fuse([c("z", 1), c("z", 1), c("a", 0)], [c("a", 1)],
                  tenant="a", method="rrf")
    assert result[0].passage_id == "a"
    assert result[0].score == pytest.approx(1 / 62 + 1 / 61)
    assert fuse([c("z", 2)], [c("a", 2)], tenant="a", method="rrf")[0].passage_id == "a"


@pytest.mark.parametrize("bad", [math.nan, math.inf, -math.inf])
def test_invalid_scores_fail_closed(bad: float) -> None:
    with pytest.raises(ValueError):
        fuse([c("a", bad)], [], tenant="a", method="linear")


def test_foreign_candidate_is_rejected_even_with_zero_weight() -> None:
    with pytest.raises(ValueError):
        fuse([c("same", 1)], [c("same", 1, "b")], tenant="a", method="linear", sparse_weight=1)


def test_pairing_is_strict_and_counts_severe_regression() -> None:
    result = paired_deltas({"1": 1.0, "2": 0.5, "3": 0.0}, {"1": 0.5, "2": 0.5, "3": 0.5})
    assert (result["wins"], result["ties"], result["losses"]) == (1, 1, 1)
    assert result["severe_losses"] == 1
    with pytest.raises(ValueError):
        paired_deltas({"1": 1.0}, {"2": 1.0})
