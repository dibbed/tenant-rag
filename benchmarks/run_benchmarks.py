"""CLI entrypoint to execute TenantRAG performance benchmarks and export JSON."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


def main() -> int:
    parser = argparse.ArgumentParser(description="Run TenantRAG reproducible performance benchmarks")
    parser.add_argument("--output", help="Optional JSON output path")
    parser.add_argument("--quick", action="store_true", help="Run shorter soak/startup iterations")
    args = parser.parse_args()

    os.environ.setdefault("CUDA_VISIBLE_DEVICES", "")
    os.environ.setdefault("TORCH_DEVICE", "cpu")

    from benchmarks.suite import run_all_benchmarks

    payload = asyncio.run(run_all_benchmarks(quick=args.quick))
    rendered = json.dumps(payload, indent=2, ensure_ascii=False)
    if args.output:
        Path(args.output).parent.mkdir(parents=True, exist_ok=True)
        Path(args.output).write_text(rendered + "\n", encoding="utf-8")
    print(rendered)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
