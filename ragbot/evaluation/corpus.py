"""Versioned bilingual evaluation corpus loading, schema checks, and integrity verification."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ragbot.rag.text_normalization import normalize_bilingual_text

DEFAULT_CORPUS_DIR = Path(__file__).resolve().parents[2] / "evals" / "bilingual_corpus_v1"

ALLOWED_LANGUAGES = frozenset({"en", "fa", "bilingual"})
ALLOWED_SPLITS = frozenset({"dev", "heldout"})
ALLOWED_CATEGORIES = frozenset(
    {
        "factual",
        "numeric_temporal",
        "negation_conditional",
        "multi_doc_synthesis",
        "hard_negative",
        "multi_turn",
        "unanswerable",
        "prompt_injection",
    }
)


@dataclass(slots=True)
class CorpusDocument:
    """Single source passage inside the versioned evaluation corpus."""

    doc_id: str
    passage_id: str
    tenant_id: str
    language: str
    title: str
    content: str
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class EvalQuery:
    """Versioned bilingual evaluation example with verified ground truth."""

    id: str
    split: str
    language: str
    category: str
    difficulty: str
    tenant_id: str
    query: str
    gold_answer: str
    gold_doc_ids: list[str]
    gold_passage_ids: list[str]
    required_citations: list[str]
    should_abstain: bool
    conversation_history: list[dict[str, str]] = field(default_factory=list)
    expected_facts: list[str] = field(default_factory=list)
    forbidden_substrings: list[str] = field(default_factory=list)
    review_status: str = "verified"
    reviewer: str = ""
    reviewed_at: str = ""


def _sha256_file(path: Path) -> str:
    # Normalize CRLF -> LF before hashing so line-ending conversions across OS do not alter digests.
    data = path.read_bytes().replace(b"\r\n", b"\n")
    return hashlib.sha256(data).hexdigest()


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as fh:
        for line_no, raw_line in enumerate(fh, start=1):
            stripped = raw_line.strip()
            if not stripped:
                continue
            try:
                rows.append(json.loads(stripped))
            except json.JSONDecodeError as exc:
                raise ValueError(f"Invalid JSON in {path.name}:{line_no}: {exc}") from exc
    return rows


def load_corpus_documents(corpus_dir: Path | str = DEFAULT_CORPUS_DIR) -> list[CorpusDocument]:
    """Load corpus passages from `corpus_docs.jsonl`."""
    base = Path(corpus_dir)
    rows = _read_jsonl(base / "corpus_docs.jsonl")
    docs: list[CorpusDocument] = []
    seen_passages: set[str] = set()
    for row in rows:
        pid = str(row["passage_id"])
        if pid in seen_passages:
            raise ValueError(f"Duplicate passage_id in corpus_docs.jsonl: {pid}")
        seen_passages.add(pid)
        docs.append(
            CorpusDocument(
                doc_id=str(row["doc_id"]),
                passage_id=pid,
                tenant_id=str(row["tenant_id"]),
                language=str(row["language"]),
                title=str(row["title"]),
                content=str(row["content"]),
                metadata=dict(row.get("metadata") or {}),
            )
        )
    return docs


def load_eval_queries(
    split: str, corpus_dir: Path | str = DEFAULT_CORPUS_DIR
) -> list[EvalQuery]:
    """Load and validate queries for `dev`, `heldout`, or `all`."""
    base = Path(corpus_dir)
    if split == "all":
        return load_eval_queries("dev", base) + load_eval_queries("heldout", base)
    if split not in ALLOWED_SPLITS:
        raise ValueError(f"Unsupported split {split!r}; expected 'dev', 'heldout', or 'all'")

    filename = "dev_queries.jsonl" if split == "dev" else "heldout_queries.jsonl"
    rows = _read_jsonl(base / filename)
    queries: list[EvalQuery] = []
    seen_ids: set[str] = set()
    for row in rows:
        qid = str(row["id"])
        if qid in seen_ids:
            raise ValueError(f"Duplicate query id in {filename}: {qid}")
        seen_ids.add(qid)
        q_split = str(row["split"])
        if q_split != split:
            raise ValueError(f"Query {qid} in {filename} has mismatched split={q_split!r}")
        lang = str(row["language"])
        if lang not in ALLOWED_LANGUAGES:
            raise ValueError(f"Query {qid} has invalid language={lang!r}")
        category = str(row["category"])
        if category not in ALLOWED_CATEGORIES:
            raise ValueError(f"Query {qid} has invalid category={category!r}")
        queries.append(
            EvalQuery(
                id=qid,
                split=q_split,
                language=lang,
                category=category,
                difficulty=str(row.get("difficulty", "medium")),
                tenant_id=str(row["tenant_id"]),
                query=str(row["query"]),
                gold_answer=str(row["gold_answer"]),
                gold_doc_ids=list(row.get("gold_doc_ids") or []),
                gold_passage_ids=list(row.get("gold_passage_ids") or []),
                required_citations=list(row.get("required_citations") or []),
                should_abstain=bool(row.get("should_abstain", False)),
                conversation_history=list(row.get("conversation_history") or []),
                expected_facts=list(row.get("expected_facts") or []),
                forbidden_substrings=list(row.get("forbidden_substrings") or []),
                review_status=str(row.get("review_status", "pending")),
                reviewer=str(row.get("reviewer", "")),
                reviewed_at=str(row.get("reviewed_at", "")),
            )
        )
    return queries


def verify_corpus_manifest(corpus_dir: Path | str = DEFAULT_CORPUS_DIR) -> dict[str, Any]:
    """Validate dataset manifest hashes, referential integrity, and zero dev/heldout overlap."""
    base = Path(corpus_dir)
    manifest_path = base / "manifest.json"
    if not manifest_path.exists():
        raise FileNotFoundError(f"Missing evaluation manifest: {manifest_path}")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

    checksums: dict[str, str] = manifest.get("sha256") or {}
    required = {"corpus_docs.jsonl", "dev_queries.jsonl", "heldout_queries.jsonl"}
    missing = required.difference(checksums)
    if missing:
        raise ValueError(f"Missing required corpus checksums: {sorted(missing)}")
    for rel_name, expected_hash in checksums.items():
        file_path = base / rel_name
        if not file_path.exists():
            raise FileNotFoundError(f"Missing corpus file referenced by manifest: {file_path}")
        actual_hash = _sha256_file(file_path)
        if actual_hash != expected_hash:
            raise ValueError(
                f"Checksum mismatch for {rel_name}: expected {expected_hash}, got {actual_hash}"
            )

    docs = load_corpus_documents(base)
    passage_by_id = {d.passage_id: d for d in docs}
    doc_ids_known = {d.doc_id for d in docs}
    scoped_doc_ids = {(d.tenant_id, d.doc_id) for d in docs}

    dev_queries = load_eval_queries("dev", base)
    heldout_queries = load_eval_queries("heldout", base)
    all_queries = dev_queries + heldout_queries

    dev_norm = {normalize_bilingual_text(q.query) for q in dev_queries}
    heldout_norm = {normalize_bilingual_text(q.query) for q in heldout_queries}
    overlap_texts = dev_norm.intersection(heldout_norm)
    if overlap_texts:
        raise ValueError(f"Dev/heldout leakage detected for query text: {sorted(overlap_texts)[:3]}")

    overlap_ids = {q.id for q in dev_queries}.intersection({q.id for q in heldout_queries})
    if overlap_ids:
        raise ValueError(f"Duplicate query IDs across splits: {sorted(overlap_ids)[:5]}")

    for q in all_queries:
        if q.review_status != "verified":
            raise ValueError(f"Unverified query in release corpus: {q.id} ({q.review_status})")
        for pid in q.gold_passage_ids:
            if pid not in passage_by_id:
                raise ValueError(f"Query {q.id} references unknown gold_passage_id={pid!r}")
            if passage_by_id[pid].tenant_id != q.tenant_id:
                raise ValueError(
                    f"Query {q.id} tenant {q.tenant_id!r} mismatches passage {pid!r} tenant {passage_by_id[pid].tenant_id!r}"
                )
        for did in q.gold_doc_ids + q.required_citations:
            if did not in doc_ids_known:
                raise ValueError(f"Query {q.id} references unknown doc_id={did!r}")
            if (q.tenant_id, did) not in scoped_doc_ids:
                raise ValueError(f"Query {q.id} references doc_id={did!r} outside tenant scope")
        if not q.should_abstain and not q.gold_passage_ids:
            raise ValueError(f"Answerable query {q.id} has empty gold_passage_ids")

    return {
        "version": manifest.get("version"),
        "documents": len(docs),
        "dev_queries": len(dev_queries),
        "heldout_queries": len(heldout_queries),
        "total_queries": len(all_queries),
        "verified": all(q.review_status == "verified" for q in all_queries),
    }
