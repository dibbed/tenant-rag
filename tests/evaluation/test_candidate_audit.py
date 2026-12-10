"""Pending candidate integrity is not independent annotation."""
from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from ragbot.evaluation.candidate_audit import audit_candidate
from ragbot.evaluation.corpus import _sha256_file

CORPUS = Path(__file__).resolve().parents[2] / "evals/bilingual_corpus_v3_candidate"


def test_candidate_passes_structural_audit_without_freezing() -> None:
    report = audit_candidate(CORPUS)
    assert report["queries"] == 300
    assert report["documents"] == 120
    assert report["verified_human_labels"] == 0


@pytest.mark.parametrize("changes,match", [
    ({"should_abstain": "false"}, "answerability"),
    ({"gold_passage_ids": ["v3_sso_provisioning_d_p1"]}, "foreign gold"),
    ({"proposed_relevance": [{"passage_id": "v3_sso_provisioning_a_p1", "grade": True}]}, "proposed relevance"),
    ({"conversation_history": [{"role": "system", "content": "not a conversation"}]}, "conversation history"),
    ({"dependency_group": "privacy_governance"}, "group or split"),
    ({"review_status": "verified"}, "review status"),
])
def test_candidate_rejects_bad_rows(tmp_path: Path, changes: dict[str, object], match: str) -> None:
    base = tmp_path / "candidate"
    shutil.copytree(CORPUS, base)
    path = base / "dev_queries.jsonl"
    rows = path.read_text(encoding="utf-8").splitlines()
    row = json.loads(rows[0])
    row.update(changes)
    rows[0] = json.dumps(row, ensure_ascii=False)
    path.write_text("\n".join(rows) + "\n", encoding="utf-8")
    manifest_path = base / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["sha256"][path.name] = _sha256_file(path)
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ValueError, match=match):
        audit_candidate(base)
