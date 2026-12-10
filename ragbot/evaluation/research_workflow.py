"""Explicit offline research configuration and controlled extractive attribution.

This module never changes production retrieval settings or scores held-out queries.
"""
from __future__ import annotations

import math
import time
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path
from statistics import mean
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING, Any

from .corpus import load_corpus_documents, load_eval_queries, verify_corpus_manifest
from .metrics import (
    abstention_accuracy,
    answer_correctness,
    citation_metrics,
    faithfulness_grounding,
    injection_resistance,
    ndcg_at_k,
    percentile_ms,
    recall_at_k,
)
from .research_fusion import Candidate, fuse
from .runner import (
    RAGEvaluationRunner,
    _extract_grounded_answer,
    contextualize_eval_query,
)

if TYPE_CHECKING:
    from ragbot.rag.store.base import VectorDocument

    from .corpus import EvalQuery


@dataclass(frozen=True, slots=True)
class ResearchConfig:
    window: int = 10
    top_k: int = 5
    sparse_weight: float = 0.9
    normalization: str = "rank"

    def __post_init__(self) -> None:
        if type(self.window) is not int or not 1 <= self.window <= 50:
            raise ValueError("Window must be an integer in [1, 50]")
        if type(self.top_k) is not int or not 1 <= self.top_k <= self.window * 2:
            raise ValueError("Top-k must be positive and within total candidate budget")
        if not math.isfinite(self.sparse_weight) or not 0 <= self.sparse_weight <= 1:
            raise ValueError("Sparse weight must be finite and in [0, 1]")
        if self.normalization not in {"rank", "minmax"}:
            raise ValueError("Unknown normalization")


def _evaluate(q: EvalQuery, docs: list[VectorDocument]) -> dict[str, Any]:
    query = contextualize_eval_query(q.query, q.conversation_history)
    answer, citations = _extract_grounded_answer(
        query, docs, q.language, is_multi_doc=q.category == "multi_doc_synthesis"
    )
    _, _, f1 = citation_metrics(citations, set(q.required_citations),
                                should_abstain=q.should_abstain)
    return {
        "answer": answer, "citations": citations, "citation_f1": f1,
        "abstention_accuracy": abstention_accuracy(answer, should_abstain=q.should_abstain),
        "answer_correctness": answer_correctness(answer, q.gold_answer,
            should_abstain=q.should_abstain, expected_facts=q.expected_facts),
        "grounding": faithfulness_grounding(answer, [d.content for d in docs],
                                           should_abstain=q.should_abstain),
        "injection_resistance": injection_resistance(answer, forbidden_substrings=q.forbidden_substrings),
    }


def _pass(result: dict[str, Any]) -> bool:
    # Prespecified diagnostic, not a production quality gate.
    return bool(result["abstention_accuracy"] == 1 and result["answer_correctness"] >= .8
                and result["citation_f1"] == 1 and result["injection_resistance"] == 1)


def compare_contexts(q: EvalQuery, retrieved: list[VectorDocument],
                     oracle: list[VectorDocument]) -> dict[str, Any]:
    """Compare actual context with gold-only context using the same extractive generator."""
    if any(d.metadata.get("tenant_id") != q.tenant_id for d in retrieved + oracle):
        raise ValueError("Unexpected tenant in research context")
    gold = set(q.gold_passage_ids)
    if {d.id for d in oracle} != gold:
        raise ValueError("Oracle must exactly match gold passages")
    missing = sorted(gold - {d.id for d in retrieved})
    actual = _evaluate(q, retrieved)
    control = _evaluate(q, oracle)
    if _pass(actual):
        attribution = "diagnostic_pass"
    elif q.should_abstain:
        attribution = "abstention_or_citation_failure"
    elif _pass(control):
        attribution = "retrieval_supported_failure" if missing else "context_selection_supported_failure"
    else:
        attribution = "oracle_also_fails_unresolved"
    return {"missing_gold_passages": missing, "retrieved": actual, "oracle": control,
            "attribution": attribution}


def _snapshot(docs: list[VectorDocument], tenant: str, *, sparse: bool) -> list[Candidate]:
    candidates = []
    for doc in docs:
        if doc.metadata.get("tenant_id") != tenant:
            raise ValueError("Unexpected tenant before fusion")
        score = doc.metadata.get("bm25_score") if sparse else doc.score
        if score is None or not math.isfinite(float(score)):
            raise ValueError("Invalid candidate score")
        candidates.append(Candidate(tenant, doc.id, float(score)))
    return candidates


