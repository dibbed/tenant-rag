# PyPI release process

Package: tenant-rag. Supported Python: 3.11.5 through 3.12. Keep the version in pyproject.toml and ragbot/__init__.py synchronized.

## Published release

[TenantRAG 1.0.0](https://pypi.org/project/tenant-rag/1.0.0/) was published on 2026-12-07 from commit `6ca0099601ba5cabd6c58e8a20a5bf781c0c2d84`. [Exact-commit CI](https://github.com/dibbed/tenant-rag/actions/runs/47861597937) and [OIDC publishing](https://github.com/dibbed/tenant-rag/actions/runs/47893936093) succeeded. The SHA-256 digests of the PyPI wheel and sdist match the downloaded CI artifacts. A separate Windows Python 3.12.8 environment installed version 1.0.0 from PyPI, checked all 134 installed distributions, and passed the import/version and both CLI help checks. The [GitHub release](https://github.com/dibbed/tenant-rag/releases/tag/v1.0.0) includes the matching files, SHA256SUMS.txt, a build-environment SBOM (30 components) and a separate Windows/Python 3.12 runtime SBOM (133 dependency components, excluding TenantRAG). This is not a production deployment certification or independent human review.

## One-time setup

Register a pending trusted publisher at https://pypi.org/manage/account/publishing/ using:

- Project: tenant-rag
- Owner: dibbed
- Repository: tenant-rag
- Workflow: publish.yml
- Environment: pypi

Create the pypi environment in GitHub repository settings, restrict deployments to main, and enable reviewer approval where appropriate. No permanent PyPI token is required.

## Verify and publish

1. Merge the reviewed release changes into main and confirm the Verification Pipeline passed for the exact commit.
2. Run the PyPI workflow manually with publish unchecked to validate the wheel and sdist without uploading.
3. Confirm the intended version has never been uploaded to PyPI. Run again on main with publish checked. All artifact, clean-install, and CI gates must pass before the isolated OIDC publishing job runs.
4. Verify the release on PyPI, test a fresh pip install tenant-rag==VERSION, and create matching release notes and tag.

Publishing is never triggered by pushes or pull requests. Failed checks must not be bypassed. The existing source checkout is still required for the repository's Alembic migration workflow and example configuration; the installed package alone is not a verified production deployment.


## 2.0 beta scope

The owner authorized publication after merging Phase 6. The release preparation selects a **public beta for core evaluation** because stable-release criteria remain unmet. The version is `2.0.0b1` (PEP 440 beta, not a stable version); 2.x denotes the deployment compatibility change. This does not close the stable-release gate RR-41. Do not claim independent human gold, an untouched final holdout, better production relevance, or production-ready distributed serving.

- Use a fresh Python 3.11/3.12 environment, core only, default FAISS, synthetic data and one worker/replica per dataset. Existing multi-worker deployments must migrate to one owner before considering the beta.
- The published b1 optional locked `full`, `vectorstores`, `ocr`, `dev` and `test` environments had reported advisories. Chroma/orjson has no supported patched path at this checkpoint. Other findings include protobuf, pyasn1, virtualenv and pytest. Do not install those extras for untrusted workloads. Their report-only status is not a clean audit or permission to expose them.
- No retrieval defaults changed. The exploratory AI-reviewed results are released as research code, not as evidence for production adoption.
- Use the existing exact-main verification and Trusted Publishing gate; no suppression, credentials workaround or forced publish. Verify public registry files and installed version before reporting success.

## Phase 7 security and compatibility beta (published)

All shipped extras and the release build environment must pass the strict supply-chain gate. Chroma is excluded from the candidate's install paths. CI now uses uv 0.13.14 (fix for GHSA-hq85-5cpj-mr62); the regenerated export retains identical locked versions and hashes. The Stage 02 checkpoint passed and 2.0.0b2 was published on 2026-12-11 UTC. Historical b1 warnings still apply to the published b1 distribution.

[Beta 2 on PyPI](https://pypi.org/project/tenant-rag/2.0.0b2/) and [GitHub prerelease](https://github.com/dibbed/tenant-rag/releases/tag/v2.0.0b2) match exact release commit `2aa94315e259be708c853b9f8a0fb309c65462de`. Exact-main CI, dry run and OIDC publication succeeded; both public files and six release assets were verified by SHA-256. Fresh public installs on Linux 3.11.5 (constrained) and Windows 3.12.8 (ordinary) passed, with 188 distinct pairs clean in fresh OSV queries. G02 passes for security/compatibility beta only. Migration, recovery, concurrency, real-model and soak gates are pending. See [G02 evidence](releases/phase7/artifacts/02/b2-release-2aa94315/G02-verification.json).
