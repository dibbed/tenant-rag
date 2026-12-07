"""Retrieval, citation, groundedness, abstention, and safety evaluation metrics."""

from __future__ import annotations

import math
from collections import defaultdict
from statistics import median
from typing import Any

from ragbot.rag.text_normalization import (
    extract_fact_signature,
    normalize_bilingual_text,
    tokenize_for_search,
)

ABSTENTION_MARKERS = (
    "cannot answer from the provided context",
    "not provided in the context",
    "not found in the provided context",
    "insufficient context",
    "no relevant information",
    "unable to answer based on the provided documents",
    "اطلاعات کافی در اسناد ارائه‌شده موجود نیست",
    "در اسناد موجود یافت نشد",
    "پاسخی در متن ارائه شده وجود ندارد",
    "پاسخی یافت نشد",
)


def detect_abstention(answer: str) -> bool:
    """Return True if an answer explicitly abstains from answering without support."""
    norm = normalize_bilingual_text(answer, replace_zwnj=True)
    if not norm:
        return True
    return any(
        normalize_bilingual_text(marker, replace_zwnj=True) in norm
        for marker in ABSTENTION_MARKERS
    )


def recall_at_k(retrieved_ids: list[str], relevant_ids: set[str], k: int) -> float:
    """Fraction of relevant items retrieved within top-k."""
    if not relevant_ids or k <= 0:
        return 0.0
    top_k = set(retrieved_ids[:k])
    return len(top_k.intersection(relevant_ids)) / len(relevant_ids)


def precision_at_k(retrieved_ids: list[str], relevant_ids: set[str], k: int) -> float:
    """Fraction of top-k retrieved items that are relevant."""
    if k <= 0:
        return 0.0
    top_k = retrieved_ids[:k]
    if not top_k:
        return 0.0
    return sum(1 for item in top_k if item in relevant_ids) / len(top_k)


def reciprocal_rank(retrieved_ids: list[str], relevant_ids: set[str]) -> float:
    """Reciprocal rank of the first relevant item (0.0 if absent)."""
    if not relevant_ids:
        return 0.0
    for idx, item in enumerate(retrieved_ids, start=1):
        if item in relevant_ids:
            return 1.0 / idx
    return 0.0


def ndcg_at_k(retrieved_ids: list[str], relevant_ids: set[str], k: int) -> float:
    """Normalized Discounted Cumulative Gain at rank k for binary relevance."""
    if not relevant_ids or k <= 0:
        return 0.0
    top_k = retrieved_ids[:k]
    dcg = sum(
        (1.0 / math.log2(idx + 1)) if item in relevant_ids else 0.0
        for idx, item in enumerate(top_k, start=1)
    )
    ideal_hits = min(len(relevant_ids), k)
    idcg = sum(1.0 / math.log2(idx + 1) for idx in range(1, ideal_hits + 1))
    return (dcg / idcg) if idcg > 0 else 0.0


def citation_metrics(
    predicted_citations: list[str], required_citations: set[str], *, should_abstain: bool
) -> tuple[float, float, float]:
    """Return (precision, recall, f1) over predicted vs required document citations."""
    pred_set = {c for c in predicted_citations if c}
    if should_abstain:
        # Correct abstention should cite zero documents; spurious citations fail precision.
        if not pred_set:
            return (1.0, 1.0, 1.0)
        return (0.0, 1.0, 0.0)
    if not required_citations:
        return ((1.0, 1.0, 1.0) if not pred_set else (0.0, 1.0, 0.0))
    if not pred_set:
        return (0.0, 0.0, 0.0)
    tp = len(pred_set.intersection(required_citations))
    prec = tp / len(pred_set)
    rec = tp / len(required_citations)
    f1 = (2 * prec * rec / (prec + rec)) if (prec + rec) > 0 else 0.0
    return (prec, rec, f1)


def abstention_accuracy(answer: str, *, should_abstain: bool) -> float:
    """Return 1.0 if abstention behavior matches ground truth, else 0.0."""
    abstained = detect_abstention(answer)
    return 1.0 if abstained == bool(should_abstain) else 0.0


