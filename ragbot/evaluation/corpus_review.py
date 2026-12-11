"""Blind, tenant-scoped corpus review without promoting candidate labels."""

from __future__ import annotations

import hashlib
import json
from datetime import date
from typing import TYPE_CHECKING, Any

from .corpus import _sha256_file, load_corpus_documents, load_eval_queries

if TYPE_CHECKING:
    from pathlib import Path


def _digest(payload: dict[str, Any]) -> str:
    data = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def export_review(corpus: Path, tenant: str, output: Path) -> None:
    """Export a blind packet for one tenant; never include gold or split labels."""
    manifest = json.loads((corpus / "manifest.json").read_text(encoding="utf-8"))
    for name in ("corpus_docs.jsonl", "dev_queries.jsonl", "heldout_queries.jsonl"):
        if _sha256_file(corpus / name) != manifest.get("sha256", {}).get(name):
            raise ValueError(f"Corpus checksum mismatch: {name}")
    docs = load_corpus_documents(corpus)
    queries = load_eval_queries("all", corpus)
    if len({q.id for q in queries}) != len(queries):
        raise ValueError("Duplicate query IDs across splits")
    questions = [
        {"query_id": q.id, "tenant_id": q.tenant_id, "language": q.language,
         "question": q.query, "conversation_history": q.conversation_history}
        for q in sorted(queries, key=lambda q: q.id) if q.tenant_id == tenant
    ]
    documents = [
        {"doc_id": d.doc_id, "passage_id": d.passage_id, "tenant_id": d.tenant_id,
         "language": d.language, "title": d.title, "content": d.content}
        for d in sorted(docs, key=lambda d: d.passage_id) if d.tenant_id == tenant
    ]
    if not questions or not documents:
        raise ValueError("Unknown or empty review tenant")
    packet = {"tenant_id": tenant, "questions": questions, "documents": documents}
    with output.open("x", encoding="utf-8") as fh:
        json.dump({**packet, "packet_sha256": _digest(packet)}, fh, ensure_ascii=False, indent=2)
        fh.write("\n")


def _passages(value: Any, allowed: set[str]) -> set[str]:
    if not isinstance(value, list) or any(
        not isinstance(pid, str) or pid not in allowed for pid in value
    ) or len(set(value)) != len(value):
        raise ValueError("Invalid or foreign passage references")
    return set(value)


def validate_submission(packet_path: Path, submission_path: Path) -> dict[str, Any]:
    """Validate a submission without modifying it or certifying human identity."""
    packet = json.loads(packet_path.read_text(encoding="utf-8"))
    packet_hash = packet.pop("packet_sha256", None)
    if packet_hash != _digest(packet):
        raise ValueError("Packet checksum mismatch")
    raw = submission_path.read_bytes()
    submission = json.loads(raw)
    if submission.get("packet_sha256") != packet_hash:
        raise ValueError("Submission refers to a different packet")
    for field in ("reviewer_id", "reviewed_at", "language_competency"):
        value = submission.get(field)
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"Missing reviewer provenance: {field}")
    date.fromisoformat(submission["reviewed_at"])
    tenant = packet["tenant_id"]
    if any(row["tenant_id"] != tenant for row in packet["documents"] + packet["questions"]):
        raise ValueError("Packet contains foreign tenant data")
    allowed = {d["passage_id"] for d in packet["documents"]}
    expected = {q["query_id"] for q in packet["questions"]}
    seen: set[str] = set()
    rows = submission.get("judgments")
    if not isinstance(rows, list):
        raise ValueError("Judgments must be a list")
    for row in rows:
        qid = row.get("query_id")
        if qid not in expected or qid in seen:
            raise ValueError("Unknown or duplicate query ID")
        seen.add(qid)
        answerable = row.get("answerable")
        if type(answerable) is not bool:
            raise ValueError("Answerability must be boolean")
        if not isinstance(row.get("reason"), str) or not row["reason"].strip():
            raise ValueError("Missing judgment rationale")
        required = _passages(row.get("required_passages"), allowed)
        alternatives = row.get("alternative_passage_sets")
        if not isinstance(alternatives, list):
            raise ValueError("Alternative passage sets must be a list")
        alternative_sets = [_passages(group, allowed) for group in alternatives]
        grades = row.get("grades")
        if not isinstance(grades, dict) or any(
            pid not in allowed or type(grade) is not int or not 0 <= grade <= 3
            for pid, grade in grades.items()
        ):
            raise ValueError("Invalid relevance grades or foreign passage")
        if answerable:
            if not isinstance(row.get("answer"), str) or not row["answer"].strip() or not required:
                raise ValueError("Answerable judgment requires an answer and evidence")
            for group in [required, *alternative_sets]:
                if not group or any(grades.get(pid, 0) < 2 for pid in group):
                    raise ValueError("Supporting evidence must be explicitly graded relevant")
        elif required or alternatives:
            raise ValueError("Unanswerable judgment cannot have sufficient evidence")
    return {
        "packet_sha256": packet_hash,
        "submission_sha256": hashlib.sha256(raw).hexdigest(),
        "reviewer_id": submission["reviewer_id"],
        "reviewed_at": submission["reviewed_at"],
        "reviewed": len(seen),
        "missing_query_ids": sorted(expected - seen),
        "complete": seen == expected,
        "independence_verified": False,
    }


def compare_submissions(packet_path: Path, first: Path, second: Path) -> dict[str, Any]:
    """Compare two submissions, without asserting independent human identity."""
    a_info = validate_submission(packet_path, first)
    b_info = validate_submission(packet_path, second)
    if a_info["reviewer_id"] == b_info["reviewer_id"]:
        raise ValueError("Distinct reviewer IDs are required")
    a = {r["query_id"]: r for r in json.loads(first.read_bytes())["judgments"]}
    b = {r["query_id"]: r for r in json.loads(second.read_bytes())["judgments"]}
    shared = sorted(a.keys() & b.keys())
    n = len(shared)
    observed = sum(a[q]["answerable"] == b[q]["answerable"] for q in shared) / n if n else None
    expected = None
    kappa = None
    if n:
        p = sum(a[q]["answerable"] for q in shared) / n
        r = sum(b[q]["answerable"] for q in shared) / n
        expected = p * r + (1 - p) * (1 - r)
        if observed is not None and expected < 1:
            kappa = (observed - expected) / (1 - expected)
    grade_pairs = [(a[q]["grades"][pid], b[q]["grades"][pid]) for q in shared
                   for pid in a[q]["grades"].keys() & b[q]["grades"].keys()]
    disagreements = [
        {"query_id": q, "fields": [field for field in
         ("answerable", "answer", "required_passages", "alternative_passage_sets", "grades")
         if a[q].get(field) != b[q].get(field)]}
        for q in shared
    ]
    return {"first": a_info, "second": b_info, "shared_queries": n,
            "answerability_agreement": observed, "answerability_cohen_kappa": kappa,
            "jointly_graded_passages": len(grade_pairs),
            "grade_exact_agreement": (sum(x == y for x, y in grade_pairs) / len(grade_pairs)
                                      if grade_pairs else None),
            "disagreements": [row for row in disagreements if row["fields"]],
            "independence_verified": False,
            "note": "Mechanical comparison only; verify human provenance and adjudicate disagreements separately."}
