"""Corpus verification must scope document labels as well as passage labels."""

from __future__ import annotations

import hashlib
import json
from typing import TYPE_CHECKING

import pytest

from ragbot.evaluation.corpus import verify_corpus_manifest

if TYPE_CHECKING:
    from pathlib import Path


@pytest.fixture
def corpus(tmp_path: Path) -> Path:
    docs = [
        {"doc_id": did, "passage_id": pid, "tenant_id": tenant,
         "language": "en", "title": "Policy", "content": "Retention is 30 days."}
        for did, pid, tenant in (
            ("local", "p1", "a"), ("foreign", "p2", "b"),
            ("shared", "p3", "a"), ("shared", "p4", "b"),
        )
    ]
    query = {"id": "q1", "split": "dev", "tenant_id": "a", "language": "en",
             "category": "factual", "query": "What is retention?", "gold_answer": "30 days",
             "gold_passage_ids": ["p1"], "gold_doc_ids": ["local"],
             "required_citations": ["local"], "review_status": "verified"}
    for name, rows in (("corpus_docs.jsonl", docs), ("dev_queries.jsonl", [query]),
                       ("heldout_queries.jsonl", [])):
        (tmp_path / name).write_bytes("".join(json.dumps(row) + "\n" for row in rows).encode())
    _write_manifest(tmp_path)
    return tmp_path


def _write_manifest(base: Path, *, omit: str | None = None) -> None:
    hashes = {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
              for p in base.glob("*.jsonl") if p.name != omit}
    (base / "manifest.json").write_text(json.dumps({"version": "test", "sha256": hashes}), encoding="utf-8")


def _change_query(base: Path, **changes: list[str]) -> None:
    path = base / "dev_queries.jsonl"
    row = json.loads(path.read_text(encoding="utf-8"))
    row.update(changes)
    path.write_bytes((json.dumps(row) + "\n").encode())
    _write_manifest(base)


@pytest.mark.parametrize("field", ["gold_doc_ids", "required_citations"])
def test_reject_foreign_document_label(corpus: Path, field: str) -> None:
    _change_query(corpus, **{field: ["foreign"]})
    with pytest.raises(ValueError, match="outside tenant"):
        verify_corpus_manifest(corpus)


def test_shared_document_id_is_valid_in_own_tenant(corpus: Path) -> None:
    _change_query(corpus, gold_passage_ids=["p3"], gold_doc_ids=["shared"], required_citations=["shared"])
    assert verify_corpus_manifest(corpus)["verified"] is True


def test_unknown_document_rejected(corpus: Path) -> None:
    _change_query(corpus, required_citations=["missing"])
    with pytest.raises(ValueError, match="unknown doc_id"):
        verify_corpus_manifest(corpus)


@pytest.mark.parametrize("name", ["corpus_docs.jsonl", "dev_queries.jsonl", "heldout_queries.jsonl"])
def test_required_file_checksum_cannot_be_omitted(corpus: Path, name: str) -> None:
    _write_manifest(corpus, omit=name)
    with pytest.raises(ValueError, match="Missing required corpus checksums"):
        verify_corpus_manifest(corpus)
