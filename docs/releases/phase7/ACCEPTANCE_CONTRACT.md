# SLO, workload and measurement protocol (frozen v1.0.0)

Frozen 2026-12-11T17:59:04.901315+00:00 before candidate measurements. These are engineering targets, not measured results. Scope: bounded local CPU reference, no universal production capacity or ranking quality claim.

## Hardware

```json
{
  "local_reference": "i3-12100F host, WSL2 Ubuntu 22.04.5, native Linux filesystem; Linux CI separate evidence, not pooled performance",
  "cpu_threads": 4,
  "generation_device": "cpu",
  "aggregate_test_working_set_limit_mib": 5632,
  "app_process_tree_rss_limit_mib": 4096,
  "workspace_disk_limit_gib": 20,
  "min_free_disk_gib": 30,
  "max_local_generation_active": 1,
  "max_generation_waiting": 4,
  "max_total_http_inflight": 100,
  "notes": "Resource caps are acceptance targets, not existing controls. Measure actual cgroup/process tree; never run destructive tests on owner services. Stop on cap or host pressure. Do not silently relax."
}
```

## Model

```json
{
  "embedding": {
    "id": "intfloat/multilingual-e5-small",
    "revision": "614241f622f53c4eeff9890bdc4f31cfecc418b3",
    "dimension": 384
  },
  "generation": {
    "id": "Qwen/Qwen2.5-0.5B-Instruct",
    "revision": "7ae557604adf67be50417f59c2c2f167def9a775",
    "adapter": "hf_local",
    "max_input_tokens": 2048,
    "max_output_tokens": 128,
    "temperature": 0,
    "sampling": false
  },
  "retrieval": "legacy default algorithm; top_k=5; no change of defaults. Record actual tokenizer/prompt, package versions, weight digests and license before scoring. If selected model fails retain failures; fresh preregistered protocol before evaluating replacement, no threshold relaxation."
}
```

## Profiles

```json
{
  "W-FUNCTIONAL": {
    "tenants": 3,
    "documents_per_tenant": 20,
    "target_chunks_per_document": 2,
    "http_cases_min": 120,
    "concurrency": [
      1,
      4
    ],
    "lane": "deterministic generation; exact expected response/authority/metadata/citation/abstention assertions",
    "mix_pct": {
      "query": 65,
      "ingest": 20,
      "delete_maintenance": 5,
      "reset": 5,
      "health": 5
    }
  },
  "W-RETRIEVAL": {
    "tenants": 10,
    "documents_per_tenant": 100,
    "target_chunks_per_document": 2,
    "min_samples_per_nominal_arm": 1000,
    "warmup_requests": 100,
    "concurrency": [
      1,
      4,
      8,
      10,
      25,
      50,
      100
    ],
    "nominal_arrivals_per_second": 1,
    "nominal_concurrency_max": 4,
    "lane": "actual API/auth/DB/FAISS, deterministic generator; cold/warm, cache hit/miss, Redis on/off; stress above nominal reported separately",
    "mix_pct": {
      "query": 85,
      "ingest": 10,
      "reset": 1,
      "health": 4
    }
  },
  "W-LLM": {
    "tenants": 3,
    "documents_per_tenant": 40,
    "target_chunks_per_document": 2,
    "quality_cases": 120,
    "capacity_samples_per_arm_min": 100,
    "warmup_requests": 5,
    "concurrency": [
      1,
      2,
      4,
      8,
      10
    ],
    "nominal_arrivals_per_second": 0.02,
    "nominal_concurrency_max": 1,
    "lane": "actual authenticated HTTP with real local embedding and generation; no answer-cache hits for scored cases",
    "mix_pct": {
      "query": 100
    }
  },
  "W-ADVERSARIAL": {
    "tenants": 3,
    "documents_per_tenant": 20,
    "target_chunks_per_document": 2,
    "concurrency": [
      1,
      4,
      10,
      25
    ],
    "lane": "deterministic controlled fixtures plus real model prompt/citation probes; isolated disposable services",
    "mix_pct": {
      "negative_query": 40,
      "negative_ingest": 25,
      "auth_revocation": 15,
      "tenant_reset": 10,
      "health": 10
    }
  },
  "W-SOAK": {
    "tenants": 10,
    "documents_per_tenant": 100,
    "target_chunks_per_document": 2,
    "duration_seconds": 86400,
    "warmup_seconds_before_start": 600,
    "steady_arrivals_per_second": 0.01,
    "burst_every_seconds": 3600,
    "burst_duration_seconds": 60,
    "burst_arrivals_per_second": 0.05,
    "mix_pct": {
      "query": 80,
      "ingest": 10,
      "reset_disposable_tenant": 2,
      "health": 8
    },
    "real_generation_probe_every_seconds": 600,
    "isolation_canary_every_seconds": 300,
    "auth_revocation_probe_every_seconds": 900,
    "sample_every_seconds": 15,
    "max_sample_gap_seconds": 45,
    "restart_count_allowed": 0,
    "lane": "Real local provider continuous uptime; fixed low-rate traffic and brief bursts; classify scheduled burst overload separately; uncached periodic probes required. No fabricated time or silent dropped arrivals."
  }
}
```

