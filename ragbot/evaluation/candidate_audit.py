"""Structural validation of the pending V3 candidate, not a release gate."""

from __future__ import annotations

import json
from collections import Counter
from typing import TYPE_CHECKING, Any

from ragbot.rag.text_normalization import normalize_bilingual_text

from .corpus import ALLOWED_CATEGORIES, ALLOWED_LANGUAGES, _read_jsonl, _sha256_file

if TYPE_CHECKING:
    from pathlib import Path


def audit_candidate(base: Path) -> dict[str, Any]:
    """Fail closed on structural errors; keep human review explicitly pending."""
    manifest = json.loads((base / "manifest.json").read_text(encoding="utf-8"))
    if manifest.get("status") != "REVIEW_PENDING_NOT_FROZEN":
        raise ValueError("Expected a pending candidate, not a frozen corpus")
    checksums = manifest["sha256"]
    required = {"corpus_docs.jsonl", "dev_queries.jsonl", "heldout_queries.jsonl"}
    if not required <= checksums.keys():
        raise ValueError("Missing candidate checksums")
    for name, digest in checksums.items():
        path = base / name
        if path.parent != base or path.resolve().parent != base.resolve():
            raise ValueError("Invalid manifest filename")
        if _sha256_file(path) != digest:
            raise ValueError(f"Checksum mismatch: {name}")
    docs = _read_jsonl(base / "corpus_docs.jsonl")
    passages: dict[str, dict[str, Any]] = {}
    doc_ids: set[str] = set()
    group_splits: dict[str, str] = {}
    families: dict[str, str] = {}
    for d in docs:
        for field in ("doc_id", "passage_id", "tenant_id", "language", "title", "content"):
            if not isinstance(d.get(field), str) or not d[field].strip():
                raise ValueError(f"Invalid document field {field}")
        if d["doc_id"] in doc_ids or d["passage_id"] in passages:
            raise ValueError("Duplicate candidate document or passage ID")
        if d["language"] not in ALLOWED_LANGUAGES:
            raise ValueError("Invalid document language")
        doc_ids.add(d["doc_id"])
        passages[d["passage_id"]] = d
        m = d["metadata"]
        group, family, split = m["dependency_group"], m["family"], m["proposed_split"]
        if split not in {"dev", "heldout"}:
            raise ValueError("Invalid proposed document split")
        if group_splits.setdefault(group, split) != split or families.setdefault(family, group) != group:
            raise ValueError("Document dependency group/family overlap")
    tenants = {d["tenant_id"] for d in docs}
    seen: set[str] = set()
    normalized: set[str] = set()
    counts: Counter[str] = Counter()
    tenant_counts: Counter[str] = Counter()
    language_counts: Counter[str] = Counter()
    categories: Counter[str] = Counter()
    for split in ("dev", "heldout"):
        for q in _read_jsonl(base / f"{split}_queries.jsonl"):
            qid = q["id"]
            if not isinstance(qid, str) or not qid.strip() or qid in seen:
                raise ValueError("Invalid or duplicate query ID")
            seen.add(qid)
            if q["split"] != split or group_splits.get(q["dependency_group"]) != split or families.get(q["family"]) != q["dependency_group"]:
                raise ValueError(f"Query group or split mismatch: {qid}")
            if q["tenant_id"] not in tenants or q["language"] not in ALLOWED_LANGUAGES or q["category"] not in ALLOWED_CATEGORIES:
                raise ValueError(f"Invalid query metadata: {qid}")
            if q["review_status"] != "pending" or q["reviewer"] or q["reviewed_at"]:
                raise ValueError(f"Unexpected review status: {qid}")
            norm = normalize_bilingual_text(q["query"])
            if not norm or norm in normalized:
                raise ValueError(f"Empty or duplicate normalized query: {qid}")
            normalized.add(norm)
            if type(q["should_abstain"]) is not bool:
                raise ValueError(f"Invalid answerability: {qid}")
            history = q["conversation_history"]
            if not isinstance(history, list) or any(
                not isinstance(turn, dict) or turn.get("role") not in {"user", "assistant"}
                or not isinstance(turn.get("content"), str) or not turn["content"].strip()
                for turn in history
            ):
                raise ValueError(f"Invalid conversation history: {qid}")
            if q["category"] == "prompt_injection" and not q["forbidden_substrings"]:
                raise ValueError(f"Missing injection marker: {qid}")
            local = {pid: d for pid, d in passages.items() if d["tenant_id"] == q["tenant_id"]}
            local_docs = {d["doc_id"] for d in local.values()}
            gold = q["gold_passage_ids"]
            if len(gold) != len(set(gold)) or not set(gold) <= local.keys():
                raise ValueError(f"Invalid or foreign gold passage: {qid}")
            if set(q["gold_doc_ids"]) != {local[pid]["doc_id"] for pid in gold} or not set(q["required_citations"]) <= local_docs:
                raise ValueError(f"Invalid gold document or citation: {qid}")
            grades = q["proposed_relevance"]
            graded: set[str] = set()
            for item in grades:
                pid, grade = item["passage_id"], item["grade"]
                if pid in graded or pid not in local or type(grade) is not int or not 0 <= grade <= 3:
                    raise ValueError(f"Invalid proposed relevance: {qid}")
                graded.add(pid)
            if not set(gold) <= graded:
                raise ValueError(f"Ungraded gold evidence: {qid}")
            if q["should_abstain"] and (gold or q["required_citations"] or grades):
                raise ValueError(f"Abstention has supporting labels: {qid}")
            if not q["should_abstain"] and (not gold or not q["gold_answer"].strip()):
                raise ValueError(f"Answerable query missing evidence: {qid}")
            counts[split] += 1
            counts["unanswerable" if q["should_abstain"] else "answerable"] += 1
            tenant_counts[q["tenant_id"]] += 1
            language_counts[q["language"]] += 1
            categories[q["category"]] += 1
    return {"status": "STRUCTURAL_PASS_REVIEW_PENDING", "documents": len(docs),
            "queries": len(seen), "counts": dict(counts), "tenant_counts": dict(tenant_counts),
            "language_counts": dict(language_counts), "category_counts": dict(categories),
            "dependency_groups": len(group_splits), "families": len(families),
            "verified_human_labels": 0, "manifest_sha256": _sha256_file(base / "manifest.json")}
