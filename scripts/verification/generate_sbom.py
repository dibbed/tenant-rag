#!/usr/bin/env python3
"""Generate a CycloneDX 1.5 JSON SBOM for the installed TenantRAG environment and dist artifacts."""

from __future__ import annotations

import argparse
import hashlib
import importlib.metadata as md
import json
import subprocess
import sys
import tomllib
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]


def _canonical_pypi_name(name: str) -> str:
    return name.strip().lower().replace("_", "-")


def _git_sha(repo_root: Path) -> str:
    proc = subprocess.run(
        ["git", "-C", str(repo_root), "rev-parse", "HEAD"],
        capture_output=True,
        text=True,
        check=False,
        timeout=5,
    )
    return proc.stdout.strip() or "unknown"


def _dist_hashes(dist_dir: Path | None) -> list[dict[str, str]]:
    if dist_dir is None or not dist_dir.is_dir():
        return []
    return [
        {
            "name": path.name,
            "alg": "SHA-256",
            "content": hashlib.sha256(path.read_bytes()).hexdigest(),
        }
        for path in sorted(dist_dir.iterdir())
        if path.is_file() and path.suffix in (".whl", ".gz")
    ]


def build_cyclonedx_sbom(
    *,
    repo_root: Path = ROOT,
    dist_dir: Path | None = None,
    scope: str = "runtime",
) -> dict[str, Any]:
    """Build a CycloneDX 1.5 JSON document from installed distributions."""
    try:
        pkg_version = md.version("tenant-rag")
    except md.PackageNotFoundError:
        with (repo_root / "pyproject.toml").open("rb") as source:
            project = tomllib.load(source)["project"]
        if _canonical_pypi_name(project["name"]) != "tenant-rag":
            raise ValueError("Unexpected SBOM source project") from None
        pkg_version = str(project["version"])

    seen: set[tuple[str, str]] = set()
    components: list[dict[str, Any]] = []
    for dist in sorted(md.distributions(), key=lambda d: _canonical_pypi_name(str(d.metadata.get("Name", "")))):
        raw_name = dist.metadata.get("Name") or ""
        version = dist.version or "0.0.0"
        if not raw_name:
            continue
        canon = _canonical_pypi_name(raw_name)
        if canon == "tenant-rag" or (canon, version) in seen:
            continue
        seen.add((canon, version))
        license_val = (dist.metadata.get("License-Expression") or dist.metadata.get("License") or "").strip()
        comp: dict[str, Any] = {
            "type": "library",
            "bom-ref": f"pkg:pypi/{canon}@{version}",
            "name": raw_name,
            "version": version,
            "purl": f"pkg:pypi/{canon}@{version}",
        }
        if license_val and len(license_val) <= 120 and "\n" not in license_val:
            comp["licenses"] = [{"license": {"name": license_val}}]
        components.append(comp)

    artifacts = _dist_hashes(dist_dir)
    properties = [
        {"name": "tenantrag:git_sha", "value": _git_sha(repo_root)},
        {"name": "tenantrag:environment_scope", "value": scope},
    ]
    properties.extend(
        {
            "name": f"tenantrag:artifact:{art['name']}:sha256",
            "value": art["content"],
        }
        for art in artifacts
    )

    return {
        "bomFormat": "CycloneDX",
        "specVersion": "1.5",
        "serialNumber": f"urn:uuid:{uuid.uuid4()}",
        "version": 1,
        "metadata": {
            "timestamp": datetime.now(tz=UTC).isoformat(),
            "tools": {
                "components": [
                    {
                        "type": "application",
                        "name": "tenantrag-generate-sbom",
                        "version": "1.0.0",
                    }
                ]
            },
            "component": {
                "type": "application",
                "bom-ref": f"pkg:pypi/tenant-rag@{pkg_version}",
                "name": "tenant-rag",
                "version": pkg_version,
                "purl": f"pkg:pypi/tenant-rag@{pkg_version}",
                "licenses": [{"license": {"id": "MIT"}}],
            },
            "properties": properties,
        },
        "components": components,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate CycloneDX 1.5 JSON SBOM.")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--dist-dir", type=Path, default=None)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--scope", choices=("build", "runtime"), default="runtime")
    args = parser.parse_args(argv)

    sbom = build_cyclonedx_sbom(repo_root=args.root.resolve(), dist_dir=args.dist_dir, scope=args.scope)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(sbom, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote CycloneDX SBOM ({len(sbom['components'])} components) to {args.output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