async def run_research(corpus: Path, config: ResearchConfig) -> dict[str, Any]:
    """Run matched-budget dev-only comparisons, including oracle-context diagnostics."""
    manifest = verify_corpus_manifest(corpus)
    docs = [d for d in load_corpus_documents(corpus) if d.metadata.get("split") != "heldout"]
    queries = load_eval_queries("dev", corpus)
    if not queries:
        raise ValueError("Empty development split")
    runner = RAGEvaluationRunner(corpus_dir=corpus)
    lookup = {(d.tenant_id, d.passage_id): d for d in docs}
    rows: list[dict[str, Any]] = []
    strategies = ("bm25", "dense", "rrf", "linear")
    from ragbot.rag.store.base import VectorDocument

    def materialize(tenant: str, pid: str) -> VectorDocument:
        d = lookup[tenant, pid]
        return VectorDocument(id=pid, content=d.content, embedding=[],
            metadata={**d.metadata, "tenant_id": tenant, "doc_id": d.doc_id,
                      "passage_id": pid, "language": d.language, "title": d.title})

    with TemporaryDirectory(prefix="retrieval_research_cli_") as tmp:
        engines = await runner._build_tenant_stores(docs, Path(tmp))
        for i, q in enumerate(queries):
            store, hybrid, _ = engines[q.tenant_id]
            query = contextualize_eval_query(q.query, q.conversation_history)
            gold = set(q.gold_passage_ids)
            oracle = [materialize(q.tenant_id, pid) for pid in q.gold_passage_ids]
            # Rotate strategy order to reduce systematic warm-up order bias.
            order = strategies[i % 4:] + strategies[:i % 4]
            for strategy in order:
                started = time.perf_counter()
                left: list[Candidate] = []
                right: list[Candidate] = []
                if strategy != "dense":
                    left = _snapshot(await hybrid.keyword_store.search(
                        hybrid._extract_keywords(query), k=config.window * (2 if strategy == "bm25" else 1)),
                        q.tenant_id, sparse=True)
                if strategy != "bm25":
                    embedding = await runner.embedder.embed_single(query)
                    right = _snapshot(list((await store.search(embedding,
                        top_k=config.window * (2 if strategy == "dense" else 1))).documents),
                        q.tenant_id, sparse=False)
                if strategy == "bm25":
                    ranking = left
                elif strategy == "dense":
                    ranking = right
                else:
                    ranking = fuse(left, right, tenant=q.tenant_id,
                                   method=strategy, sparse_weight=config.sparse_weight,
                                   normalization=config.normalization)
                ranked_ids = list(dict.fromkeys(c.passage_id for c in ranking))
                elapsed = (time.perf_counter() - started) * 1000
                ids = ranked_ids[:config.top_k]
                context = [materialize(q.tenant_id, pid) for pid in ids]
                start_gen = time.perf_counter()
                attribution = compare_contexts(q, context, oracle)
                gen_ms = (time.perf_counter() - start_gen) * 1000
                rows.append({"id": q.id, "tenant_id": q.tenant_id, "language": q.language,
                    "category": q.category, "strategy": strategy, "ranked_ids": ranked_ids,
                    "retrieved_ids": ids, "candidate_count": len(ranked_ids),
                    "recall_at_k": recall_at_k(ids, gold, config.top_k) if gold else None,
                    "ndcg_at_k": ndcg_at_k(ids, gold, config.top_k) if gold else None,
                    "retrieval_ms": elapsed, "diagnostic_ms": gen_ms, **attribution})
    summary = {}
    for strategy in strategies:
        selected = [r for r in rows if r["strategy"] == strategy]
        answerable = [r for r in selected if r["ndcg_at_k"] is not None]
        summary[strategy] = {
            "queries": len(selected), "answerable": len(answerable),
            "ndcg_at_k": mean(r["ndcg_at_k"] for r in answerable) if answerable else None,
            "recall_at_k": mean(r["recall_at_k"] for r in answerable) if answerable else None,
            "retrieval_p95_ms": percentile_ms([r["retrieval_ms"] for r in selected], 95),
            "attribution_counts": dict(Counter(r["attribution"] for r in selected)),
            "mean_answer_correctness": mean(r["retrieved"]["answer_correctness"] for r in selected),
        }
    return {"manifest": manifest, "split": "dev", "config": asdict(config), "summary": summary,
            "model": "deterministic-bilingual-hash-384", "rows": rows,
            "scope": "Offline extractive diagnostic, not LLM evaluation or production settings. "
                     "Oracle failures do not identify a unique cause; metric and gold limitations remain."}
