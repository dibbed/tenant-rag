# TenantRAG 2.0.0b2 — security and compatibility beta

**Pre-release for isolated local evaluation, not a stable or production certification.**

- Remove Chroma/orjson from declared installation paths. Excluded/unknown backend configurations fail closed; historical data and tests are retained. Qdrant server and OCR remain conditional/experimental, not qualified production targets.
- Remediate audited dependency families and upgrade uv to 0.13.14 after the critical toolchain advisory.
- Require fresh, blocking audit evidence for core, every shipped extra and actual release build tools. Verify runtime inventory and separate build/runtime SBOMs.
- Preserve single-worker, single-owner deployment contract and legacy retrieval defaults. Migration/recovery, concurrency, real-model API quality, capacity and soak gates are still pending. No claim of independent human retrieval evaluation or distributed serving.

## Verification

- Source: `2aa94315e259be708c853b9f8a0fb309c65462de`
- [Exact-main CI](https://github.com/dibbed/tenant-rag/actions/runs/48872845285): 21/21 successful jobs; 1,346 passed and 36 skipped per Python, security 404/404 per Python; real PostgreSQL 23/23, real Redis security suite, blocking static checks and Docker check pass. Chroma exclusions, Qdrant server and paid-provider limitations remain documented.
- [Dry run](https://github.com/dibbed/tenant-rag/actions/runs/48876189730): all five applicable jobs passed.
- [Actual OIDC publish](https://github.com/dibbed/tenant-rag/actions/runs/48876784423): seven jobs passed. Actual public wheel and sdist SHA-256/size match the uploaded artifacts. Build audit: 50 packages, zero advisories. Four fresh CI package installs audited.
- Actual independent PyPI installs on Linux Python 3.11.5 (locked constraints) and Windows Python 3.12.8 (ordinary resolution) passed import/version, pip check and both CLI aliases. Independent SBOMs contain 150 and 132 dependency components, respectively.
- Fresh direct OSV querybatch audited all 188 distinct installed name/version pairs in the two independent public installs with zero advisories.
- Attached SHA256SUMS.txt, build SBOM and independent runtime SBOMs identify the release artifacts and source SHA.

Install for evaluation:

```bash
pip install tenant-rag==2.0.0b2
```

[PyPI version](https://pypi.org/project/tenant-rag/2.0.0b2/) · [Support target and limitations](https://github.com/dibbed/tenant-rag/blob/2aa94315e259be708c853b9f8a0fb309c65462de/docs/releases/phase7/SUPPORT_MATRIX.md)
