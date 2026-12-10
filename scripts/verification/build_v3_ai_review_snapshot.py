"""Build and validate a separate AI-reviewed exploratory corpus, never a release corpus."""
from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from ragbot.evaluation.candidate_audit import audit_candidate
from ragbot.evaluation.corpus import _read_jsonl, _sha256_file
from ragbot.evaluation.corpus_review import export_review, validate_submission

SOURCE = Path("evals/bilingual_corpus_v3_candidate")
TARGET = Path("evals/bilingual_corpus_v3_ai_reviewed_pilot")
ARTIFACTS = Path("docs/research/retrieval-optimization/artifacts")
STATUS = "AI_REVIEWED_EXPLORATORY_NOT_RELEASE"
REVIEWER = "openai-gpt-6.2-assisted-review"
EXCLUSIONS = {
    "v3_attachment_preview_01": "The source specifies lifetime but not the exact start event.",
    "v3_search_pagination_01": "The source specifies expiry duration but not the exact start event.",
    "v3_consent_revocation_10": "The source says the receipt is displayed, not the precise UI location.",
    "v3_regional_residency_10": "An error counter is assumed to qualify as a non-content health counter.",
    "v3_usage_metering_06": "Sandbox alone does not establish that the operation was experimental.",
}
CONFIG = {
    "strategies": ["bm25", "dense_e5", "rrf_e5", "rank_linear_e5_0.9"],
    "single_window": 20,
    "hybrid_window_per_arm": 10,
    "top_k": 5,
    "rank_constant": 60,
    "sparse_weight": 0.9,
    "normalization": "rank",
    "embedding_model": "intfloat/multilingual-e5-small",
    "embedding_revision": "614241f622f53c4eeff9890bdc4f31cfecc418b3",
    "rerankers": {
        "mmarco": {
            "model": "cross-encoder/mmarco-mMiniLMv2-L12-H384-v1",
            "revision": "1427fd652930e4ba29e8149678df786c240d8825",
        },
        "horizon": {
            "model": "Horizon-Labs/multilingual-reranker-small",
            "revision": "ab6e3ce89956cd33d919807137848b90a5cce77d",
        },
    },
    "rerank_source": "rrf_e5",
    "rerank_window": 10,
    "rerank_mode": "rank_only_no_threshold",
    "rerank_max_length": 512,
    "seed": 20261210,
    "bootstrap_samples": 2000,
    "primary_cluster": "dependency_group",
    "split_policy": "Documents and questions physically separate per proposed split; per-tenant stores.",
    "generator_model": "Qwen/Qwen2.5-0.5B-Instruct",
    "generator_revision": "7ae557604adf67be50417f59c2c2f167def9a775",
    "generator_max_new_tokens": 64,
    "generator_contexts": ["bm25", "rrf_e5", "oracle"],
    "generator_dev_query_ids": [
        "v3_sso_provisioning_01", "v3_sso_provisioning_02", "v3_access_review_08",
        "v3_audit_export_08", "v3_invoice_proration_06", "v3_maintenance_window_06",
        "v3_api_idempotency_09", "v3_audit_export_09", "v3_file_quarantine_10",
        "v3_ocr_ingestion_03", "v3_sso_provisioning_10", "v3_api_idempotency_05",
    ],
    "selection_note": "Fixed existing development configurations and a small purposive generator feasibility sample; no pilot-result tuning.",
}


def _dump_json(path: Path, value: Any) -> None:
    with path.open("x", encoding="utf-8", newline="\n") as f:
        json.dump(value, f, ensure_ascii=False, indent=2)
        f.write("\n")


def _dump_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    with path.open("x", encoding="utf-8", newline="\n") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")


