"""Verify the frozen AI pilot without weakening the release corpus gate."""
from pathlib import Path

import pytest

from ragbot.evaluation.corpus import verify_corpus_manifest
from scripts.verification.build_v3_ai_review_snapshot import (
    SOURCE,
    TARGET,
    build_snapshot,
    verify_snapshot,
)


def test_ai_review_is_complete_but_not_human_or_release_verified() -> None:
    result = verify_snapshot()
    assert result["counts"]["queries"] == 300
    assert result["counts"]["primary_queries"] == 295
    assert result["independent_human_review_count"] == 0
    assert result["independence_verified"] is False
    for corpus in (SOURCE, TARGET):
        with pytest.raises(ValueError, match="Unverified"):
            verify_corpus_manifest(corpus)


def test_snapshot_builder_refuses_overwrite() -> None:
    with pytest.raises(FileExistsError):
        build_snapshot(target=TARGET)


def test_snapshot_detects_tampering(tmp_path: Path) -> None:
    import shutil

    copied = tmp_path / "pilot"
    shutil.copytree(TARGET, copied)
    with (copied / "protocol.json").open("a", encoding="utf-8") as file:
        file.write(" ")
    with pytest.raises(ValueError, match="checksum"):
        verify_snapshot(copied)
