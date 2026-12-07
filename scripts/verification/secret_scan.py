#!/usr/bin/env python3
"""Scan tracked repository files for accidental live credentials with redacted reporting."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]

ALLOWLIST_MARKERS = (
    "EXAMPLE-SECRET-DO-NOT-USE",
    "replace-with-your-",
    "change-me",
    "tenantrag_dev_insecure",
    "FAKE",
    "dummy",
    "placeholder",
    "test-only",
)

SECRET_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("private_key_block", re.compile(r"-----BEGIN (?:RSA |EC |DSA |OPENSSH )?PRIVATE KEY-----")),
    ("aws_access_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("github_pat", re.compile(r"\b(?:ghp_[A-Za-z0-9]{36}|github_pat_[A-Za-z0-9_]{22,})\b")),
    ("slack_token", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{12,}\b")),
    ("openai_live_key", re.compile(r"\bsk-(?:proj-|svcacct-)?[A-Za-z0-9_-]{24,}\b")),
    ("anthropic_live_key", re.compile(r"\bsk-ant-[A-Za-z0-9_-]{20,}\b")),
)


def _redact(token: str) -> str:
    digest = hashlib.sha256(token.encode("utf-8", errors="ignore")).hexdigest()[:10]
    prefix = token[:4] if len(token) >= 8 else ""
    return f"{prefix}...<REDACTED:{digest}>"


def _tracked_files(repo_root: Path) -> list[Path]:
    proc = subprocess.run(
        ["git", "-C", str(repo_root), "ls-files"],
        capture_output=True,
        text=True,
        check=False,
        timeout=15,
    )
    if proc.returncode != 0:
        return [
            p
            for p in repo_root.rglob("*")
            if p.is_file() and ".git" not in p.parts and ".venv" not in p.parts
        ]
    files: list[Path] = []
    for rel in proc.stdout.splitlines():
        rel_clean = rel.strip()
        if not rel_clean:
            continue
        candidate = repo_root / rel_clean
        if candidate.is_file():
            files.append(candidate)
    return files


def scan_repository(repo_root: Path = ROOT) -> dict[str, Any]:
    """Scan tracked files and return structured report with redacted match fingerprints."""
    findings: list[dict[str, Any]] = []
    scanned = 0
    for file_path in _tracked_files(repo_root):
        rel = file_path.relative_to(repo_root).as_posix()
        if rel.endswith((".png", ".jpg", ".docx", ".pdf", ".index", ".gz", ".whl")):
            continue
        try:
            text = file_path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        scanned += 1
        for lineno, line in enumerate(text.splitlines(), 1):
            if any(marker in line for marker in ALLOWLIST_MARKERS):
                continue
            # Ignore test regex fixture constructors and synthetic test strings ending with underscores/repetitions
            if rel.startswith("tests/") and any(tok in line for tok in ('"sk-' + "x", "sk_test", "'sk-" + "a")):
                continue
            for rule_name, pattern in SECRET_RULES:
                for match in pattern.finditer(line):
                    token = match.group(0)
                    if rule_name == "openai_live_key" and rel.startswith("tests/") and len(set(token[3:])) <= 6:
                        continue
                    if rule_name == "openai_live_key" and "test" in token.lower():
                        continue
                    findings.append(
                        {
                            "file": rel,
                            "line": lineno,
                            "rule": rule_name,
                            "fingerprint": _redact(token),
                        }
                    )

    return {
        "check": "secret-scan",
        "title": "Repository Secret Scan",
        "mode": "blocking",
        "status": "pass" if not findings else "fail",
        "files_scanned": scanned,
        "findings_count": len(findings),
        "findings": findings,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Scan tracked repository files for exposed secrets.")
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--report", type=Path, default=None)
    args = parser.parse_args(argv)

    report = scan_repository(args.root.resolve())
    if args.report is not None:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))
    return 0 if report["status"] == "pass" else 1


if __name__ == "__main__":
    sys.exit(main())
