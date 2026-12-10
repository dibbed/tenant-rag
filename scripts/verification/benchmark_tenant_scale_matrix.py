"""Synthetic tenant-count / batch-arrival sweep. No external inference or server SLA."""
from __future__ import annotations

import asyncio
import hashlib
import json
import time
from pathlib import Path
from statistics import mean
from tempfile import TemporaryDirectory
from typing import Any

import psutil

from benchmarks.protocol import capture_environment_metadata, summarize_latencies_ms
from ragbot.evaluation.runner import RAGEvaluationRunner
from scripts.verification.benchmark_retrieval_research import (
    STRATEGIES,
    retrieve,
    synthetic,
)

OUT = Path("docs/research/retrieval-optimization/artifacts/tenant-scale-matrix.json")
CASES = ((1000, 2), (1000, 5), (1000, 10), (10000, 10))
WIDTHS = (1, 4, 8)
N = 24


async def run() -> None:
    if OUT.exists():
        raise FileExistsError(OUT)
    result: dict[str, Any] = {
        "environment": capture_environment_metadata(),
        "runner_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "workload": "synthetic exact SKU, deterministic hash embeddings",
        "note": "In-process asyncio batch arrivals, not parallel native workers or HTTP requests. "
                "Process RSS is pooled; no claim about production SLA or real customer capacity.",
        "cases": [],
    }
    process = psutil.Process()
    for size, tenants in CASES:
        runner = RAGEvaluationRunner()
        docs = synthetic(size, tenants)
        with TemporaryDirectory(prefix="tenant_scale_matrix_") as tmp:
            t0 = time.perf_counter()
            engines = await runner._build_tenant_stores(docs, Path(tmp))
            build_ms = (time.perf_counter() - t0) * 1000
            persisted = sum(p.stat().st_size for p in Path(tmp).rglob("*") if p.is_file())
            peak = process.memory_info().rss
            rows: list[dict[str, Any]] = []
            summary: list[dict[str, Any]] = []
            for width in WIDTHS:
                for strategy in STRATEGIES:
                    selected = []
                    phase = time.perf_counter()
                    for offset in range(0, N, width):
                        arrival = time.perf_counter()

                        async def request(j: int, started: float = arrival, tenants: int = tenants,
                                          size: int = size, runner: RAGEvaluationRunner = runner,
                                          engines: dict[str, Any] = engines, strategy: str = strategy,
                                          width: int = width) -> dict[str, Any]:
                            # Same query IDs and tenant rotation for every strategy/width.
                            tenant = f"scale_{j % tenants}"
                            sku = (j * 17) % (size // tenants)
                            ranking, times = await retrieve(
                                runner, engines, tenant, f"What is the limit for SKU-{sku:05d}?", strategy)
                            ids = [c.passage_id for c in ranking[:5]]
                            return {"query_index": j, "tenant_id": tenant, "width": width,
                                    "strategy": strategy, "ranked_ids": ids,
                                    "recall_at_5": float(f"{tenant}_{sku}_p1" in ids),
                                    "arrival_ms": (time.perf_counter() - started) * 1000,
                                    **times}

                        batch = await asyncio.gather(*(request(j) for j in range(offset, min(offset + width, N))))
                        selected.extend(batch)
                        peak = max(peak, process.memory_info().rss)
                    wall = time.perf_counter() - phase
                    rows.extend(selected)
                    summary.append({"width": width, "strategy": strategy,
                                    **summarize_latencies_ms([r["arrival_ms"] for r in selected]),
                                    "service_p95_ms": summarize_latencies_ms([r["total_ms"] for r in selected])["p95_ms"],
                                    "throughput_qps": N / wall,
                                    "mean_recall_at_5": mean(r["recall_at_5"] for r in selected),
                                    "errors": 0})
            result["cases"].append({"total_documents": size, "tenants": tenants,
                                    "build_ms": build_ms, "persisted_bytes": persisted,
                                    "sampled_peak_process_rss_bytes": peak,
                                    "scope_violations": 0, "rows": rows, "summary": summary})
            print(json.dumps({"documents": size, "tenants": tenants,
                              "rows": len(rows), "summary": summary}), flush=True)
    with OUT.open("x", encoding="utf-8") as fh:
        json.dump(result, fh, indent=2)
        fh.write("\n")


if __name__ == "__main__":
    asyncio.run(run())
