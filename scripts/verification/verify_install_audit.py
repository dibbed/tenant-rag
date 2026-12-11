"""Validate a fresh distribution install against its actual dependency audit."""

from __future__ import annotations

import argparse
import importlib.metadata as md
import json
import re
import tomllib
from pathlib import Path
from typing import Any

from scripts.verification.summary import strict_audit_problems


def canonical_name(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def install_audit_problems(
    report: dict[str, Any], installed: dict[str, str], expected_version: str
) -> list[str]:
    """Require exact dependency coverage; only the local release itself may be unaudited."""
    problems: list[str] = []
    actual = {canonical_name(name): version for name, version in installed.items()}
    if actual.get("tenant-rag") != expected_version:
        problems.append("installed TenantRAG version does not match the candidate")
    if len(actual) != len(installed):
        problems.append("duplicate normalized installed distributions")
    skipped = report.get("skipped")
    project_only_skip = (
        isinstance(skipped, list)
        and len(skipped) == 1
        and isinstance(skipped[0], dict)
        and canonical_name(str(skipped[0].get("name", ""))) == "tenant-rag"
        and bool(skipped[0].get("reason"))
    )
    normalized = {**report, "skipped": []} if project_only_skip else report
    problems.extend(strict_audit_problems(normalized))
    if report.get("status") != "pass":
        problems.append("audit did not pass")
    audited: dict[str, str] = {}
    packages = report.get("packages")
    if isinstance(packages, list):
        for item in packages:
            if not isinstance(item, str) or item.count("==") != 1:
                problems.append("invalid audited package row")
                continue
            name, version = item.split("==")
            name = canonical_name(name)
            if not name or not version or name in audited:
                problems.append("invalid or duplicate audited package row")
                continue
            audited[name] = version
    if project_only_skip:
        actual.pop("tenant-rag", None)
    if actual != audited:
        problems.append("actual installed dependency inventory differs from audited inventory")
    return problems


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--project", type=Path, default=Path("pyproject.toml"))
    args = parser.parse_args()
    with args.project.open("rb") as source:
        expected = tomllib.load(source)["project"]["version"]
    report = json.loads(args.report.read_text(encoding="utf-8"))
    installed: dict[str, str] = {}
    for dist in md.distributions():
        name = canonical_name(dist.metadata["Name"])
        if name in installed:
            raise SystemExit(f"Duplicate installed distribution: {name}")
        installed[name] = dist.version
    problems = install_audit_problems(report, installed, expected)
    if problems:
        print(json.dumps({"status": "fail", "problems": problems}))
        return 1
    print(json.dumps({"status": "pass", "installed": len(installed), "version": expected}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