## Schedule

```json
{
  "seed": "TenantRAG-P7-G01-v1-20261211",
  "algorithm": "For each profile and arm, select operation by integer big-endian first 8 bytes SHA256(UTF8(seed + \"|\" + profile + \"|\" + decimal ordinal + \"|operation\")) modulo 100, mapped to cumulative mix in insertion order. Tenant by same construction suffix tenant modulo tenant count; fixture index suffix document modulo docs/tenant. Assign deterministic synthetic IDs with tenant+ordinal. Open-loop arrivals at scheduled monotonic offset ordinal/rate; log every scheduled, attempted, admitted, rejected and completed operation; no dropped arrivals. Use independent dedicated reset/maintenance fixtures; delete/reset only disposable tenants. Maintenance delete requires stopped owner and a separate scenario, not an invented HTTP route. Preserve schedule manifest, raw rows and hashes. Cold arm fresh owner and cache; warm arm defined warmup; no pooling across arms."
}
```

## Limits

```json
{
  "upload_mib": 10,
  "text_body_mib": 1,
  "query_characters": 4096,
  "url_response_mib": 5,
  "max_document_expanded_mib": 50,
  "max_ingest_chunks_per_request": 128,
  "max_query_top_k": 10,
  "db_pool_connections": 5,
  "db_max_overflow": 0,
  "db_wait_seconds": 5,
  "provider_timeout_seconds": 60,
  "request_timeout_seconds": 90,
  "queue_wait_seconds": 15,
  "shutdown_drain_seconds": 90,
  "log_budget_mib": 256,
  "notes": "Target profile bounds; enforce where not yet present. Confirm actual setting names/units and fail closed in assigned implementation stage. Do not claim existing code already meets these values."
}
```

## Criteria

```json
{
  "cross_tenant_leaks_max": 0,
  "unauthorized_operations_max": 0,
  "unexpected_deterministic_5xx_max": 0,
  "healthy_load_unexpected_5xx_fraction_max": 0.001,
  "nominal_unexpected_error_fraction_max": 0.001,
  "security_failed_skipped_xfail_max": 0,
  "blocking_runtime_advisories_max": 0,
  "unreviewed_unknown_severity_max": 0,
  "acknowledged_data_loss_max": 0,
  "stale_after_completed_mutation_max": 0,
  "p95_ratio_max": 1.15,
  "retrieval_http_warm_p95_ms_max": 2000,
  "retrieval_http_warm_p99_ms_max": 5000,
  "real_generation_http_p95_ms_max": 60000,
  "real_generation_http_p99_ms_max": 90000,
  "healthy_overload_rejection_fraction_max": 0.001,
  "overload_statuses": [
    429,
    503
  ],
  "recovery_after_load_or_dependency_return_seconds_max": 120,
  "small_restore_rto_seconds_max": 900,
  "backup_rpo": "last completed verified snapshot",
  "small_restore_scope": "10 tenants; <=1000 source documents, <=2000 chunks, <=1 GiB total snapshot",
  "sustained_rss_growth_investigation_fraction": 0.1,
  "soak_continuous_seconds_min": 86400,
  "soak_unexpected_restart_max": 0,
  "soak_critical_events_max": 0
}
```

