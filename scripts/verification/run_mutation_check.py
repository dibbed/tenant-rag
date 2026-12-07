#!/usr/bin/env python3
"""Focused deterministic AST mutation testing runner for security-critical TenantRAG modules."""

from __future__ import annotations

import argparse
import ast
import copy
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_TARGETS = (
    Path("ragbot/multi_tenant/authorization.py"),
    Path("ragbot/multi_tenant/isolation.py"),
)
DEFAULT_TESTS = (
    "tests/unit/test_property_invariants.py",
    "tests/security/test_phase2_authorization_boundaries.py",
    "tests/security/test_phase4_1_security_hardening.py",
)


def _generate_mutants(source: str, rel_path: str) -> list[tuple[str, int, str, str]]:
    """Produce single-site AST mutants for boolean, comparison, and boundary operators."""
    tree = ast.parse(source)
    mutants: list[tuple[str, int, str, str]] = []

    def _emit(node: ast.AST, attr: str, new_val: Any, desc: str) -> None:
        cloned = copy.deepcopy(tree)
        for cand in ast.walk(cloned):
            if (
                type(cand) is type(node)
                and getattr(cand, "lineno", None) == getattr(node, "lineno", None)
                and getattr(cand, "col_offset", None) == getattr(node, "col_offset", None)
            ):
                setattr(cand, attr, new_val)
                break
        ast.fix_missing_locations(cloned)
        mutants.append((rel_path, getattr(node, "lineno", 0), desc, ast.unparse(cloned)))

    for node in ast.walk(tree):
        if isinstance(node, ast.Compare) and len(node.ops) == 1:
            op = node.ops[0]
            swaps: dict[type[ast.cmpop], ast.cmpop] = {
                ast.Eq: ast.NotEq(),
                ast.NotEq: ast.Eq(),
                ast.In: ast.NotIn(),
                ast.NotIn: ast.In(),
                ast.Is: ast.IsNot(),
                ast.IsNot: ast.Is(),
                ast.Lt: ast.GtE(),
                ast.LtE: ast.Gt(),
                ast.Gt: ast.LtE(),
                ast.GtE: ast.Lt(),
            }
            repl = swaps.get(type(op))
            if repl is not None:
                _emit(node, "ops", [repl], f"{type(op).__name__}->{type(repl).__name__}")
        elif isinstance(node, ast.BoolOp):
            repl_b = ast.Or() if isinstance(node.op, ast.And) else ast.And()
            _emit(node, "op", repl_b, f"{type(node.op).__name__}->{type(repl_b).__name__}")
        elif isinstance(node, ast.Constant) and isinstance(node.value, bool):
            # Skip `if __name__ == "__main__":` or non-logic doc constants; invert returned/assigned bools.
            _emit(node, "value", not node.value, f"{node.value}->{not node.value}")

    return mutants


def _materialize_overlay(tmp_path: Path, rel: Path, mutated_src: str) -> None:
    overlay_file = tmp_path / rel
    overlay_file.parent.mkdir(parents=True, exist_ok=True)
    for parent_idx in range(1, len(rel.parts)):
        sub_pkg = tmp_path.joinpath(*rel.parts[:parent_idx])
        orig_init = ROOT.joinpath(*rel.parts[:parent_idx], "__init__.py")
        if orig_init.exists() and not (sub_pkg / "__init__.py").exists():
            shutil.copy2(orig_init, sub_pkg / "__init__.py")
    orig_pkg_dir = (ROOT / rel).parent
    overlay_pkg_dir = overlay_file.parent
    for sib in orig_pkg_dir.glob("*.py"):
        if not (overlay_pkg_dir / sib.name).exists():
            shutil.copy2(sib, overlay_pkg_dir / sib.name)
    overlay_file.write_text(mutated_src, encoding="utf-8")


def _worker_run_stage1(manifest_path: Path) -> int:
    """Run all mutants in one pre-warmed Python process against fast direct assertions."""
    import importlib
    import tempfile as _tf

    payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    overlay_root = Path(payload["overlay_root"])
    mutants = payload["mutants"]
    sys.path.insert(0, str(overlay_root))

    stage1_survivors: list[int] = []
    for item in mutants:
        idx = int(item["idx"])
        rel = Path(item["rel"])
        mutated_src = item["source"]
        _materialize_overlay(overlay_root, rel, mutated_src)
        for mod_name in list(sys.modules):
            if mod_name.startswith(
                (
                    "ragbot.multi_tenant",
                    "tests.unit.test_property_invariants",
                    "test_property_invariants",
                )
            ):
                sys.modules.pop(mod_name, None)
        importlib.invalidate_caches()
        survived = False
        with _tf.TemporaryDirectory() as td:
            try:
                tp = importlib.import_module("tests.unit.test_property_invariants")
                tp.test_tenant_isolation_boundary_edge_cases()
                tp.test_property_valid_tenant_ids_roundtrip()
                tp.test_property_authorization_and_reset_boundaries()
                tp.test_property_sanitized_upload_filename_always_safe()
                tp.test_property_safe_resolve_under_containment(Path(td))
                survived = True
            except Exception:
                survived = False
            finally:
                shutil.rmtree(overlay_root / rel.parts[0], ignore_errors=True)
        if survived:
            stage1_survivors.append(idx)

    Path(payload["out_path"]).write_text(json.dumps(stage1_survivors), encoding="utf-8")
    return 0


