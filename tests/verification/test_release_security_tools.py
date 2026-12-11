"""Verification tests for secret scanning, CycloneDX SBOM generation, and packaged templates."""

from __future__ import annotations

import importlib.metadata as md
from typing import TYPE_CHECKING

from ragbot.configs.setup import resolve_env_template
from scripts.verification.generate_sbom import build_cyclonedx_sbom
from scripts.verification.secret_scan import _redact, scan_repository

if TYPE_CHECKING:
    from pathlib import Path

    import pytest


def test_secret_scanner_passes_on_repository_and_redacts_matches(tmp_path: Path) -> None:
    """Repository passes secret scan and synthetic key matches are detected without raw echo."""
    repo_report = scan_repository()
    assert repo_report["status"] == "pass"
    assert repo_report["files_scanned"] > 50

    sample_secret = "sk-" + "proj-RealLookingSecretValue1234567890ABCD"
    leaked = tmp_path / "leak.txt"
    leaked.write_text(f"API_KEY={sample_secret}\n", encoding="utf-8")

    # Simulate tracked scan on isolated temp directory by removing .git fallback dependency
    res = scan_repository(tmp_path)
    assert res["status"] == "fail"
    assert res["findings_count"] == 1
    assert res["findings"][0]["fingerprint"] == _redact(sample_secret)
    assert sample_secret not in str(res)


def test_cyclonedx_sbom_structure_and_dist_hashes(tmp_path: Path) -> None:
    """Generated SBOM adheres to CycloneDX 1.5 metadata and includes artifact SHA-256 digests."""
    fake_whl = tmp_path / "tenant_rag-1.0.0-py3-none-any.whl"
    fake_whl.write_bytes(b"wheel-bytes")

    sbom = build_cyclonedx_sbom(dist_dir=tmp_path)
    assert sbom["bomFormat"] == "CycloneDX"
    assert sbom["specVersion"] == "1.5"
    assert sbom["metadata"]["component"]["name"] == "tenant-rag"
    assert len(sbom["components"]) > 20
    prop_names = {p["name"] for p in sbom["metadata"]["properties"]}
    assert "tenantrag:git_sha" in prop_names
    assert f"tenantrag:artifact:{fake_whl.name}:sha256" in prop_names


def test_resolve_env_template_falls_back_to_packaged_copy(tmp_path: Path) -> None:
    """Outside a source checkout, resolve_env_template locates the packaged env.example file."""
    resolved = resolve_env_template(tmp_path, "env.example")
    assert resolved.exists()
    assert resolved.name == "env.example"


def test_build_sbom_uses_source_version_when_distribution_not_installed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def missing(_name: str) -> str:
        raise md.PackageNotFoundError("tenant-rag")

    monkeypatch.setattr(md, "version", missing)
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "tenant-rag"\nversion = "2.0.0b1"\n', encoding="utf-8"
    )
    result = build_cyclonedx_sbom(repo_root=tmp_path)
    assert result["metadata"]["component"]["version"] == "2.0.0b1"
    assert result["metadata"]["component"]["purl"] == "pkg:pypi/tenant-rag@2.0.0b1"
