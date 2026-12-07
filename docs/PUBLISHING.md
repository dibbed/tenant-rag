# PyPI release process

Package: tenant-rag. Supported Python: 3.11.5 through 3.12. Keep the version in pyproject.toml and ragbot/__init__.py synchronized.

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