def run_mutation_suite(
    *,
    targets: tuple[Path, ...] = DEFAULT_TARGETS,
    tests: tuple[str, ...] = DEFAULT_TESTS,
    timeout_s: int = 120,
    output: Path | None = None,
) -> dict[str, Any]:
    """Run targeted tests against each mutant using a pre-warmed overlay worker."""
    with tempfile.TemporaryDirectory(prefix="tenantrag_mut_") as tmp:
        tmp_path = Path(tmp)
        overlay_root = tmp_path / "overlay"
        overlay_root.mkdir()
        env = {
            **os.environ,
            "CUDA_VISIBLE_DEVICES": "",
            "TORCH_DEVICE": "cpu",
            "PYTHONPATH": f"{overlay_root}{os.pathsep}{ROOT}",
        }

        all_mutants: list[tuple[int, Path, str, int, str, str]] = []
        idx = 1
        for rel in targets:
            src_path = ROOT / rel
            source = src_path.read_text(encoding="utf-8")
            for rel_str, lineno, desc, mutated_src in _generate_mutants(source, rel.as_posix()):
                all_mutants.append((idx, rel, rel_str, lineno, desc, mutated_src))
                idx += 1

        manifest_path = tmp_path / "mutants.json"
        stage1_out = tmp_path / "stage1_survivors.json"
        manifest_path.write_text(
            json.dumps(
                {
                    "overlay_root": str(overlay_root),
                    "test_target": tests[0],
                    "out_path": str(stage1_out),
                    "mutants": [
                        {"idx": m_idx, "rel": rel.as_posix(), "source": m_src}
                        for m_idx, rel, _, _, _, m_src in all_mutants
                    ],
                }
            ),
            encoding="utf-8",
        )
        subprocess.run(
            [sys.executable, __file__, "--worker", str(manifest_path)],
            cwd=str(ROOT),
            env={**os.environ, "CUDA_VISIBLE_DEVICES": "", "TORCH_DEVICE": "cpu", "PYTHONPATH": str(ROOT)},
            check=True,
            timeout=max(timeout_s, 180),
        )
        stage1_survivor_ids = set(json.loads(stage1_out.read_text(encoding="utf-8")))

        killed = len(all_mutants) - len(stage1_survivor_ids)
        survived = 0
        timed_out = 0
        survivors: list[dict[str, Any]] = []
        remaining_tests = tests[1:] or tests

        for m_idx, rel, rel_str, lineno, desc, mutated_src in all_mutants:
            if m_idx not in stage1_survivor_ids:
                continue
            print(f"[mutation] Stage 2 check mutant {m_idx}/{len(all_mutants)}: {rel_str}:{lineno} ({desc})", file=sys.stderr, flush=True)
            _materialize_overlay(overlay_root, rel, mutated_src)
            try:
                mutant_killed = False
                for suite_file in remaining_tests:
                    proc = subprocess.run(
                        [sys.executable, "-m", "pytest", "-q", "-x", "-o", "addopts=", "-p", "no:cov", suite_file],
                        cwd=str(ROOT),
                        env=env,
                        capture_output=True,
                        text=True,
                        timeout=60,
                        check=False,
                    )
                    if proc.returncode != 0:
                        mutant_killed = True
                        break
                if mutant_killed:
                    killed += 1
                else:
                    survived += 1
                    survivors.append({"index": m_idx, "file": rel_str, "line": lineno, "mutation": desc})
            except subprocess.TimeoutExpired:
                timed_out += 1
            finally:
                shutil.rmtree(overlay_root / rel.parts[0], ignore_errors=True)

        total = len(all_mutants)
        detected = killed + timed_out
        score = round(detected / total, 4) if total else 0.0
        report = {
            "targets": [t.as_posix() for t in targets],
            "tests": list(tests),
            "total_mutants": total,
            "killed": killed,
            "survived": survived,
            "timeout": timed_out,
            "score_definition": "(killed + timeout) / total_mutants",
            "mutation_score": score,
            "survivors": survivors,
        }
        if output is not None:
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run focused AST mutation suite on critical modules.")
    parser.add_argument("--output", type=Path, default=None)
    parser.add_argument("--timeout", type=int, default=120)
    parser.add_argument("--worker", type=Path, default=None)
    args = parser.parse_args(argv)
    if args.worker is not None:
        return _worker_run_stage1(args.worker)
    report = run_mutation_suite(timeout_s=args.timeout, output=args.output)
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
