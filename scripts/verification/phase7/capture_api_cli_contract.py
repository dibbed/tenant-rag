"""Capture OpenAPI and CLI contracts from one isolated installed distribution."""

from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
import os
import pathlib
import subprocess
import sys
import sysconfig
from typing import Any

EXPECTED_ENTRY_POINTS = {
    "tenantrag": "ragbot.cli:main",
    "tenant-rag": "ragbot.cli:main",
    "ragbot-cli": "ragbot.cli:main",
    "ragbot": "ragbot.main:main",
    "ragbot-setup": "ragbot.configs.setup:main",
    "ragbot-migrate": "ragbot.configs.migrate:main",
}


def parser_contract(parser: argparse.ArgumentParser) -> dict[str, Any]:
    """Record actual parser options and nested commands without invoking handlers."""
    options = []
    commands = {}
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            commands.update(
                {name: parser_contract(child) for name, child in action.choices.items()}
            )
            continue
        options.append(
            {
                "names": action.option_strings or [action.dest],
                "dest": action.dest,
                "required": action.required,
                "nargs": action.nargs,
                "default": action.default,
                "choices": list(action.choices) if action.choices is not None else None,
                "type": getattr(action.type, "__name__", None),
            }
        )
    return {"options": options, "commands": commands}


def deny_network(event: str, _args: tuple[Any, ...]) -> None:
    if event in {"socket.connect", "socket.getaddrinfo"}:
        raise RuntimeError("Network prohibited in contract capture")


def capture(version: str, source_sha: str, output: pathlib.Path) -> None:
    sys.addaudithook(deny_network)
    import ragbot
    from ragbot.api.app import create_app
    from ragbot.cli import _build_parser

    distribution = importlib.metadata.distribution("tenant-rag")
    assert distribution.version == version == ragbot.__version__
    assert pathlib.Path(ragbot.__file__).resolve().is_relative_to(
        pathlib.Path(sys.prefix).resolve()
    ), "Must import installed distribution, not repository source"
    entry_points = {
        item.name: item.value
        for item in distribution.entry_points
        if item.group == "console_scripts"
    }
    assert entry_points == EXPECTED_ENTRY_POINTS

    scripts = pathlib.Path(sysconfig.get_path("scripts"))
    results = {}
    for name in sorted(entry_points):
        executable = scripts / (name + (".exe" if os.name == "nt" else ""))
        completed = subprocess.run(
            [str(executable), "--help"],
            cwd=pathlib.Path.cwd(),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=90,
            check=False,
        )
        assert completed.returncode == 0, f"{name} --help failed: {completed.returncode}"
        assert "usage:" in completed.stdout.lower(), f"{name} help unavailable"
        results[name] = {
            "exit_code": completed.returncode,
            "help_sha256": hashlib.sha256(completed.stdout.encode()).hexdigest(),
        }

    # Construct the real factory, but never start ASGI lifespan or model/service I/O.
    schema = create_app().openapi()
    assert schema["info"]["version"] == version
    output.mkdir(parents=True, exist_ok=False)
    (output / "openapi.json").write_text(
        json.dumps(schema, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    report = {
        "version": version,
        "source_sha": source_sha,
        "python": sys.version.split()[0],
        "fastapi": importlib.metadata.version("fastapi"),
        "pydantic": importlib.metadata.version("pydantic"),
        "entry_points": entry_points,
        "help": results,
        "parser": parser_contract(_build_parser()),
        "scope": "Installed distribution; real app factory without lifespan; CLI help only.",
    }
    (output / "contract.json").write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", required=True)
    parser.add_argument("--source-sha", required=True)
    parser.add_argument("--output", type=pathlib.Path, required=True)
    args = parser.parse_args()
    capture(args.version, args.source_sha, args.output)


if __name__ == "__main__":
    main()
