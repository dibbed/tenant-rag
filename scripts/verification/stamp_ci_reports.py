"""Attach current checkout and run identity to fresh CI reports."""

import argparse
import json
import os
import re
import subprocess
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    sha = os.environ["GITHUB_SHA"]
    run = os.environ["GITHUB_RUN_ID"]
    checkout = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    if not re.fullmatch(r"[0-9a-f]{40}", sha) or sha != checkout or not run.isdigit():
        raise SystemExit("Invalid current workflow identity")
    for path in sorted(args.directory.glob("*.json")):
        report = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(report, dict):
            continue
        rag = re.fullmatch(r"rag-eval-py(3\.[0-9]+)\.json", path.name)
        if rag:
            report.update(check="rag-eval", python=rag.group(1), mode="blocking")
        elif path.name == "release-toolchain-audit.json":
            report["check"] = "release-toolchain-audit"
        if "check" not in report or "status" not in report:
            continue
        for key, value in (("source_sha", sha), ("workflow_run_id", run)):
            if key in report and report[key] != value:
                raise SystemExit(f"Refusing to overwrite {key} in {path.name}")
            report[key] = value
        path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
