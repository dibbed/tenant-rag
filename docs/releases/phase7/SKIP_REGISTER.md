# Baseline skip register

36 distinct node IDs, 72 Python-specific observations. The 23 PostgreSQL node IDs passed the dedicated exact-source job; 11 Chroma, 1 network Qdrant, 1 provider remain pending scope or execution. No approved exclusions. [JSON](skip_register.json).

| Node ID | Python | Reason | Resolution | Owner stage |
|---|---|---|---|---|
| `tests/e2e/test_vector_store_e2e_comprehensive.py::TestCompleteWorkflowE2E::test_chroma_complete_workflow` | 3.11.18 | Skipped: chromadb is optional (vectorstores extra) and not installed | PENDING | 02/05 |
| `tests/e2e/test_vector_store_e2e_comprehensive.py::TestErrorHandlingE2E::test_search_failure_recovery` | 3.11.18 | Skipped: chromadb is optional (vectorstores extra) and not installed | PENDING | 02/05 |
| `tests/e2e/test_vector_store_e2e_comprehensive.py::TestPerformanceE2E::test_concurrent_operations_performance` | 3.11.18 | Skipped: chromadb is optional (vectorstores extra) and not installed | PENDING | 02/05 |
| `tests/integration/test_live_tenant_backend_matrix.py::test_tenant_backend_same_ids_concurrent_search_delete_and_reset[chromadb-chromadb]` | 3.11.18 | Skipped: could not import 'chromadb': No module named 'chromadb' | PENDING | 02/05 |
| `tests/integration/test_live_tenant_backend_matrix.py::test_tenant_backend_same_ids_concurrent_search_delete_and_reset[qdrant_server-qdrant_client]` | 3.11.18 | Skipped: TEST_QDRANT_URL required for disposable server test | PENDING | 05 |
| `tests/integration/test_migrate_faiss_to_chroma.py::test_migrate_faiss_to_chroma` | 3.11.18 | Skipped: chromadb not installed | PENDING | 02/05 |
| `tests/integration/test_phase4_quality_integration.py::TestPhase4QualityIntegration::test_qa_chain_quality_metrics_integration` | 3.11.18 | Skipped: Requires OpenAI API key | PENDING | 06 |
| `tests/integration/test_vector_store_integrations.py::test_chroma_store_ingest_and_search` | 3.11.18 | Skipped: chromadb not installed | PENDING | 02/05 |
| `tests/integration/test_vector_store_rag_integration.py::TestVectorStoreEmbeddingIntegration::test_chroma_with_embeddings` | 3.11.18 | Skipped: chromadb is optional (vectorstores extra) and not installed | PENDING | 02/05 |
| `tests/integration/test_vector_store_rag_integration.py::TestVectorStoreLoaderIntegration::test_store_with_url_loader` | 3.11.18 | Skipped: chromadb is optional (vectorstores extra) and not installed | PENDING | 02/05 |
| `tests/integration/test_vector_store_rag_integration.py::TestVectorStorePerformanceIntegration::test_concurrent_operations` | 3.11.18 | Skipped: chromadb is optional (vectorstores extra) and not installed | PENDING | 02/05 |
| `tests/integration/test_vector_store_rag_integration.py::TestVectorStoreQAIntegration::test_store_with_qa_generator` | 3.11.18 | Skipped: chromadb is optional (vectorstores extra) and not installed | PENDING | 02/05 |
| `tests/postgres/test_phase5_postgres.py::test_alembic_database_is_at_repository_head` | 3.11.18 | Skipped: TEST_DATABASE_URL is required for real PostgreSQL verification | EXECUTED_IN_REQUIRED_JOB | 05 |
| `tests/postgres/test_phase5_postgres.py::test_all_tenant_tables_have_rls_enabled` | 3.11.18 | Skipped: TEST_DATABASE_URL is required for real PostgreSQL verification | EXECUTED_IN_REQUIRED_JOB | 05 |
| `tests/postgres/test_phase5_postgres.py::test_api_key_multi_worker_revocation` | 3.11.18 | Skipped: TEST_DATABASE_URL is required for real PostgreSQL verification | EXECUTED_IN_REQUIRED_JOB | 05 |
| `tests/postgres/test_phase5_postgres.py::test_auth_bootstrap_functions_work_for_runtime_role_without_tenant_context` | 3.11.18 | Skipped: TEST_DATABASE_URL is required for real PostgreSQL verification | EXECUTED_IN_REQUIRED_JOB | 05 |
| `tests/postgres/test_phase5_postgres.py::test_concurrent_duplicate_user` | 3.11.18 | Skipped: TEST_DATABASE_URL is required for real PostgreSQL verification | EXECUTED_IN_REQUIRED_JOB | 05 |
| `tests/postgres/test_phase5_postgres.py::test_cross_tenant_rls_delete` | 3.11.18 | Skipped: TEST_DATABASE_URL is required for real PostgreSQL verification | EXECUTED_IN_REQUIRED_JOB | 05 |
| `tests/postgres/test_phase5_postgres.py::test_cross_tenant_rls_update` | 3.11.18 | Skipped: TEST_DATABASE_URL is required for real PostgreSQL verification | EXECUTED_IN_REQUIRED_JOB | 05 |
| `tests/postgres/test_phase5_postgres.py::test_pg_connection_pool_reuse_and_rollback_context_isolation` | 3.11.18 | Skipped: TEST_DATABASE_URL is required for real PostgreSQL verification | EXECUTED_IN_REQUIRED_JOB | 05 |
| `tests/postgres/test_phase5_postgres.py::test_pg_create_api_key_without_user_flushes_auto_owner` | 3.11.18 | Skipped: TEST_DATABASE_URL is required for real PostgreSQL verification | EXECUTED_IN_REQUIRED_JOB | 05 |
| `tests/postgres/test_phase5_postgres.py::test_pg_deactivated_user_api_key_and_role_downgrade` | 3.11.18 | Skipped: TEST_DATABASE_URL is required for real PostgreSQL verification | EXECUTED_IN_REQUIRED_JOB | 05 |
| `tests/postgres/test_phase5_postgres.py::test_quota_concurrent_limit` | 3.11.18 | Skipped: TEST_DATABASE_URL is required for real PostgreSQL verification | EXECUTED_IN_REQUIRED_JOB | 05 |
| `tests/postgres/test_phase5_postgres.py::test_rls_blocks_unscoped_repository_query` | 3.11.18 | Skipped: TEST_DATABASE_URL is required for real PostgreSQL verification | EXECUTED_IN_REQUIRED_JOB | 05 |
| `tests/postgres/test_phase5_postgres.py::test_runtime_cannot_forge_system_admin_context` | 3.11.18 | Skipped: TEST_DATABASE_URL is required for real PostgreSQL verification | EXECUTED_IN_REQUIRED_JOB | 05 |
| `tests/postgres/test_phase5_postgres.py::test_runtime_role_is_default_deny_without_tenant_context` | 3.11.18 | Skipped: TEST_DATABASE_URL is required for real PostgreSQL verification | EXECUTED_IN_REQUIRED_JOB | 05 |
| `tests/postgres/test_phase5_postgres.py::test_runtime_role_is_not_privileged_to_bypass_rls` | 3.11.18 | Skipped: TEST_DATABASE_URL is required for real PostgreSQL verification | EXECUTED_IN_REQUIRED_JOB | 05 |
| `tests/postgres/test_phase5_postgres.py::test_runtime_uses_narrow_system_function_for_cross_tenant_listing` | 3.11.18 | Skipped: TEST_DATABASE_URL is required for real PostgreSQL verification | EXECUTED_IN_REQUIRED_JOB | 05 |
| `tests/postgres/test_phase5_postgres.py::test_session_logout_cross_worker` | 3.11.18 | Skipped: TEST_DATABASE_URL is required for real PostgreSQL verification | EXECUTED_IN_REQUIRED_JOB | 05 |
| `tests/postgres/test_phase5_postgres.py::test_session_validate_cross_worker` | 3.11.18 | Skipped: TEST_DATABASE_URL is required for real PostgreSQL verification | EXECUTED_IN_REQUIRED_JOB | 05 |
| `tests/postgres/test_phase5_postgres.py::test_sqlite_migration_failure_rollback` | 3.11.18 | Skipped: TEST_DATABASE_URL is required for real PostgreSQL verification | EXECUTED_IN_REQUIRED_JOB | 05 |
| `tests/postgres/test_phase5_postgres.py::test_sqlite_migration_refuses_nonempty_target` | 3.11.18 | Skipped: TEST_DATABASE_URL is required for real PostgreSQL verification | EXECUTED_IN_REQUIRED_JOB | 05 |
| `tests/postgres/test_phase5_postgres.py::test_tenant_context_limits_select_and_with_check_blocks_cross_tenant_insert` | 3.11.18 | Skipped: TEST_DATABASE_URL is required for real PostgreSQL verification | EXECUTED_IN_REQUIRED_JOB | 05 |
| `tests/postgres/test_phase5_postgres.py::test_tenant_create_rollback` | 3.11.18 | Skipped: TEST_DATABASE_URL is required for real PostgreSQL verification | EXECUTED_IN_REQUIRED_JOB | 05 |
| `tests/postgres/test_phase5_postgres.py::test_usage_atomic_increment` | 3.11.18 | Skipped: TEST_DATABASE_URL is required for real PostgreSQL verification | EXECUTED_IN_REQUIRED_JOB | 05 |
| `tests/unit/test_chroma_hybrid.py::test_chroma_hybrid_search_returns_results` | 3.11.18 | Skipped: chromadb not installed | PENDING | 02/05 |
| `tests/e2e/test_vector_store_e2e_comprehensive.py::TestCompleteWorkflowE2E::test_chroma_complete_workflow` | 3.12.16 | Skipped: chromadb is optional (vectorstores extra) and not installed | PENDING | 02/05 |
| `tests/e2e/test_vector_store_e2e_comprehensive.py::TestErrorHandlingE2E::test_search_failure_recovery` | 3.12.16 | Skipped: chromadb is optional (vectorstores extra) and not installed | PENDING | 02/05 |
| `tests/e2e/test_vector_store_e2e_comprehensive.py::TestPerformanceE2E::test_concurrent_operations_performance` | 3.12.16 | Skipped: chromadb is optional (vectorstores extra) and not installed | PENDING | 02/05 |
| `tests/integration/test_live_tenant_backend_matrix.py::test_tenant_backend_same_ids_concurrent_search_delete_and_reset[chromadb-chromadb]` | 3.12.16 | Skipped: could not import 'chromadb': No module named 'chromadb' | PENDING | 02/05 |
| `tests/integration/test_live_tenant_backend_matrix.py::test_tenant_backend_same_ids_concurrent_search_delete_and_reset[qdrant_server-qdrant_client]` | 3.12.16 | Skipped: TEST_QDRANT_URL required for disposable server test | PENDING | 05 |
| `tests/integration/test_migrate_faiss_to_chroma.py::test_migrate_faiss_to_chroma` | 3.12.16 | Skipped: chromadb not installed | PENDING | 02/05 |
| `tests/integration/test_phase4_quality_integration.py::TestPhase4QualityIntegration::test_qa_chain_quality_metrics_integration` | 3.12.16 | Skipped: Requires OpenAI API key | PENDING | 06 |
| `tests/integration/test_vector_store_integrations.py::test_chroma_store_ingest_and_search` | 3.12.16 | Skipped: chromadb not installed | PENDING | 02/05 |
| `tests/integration/test_vector_store_rag_integration.py::TestVectorStoreEmbeddingIntegration::test_chroma_with_embeddings` | 3.12.16 | Skipped: chromadb is optional (vectorstores extra) and not installed | PENDING | 02/05 |
| `tests/integration/test_vector_store_rag_integration.py::TestVectorStoreLoaderIntegration::test_store_with_url_loader` | 3.12.16 | Skipped: chromadb is optional (vectorstores extra) and not installed | PENDING | 02/05 |
| `tests/integration/test_vector_store_rag_integration.py::TestVectorStorePerformanceIntegration::test_concurrent_operations` | 3.12.16 | Skipped: chromadb is optional (vectorstores extra) and not installed | PENDING | 02/05 |
| `tests/integration/test_vector_store_rag_integration.py::TestVectorStoreQAIntegration::test_store_with_qa_generator` | 3.12.16 | Skipped: chromadb is optional (vectorstores extra) and not installed | PENDING | 02/05 |
| `tests/postgres/test_phase5_postgres.py::test_alembic_database_is_at_repository_head` | 3.12.16 | Skipped: TEST_DATABASE_URL is required for real PostgreSQL verification | EXECUTED_IN_REQUIRED_JOB | 05 |
| `tests/postgres/test_phase5_postgres.py::test_all_tenant_tables_have_rls_enabled` | 3.12.16 | Skipped: TEST_DATABASE_URL is required for real PostgreSQL verification | EXECUTED_IN_REQUIRED_JOB | 05 |
| `tests/postgres/test_phase5_postgres.py::test_api_key_multi_worker_revocation` | 3.12.16 | Skipped: TEST_DATABASE_URL is required for real PostgreSQL verification | EXECUTED_IN_REQUIRED_JOB | 05 |
| `tests/postgres/test_phase5_postgres.py::test_auth_bootstrap_functions_work_for_runtime_role_without_tenant_context` | 3.12.16 | Skipped: TEST_DATABASE_URL is required for real PostgreSQL verification | EXECUTED_IN_REQUIRED_JOB | 05 |
| `tests/postgres/test_phase5_postgres.py::test_concurrent_duplicate_user` | 3.12.16 | Skipped: TEST_DATABASE_URL is required for real PostgreSQL verification | EXECUTED_IN_REQUIRED_JOB | 05 |
| `tests/postgres/test_phase5_postgres.py::test_cross_tenant_rls_delete` | 3.12.16 | Skipped: TEST_DATABASE_URL is required for real PostgreSQL verification | EXECUTED_IN_REQUIRED_JOB | 05 |
| `tests/postgres/test_phase5_postgres.py::test_cross_tenant_rls_update` | 3.12.16 | Skipped: TEST_DATABASE_URL is required for real PostgreSQL verification | EXECUTED_IN_REQUIRED_JOB | 05 |
| `tests/postgres/test_phase5_postgres.py::test_pg_connection_pool_reuse_and_rollback_context_isolation` | 3.12.16 | Skipped: TEST_DATABASE_URL is required for real PostgreSQL verification | EXECUTED_IN_REQUIRED_JOB | 05 |
| `tests/postgres/test_phase5_postgres.py::test_pg_create_api_key_without_user_flushes_auto_owner` | 3.12.16 | Skipped: TEST_DATABASE_URL is required for real PostgreSQL verification | EXECUTED_IN_REQUIRED_JOB | 05 |
| `tests/postgres/test_phase5_postgres.py::test_pg_deactivated_user_api_key_and_role_downgrade` | 3.12.16 | Skipped: TEST_DATABASE_URL is required for real PostgreSQL verification | EXECUTED_IN_REQUIRED_JOB | 05 |
| `tests/postgres/test_phase5_postgres.py::test_quota_concurrent_limit` | 3.12.16 | Skipped: TEST_DATABASE_URL is required for real PostgreSQL verification | EXECUTED_IN_REQUIRED_JOB | 05 |
| `tests/postgres/test_phase5_postgres.py::test_rls_blocks_unscoped_repository_query` | 3.12.16 | Skipped: TEST_DATABASE_URL is required for real PostgreSQL verification | EXECUTED_IN_REQUIRED_JOB | 05 |
| `tests/postgres/test_phase5_postgres.py::test_runtime_cannot_forge_system_admin_context` | 3.12.16 | Skipped: TEST_DATABASE_URL is required for real PostgreSQL verification | EXECUTED_IN_REQUIRED_JOB | 05 |
| `tests/postgres/test_phase5_postgres.py::test_runtime_role_is_default_deny_without_tenant_context` | 3.12.16 | Skipped: TEST_DATABASE_URL is required for real PostgreSQL verification | EXECUTED_IN_REQUIRED_JOB | 05 |
| `tests/postgres/test_phase5_postgres.py::test_runtime_role_is_not_privileged_to_bypass_rls` | 3.12.16 | Skipped: TEST_DATABASE_URL is required for real PostgreSQL verification | EXECUTED_IN_REQUIRED_JOB | 05 |
| `tests/postgres/test_phase5_postgres.py::test_runtime_uses_narrow_system_function_for_cross_tenant_listing` | 3.12.16 | Skipped: TEST_DATABASE_URL is required for real PostgreSQL verification | EXECUTED_IN_REQUIRED_JOB | 05 |
| `tests/postgres/test_phase5_postgres.py::test_session_logout_cross_worker` | 3.12.16 | Skipped: TEST_DATABASE_URL is required for real PostgreSQL verification | EXECUTED_IN_REQUIRED_JOB | 05 |
| `tests/postgres/test_phase5_postgres.py::test_session_validate_cross_worker` | 3.12.16 | Skipped: TEST_DATABASE_URL is required for real PostgreSQL verification | EXECUTED_IN_REQUIRED_JOB | 05 |
| `tests/postgres/test_phase5_postgres.py::test_sqlite_migration_failure_rollback` | 3.12.16 | Skipped: TEST_DATABASE_URL is required for real PostgreSQL verification | EXECUTED_IN_REQUIRED_JOB | 05 |
| `tests/postgres/test_phase5_postgres.py::test_sqlite_migration_refuses_nonempty_target` | 3.12.16 | Skipped: TEST_DATABASE_URL is required for real PostgreSQL verification | EXECUTED_IN_REQUIRED_JOB | 05 |
| `tests/postgres/test_phase5_postgres.py::test_tenant_context_limits_select_and_with_check_blocks_cross_tenant_insert` | 3.12.16 | Skipped: TEST_DATABASE_URL is required for real PostgreSQL verification | EXECUTED_IN_REQUIRED_JOB | 05 |
| `tests/postgres/test_phase5_postgres.py::test_tenant_create_rollback` | 3.12.16 | Skipped: TEST_DATABASE_URL is required for real PostgreSQL verification | EXECUTED_IN_REQUIRED_JOB | 05 |
| `tests/postgres/test_phase5_postgres.py::test_usage_atomic_increment` | 3.12.16 | Skipped: TEST_DATABASE_URL is required for real PostgreSQL verification | EXECUTED_IN_REQUIRED_JOB | 05 |
| `tests/unit/test_chroma_hybrid.py::test_chroma_hybrid_search_returns_results` | 3.12.16 | Skipped: chromadb not installed | PENDING | 02/05 |
