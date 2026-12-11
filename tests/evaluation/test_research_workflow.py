"""Research-only configurable evaluation and generation attribution."""
import hashlib
import json
from pathlib import Path

import pytest

from ragbot.evaluation.corpus import EvalQuery
from ragbot.evaluation.research_workflow import (
    ResearchConfig,
    compare_contexts,
    run_research,
)
from ragbot.rag.store.base import VectorDocument


def _query() -> EvalQuery:
    return EvalQuery(id="q", split="dev", language="en", category="factual",
                     difficulty="easy", tenant_id="a", query="What is retention?",
                     gold_answer="Retention is 30 days.", gold_doc_ids=["d"],
                     gold_passage_ids=["p"], required_citations=["d"], should_abstain=False)


def _doc(tenant: str = "a") -> VectorDocument:
    return VectorDocument(id="p", content="Retention is 30 days.", embedding=[],
                          metadata={"tenant_id": tenant, "doc_id": "d", "language": "en"})


def test_config_rejects_bad_budgets_and_weights() -> None:
    for kwargs in ({"window": 0}, {"window": 51}, {"sparse_weight": float("nan")},
                   {"sparse_weight": 1.1}, {"normalization": "wrong"}):
        with pytest.raises(ValueError):
            ResearchConfig(**kwargs)


def test_attribution_distinguishes_missing_evidence_and_oracle() -> None:
    row = compare_contexts(_query(), [], [_doc()])
    assert row["missing_gold_passages"] == ["p"]
    assert row["retrieved"]["abstention_accuracy"] == 0
    assert row["oracle"]["abstention_accuracy"] == 1
    assert row["attribution"] == "retrieval_supported_failure"


def test_reject_foreign_context_even_if_gold_id_matches() -> None:
    with pytest.raises(ValueError, match="tenant"):
        compare_contexts(_query(), [_doc("b")], [_doc()])


@pytest.mark.asyncio
async def test_cli_writes_matched_results_and_never_overwrites(tmp_path: Path) -> None:
    from ragbot.cli import _build_parser

    corpus = tmp_path / "corpus"
    corpus.mkdir()
    q = _query()
    from dataclasses import asdict

    docs = [{"doc_id": "d", "passage_id": "p", "tenant_id": "a",
             "language": "en", "title": "Retention", "content": "Retention is 30 days."}]
    hashes = {}
    for filename, rows in (("corpus_docs.jsonl", docs),
                           ("dev_queries.jsonl", [asdict(q)]), ("heldout_queries.jsonl", [])):
        raw = "".join(json.dumps(row) + "\n" for row in rows).encode()
        (corpus / filename).write_bytes(raw)
        hashes[filename] = hashlib.sha256(raw).hexdigest()
    (corpus / "manifest.json").write_text(json.dumps({"version": "fixture", "sha256": hashes}), encoding="utf-8")
    output = tmp_path / "result.json"
    args = _build_parser().parse_args(["retrieval-research", "--corpus-dir", str(corpus),
                                     "--window", "2", "--top-k", "1", "--output", str(output)])
    assert await args.func(args) == 0
    data = output.read_bytes()
    report = json.loads(data)
    assert report["split"] == "dev"
    assert len(report["rows"]) == 4
    assert {row["strategy"] for row in report["rows"]} == {"bm25", "dense", "rrf", "linear"}
    assert all(row["retrieved_ids"] == ["p"] for row in report["rows"])
    assert await args.func(args) == 1
    assert output.read_bytes() == data


@pytest.mark.asyncio
async def test_candidate_corpus_cannot_be_scored() -> None:
    with pytest.raises(ValueError, match="Unverified"):
        await run_research(Path("evals/bilingual_corpus_v3_candidate"), ResearchConfig())
