"""Compare previously captured versioned API and CLI contracts."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any


def compare(old: dict[str, Any], new: dict[str, Any]) -> dict[str, Any]:
    shared = old.keys() & new.keys()
    return {
        "added": sorted(new.keys() - old.keys()),
        "removed": sorted(old.keys() - new.keys()),
        "changed": {
            key: {"before": old[key], "after": new[key]}
            for key in sorted(shared)
            if old[key] != new[key]
        },
    }


def compare_parser(old: dict[str, Any], new: dict[str, Any]) -> dict[str, Any]:
    """Keep option comparisons scoped to each parser, including nested commands."""
    commands = compare(old["commands"], new["commands"])
    return {
        "options": compare(
            {item["dest"]: item for item in old["options"]},
            {item["dest"]: item for item in new["options"]},
        ),
        "added_commands": commands["added"],
        "removed_commands": commands["removed"],
        "changed_commands": {
            name: compare_parser(value["before"], value["after"])
            for name, value in commands["changed"].items()
        },
    }


def removed_commands(diff: dict[str, Any], prefix: str = "") -> list[str]:
    removed = [prefix + name for name in diff["removed_commands"]]
    for name, child in diff["changed_commands"].items():
        removed.extend(removed_commands(child, prefix + name + " "))
    return removed


def read(root: Path, version: str, name: str) -> dict[str, Any]:
    return json.loads((root / version / name).read_text(encoding="utf-8"))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    args = parser.parse_args()
    root = args.root
    current_schema = read(root, "candidate", "openapi.json")
    current_cli = read(root, "candidate", "contract.json")
    results = {}
    for version in ("1.0.0", "2.0.0b1"):
        schema = read(root, version, "openapi.json")
        cli = read(root, version, "contract.json")
        results[version] = {
            "paths": compare(schema["paths"], current_schema["paths"]),
            "schemas": compare(
                schema["components"]["schemas"], current_schema["components"]["schemas"]
            ),
            "security_schemes": compare(
                schema["components"].get("securitySchemes", {}),
                current_schema["components"].get("securitySchemes", {}),
            ),
            "entry_points": compare(cli["entry_points"], current_cli["entry_points"]),
            "cli_parser": compare_parser(cli["parser"], current_cli["parser"]),
        }
    (root / "openapi-diff.json").write_text(
        json.dumps(results, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    # Hard regressions; any other differences are emitted for explicit review.
    for version, diff in results.items():
        assert not diff["paths"]["removed"], f"{version}: removed API paths"
        assert not diff["schemas"]["removed"], f"{version}: removed schemas"
        assert not diff["entry_points"]["removed"], f"{version}: removed CLI aliases"
        assert not diff["entry_points"]["changed"], f"{version}: changed CLI entrypoints"
        assert not removed_commands(diff["cli_parser"]), f"{version}: removed CLI commands"
    print("Contract comparison captured; review every emitted change before acceptance.")


if __name__ == "__main__":
    main()
