"""Offline semantic duplicate screening of V3 question and passage text (not retrieval scoring)."""
from __future__ import annotations

import hashlib
import json
import os
import platform
import subprocess
from collections import Counter
from importlib.metadata import version
from itertools import combinations
from pathlib import Path
from typing import Any

import numpy as np
import torch
from huggingface_hub import snapshot_download
from sentence_transformers import SentenceTransformer

from ragbot.evaluation.corpus import (
    _sha256_file,
    load_corpus_documents,
    load_eval_queries,
)
from ragbot.rag.text_normalization import normalize_bilingual_text, tokenize_for_search
from scripts.verification.run_neural_dense_research import MODEL, MODEL_FILES, REVISION

ROOT = Path(__file__).resolve().parents[2]
CORPUS = ROOT / "evals/bilingual_corpus_v3_candidate"
OUT = ROOT / "docs/research/retrieval-optimization/artifacts/v3-semantic-screen.json"


def screen(model: SentenceTransformer, rows: list[dict[str, str]], prefix: str) -> dict[str, Any]:
    texts = [row["text"] for row in rows]
    norms = [normalize_bilingual_text(text) for text in texts]
    tokens = [set(tokenize_for_search(text)) for text in texts]
    vectors = model.encode([prefix + text for text in texts], normalize_embeddings=True,
                           batch_size=8, show_progress_bar=False)
    if not np.isfinite(vectors).all() or not np.allclose(np.linalg.norm(vectors, axis=1), 1, atol=1e-5):
        raise RuntimeError("Invalid semantic screening vectors")
    scores = vectors @ vectors.T
    flags = []
    for i, j in combinations(range(len(rows)), 2):
        cosine = float(scores[i, j])
        union = tokens[i] | tokens[j]
        lexical = len(tokens[i] & tokens[j]) / len(union) if union else 0.0
        if cosine >= 0.90 or lexical >= 0.65 or norms[i] == norms[j]:
            flags.append({"left": rows[i]["id"], "right": rows[j]["id"],
                          "cosine": cosine, "jaccard": lexical,
                          "cross_language": rows[i]["language"] != rows[j]["language"],
                          "cross_split": rows[i]["split"] != rows[j]["split"],
                          "cross_tenant": rows[i]["tenant"] != rows[j]["tenant"]})
    flags.sort(key=lambda row: (-row["cosine"], row["left"], row["right"]))
    return {"rows": len(rows), "pairs": len(rows) * (len(rows)-1) // 2,
            "exact_duplicate_count": len(norms)-len(set(norms)),
            "flags": flags, "flag_count": len(flags),
            "cross_split_flags": sum(row["cross_split"] for row in flags),
            "cross_language_flags": sum(row["cross_language"] for row in flags)}


def main() -> None:
    if OUT.exists():
        raise FileExistsError(OUT)
    manifest = json.loads((CORPUS / "manifest.json").read_text(encoding="utf-8"))
    for name in ("corpus_docs.jsonl", "dev_queries.jsonl", "heldout_queries.jsonl"):
        if _sha256_file(CORPUS / name) != manifest["sha256"][name]:
            raise ValueError(f"Checksum mismatch: {name}")
    torch.set_num_threads(min(4, os.cpu_count() or 1))
    path = Path(snapshot_download(MODEL, revision=REVISION, local_files_only=True, allow_patterns=MODEL_FILES))
    if not all((path / name).is_file() for name in MODEL_FILES):
        raise RuntimeError("Incomplete pinned E5 snapshot")
    model = SentenceTransformer(str(path), device="cpu", trust_remote_code=False, local_files_only=True)
    queries = load_eval_queries("all", CORPUS)
    docs = load_corpus_documents(CORPUS)
    qrows = [{"id": q.id, "text": q.query, "language": q.language,
              "tenant": q.tenant_id, "split": q.split} for q in queries]
    drows = [{"id": d.passage_id, "text": d.content, "language": d.language,
              "tenant": d.tenant_id, "split": str(d.metadata.get("proposed_split"))} for d in docs]
    result = {
        "source_commit": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
        "runner_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "corpus_manifest_sha256": _sha256_file(CORPUS / "manifest.json"),
        "model": MODEL, "revision": REVISION, "device": "cpu",
        "platform": platform.platform(), "python": platform.python_version(),
        "dependencies": {name: version(name) for name in ("numpy", "torch", "sentence-transformers", "huggingface-hub")},
        "seed": None, "cosine_threshold": 0.90, "jaccard_threshold": 0.65,
        "query_tenants": dict(Counter(q.tenant_id for q in queries)),
        "queries": screen(model, qrows, "query: "),
        "passages": screen(model, drows, "passage: "),
        "limitations": "Unsupervised text similarity only; not retrieval evaluation, not proof of duplicates or semantic correctness. No gold labels scored. Review all flagged pairs independently; thresholds are screening heuristics.",
    }
    with OUT.open("x", encoding="utf-8") as fh:
        json.dump(result, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    print(json.dumps({key: {k: v for k, v in result[key].items() if k != "flags"} for key in ("queries", "passages")}))


if __name__ == "__main__":
    main()