def build_snapshot(source: Path = SOURCE, target: Path = TARGET,
                   artifacts: Path = ARTIFACTS) -> dict[str, Any]:
    """Copy reviewed labels into a distinct, explicitly non-release version."""
    if target.exists():
        raise FileExistsError(target)
    source_audit = audit_candidate(source)
    raw_docs = _read_jsonl(source / "corpus_docs.jsonl")
    lookup = {d["passage_id"]: d for d in raw_docs}
    judgments: dict[str, dict[str, Any]] = {}
    evidence: dict[str, str] = {}
    validation = []
    with TemporaryDirectory(prefix="v3_ai_review_verify_") as tmp:
        for tenant in ("alpha", "beta"):
            packet = Path(tmp) / (tenant + ".json")
            export_review(source, "candidate_" + tenant, packet)
            submission = artifacts / f"v3-ai-review-{tenant}.json"
            info = validate_submission(packet, submission)
            payload = json.loads(submission.read_text(encoding="utf-8"))
            if not info["complete"] or payload["reviewer_id"] != REVIEWER or payload["independence_verified"] is not False or payload["review_type"] != "AI_ASSISTED_SINGLE_MODEL_REVIEW":
                raise ValueError("Missing or incorrectly described AI review")
            validation.append({**info, "submission_sha256_normalized_lf": _sha256_file(submission)})
            for row in payload["judgments"]:
                if row["query_id"] in judgments:
                    raise ValueError("Duplicate reviewed query")
                judgments[row["query_id"]] = row
            evidence[submission.name] = _sha256_file(submission)
    screen_path = artifacts / "v3-semantic-screen.json"
    screen = json.loads(screen_path.read_text(encoding="utf-8"))
    pair_path = artifacts / "v3-ai-pair-adjudication.json"
    pair_review = json.loads(pair_path.read_text(encoding="utf-8"))
    if pair_review["independence_verified"] is not False:
        raise ValueError("Incorrect pair-review provenance")
    expected = {(kind, row["left"], row["right"], row["cross_split"])
                for kind in ("queries", "passages") for row in screen[kind]["flags"]}
    observed = {(row["kind"], row["left"], row["right"], row["cross_split"])
                for row in pair_review["pairs"]}
    if expected != observed or len(observed) != len(pair_review["pairs"]):
        raise ValueError("Incomplete pair adjudication")
    if any(not row["reason"].strip() or (row["cross_split"] and row["disposition"] != "DISTINCT_QUESTION_OR_POLICY") for row in pair_review["pairs"]):
        raise ValueError("Unresolved cross-split review flag")
    evidence[screen_path.name] = _sha256_file(screen_path)
    evidence[pair_path.name] = _sha256_file(pair_path)
    original_rows = {split: _read_jsonl(source / f"{split}_queries.jsonl") for split in ("dev", "heldout")}
    if judgments.keys() != {q["id"] for rows in original_rows.values() for q in rows}:
        raise ValueError("Review does not cover every query")
    if {qid for qid, row in judgments.items() if row["needs_adjudication"]} != EXCLUSIONS.keys():
        raise ValueError("Ambiguity/exclusion decision mismatch")
    reviewed: dict[str, list[dict[str, Any]]] = {}
    differences = []
    for split, rows in original_rows.items():
        reviewed[split] = []
        for q in rows:
            j = judgments[q["id"]]
            required = j["required_passages"]
            original = q["gold_passage_ids"]
            if q["should_abstain"] == j["answerable"]:
                raise ValueError("Unexpected answerability disagreement, explicit adjudication needed")
            optional = sorted(set(original) - set(required))
            grades = dict(j["grades"])
            if set(original) != set(required):
                # Nine observed cases: second passage describes background or a
                # condition already given in the question, not necessary evidence.
                if set(required) - set(original) or not optional:
                    raise ValueError("Unexpected new evidence requiring adjudication")
                for pid in optional:
                    grades[pid] = 1
                differences.append({"id": q["id"], "original_required": original,
                                    "adjudicated_required": required, "optional_context": optional,
                                    "rationale": "The retained passage directly answers the question; "
                                                 "the other describes background/condition given in the question."})
            answer = j["answer"]
            if q["id"] == "v3_usage_metering_06":
                answer = "The completed operation ID is counted once. Experimental usage in sandbox is excluded from billing; sandbox alone does not establish experimental status."
            gold_docs = list(dict.fromkeys(lookup[pid]["doc_id"] for pid in required))
            new_q = {k: v for k, v in q.items() if k not in {"proposed_relevance", "review_notes"}}
            new_q.update({"gold_answer": answer, "gold_passage_ids": required,
                          "gold_doc_ids": gold_docs, "required_citations": gold_docs,
                          "expected_facts": [], "should_abstain": not j["answerable"],
                          "review_status": "ai_reviewed", "reviewer": REVIEWER,
                          "reviewed_at": "2026-12-10", "annotation_provenance": "Single AI review, not independent human gold.",
                          "relevance_grades": grades, "optional_context_passage_ids": optional,
                          "excluded_primary": q["id"] in EXCLUSIONS,
                          "exclusion_reason": EXCLUSIONS.get(q["id"]),
                          "review_reason": j["reason"]})
            reviewed[split].append(new_q)
    if len(differences) != 9:
        raise ValueError("Unexpected evidence difference count")
    for d in raw_docs:
        d["metadata"]["split"] = d["metadata"]["proposed_split"]
    if not set(CONFIG["generator_dev_query_ids"]) <= {q["id"] for q in reviewed["dev"] if not q["excluded_primary"]}:
        raise ValueError("Invalid generator sample")
    target.mkdir(parents=False)
    _dump_jsonl(target / "corpus_docs.jsonl", raw_docs)
    for split, rows in reviewed.items():
        _dump_jsonl(target / f"{split}_queries.jsonl", rows)
    _dump_json(target / "adjudication.json", {"validation": validation, "evidence_differences": differences,
        "exclusions": EXCLUSIONS, "pair_counts": pair_review["counts"],
        "independent_human_review_count": 0, "independence_verified": False})
    _dump_json(target / "protocol.json", CONFIG)
    counts = {split: dict(Counter("excluded" if q["excluded_primary"] else "primary" for q in rows))
              for split, rows in reviewed.items()}
    manifest = {"version": target.name, "status": STATUS, "license": "MIT",
                "created_at": "2026-12-10", "source_manifest_sha256": source_audit["manifest_sha256"],
                "source_version": source.name, "review_artifact_sha256": evidence,
                "review_type": "AI_ASSISTED_SINGLE_MODEL_REVIEW",
                "independent_human_review_count": 0, "independence_verified": False,
                "counts": {"documents": len(raw_docs), "queries": len(judgments),
                           "primary_queries": len(judgments) - len(EXCLUSIONS), "splits": counts},
                "scope": "Frozen for exploratory AI-reviewed pilot only. NOT a final held-out/release corpus.",
                "sha256": {f.name: _sha256_file(f) for f in sorted(target.iterdir())}}
    _dump_json(target / "manifest.json", manifest)
    verify_snapshot(target)
    return manifest


