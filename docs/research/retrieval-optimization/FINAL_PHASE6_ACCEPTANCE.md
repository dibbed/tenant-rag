# Phase 6 final scoped engineering acceptance

**Decision: scoped research/engineering complete; release NO-GO.**

The final tested implementation is `f849dfce1dd7335bece6bc25821938c8a76700c4`. 41 of 42 ledger items have terminal scoped dispositions, zero TODO or IN_PROGRESS; RR-41 remains BLOCKED. This is not a statement of general production readiness. Distributed multi-writer serving was explicitly rejected, not implemented, under [ADR-0006](../../adr/0006-single-owner-tenant-serving.md).

## Verification evidence

- [Verification 48811646676](https://github.com/dibbed/tenant-rag/actions/runs/48811646676): all 20 jobs successful at exact implementation SHA. Python 3.11 and 3.12: 1298 passed, 36 skipped, zero failures each. Security: 404 passed, zero skips each. Real PostgreSQL: 23 passed. Blocking Ruff, MyPy, Bandit, container build and dependency gates passed. Core dependency audit: 150 packages, zero blocking, accepted or non-blocking advisories.
- [Package 48811646580](https://github.com/dibbed/tenant-rag/actions/runs/48811646580): build and all four clean wheel/sdist smoke tests passed; release and publish skipped.
- Current-source local combined regression: 516 passed, one skip (network Qdrant), zero failures. Nine real Redis 5.0.14.1 tests; two independent process tests exercise cache invalidation and local owner contention. Local MyPy timed out; exact implementation CI MyPy passed.
- Frozen V3 manifest b547c561742ca39773da7401e1b42db24969b3c3ec3cecfa0b2b63cc8a03ce99, candidate and frozen corpus unchanged since freeze 9814366. Revalidated 12 source hashes in the two combined analysis artifacts. Secret scan: 583 tracked files, zero findings. No user-owned prompt staged. Main remains 0b5f945a84c85e278bc09330d513e4de6c029915.

## Experimental conclusions

300 AI-reviewed questions and 120 passages; 104 flagged pairs adjudicated; five ambiguity exclusions retained. 1800 retrieval/reranking rows, 36 actual pinned local Qwen completions, 252 measured HTTP requests across six strategies. See the [combined V3 analysis](artifacts/v3-ai-pilot-combined-analysis.json) and [HTTP analysis](artifacts/v3-http-combined.json). The second split has been exposed and is not an independent holdout. AI review is single-model, human count zero. No statistically supported change of default. HTTP QA was deterministic, not production LLM serving, and the six-query latency sample is exploratory. RRF and linear are validated opt-ins; legacy remains default.

## Explicit non-acceptance and release gate

- Single-owner local serving is supported within the verified scope; concurrent multi-host mutation, shared write fencing, multi-process inference limits and atomic transport are not certified. Do not deploy multiple writers against the same dataset.
- Optional extras remain report-only and have unresolved advisories (including Chroma/orjson; also other optional dependency findings in CI). A green optional audit job is not an absence of vulnerabilities. Do not expose affected configurations to untrusted workloads. The core audit is clean at the stated checkpoint only.
- Fresh network Qdrant rerun refused a truncated archive; previous verified four-backend run remains historical evidence. No checksum bypass.
- Independent human review and a genuinely untouched release holdout are absent. User-authorized AI review is an exploratory alternative, not a substitute for independent gold. The experiment does not justify changing defaults or publishing a new release.

No merge, tag, version or release has been performed. PR #17 remains draft. This final evidence-only documentation commit follows the verified implementation; it changes no executable code, tests, dependencies, configuration files or frozen artifacts. Future edits and release decisions must be independently reverified.
