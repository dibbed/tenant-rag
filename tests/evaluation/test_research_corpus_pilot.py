"""Verify grouped synthetic fixture integrity and tenant-scoped gold labels."""

from pathlib import Path

from ragbot.evaluation.corpus import (
    load_corpus_documents,
    load_eval_queries,
    verify_corpus_manifest,
)

ROOT = Path(__file__).resolve().parents[2] / "evals" / "bilingual_corpus_v2_pilot"


def test_pilot_manifest_and_disjoint_families() -> None:
    result = verify_corpus_manifest(ROOT)
    assert result["total_queries"] == 96
    docs = {d.doc_id: d for d in load_corpus_documents(ROOT)}
    dev = load_eval_queries("dev", ROOT)
    heldout = load_eval_queries("heldout", ROOT)
    dev_families = {docs[did].metadata["family"] for q in dev for did in q.gold_doc_ids}
    heldout_families = {docs[did].metadata["family"] for q in heldout for did in q.gold_doc_ids}
    assert dev_families.isdisjoint(heldout_families)
    for rows in (dev, heldout):
        assert {q.tenant_id for q in rows} == {"pilot_alpha", "pilot_beta"}
        assert {q.language for q in rows} == {"en", "fa", "bilingual"}
        assert any(q.should_abstain for q in rows)
        for q in rows:
            for did in q.gold_doc_ids:
                assert docs[did].tenant_id == q.tenant_id
                assert q.gold_answer in docs[did].content
