"""Stable-core CI must fail closed on missing, stale or unsafe evidence."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    from pathlib import Path

SHA = "a" * 40
RUN = "123456"
VERSIONS = ("3.11", "3.12")
EXTRAS = ("dev", "test", "full", "offline", "ocr", "ml", "hf", "vectorstores", "docs")


def write(directory: Path, name: str, **fields):
    report = {
        "check": name,
        "mode": "blocking",
        "status": "pass",
        "source_sha": SHA,
        "workflow_run_id": RUN,
        **fields,
    }
    path = directory / (name + ("-" + fields["python"] if "python" in fields else "") + ".json")
    path.write_text(json.dumps(report), encoding="utf-8")
    return path


@pytest.fixture
def strict_reports(tmp_path, monkeypatch):
    monkeypatch.setenv("GITHUB_SHA", SHA)
    monkeypatch.setenv("GITHUB_RUN_ID", RUN)
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    needs = {
        name: {"result": "success"}
        for name in ("tests", "security-suite", "static-analysis", "postgresql", "dependency-audit", "optional-extras-audit", "release-toolchain-audit", "container")
    }
    monkeypatch.setenv("NEEDS_JSON", json.dumps(needs))
    for v in VERSIONS:
        write(tmp_path, "tests", python=v)
        write(tmp_path, "security-suite", python=v)
        write(tmp_path, "rag-eval", python=v, status="passed", failures=[])
    for check in ("static-ruff", "static-mypy", "static-bandit", "postgresql", "container", "secret-scan"):
        write(tmp_path, check)
    for check in ("dependency-audit", "release-toolchain-audit", *("optional-extra-" + e for e in EXTRAS)):
        write(tmp_path, check, fail_on="low", packages=["example==1.0"], blocking=[], accepted=[], non_blocking=[], lookup_errors=[], skipped=[], exceptions={"invalid": [], "unused": []}, problems=[])
    return tmp_path


def run_gate(summary, directory):
    return summary.main(["--reports", str(directory), "--needs-env", "NEEDS_JSON", "--strict-ci"])


@pytest.fixture
def summary(verification_script):
    return verification_script("summary")


def test_complete_exact_run_passes(summary, strict_reports):
    assert run_gate(summary, strict_reports) == 0


@pytest.mark.parametrize(
    ("name", "changes"),
    [
        ("optional-extra-ocr", {"status": "fail"}),
        ("optional-extra-test", {"mode": "report-only"}),
        ("optional-extra-dev", {"source_sha": "b" * 40}),
        ("optional-extra-full", {"workflow_run_id": "older"}),
        ("dependency-audit", {"blocking": [{"id": "GHSA-aaaa-bbbb-cccc"}]}),
        ("dependency-audit", {"accepted": [{"id": "GHSA-aaaa-bbbb-cccc", "severity": "HIGH"}]}),
        ("dependency-audit", {"non_blocking": [{"id": "GHSA-aaaa-bbbb-cccc", "severity": "LOW"}]}),
        ("dependency-audit", {"lookup_errors": ["lookup failed"]}),
        ("dependency-audit", {"packages": []}),
        ("dependency-audit", {"fail_on": "high"}),
        ("secret-scan", {"status": "fail"}),
        ("rag-eval-3.12", {"status": "failed"}),
    ],
)
def test_inconsistent_or_unsafe_report_fails(summary, strict_reports, name, changes):
    path = strict_reports / f"{name}.json"
    report = json.loads(path.read_text(encoding="utf-8"))
    report.update(changes)
    path.write_text(json.dumps(report), encoding="utf-8")
    assert run_gate(summary, strict_reports) == 1


@pytest.mark.parametrize("name", ["optional-extra-ocr", "release-toolchain-audit", "rag-eval-3.11", "secret-scan"])
def test_missing_required_report_fails(summary, strict_reports, name):
    (strict_reports / f"{name}.json").unlink()
    assert run_gate(summary, strict_reports) == 1


def test_duplicate_report_cannot_override_failure(summary, strict_reports):
    original = strict_reports / "dependency-audit.json"
    (strict_reports / "duplicate.json").write_bytes(original.read_bytes())
    assert run_gate(summary, strict_reports) == 1


def test_failed_or_skipped_required_job_fails_even_with_green_report(summary, strict_reports, monkeypatch):
    needs = json.loads(__import__("os").environ["NEEDS_JSON"])
    needs["optional-extras-audit"]["result"] = "skipped"
    monkeypatch.setenv("NEEDS_JSON", json.dumps(needs))
    assert run_gate(summary, strict_reports) == 1


def test_fresh_runtime_audit_must_cover_actual_installed_inventory(verification_script):
    check = verification_script("verify_install_audit")
    report = {
        "status": "pass", "fail_on": "low", "packages": ["foo==1.0"],
        "blocking": [], "accepted": [], "non_blocking": [], "lookup_errors": [],
        "skipped": [{"name": "tenant-rag", "reason": "local release candidate"}],
        "problems": [], "exceptions": {"invalid": []},
    }
    installed = {"tenant-rag": "2.0.0b2", "foo": "1.0"}
    assert check.install_audit_problems(report, installed, "2.0.0b2") == []
    assert check.install_audit_problems(report, {**installed, "bar": "1.0"}, "2.0.0b2")
    assert check.install_audit_problems(report, installed, "2.0.0b3")
    report["skipped"].append({"name": "foo", "reason": "unavailable"})
    assert check.install_audit_problems(report, installed, "2.0.0b2")


def test_runtime_audit_never_accepts_dependency_version_mismatch(verification_script):
    check = verification_script("verify_install_audit")
    report = {
        "status": "pass", "fail_on": "low", "packages": ["foo==1.0", "tenant-rag==2.0.0b2"],
        "blocking": [], "accepted": [], "non_blocking": [], "lookup_errors": [],
        "skipped": [], "problems": [], "exceptions": {"invalid": []},
    }
    installed = {"tenant-rag": "2.0.0b2", "foo": "1.1"}
    assert check.install_audit_problems(report, installed, "2.0.0b2")
