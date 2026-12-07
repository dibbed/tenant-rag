# ADR-0005: Python 3.11+ Baseline, Lockfile Parity, and Gated OIDC Release Pipeline

- **Status:** Accepted
- **Scope:** `pyproject.toml`, `uv.lock`, `requirements.txt`, `.github/workflows/ci.yml`, `.github/workflows/publish.yml`, `scripts/verification/`

## Context

Earlier packaging shipped broken root setup paths (`env.example` absent from installed wheels), conflicting legacy docs in repository root, mixed Python 3.10–3.12 ruff targets, excluded coverage files inflating reported percentages, and no secret scanning or SBOM provenance gates on release builds.

## Decision

1. **Python `>=3.11.5,<3.13` and lockfile parity:** Pin `uv.lock` as single source of truth with blocking `uv lock --check` and byte-identical `uv export --frozen` vs `requirements.txt` validation in CI, plus isolated `pip-audit` gates (`0` blocking advisories across the 133 locked runtime dependencies).
2. **Packaged templates & clean wheel:** Package `ragbot/configs/env.example` directly in the wheel via `package-data`, archive legacy root documents under `docs/legacy/`, and verify fresh outside-checkout wheel/sdist installs across Python 3.11 and 3.12.
3. **Un-omitted coverage, property & mutation gates:** Measure full `ragbot` line (`56.18%`) and branch (`42.04%`) coverage without hiding low-coverage modules; maintain Hypothesis invariants (`tests/unit/test_property_invariants.py`) and AST mutation checks (`scripts/verification/run_mutation_check.py`: `34/35` killed on security-critical paths).
4. **OIDC Trusted Publishing & provenance:** Trigger PyPI uploads manually only on `main` after verifying exact-SHA `Verification Pipeline` success (`release-gate`), CycloneDX SBOM generation, secret scan (`0` findings), and Sigstore build attestations.

## Consequences

- Python 3.10 is unsupported by design.
- Upstream upload availability is an external dependency. The initial 1.0.0 attempt was blocked by the temporary PyPI upload freeze; a later [successful OIDC run](https://github.com/dibbed/tenant-rag/actions/runs/47893936093) published the verified [1.0.0 release](https://pypi.org/project/tenant-rag/1.0.0/).