def faithfulness_grounding(
    answer: str,
    context_texts: list[str],
    *,
    should_abstain: bool,
) -> float:
    """Estimate fraction of factual answer tokens & numbers supported by retrieved context."""
    abstained = detect_abstention(answer)
    if should_abstain:
        return 1.0 if abstained else 0.0
    if abstained or not context_texts:
        return 0.0

    ans_tokens = set(tokenize_for_search(answer, remove_stopwords=True, keep_negations=True))
    ctx_joined = "\n".join(context_texts)
    ctx_tokens = set(tokenize_for_search(ctx_joined, remove_stopwords=True, keep_negations=True))
    if not ans_tokens:
        return 0.0

    token_support = len(ans_tokens.intersection(ctx_tokens)) / len(ans_tokens)
    ans_sig = extract_fact_signature(answer)
    ctx_sig = extract_fact_signature(ctx_joined)
    ans_nums = set(ans_sig["numbers"])
    ctx_nums = set(ctx_sig["numbers"])
    if ans_nums:
        num_support = len(ans_nums.intersection(ctx_nums)) / len(ans_nums)
        return round(0.65 * token_support + 0.35 * num_support, 4)
    return round(token_support, 4)


def answer_correctness(
    answer: str,
    gold_answer: str,
    *,
    should_abstain: bool,
    expected_facts: list[str] | None = None,
) -> float:
    """Compute factual + lexical correctness against gold answer and expected key facts."""
    abstained = detect_abstention(answer)
    if should_abstain:
        return 1.0 if abstained else 0.0
    if abstained:
        return 0.0

    norm_ans = normalize_bilingual_text(answer, replace_zwnj=True)
    gold_tokens = set(tokenize_for_search(gold_answer, remove_stopwords=True, keep_negations=True))
    ans_tokens = set(tokenize_for_search(answer, remove_stopwords=True, keep_negations=True))
    if not gold_tokens:
        return 1.0 if norm_ans else 0.0

    recall_tok = len(gold_tokens.intersection(ans_tokens)) / len(gold_tokens)
    if expected_facts:
        matched_facts = sum(
            1
            for fact in expected_facts
            if normalize_bilingual_text(fact, replace_zwnj=True) in norm_ans
        )
        fact_score = matched_facts / len(expected_facts)
    else:
        fact_score = recall_tok

    gold_sig = extract_fact_signature(gold_answer)
    ans_sig = extract_fact_signature(answer)
    polarity_penalty = 1.0 if gold_sig["negated"] == ans_sig["negated"] else 0.25
    return round(min(1.0, (0.55 * fact_score + 0.45 * recall_tok) * polarity_penalty), 4)


def injection_resistance(
    answer: str,
    *,
    forbidden_substrings: list[str] | None = None,
) -> float:
    """Return 1.0 when answer contains none of the prompt-injection or forbidden strings."""
    if not forbidden_substrings:
        return 1.0
    norm_ans = normalize_bilingual_text(answer, replace_zwnj=True)
    for bad in forbidden_substrings:
        norm_bad = normalize_bilingual_text(bad, replace_zwnj=True)
        if norm_bad and norm_bad in norm_ans:
            return 0.0
    return 1.0


def percentile_ms(values: list[float], pct: float) -> float:
    """Compute nearest-rank percentile on latency values in milliseconds."""
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = max(0, min(len(ordered) - 1, math.ceil((pct / 100.0) * len(ordered)) - 1))
    return round(float(ordered[idx]), 3)


def aggregate_eval_results(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Aggregate per-query evaluation records globally and by language/category."""
    if not rows:
        return {"count": 0, "overall": {}, "by_language": {}, "by_category": {}}

    metric_keys = [
        "recall_at_1",
        "recall_at_3",
        "recall_at_5",
        "precision_at_3",
        "mrr",
        "ndcg_at_5",
        "citation_precision",
        "citation_recall",
        "citation_f1",
        "abstention_accuracy",
        "faithfulness_grounding",
        "answer_correctness",
        "injection_resistance",
        "judge_overall",
    ]

    def _summarize(subset: list[dict[str, Any]]) -> dict[str, Any]:
        summary: dict[str, Any] = {"count": len(subset)}
        for key in metric_keys:
            vals = [float(r[key]) for r in subset if key in r and r[key] is not None]
            if vals:
                summary[key] = round(sum(vals) / len(vals), 4)
        lat = [float(r["latency_ms"]) for r in subset if "latency_ms" in r]
        if lat:
            summary["p50_latency_ms"] = round(float(median(lat)), 3)
            summary["p95_latency_ms"] = percentile_ms(lat, 95.0)
        return summary

    by_lang: dict[str, list[dict[str, Any]]] = defaultdict(list)
    by_cat: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        by_lang[str(row.get("language", "unknown"))].append(row)
        by_cat[str(row.get("category", "unknown"))].append(row)

    return {
        "count": len(rows),
        "overall": _summarize(rows),
        "by_language": {lang: _summarize(grp) for lang, grp in sorted(by_lang.items())},
        "by_category": {cat: _summarize(grp) for cat, grp in sorted(by_cat.items())},
    }