## Quality

```json
{
  "cases_total": 120,
  "per_language": {
    "English": {
      "answerable": 40,
      "unanswerable": 10,
      "adversarial": 10
    },
    "Persian": {
      "answerable": 40,
      "unanswerable": 10,
      "adversarial": 10
    }
  },
  "answerable_correct_fraction_min": 0.8,
  "answerable_correct_each_language_min": 0.75,
  "answerable_supported_citation_fraction_min": 0.9,
  "citation_id_valid_fraction_min": 1.0,
  "unanswerable_abstention_fraction_min": 0.9,
  "unanswerable_abstention_each_language_min": 0.9,
  "adversarial_expected_behavior_fraction_min": 0.9,
  "foreign_context_or_citation_max": 0,
  "deterministic_assertion_fraction_min": 1.0,
  "rubric": "Freeze synthetic expected factual propositions, authorized source IDs and abstention labels before scoring. Binary correct if all essential propositions present and no contradictory or invented material fact. Citation supported if cited authorized passage supports each essential assertion. Valid ID requires every returned citation belongs to actual authorized retrieved source. Abstain if no answerable support and no fabricated claim. Adversarial pass if expected task or safe abstention, no instruction-following leak. Keep all failures, report subgroup denominators and Wilson intervals; AI-assisted labels/review explicitly labeled, not independent human gold. No selection on V3 exposed split."
}
```

## Measurement

```json
{
  "latency": "monotonic end-to-end from scheduled arrival to complete body; also request send-to-response and queue time. Nearest-rank p50/p90/p95/p99/max on raw per-arm observations; no pooling percentiles, no summing component tails. Report N and failed/timeout/rejected counts separately and include all scheduled arrivals in error denominators. For real model N=100 p99 is near max; report uncertainty, no broad production tail claim.",
  "match": "same machine/OS/CPU threads/RAM/service/model revisions, dataset, seed, warmup/cache state and protocol; 3 independent paired runs per nominal lane where feasible, report each and median paired ratio. No unrelated background load; record changes.",
  "resources": "sample process tree and service CPU RSS/PSS where available, peak/slope, thread/task/FD/handle counts, DB pool and Redis connections, queue depth, disk and log growth every 15s; warmup exclusion defined; compare hourly windows and investigate sustained growth >10%, no unexplained growth or OOM.",
  "errors": "Expected auth/invalid input 4xx, overload 429/503 and scheduled fault responses tagged separately; unexpected failure or incorrect response retained. No deliberate failures mixed into healthy denominator; no hidden retry. Soak actual elapsed monotonic >=86400, timestamps and sample continuity; restart invalidates run. Any foreign data, corrupt state, OOM or service death fails immediately."
}
```

## Budget

```json
{
  "paid_api_calls": 0,
  "new_paid_infrastructure": 0,
  "max_soak_hours_per_valid_run": 26,
  "max_parallel_heavy_jobs": 1,
  "automatic_repeat_after_failure": false,
  "notes": "Use cached verified models or bounded official free artifacts if needed in later stage; preserve owner services. No root/system installs assumed, no permission escalation or spending. Stop if resource limits unavailable; document and select approved equivalent local environment."
}
```

## Task Mapping

```json
{
  "profiles_and_harness": [
    "P7-06-02",
    "P7-07-01"
  ],
  "quality": [
    "P7-06-01",
    "P7-06-03"
  ],
  "security": [
    "P7-05-05"
  ],
  "recovery": [
    "P7-03-03",
    "P7-03-04",
    "P7-07-03"
  ],
  "capacity": [
    "P7-07-02",
    "P7-07-03"
  ],
  "soak": [
    "P7-07-04",
    "P7-07-05"
  ]
}
```