def verify_snapshot(target: Path = TARGET) -> dict[str, Any]:
    """Explicit experimental gate, deliberately separate from release corpus validation."""
    m = json.loads((target / "manifest.json").read_text(encoding="utf-8"))
    if m["status"] != STATUS or m["independence_verified"] is not False or m["independent_human_review_count"] != 0:
        raise ValueError("Not the AI-reviewed exploratory snapshot")
    required = {"corpus_docs.jsonl", "dev_queries.jsonl", "heldout_queries.jsonl", "adjudication.json", "protocol.json"}
    if set(m["sha256"]) != required:
        raise ValueError("Unexpected snapshot files")
    for name, digest in m["sha256"].items():
        if _sha256_file(target / name) != digest:
            raise ValueError("Snapshot checksum mismatch: " + name)
    if json.loads((target / "protocol.json").read_text(encoding="utf-8")) != CONFIG:
        raise ValueError("Protocol changed")
    docs = _read_jsonl(target / "corpus_docs.jsonl")
    lookup = {d["passage_id"]: d for d in docs}
    if len(lookup) != len(docs) or len({d["doc_id"] for d in docs}) != len(docs):
        raise ValueError("Duplicate documents")
    groups: dict[str, str] = {}
    for d in docs:
        group, split = d["metadata"]["dependency_group"], d["metadata"]["split"]
        if split not in {"dev", "heldout"} or groups.setdefault(group, split) != split:
            raise ValueError("Dependency group overlap")
    ids: set[str] = set()
    excluded: set[str] = set()
    for split in ("dev", "heldout"):
        for q in _read_jsonl(target / f"{split}_queries.jsonl"):
            if q["id"] in ids or q["split"] != split or groups[q["dependency_group"]] != split:
                raise ValueError("Query identity/split overlap")
            ids.add(q["id"])
            if q["review_status"] != "ai_reviewed" or q["reviewer"] != REVIEWER:
                raise ValueError("Misrepresented review")
            if q["excluded_primary"]:
                excluded.add(q["id"])
            relevant = q["gold_passage_ids"]
            if bool(relevant) == q["should_abstain"]:
                raise ValueError("Invalid answerability")
            for pid in set(relevant) | q["relevance_grades"].keys():
                d = lookup[pid]
                if d["tenant_id"] != q["tenant_id"] or d["metadata"]["split"] != split:
                    raise ValueError("Foreign or cross-split evidence")
            if set(q["required_citations"]) != {lookup[pid]["doc_id"] for pid in relevant}:
                raise ValueError("Invalid citations")
    if excluded != EXCLUSIONS.keys() or len(ids) != m["counts"]["queries"] or len(docs) != m["counts"]["documents"]:
        raise ValueError("Snapshot count mismatch")
    return m


if __name__ == "__main__":
    print(json.dumps(build_snapshot(), ensure_ascii=False, indent=2))
