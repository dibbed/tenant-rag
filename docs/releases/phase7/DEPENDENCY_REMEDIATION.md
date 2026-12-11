# Stage 02 dependency remediation: entry review (IN PROGRESS)

Observed 2026-12-11T18:33:15.002642+00:00. Entry SHA: `85a759f06c0909199f5c710b1b5b43315c4ea482`. G01 passed; P7-02-01 only active. [Linux Python 3.11 actual isolated audit run](https://github.com/dibbed/tenant-rag/actions/runs/48845073565). No runtime/config/package changes.

## Actual entry audit matrix

| Profile | Installed packages | Blocking | Nonblocking | Audit status |
|---|---:|---:|---:|---|
| core | 150 | 0 | 0 | pass |
| dev | 175 | 7 | 10 | fail |
| docs | 165 | 0 | 0 | pass |
| full | 187 | 11 | 4 | fail |
| hf | 150 | 0 | 0 | pass |
| ml | 150 | 0 | 0 | pass |
| ocr | 171 | 5 | 0 | fail |
| offline | 150 | 0 | 0 | pass |
| test | 169 | 1 | 1 | fail |
| vectorstores | 187 | 11 | 4 | fail |

36 unique package/version/advisory records, 22 blocking; profile counts overlap. Core clean in this observed Linux Python 3.11 audit; not a new clean-install certification. All optional jobs were report-only and their green job conclusions do not override failing reports. No accepted exceptions.

## Current official metadata and advisory review

All 36 IDs resolved to official PyPI-ecosystem records, four via PYSEC aliases after direct GHSA lookups failed. Registry latest 15 packages retrieved. Candidate releases and Requires-Python verified for ten package/version pairs. These are candidates, not a resolved or audited lock delta.

| Package | Locked version | Advisory | Severity | Latest retrieved | Fixed versions from audit | Action |
|---|---|---|---|---|---|---|
| chromadb | 1.5.9 | [GHSA-2wm9-hf6c-p5cr](https://api.osv.dev/v1/vulns/GHSA-2wm9-hf6c-p5cr) | HIGH | 1.5.9 | none reported | QUARANTINE |
| chromadb | 1.5.9 | [GHSA-36p7-vc44-83pf](https://api.osv.dev/v1/vulns/GHSA-36p7-vc44-83pf) | CRITICAL | 1.5.9 | none reported | QUARANTINE |
| chromadb | 1.5.9 | [GHSA-f4j7-r4q5-qw2c](https://api.osv.dev/v1/vulns/GHSA-f4j7-r4q5-qw2c) | CRITICAL | 1.5.9 | none reported | QUARANTINE |
| chromadb | 1.5.9 | [GHSA-xph7-9rjv-w5fr](https://api.osv.dev/v1/vulns/GHSA-xph7-9rjv-w5fr) | HIGH | 1.5.9 | none reported | QUARANTINE |
| oauthlib | 3.3.1 | [GHSA-3jp2-3mrg-2vxc](https://api.osv.dev/v1/vulns/GHSA-3jp2-3mrg-2vxc) | HIGH | 4.0.1 | 4.0.1 | UPGRADE_OR_REMOVE_TRANSITIVE_PATH_PENDING_RESOLUTION |
| oauthlib | 3.3.1 | [GHSA-7984-qgvg-3j9c](https://api.osv.dev/v1/vulns/GHSA-7984-qgvg-3j9c) | HIGH | 4.0.1 | 4.0.0 | UPGRADE_OR_REMOVE_TRANSITIVE_PATH_PENDING_RESOLUTION |
| oauthlib | 3.3.1 | [GHSA-hj66-6f7g-4r5v](https://api.osv.dev/v1/vulns/GHSA-hj66-6f7g-4r5v) | MODERATE | 4.0.1 | 4.0.0 | UPGRADE_OR_REMOVE_TRANSITIVE_PATH_PENDING_RESOLUTION |
| oauthlib | 3.3.1 | [GHSA-xpv3-w29h-x7cv](https://api.osv.dev/v1/vulns/GHSA-xpv3-w29h-x7cv) | MODERATE | 4.0.1 | 4.0.0 | UPGRADE_OR_REMOVE_TRANSITIVE_PATH_PENDING_RESOLUTION |
| opentelemetry-api | 1.45.0 | [GHSA-mf5v-w3w3-f6cg](https://api.osv.dev/v1/vulns/GHSA-mf5v-w3w3-f6cg) | MODERATE | 1.46.1 | 1.45.2 | UPGRADE_OR_REMOVE_TRANSITIVE_PATH_PENDING_RESOLUTION |
| opentelemetry-api | 1.45.0 | [GHSA-xcq7-p3pf-p88h](https://api.osv.dev/v1/vulns/GHSA-xcq7-p3pf-p88h) | MODERATE | 1.46.1 | 1.45.1 | UPGRADE_OR_REMOVE_TRANSITIVE_PATH_PENDING_RESOLUTION |
| orjson | 3.12.0 | [GHSA-8w9h-qcf8-jg86](https://api.osv.dev/v1/vulns/PYSEC-2026-4403) | UNKNOWN | 3.13.0 | none reported | QUARANTINE |
| orjson | 3.12.0 | [GHSA-gxwc-9pfr-x84p](https://api.osv.dev/v1/vulns/PYSEC-2026-4404) | UNKNOWN | 3.13.0 | none reported | QUARANTINE |
| orjson | 3.12.0 | [GHSA-x24x-6cph-g679](https://api.osv.dev/v1/vulns/PYSEC-2026-4406) | UNKNOWN | 3.13.0 | none reported | QUARANTINE |
| orjson | 3.12.0 | [GHSA-xx49-6mph-j9xm](https://api.osv.dev/v1/vulns/PYSEC-2026-4405) | UNKNOWN | 3.13.0 | none reported | QUARANTINE |
| protobuf | 4.25.9 | [GHSA-7gcm-g887-7qv7](https://api.osv.dev/v1/vulns/GHSA-7gcm-g887-7qv7) | HIGH | 7.37.0 | 5.29.6, 6.33.5 | UPGRADE_OR_REMOVE_TRANSITIVE_PATH_PENDING_RESOLUTION |
| pyasn1 | 0.6.4 | [GHSA-2qm8-x737-gmw5](https://api.osv.dev/v1/vulns/GHSA-2qm8-x737-gmw5) | HIGH | 0.6.5 | 0.6.5 | UPGRADE_OR_REMOVE_TRANSITIVE_PATH_PENDING_RESOLUTION |
| pyasn1 | 0.6.4 | [GHSA-9m75-vc3g-4x39](https://api.osv.dev/v1/vulns/GHSA-9m75-vc3g-4x39) | HIGH | 0.6.5 | 0.6.5 | UPGRADE_OR_REMOVE_TRANSITIVE_PATH_PENDING_RESOLUTION |
| pyasn1 | 0.6.4 | [GHSA-fm9c-5rcf-2q5p](https://api.osv.dev/v1/vulns/GHSA-fm9c-5rcf-2q5p) | HIGH | 0.6.5 | 0.6.5 | UPGRADE_OR_REMOVE_TRANSITIVE_PATH_PENDING_RESOLUTION |
| pyasn1 | 0.6.4 | [GHSA-mm57-4v3p-rchx](https://api.osv.dev/v1/vulns/GHSA-mm57-4v3p-rchx) | HIGH | 0.6.5 | 0.6.5 | UPGRADE_OR_REMOVE_TRANSITIVE_PATH_PENDING_RESOLUTION |
| pytest | 8.4.2 | [GHSA-6w46-j5rx-g56g](https://api.osv.dev/v1/vulns/GHSA-6w46-j5rx-g56g) | MODERATE | 9.2.0 | 9.0.3 | UPGRADE_OR_REMOVE_TRANSITIVE_PATH_PENDING_RESOLUTION |
| virtualenv | 21.13.0 | [GHSA-394h-qwmc-48pf](https://api.osv.dev/v1/vulns/GHSA-394h-qwmc-48pf) | HIGH | 21.17.4 | 21.14.9 | UPGRADE_OR_REMOVE_TRANSITIVE_PATH_PENDING_RESOLUTION |
| virtualenv | 21.13.0 | [GHSA-43mp-35q3-x3fq](https://api.osv.dev/v1/vulns/GHSA-43mp-35q3-x3fq) | MODERATE | 21.17.4 | 21.14.9 | UPGRADE_OR_REMOVE_TRANSITIVE_PATH_PENDING_RESOLUTION |
| virtualenv | 21.13.0 | [GHSA-494p-63j8-28p3](https://api.osv.dev/v1/vulns/GHSA-494p-63j8-28p3) | LOW | 21.17.4 | 21.14.9 | UPGRADE_OR_REMOVE_TRANSITIVE_PATH_PENDING_RESOLUTION |
| virtualenv | 21.13.0 | [GHSA-4f8h-vr72-p32c](https://api.osv.dev/v1/vulns/GHSA-4f8h-vr72-p32c) | MODERATE | 21.17.4 | 21.14.10 | UPGRADE_OR_REMOVE_TRANSITIVE_PATH_PENDING_RESOLUTION |
| virtualenv | 21.13.0 | [GHSA-558c-9hv2-4prj](https://api.osv.dev/v1/vulns/GHSA-558c-9hv2-4prj) | MODERATE | 21.17.4 | 21.14.9 | UPGRADE_OR_REMOVE_TRANSITIVE_PATH_PENDING_RESOLUTION |
| virtualenv | 21.13.0 | [GHSA-5vjq-rrrf-7h2q](https://api.osv.dev/v1/vulns/GHSA-5vjq-rrrf-7h2q) | HIGH | 21.17.4 | 21.14.4 | UPGRADE_OR_REMOVE_TRANSITIVE_PATH_PENDING_RESOLUTION |
| virtualenv | 21.13.0 | [GHSA-6w3r-xr62-4xcp](https://api.osv.dev/v1/vulns/GHSA-6w3r-xr62-4xcp) | HIGH | 21.17.4 | 21.14.9 | UPGRADE_OR_REMOVE_TRANSITIVE_PATH_PENDING_RESOLUTION |
| virtualenv | 21.13.0 | [GHSA-8rjx-v5ww-45pp](https://api.osv.dev/v1/vulns/GHSA-8rjx-v5ww-45pp) | HIGH | 21.17.4 | 21.14.2 | UPGRADE_OR_REMOVE_TRANSITIVE_PATH_PENDING_RESOLUTION |
| virtualenv | 21.13.0 | [GHSA-c947-3pg5-gm8q](https://api.osv.dev/v1/vulns/GHSA-c947-3pg5-gm8q) | HIGH | 21.17.4 | 21.14.2 | UPGRADE_OR_REMOVE_TRANSITIVE_PATH_PENDING_RESOLUTION |
| virtualenv | 21.13.0 | [GHSA-c978-59m8-c77v](https://api.osv.dev/v1/vulns/GHSA-c978-59m8-c77v) | HIGH | 21.17.4 | 21.14.9 | UPGRADE_OR_REMOVE_TRANSITIVE_PATH_PENDING_RESOLUTION |
| virtualenv | 21.13.0 | [GHSA-cw65-gx24-rc82](https://api.osv.dev/v1/vulns/GHSA-cw65-gx24-rc82) | MODERATE | 21.17.4 | 21.14.9 | UPGRADE_OR_REMOVE_TRANSITIVE_PATH_PENDING_RESOLUTION |
| virtualenv | 21.13.0 | [GHSA-cx28-75q4-x26q](https://api.osv.dev/v1/vulns/GHSA-cx28-75q4-x26q) | LOW | 21.17.4 | 21.14.9 | UPGRADE_OR_REMOVE_TRANSITIVE_PATH_PENDING_RESOLUTION |
| virtualenv | 21.13.0 | [GHSA-fc2g-4w5p-6whm](https://api.osv.dev/v1/vulns/GHSA-fc2g-4w5p-6whm) | MODERATE | 21.17.4 | 21.14.9 | UPGRADE_OR_REMOVE_TRANSITIVE_PATH_PENDING_RESOLUTION |
| virtualenv | 21.13.0 | [GHSA-hhxq-47xx-j5xx](https://api.osv.dev/v1/vulns/GHSA-hhxq-47xx-j5xx) | MODERATE | 21.17.4 | 21.14.9 | UPGRADE_OR_REMOVE_TRANSITIVE_PATH_PENDING_RESOLUTION |
| virtualenv | 21.13.0 | [GHSA-qmx5-4p3x-wvqf](https://api.osv.dev/v1/vulns/GHSA-qmx5-4p3x-wvqf) | LOW | 21.17.4 | 21.14.9 | UPGRADE_OR_REMOVE_TRANSITIVE_PATH_PENDING_RESOLUTION |
| virtualenv | 21.13.0 | [GHSA-vxj4-q4g9-crj7](https://api.osv.dev/v1/vulns/GHSA-vxj4-q4g9-crj7) | HIGH | 21.17.4 | 21.14.7 | UPGRADE_OR_REMOVE_TRANSITIVE_PATH_PENDING_RESOLUTION |

## Scope and next actions

- Chroma 1.5.9 and orjson 3.13.0 latest are explicitly affected by current records. No verified safe path. Under G01, plan quarantine/removal of affected install paths and actual startup/config/factory refusal tests in P7-02-02 only after P7-02-01 completes. Preserve user data and source/history. No unsafe server migration.
- Qdrant network/embedded separate conditional qualification. Qdrant and OCR both pull protobuf; current parent constraints and candidate actual resolution must be tested before choosing a fixed version.
- Dev/test: review pytest 9 compatibility and targeted virtualenv version, retain all security node IDs and outcome semantics. Moderate/low findings need explicit adjudication.
- OCR: decide safe dependency graph or quarantine the unsafe optional install path per accepted scope; no removal performed.
- Lock paths are derived from actual installed profile list plus lock edges; this is reachability evidence, not proof of vulnerability exploitability in all code paths.
- No exact proposed resolver lock delta yet. Do not start P7-02-02 until this task is complete.

## WSL integration environment

WSL2 native ext4, isolated uv 0.12.19 from verified PyPI wheel (20,478,749 bytes; SHA256 a63d18a0aa38ee9f21a5406afbbaeb41303bcd954be9d6b7c1b95ac275e53958). Managed Python 3.11.5, 3.11.16 and 3.12.14 installed; system Python 3.10.12 unchanged. Exact Git archive verified (SHA256 a4b0302fbae40453e2303ec2011f45bd7f316097bbd4f280b645c87cbcbf758b), lock check resolved 249 packages. Initial WSL HTTP transfer truncated, verified Windows registry download and rechecked SHA inside WSL.

Core 3.12 locked install initially timed out at 95 seconds while downloading large Linux torch/CUDA wheels, 2.9 GiB isolated workspace observed after timeout; no active uv process at that point. Resumed in managed job 2526aaccac544021a71da29cf75431a0; job SUCCEEDED (exit 0). 150 installed core packages, uv pip check passed, actual OSV audit passed (0 blocking/accepted/non-blocking/lookup errors). Workspace 7.7G. System Python unchanged. CUDA dependency overhead is a material resource concern for CPU reference; address only with reviewed compatible package strategy, not an unverified lock edit.

## Outstanding before P7-02-01 exit

- Actual Linux 3.12 remaining nine extras; relevant Windows resolution and installed audits; supported Python floor clean-install check in P7-02-05.
- Current compatible candidate resolver and targeted proposed lock delta, per-profile fresh audits and remaining moderate/low adjudication.
- Exact source/runtime service versions/digests and safe profile installation qualification.
- Remaining job outputs and per-profile evidence; no unreviewed exclusions.

No version bump, publish, dependency remediation or new runtime claim in this entry review.

## Evidence

- [Linux 3.11 entry inventory](artifacts/02/entry-linux-ci-85a759f/entry-dependency-inventory.json) and ten per-profile audit JSON files.
- [Official advisory/registry review](artifacts/02/entry-linux-ci-85a759f/official-dependency-review.json), [candidate metadata](artifacts/02/entry-linux-ci-85a759f/candidate-package-metadata.json).
- [WSL core 3.12 audit](artifacts/02/wsl-core-312-85a759f/audit-core-3.12.json), [execution summary](artifacts/02/wsl-core-312-85a759f/execution-summary.json).

## P7-02-01 completed inventory and proposed remediation

2026-12-11T19:01:11.646548+00:00 UTC. All ten actual isolated Linux Python 3.12 profiles synced and pip-check passed. Direct official OSV querybatch from Windows audited exact installed versions with unchanged source classifier after WSL network truncation; 255 batch queries plus two supplemental, 61 primary and five alias records, no lookup errors. Windows 20 locked hashed dry-run resolutions passed (not installed audits).

| Profile | Installed | Blocking | Nonblocking | Status |
|---|---:|---:|---:|---|
| core | 150 | 0 | 0 | pass |
| dev | 175 | 7 | 10 | fail |
| test | 169 | 1 | 1 | fail |
| full | 187 | 11 | 4 | fail |
| vectorstores | 187 | 11 | 4 | fail |
| ocr | 171 | 5 | 0 | fail |
| offline | 150 | 0 | 0 | pass |
| ml | 150 | 0 | 0 | pass |
| hf | 150 | 0 | 0 | pass |
| docs | 165 | 0 | 0 | pass |

Candidate universal lock: 249 -> 221 entries including project, 220 distinct dependency/version pairs; eight updates, 28 package names removed, zero observed advisories. Candidate virtualenv 21.14.10 rejected for newly observed GHSA-cx6f-vjhg-g3cc; verified 21.14.13. Retain all platform variants including networkx 3.6.1 and 3.7. Proposed patches and hashes in proposed-lock-85a759f, NOT applied.

| Package family | Action | Rationale |
|---|---|---|
| chromadb/orjson | QUARANTINE | No verified safe latest path; remove from advertised installs, reject configuration before use, preserve data/history. |
| oauthlib | REMOVE | No remaining dependency path after Chroma exclusion in candidate. |
| protobuf/google SDK | UPGRADE | protobuf 6.33.5; google-cloud-vision 3.16.0 and compatible google-api-core required by resolver. |
| pyasn1 | UPGRADE | 0.6.5 |
| pytest/pytest-asyncio | UPGRADE | 9.0.3/1.5.0 compatible metadata; actual regression tests required. |
| virtualenv | UPGRADE | 21.14.13 verified current query. |
| opentelemetry-api | UPGRADE | 1.45.2; still required by upgraded Google SDK. |
| Unchanged core | KEEP | Preserve versions unless a fresh issue requires change. |

No risk accepted. No version bump or dependency implementation yet. P7-02-02 next, followed by incremental family changes, installed candidate audits, Python floor and service/image qualification.

## P7-02-02 enforced backend exclusion

2026-12-11T19:16:47.213319+00:00: Chroma aliases refused at config, factory, startup, health and migration; old data untouched. full/vectorstores compatibility names retain only conditional Qdrant; neither extra is qualified yet. Intermediate lock 249 -> 220 entries, 29 removed pairs, no version upgrades. Canonical export preserved core specs. Red 18 failed/2 passed; expanded green 81 passed/12 skipped (11 Chroma approved exclusions, one Qdrant server pending). Fresh WSL local wheel locked install, metadata, import outside checkout, pip check and CLI smoke passed; 150 dependencies identical to clean entry Core. Ruff passed; full MyPy timed out. Proposed eight upgrades still pending P7-02-03; do not infer G02 pass or release authorization. [Evidence](artifacts/02/backend-exclusion/verification.json).

## P7-02-03 group 1: SDK/protobuf

2026-12-11T19:34:26.434715+00:00: regenerated lock on isolated WSL2 3.12.14, upgraded protobuf 4.25.9 -> 6.33.5, google-cloud-vision 3.7.2 -> 3.16.0, google-api-core 2.25.2 -> 2.46.1; new transitive opentelemetry-api 1.45.2 selected to avoid known advisories. Added protobuf minimum to affected optional extras and bounded Qdrant client floor per proposed delta; unchanged Core export. Actual combined test+ocr install: 189 packages, pip check and SDK serialization/import and embedded Qdrant smoke pass. 77 tests passed, 2 explicit skips (Chroma and Qdrant server), 1361 tests collected. Fresh full installed audit: four HIGH pyasn1 findings, one MODERATE pytest finding, zero lookup errors; not a clean audit. All are later pending dependency families; no waivers. Google OCR actually calls Drive API, not Cloud Vision, so SDK import is not real OCR provider certification. [Verification](artifacts/02/dependency-families-b505de1/group1-verification.json) and [audit](artifacts/02/dependency-families-b505de1/group1-audit.json). P7-02-03 remains IN_PROGRESS.

## P7-02-03 group 2: pytest tooling

2026-12-11T19:50:21.608089+00:00: pytest 8.4.2 -> 9.0.3 and pytest-asyncio 1.1.0 -> 1.5.0; only these two lock versions changed, unchanged Core export. 189 installed packages, pip check passed, 1361 identical node IDs, security manifest 404/404. Initial full local run 1311 passed/49 skipped/1 failed: missing offline model cache. Old pytest reproduced same failure. Exact official E5 and MiniLM snapshots downloaded with immutable revisions and verified digests; E5 alone failed because actual IntegrationService STEmbedder selects MiniLM by passing model rather than model_name. MiniLM cache restored test; full recheck 1312 passed/49 skipped/0 failed. No source/test/default changed. Model mapping defect recorded for P7-06-01 qualification. Deprecation warning on event_loop_policy retained. Fresh installed audit: four HIGH pyasn1 only, no pytest finding, no waiver. [Evidence](artifacts/02/dependency-families-b505de1/group2-verification.json). Service and release gates still pending.

## P7-02-03 group3: virtualenv-precommit

2026-12-11T19:53:21.224687+00:00: virtualenv 21.13.0 -> 21.14.13; pre-commit 3.7.1 retained. Actual isolated virtualenv --no-download creation and interpreter prefix smoke pass, pre-commit version smoke pass. Only intended version changed; lock and Core export parity passed. Combined actual installed profile 203 packages, pip check pass. Targeted 46 passed/0 skipped/0 failed. Official OSV audit fail: 4 blocking, 0 nonblocking, 0 lookup errors; no waivers. [Evidence](artifacts/02/dependency-families-b505de1/group3-verification.json). Remaining Apply pyasn1/auth and explicit telemetry floor, then final profile matrix.

## P7-02-03 group4: pyasn1-auth-telemetry

2026-12-11T19:54:57.631983+00:00: pyasn1 0.6.4 -> 0.6.5; explicit minimum for OpenTelemetry API 1.45.2 added (already locked). Actual DER roundtrip, Google SDK/auth imports, tracer smoke pass. Only intended version changed; lock and Core export parity passed. Combined actual installed profile 203 packages, pip check pass. Targeted 94 passed/2 skipped/0 failed. Official OSV audit pass: 0 blocking, 0 nonblocking, 0 lookup errors; no waivers. [Evidence](artifacts/02/dependency-families-b505de1/group4-verification.json). Remaining Run separate profile installed audits on supported Python/OS matrix; verify proposed delta and preserve core export.

## P7-02-03 family-upgrade exit

2026-12-11T20:00:34.823952+00:00: all four families tested and audited incrementally; eight expected upgrades, 28 package names removed since G01, exact 221-entry final lock delta matches proposed all-platform versions. Final combined 203 installed packages: zero advisories and lookup errors. Actual 20 separate Linux installs/pip checks on 3.11.5 and 3.12.14 passed (218 distinct pairs). Of these, 203 covered by current combined audit, 15 by earlier exact proposed-lock audit only; fresh recheck failed on OSV TLS in Windows and WSL after bounded retries. Do NOT report all profiles freshly clean; P7-02-05 must complete fresh per-profile and Windows audit plus required release matrix. Family-upgrade task FIXED_VERIFIED, P7-02-04 active, G02 not passed. [Matrix evidence](artifacts/02/dependency-families-b505de1/linux-matrix-verification.json).
