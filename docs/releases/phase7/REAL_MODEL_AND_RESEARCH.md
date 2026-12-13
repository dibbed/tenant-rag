# Stage 06: real-model and research checkpoint

Status: ACTIVE; P7-06-01 nominal environment verified on Windows development CPU, P7-06-02 active. G06 NOT PASSED. The mandatory Linux reference profile and frozen answer/citation/abstention acceptance remain pending.

## Verified local profile

- SentenceTransformers: intfloat/multilingual-e5-small, revision 614241f622f53c4eeff9890bdc4f31cfecc418b3, 384 dimensions.
- HF local: Qwen/Qwen2.5-0.5B-Instruct, revision 7ae557604adf67be50417f59c2c2f167def9a775, BF16 CPU, 2 torch threads, temperature 0, 32 new tokens.
- Actual Uvicorn managed lifespan, isolated PostgreSQL 17.5 with non-owner app role, actual persisted FAISS. Redis off, semantic cache off, dense-only smoke, hybrid/expansion/reranking off for the explicitly declared feasibility profile; global default strategy not changed.
- No external inference, offline HF and Python socket audit. Existing pinned safe snapshots read from local cache. Full required file sizes/hashes and actual library versions in the qualification report. Verified tiktoken vocabulary digest.
- Two synthetic tenants, real ingestion and authenticated query. Liveness/readiness 200. Actual response source and citation IDs scoped to the tenant. Both query calls succeeded.

## Reproduction contract

Use a fresh disposable loopback PostgreSQL cluster on a high port with database phase7_authority, authority_app non-owner login, separate owner/migrator and actual Alembic head, same grants as scripts/verification/phase7/phase7_authority.sh. Never point at owner's service. Use a fresh cwd and data/vector/cache roots, PYTHONPATH to repository, HF_HUB_OFFLINE=1 and TRANSFORMERS_OFFLINE=1, disable external telemetry, ENABLE_REDIS=false, MULTI_TENANT_ENABLED=true, ENVIRONMENT=production, ALLOW_ANONYMOUS=false. Configure EMBED_PROVIDER=sentence_transformers, EMBED_MODEL to the exact local revision directory, EMBED_TIMEOUT=60, EMBED_CACHE_FOLDER to disposable root; LLM_PROVIDER=hf_local, LLM_MODEL and LLM_HF_MODEL to exact generator snapshot, LLM_HF_DEVICE=cpu, LLM_MAX_TOKENS=32, LLM_TEMPERATURE=0, LLM_TIMEOUT=75. Set STORE_STORE_PATH and DATA_DIR to disposable roots, ADVANCED_RETRIEVAL_ENABLE_RERANKING=false, ADVANCED_RETRIEVAL_ENABLE_HYBRID=false, ADVANCED_RETRIEVAL_ENABLE_EXPANSION=false, ADVANCED_RETRIEVAL_ENABLE_AI_EXPANSION=false, PLUGIN_ENABLED=false, CACHE_ENABLE_SEMANTIC_CACHE=false, MULTI_FORMAT_OCR_ENABLED=false, PDF_OCR_ENABLED=false. Copy only verified cl100k_base vocabulary into isolated TIKTOKEN_CACHE_DIR. Run scripts/verification/phase7/verify_real_model_http.py --output <fresh evidence path> with locked interpreter. Stop disposable DB and preserve output. The harness asserts exact snapshot names, file sets, no remote model code, authenticates tenants, uses actual model and app, records results.

## Observed failures and remediation

First local smoke failed 422 because isolated tokenizer vocabulary was unavailable and external access denied. Cache file SHA256 verified and copied. Next smoke passed transport/retrieval, but actual Qwen answers were incorrect 0/2 (7392 vs 7391; 4827 vs 4826). Fixed actual adapter role rendering through native tokenizer chat template, not per-question prompt tuning; re-run returned 2/2 correct on same exposed cases. Preserve both outputs. Existing performance monitor warning observed; do not infer capacity from this small smoke. 83 focused tests passed; three new security manifest nodes.

This is not final quality proof, not an independent benchmark, not promotion of the tiny model, and not approval of experimental retrieval. Freeze functional dataset and evaluation protocol before final scoring; preserve RR41 research adoption block and V3 history.

[Qualification and hashes](artifacts/06/model-http-initial/qualification.json) | [First failure](artifacts/06/model-http-initial/missing-tokenizer.json) | [Flat prompt](artifacts/06/model-http-initial/flat-prompt.json) | [Chat template](artifacts/06/model-http-initial/chat-template.json)
