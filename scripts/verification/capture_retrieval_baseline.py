"""Capture unmodified legacy development baseline and its environment.

Run from repository root: python -m scripts.verification.capture_retrieval_baseline
Only the synthetic development corpus is evaluated; raw answer text is omitted.
"""

from __future__ import annotations

import asyncio
import importlib.metadata
import json
import platform
import subprocess
import sys
from pathlib import Path
from typing import Any

import psutil

from ragbot.evaluation.runner import EVAL_STRATEGIES, RAGEvaluationRunner

OUT = Path("docs/research/retrieval-optimization/artifacts")


def save(name: str, payload: dict[str, Any]) -> None:
    (OUT / name).write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


async def run() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    env = {
        "commit": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
        "python": sys.version, "os": platform.platform(), "cpu": platform.machine(),
        "logical_cpus": psutil.cpu_count(), "ram_bytes": psutil.virtual_memory().total,
        "dependencies": {x: importlib.metadata.version(x) for x in ("tenant-rag", "numpy", "faiss-cpu", "torch", "sentence-transformers", "pytest")},
        "manifest": json.loads(Path("evals/bilingual_corpus_v1/manifest.json").read_text(encoding="utf-8")),
        "embedder": "deterministic-bilingual-hash-384",
        "reranker": "heuristic; enable_model_load=False",
        "top_k": 5, "split": "dev",
    }
    save("baseline-environment.json", env)
    for strategy in EVAL_STRATEGIES:
        report = await RAGEvaluationRunner().evaluate_strategy(split="dev", strategy=strategy)
        for row in report["results"]:
            row.pop("answer", None)
        save(f"baseline-dev-{strategy}.json", report)
        print(strategy, report["summary"]["overall"], flush=True)
    cache = await RAGEvaluationRunner().evaluate_semantic_cache_safety()
    save("baseline-cache.json", cache)
    print("cache", cache, flush=True)


if __name__ == "__main__":
    asyncio.run(run())
