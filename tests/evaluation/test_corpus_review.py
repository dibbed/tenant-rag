"""Blind review packets and independent submission validation."""
from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from ragbot.evaluation.corpus import verify_corpus_manifest
from ragbot.evaluation.corpus_review import (
    compare_submissions,
    export_review,
    validate_submission,
)

CORPUS = Path(__file__).resolve().parents[2] / "evals/bilingual_corpus_v3_candidate"


def test_blind_packet_is_scoped_and_exclusive(tmp_path: Path) -> None:
    target = tmp_path / "packet.json"
    export_review(CORPUS, "candidate_beta", target)
    packet = json.loads(target.read_text(encoding="utf-8"))
    assert len(packet["questions"]) == 40
    assert len(packet["documents"]) == 30
    assert all(d["tenant_id"] == "candidate_beta" for d in packet["documents"])
    assert all(set(q) == {"query_id", "tenant_id", "language", "question", "conversation_history"} for q in packet["questions"])
    assert all("metadata" not in d for d in packet["documents"])
    with pytest.raises(FileExistsError):
        export_review(CORPUS, "candidate_beta", target)
    with pytest.raises(ValueError, match="Unverified"):
        verify_corpus_manifest(CORPUS)


def _submission(tmp_path: Path, **changes: object) -> tuple[Path, Path]:
    packet_path = tmp_path / "packet.json"
    export_review(CORPUS, "candidate_beta", packet_path)
    packet = json.loads(packet_path.read_text(encoding="utf-8"))
    q = packet["questions"][0]
    doc = packet["documents"][0]
    row = {"query_id": q["query_id"], "answerable": True, "answer": "test fixture only",
           "required_passages": [doc["passage_id"]], "alternative_passage_sets": [],
           "grades": {doc["passage_id"]: 3}, "reason": "test fixture only"}
    row.update(changes)
    submission = tmp_path / "submission.json"
    submission.write_text(json.dumps({"reviewer_id": "test-fixture", "reviewed_at": "2026-12-10",
        "language_competency": "test fixture", "packet_sha256": packet["packet_sha256"],
        "judgments": [row]}), encoding="utf-8")
    return packet_path, submission


def test_cli_export_and_partial_validation(tmp_path: Path) -> None:
    from ragbot.cli import _build_parser

    packet, submission = _submission(tmp_path)
    output = tmp_path / "cli-packet.json"
    parser = _build_parser()
    args = parser.parse_args(["corpus-review", "export", "--corpus-dir", str(CORPUS),
                              "--tenant-id", "candidate_beta", "--output", str(output)])
    assert asyncio.run(args.func(args)) == 0
    assert output.read_bytes() == packet.read_bytes()
    args = parser.parse_args(["corpus-review", "validate", "--packet", str(packet),
                              "--submission", str(submission)])
    assert asyncio.run(args.func(args)) == 1


def test_compare_reviewers_does_not_invent_agreement(tmp_path: Path) -> None:
    packet, submission = _submission(tmp_path)
    second = tmp_path / "second.json"
    payload = json.loads(submission.read_bytes())
    payload["reviewer_id"] = "second-fixture"
    second.write_text(json.dumps(payload), encoding="utf-8")
    result = compare_submissions(packet, submission, second)
    assert result["answerability_agreement"] == 1
    assert result["answerability_cohen_kappa"] is None
    assert result["disagreements"] == []
    assert result["independence_verified"] is False
    with pytest.raises(ValueError, match="Distinct reviewer"):
        compare_submissions(packet, submission, submission)


def test_partial_review_is_not_complete(tmp_path: Path) -> None:
    packet, submission = _submission(tmp_path)
    result = validate_submission(packet, submission)
    assert result["reviewed"] == 1
    assert len(result["missing_query_ids"]) == 39
    assert result["complete"] is False
    assert result["independence_verified"] is False


@pytest.mark.parametrize("changes", [
    {"required_passages": ["v3_sso_provisioning_a_p1"]},
    {"grades": {"v3_sso_provisioning_a_p1": 3}},
    {"answerable": "false"},
    {"answerable": False},
    {"alternative_passage_sets": [["v3_sso_provisioning_a_p1"]]},
    {"grades": {}},
])
def test_invalid_judgments_rejected(tmp_path: Path, changes: dict[str, object]) -> None:
    packet, submission = _submission(tmp_path, **changes)
    with pytest.raises(ValueError):
        validate_submission(packet, submission)
