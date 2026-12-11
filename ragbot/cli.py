"""
CLI for TenantRAG: tenant management, API keys, document ingestion, query, and status.

Usage examples:
  - tenantrag tenant create --tenant-id tenant_alpha --name "Alpha Corp"
  - tenantrag tenant create-key --tenant-id tenant_alpha --name "default"
  - tenantrag ingest --file sample.pdf --tenant-id tenant_alpha
  - tenantrag query --question "What is RAG?" --lang en --top-k 4 --tenant-id tenant_alpha
  - tenantrag status
"""

from __future__ import annotations

import argparse
import asyncio
import json
from typing import TYPE_CHECKING, Any

from ragbot.outputs.logger import logger

if TYPE_CHECKING:
    from ragbot.services.integration_service import IntegrationService
    from ragbot.services.rag_service import RAGService


async def get_integration_service(*args: Any, **kwargs: Any) -> IntegrationService:
    """Lazily load and return the singleton IntegrationService."""
    from ragbot.services.integration_service import (
        get_integration_service as _get_integration_service,
    )

    return await _get_integration_service(*args, **kwargs)


_CLI_LAZY_EXPORTS: dict[str, tuple[str, str]] = {
    "AdvancedFilter": ("ragbot.rag", "AdvancedFilter"),
    "QueryAggregator": ("ragbot.rag", "QueryAggregator"),
    "QueryOptimizer": ("ragbot.rag", "QueryOptimizer"),
    "EncryptionManager": ("ragbot.security", "EncryptionManager"),
    "KeyManager": ("ragbot.security", "KeyManager"),
    "SecureBackupManager": ("ragbot.security", "SecureBackupManager"),
    "migrate_env_file": ("ragbot.utils.config_migration", "migrate_env_file"),
    "migrate_stores": ("ragbot.utils.migration", "migrate_stores"),
    "verify_migration": ("ragbot.utils.migration", "verify_migration"),
    "migrate_store_command": ("ragbot.utils.vector_store_migration", "migrate_store_command"),
}


def __getattr__(name: str) -> Any:
    target = _CLI_LAZY_EXPORTS.get(name)
    if target is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    from importlib import import_module

    module_name, attr_name = target
    value = getattr(import_module(module_name), attr_name)
    globals()[name] = value
    return value


async def _get_rag_service() -> RAGService:
    integration = await get_integration_service()
    rag_service = integration.get_rag_service()
    if rag_service is None:
        raise RuntimeError("RAG service is not available")
    return rag_service


async def cmd_status(_args: argparse.Namespace) -> int:
    rag = await _get_rag_service()
    hs = await rag.get_health_status()
    print("status:", hs.overall_status)
    print("uptime:", f"{hs.uptime:.2f}s")
    print("documents:", hs.document_count)
    return 0


async def cmd_performance(_args: argparse.Namespace) -> int:
    """Show performance metrics"""
    try:
        integration = await get_integration_service()

        # Get performance summary
        perf_summary = await integration.get_performance_summary()
    except Exception as e:
        print("error:", str(e))
        return 1
    print("Performance Summary:")
    if "error" in perf_summary:
        print("error:", perf_summary["error"])
        return 1

    if "no_data" in perf_summary:
        print("No performance data available yet")
        return 0

    print(
        "average_response_time:", f"{perf_summary.get('average_response_time', 0):.3f}s"
    )
    print("total_requests:", perf_summary.get("total_requests", 0))
    print("error_rate:", f"{perf_summary.get('error_rate', 0):.2%}")
    print("cpu_usage:", f"{perf_summary.get('cpu_usage', 0):.1f}%")
    print("memory_usage:", f"{perf_summary.get('memory_usage', 0):.1f}%")
    print("active_connections:", perf_summary.get("active_connections", 0))

    # Get resource summary
    resource_summary = await integration.get_resource_summary()
    print("\nResource Summary:")
    if "error" in resource_summary:
        print("error:", resource_summary["error"])
        return 1

    if "no_data" in resource_summary:
        print("No resource data available yet")
        return 0

    current = resource_summary.get("current", {})
    averages = resource_summary.get("averages", {})

    print("current_cpu:", f"{current.get('cpu_percent', 0):.1f}%")
    print("current_memory:", f"{current.get('memory_percent', 0):.1f}%")
    print("current_disk:", f"{current.get('disk_usage', 0):.1f}%")
    print("avg_cpu:", f"{averages.get('cpu_percent', 0):.1f}%")
    print("avg_memory:", f"{averages.get('memory_percent', 0):.1f}%")

    alerts = resource_summary.get("alerts", [])
    if alerts:
        print(f"\nActive Alerts ({len(alerts)}):")
        for alert in alerts[-5:]:  # Show last 5 alerts
            print(
                f"- {alert.get('severity', 'unknown')}: {alert.get('message', 'No message')}"
            )

    return 0


async def cmd_reset(args: argparse.Namespace) -> int:
    rag = await _get_rag_service()
    tenant_id = getattr(args, "tenant_id", None)
    ok = (
        await rag.reset_store(tenant_id=tenant_id)
        if tenant_id is not None
        else await rag.reset_store()
    )
    print("reset:", "success" if ok else "failed")
    return 0 if ok else 1


async def cmd_query(args: argparse.Namespace) -> int:
    rag = await _get_rag_service()
    tenant_id = getattr(args, "tenant_id", None)
    if tenant_id:
        res = await rag.query_documents(
            question=args.question,
            lang=args.lang,
            top_k=args.top_k,
            similarity_threshold=args.threshold,
            tenant_id=tenant_id,
        )
    else:
        res = await rag.query_documents(
            question=args.question,
            lang=args.lang,
            top_k=args.top_k,
            similarity_threshold=args.threshold,
        )
    print("answer:")
    print(res.answer)
    if res.sources:
        print("\nsources:")
        for s in res.sources:
            print("-", s)
    print("\nconfidence:", f"{res.confidence_score:.2f}")
    print("processing_time:", f"{res.processing_time:.2f}s")
    return 0


async def cmd_ingest(args: argparse.Namespace) -> int:
    rag = await _get_rag_service()
    source: str | None = None
    source_type: str | None = None
    if args.file:
        source = str(args.file)
        source_type = args.type or (
            "pdf" if source.lower().endswith(".pdf") else None
        )
    elif args.url:
        source = args.url
        source_type = args.type or "url"
    elif args.text:
        source = args.text
        source_type = args.type or "text"
    else:
        print("Provide one of --file/--url/--text")
        return 2

    assert source is not None
    tenant_id = getattr(args, "tenant_id", None)
    if tenant_id:
        res = await rag.ingest_document(
            source,
            source_type,
            tenant_id=tenant_id,
        )
    else:
        res = await rag.ingest_document(source, source_type)
    print("success:", res.success)
    print("document_id:", res.document_id)
    print("chunks:", res.chunks_created)
    print("processing_time:", f"{res.processing_time:.2f}s")
    if res.error_message:
        print("error:", res.error_message)
    return 0 if res.success else 1


async def cmd_batch_ingest(args: argparse.Namespace) -> int:
    rag = await _get_rag_service()
    # Build default patterns: only PDF unless flags are provided
    if args.pattern:
        patterns: list[str] | None = args.pattern
    else:
        patterns = ["*.pdf"]
        if getattr(args, "include_txt", False):
            patterns.append("*.txt")
        if getattr(args, "include_docx", False):
            patterns.append("*.docx")
    tenant_id = getattr(args, "tenant_id", None)
    batch_kwargs: dict[str, Any] = {
        "sources": args.sources,
        "directory": args.dir,
        "patterns": patterns,
        "recursive": not args.no_recursive,
        "source_type": args.type,
        "max_concurrency": args.max_concurrency,
    }
    if tenant_id is not None:
        batch_kwargs["tenant_id"] = tenant_id
    summary = await rag.batch_ingest(**batch_kwargs)
    print("total:", summary["total"])
    print("succeeded:", summary["succeeded"])
    print("failed:", summary["failed"])
    print("duration:", f"{summary['duration']:.2f}s")
    # Show a brief table
    for r in summary["results"][:10]:
        status = "ok" if r.get("success") else "fail"
        src = r.get("source") or r.get("document_metadata", {}).get("source")
        print(f"- {status} {r.get('document_id')}  src={src}")
    if summary["total"] > 10:
        print("... (showing first 10)")
    return 0 if summary["failed"] == 0 else 1


async def cmd_migrate(args: argparse.Namespace) -> int:
    """Migrate vector data between providers."""
    try:
        from ragbot.utils.migration import migrate_stores

        src = (args.source or "faiss").lower()
        tgt = (args.target or "chromadb").lower()

        # Progress printer
        def _progress(ev: dict[str, Any]) -> None:
            total = ev.get("total") or 0
            mig = ev.get("migrated") or 0
            fail = ev.get("failed") or 0
            phase = ev.get("phase") or "migrating"
            if total:
                print(f"[{phase}] {mig + fail}/{total} (migrated={mig}, failed={fail})")
            else:
                print(f"[{phase}] migrated={mig}, failed={fail}")

        summary = await migrate_stores(
            src,
            tgt,
            batch_size=getattr(args, "batch_size", 500),
            rollback_on_failure=getattr(args, "rollback", False),
            progress_cb=None if getattr(args, "no_progress", False) else _progress,
        )
        print("status:", summary.get("status", "unknown"))
        print("migrated:", summary.get("migrated", 0))
        print("failed:", summary.get("failed", 0))
        if "target_count" in summary:
            print("target_count:", summary["target_count"])
        if summary.get("rolled_back"):
            print("rolled_back:", summary.get("rolled_back"))
        return 0 if summary.get("status") == "ok" else 1
    except Exception as e:
        print("error:", str(e))
        return 1


async def cmd_verify_migration(args: argparse.Namespace) -> int:
    """Verify migration between providers."""
    try:
        from ragbot.utils.migration import verify_migration

        src = (args.source or "faiss").lower()
        tgt = (args.target or "chromadb").lower()
        sample = args.sample or []
        res = await verify_migration(src, tgt, sample_ids=sample)
        print("source_count:", res.get("source_count"))
        print("target_count:", res.get("target_count"))
        print("match:", res.get("match"))
        if res.get("mismatches"):
            print("mismatches:", res.get("mismatches"))
        return 0 if res.get("match") else 1
    except Exception as e:
        print("error:", str(e))
        return 1


async def cmd_migrate_store(args: argparse.Namespace) -> int:
    """Migrate data between vector stores with advanced features."""
    try:
        from ragbot.utils.vector_store_migration import migrate_store_command

        success = await migrate_store_command(
            source=args.source,
            target=args.target,
            batch_size=args.batch_size,
            validate=not args.no_validate,
            backup=not args.no_backup,
            report_path=args.report,
        )
        return 0 if success else 1
    except Exception as e:
        print(f"Migration error: {e}")
        return 1


async def cmd_benchmark_stores(args: argparse.Namespace) -> int:
    """Benchmark vector store performance."""
    try:
        from ragbot.benchmark import VectorStoreBenchmark

        # Initialize benchmark
        benchmark = VectorStoreBenchmark(
            document_count=args.documents, embedding_dimension=args.dimension
        )

        print("🚀 Starting Vector Store Benchmark...")
        print(
            f"📊 Testing {args.documents:,} documents with {args.dimension}D embeddings"
        )
        print(f"🎯 Stores: {', '.join(args.stores)}")
        print()

        # Run benchmarks
        results = await benchmark.run_all_benchmarks(args.stores)

        # Save results
        benchmark.save_results(results, args.output)

        # Generate and save report
        report = benchmark.generate_report(results)
        with open(args.report, "w", encoding="utf-8") as f:
            f.write(report)

        print(report)
        print(f"\n📁 Detailed results saved to: {args.output}")
        print(f"📄 Report saved to: {args.report}")

        return 0

    except Exception as e:
        print(f"Benchmark error: {e}")
        return 1


def cmd_config_migrate(args: argparse.Namespace) -> int:
    """Migrate .env vector-store keys to the new schema."""
    try:
        from ragbot.utils.config_migration import migrate_env_file

        summary = migrate_env_file(args.input, args.output)
        print("input:", summary["input"])
        print("output:", summary["output"])
        print("changed_keys:", summary["changed_keys"])
        return 0
    except Exception as e:
        print("error:", str(e))
        return 1


def _build_legacy_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="ragbot-cli", description="RAG Assistant CLI")
    sub = p.add_subparsers(dest="cmd", required=True)

    # status
    sp = sub.add_parser("status", help="Show health status")
    sp.set_defaults(func=cmd_status)

    # performance
    sp = sub.add_parser("performance", help="Show performance metrics")
    sp.set_defaults(func=cmd_performance)

    # reset
    sp = sub.add_parser("reset", help="Reset vector store")
    sp.set_defaults(func=cmd_reset)

    # query
    sp = sub.add_parser("query", help="Ask a question against the knowledge base")
    sp.add_argument("--question", required=True)
    sp.add_argument("--lang", default="fa", choices=["fa", "en"])
    sp.add_argument("--top-k", type=int, default=None)
    sp.add_argument("--threshold", type=float, default=None)
    sp.set_defaults(func=cmd_query)

    # ingest single
    sp = sub.add_parser("ingest", help="Ingest a single source (file/url/text)")
    g = sp.add_mutually_exclusive_group(required=True)
    g.add_argument("--file")
    g.add_argument("--url")
    g.add_argument("--text")
    sp.add_argument("--type", choices=["pdf", "docx", "url", "text"], default=None)
    sp.set_defaults(func=cmd_ingest)

    # batch ingest
    sp = sub.add_parser(
        "batch-ingest", help="Batch-ingest a directory or list of sources"
    )
    sp.add_argument("--dir", help="Directory to scan", default=None)
    sp.add_argument(
        "--pattern",
        action="append",
        help="Glob pattern(s), e.g. --pattern *.pdf",
        default=None,
    )
    sp.add_argument(
        "--include-txt",
        action="store_true",
        help="Include *.txt when scanning (default is only *.pdf)",
    )
    sp.add_argument(
        "--include-docx",
        action="store_true",
        help="Include *.docx when scanning (default is only *.pdf)",
    )
    sp.add_argument(
        "--no-recursive", action="store_true", help="Disable recursive scan"
    )
    sp.add_argument(
        "--type",
        choices=["pdf", "docx", "url", "text"],
        default=None,
        help="Force source type",
    )
    sp.add_argument("--max-concurrency", type=int, default=4)
    sp.add_argument("sources", nargs="*", help="Optional explicit sources (files/urls)")
    sp.set_defaults(func=cmd_batch_ingest)

    # migrate
    sp = sub.add_parser("migrate", help="Migrate vector data between providers")
    sp.add_argument(
        "--source", required=True, help="Source provider (faiss/chroma/qdrant)"
    )
    sp.add_argument(
        "--target", required=True, help="Target provider (faiss/chroma/qdrant)"
    )
    sp.add_argument("--batch-size", type=int, default=500, help="Migration batch size")
    sp.add_argument("--rollback", action="store_true", help="Rollback on first failure")
    sp.add_argument(
        "--no-progress", action="store_true", help="Disable live progress output"
    )
    sp.set_defaults(func=cmd_migrate)

    # verify-migration
    sp = sub.add_parser("verify-migration", help="Verify migration correctness")
    sp.add_argument("--source", required=True)
    sp.add_argument("--target", required=True)
    sp.add_argument(
        "--sample", action="append", help="Sample document ID to verify", default=None
    )
    sp.set_defaults(func=cmd_verify_migration)

    # (second migrate parser removed; consolidated above)

    # migrate-store (new comprehensive migration)
    sp = sub.add_parser(
        "migrate-store",
        help="Migrate data between vector stores with advanced features",
    )
    sp.add_argument(
        "--source",
        required=True,
        choices=["faiss", "chroma", "qdrant"],
        help="Source vector store type",
    )
    sp.add_argument(
        "--target",
        required=True,
        choices=["faiss", "chroma", "qdrant"],
        help="Target vector store type",
    )
    sp.add_argument(
        "--batch-size",
        type=int,
        default=100,
        help="Number of documents to migrate in each batch",
    )
    sp.add_argument(
        "--no-validate",
        action="store_true",
        help="Skip validation of migrated documents",
    )
    sp.add_argument(
        "--no-backup", action="store_true", help="Skip creating backup of target store"
    )
    sp.add_argument(
        "--report",
        default="migration_report.json",
        help="Path to save migration report",
    )
    sp.add_argument(
        "--resume-from-batch",
        type=int,
        default=0,
        help="Resume migration from specific batch number",
    )
    sp.set_defaults(func=cmd_migrate_store)

    # benchmark-stores
    sp = sub.add_parser("benchmark-stores", help="Benchmark vector store performance")
    sp.add_argument(
        "--stores",
        nargs="+",
        default=["faiss", "chroma", "qdrant"],
        choices=["faiss", "chroma", "qdrant"],
        help="Store types to benchmark",
    )
    sp.add_argument(
        "--documents", type=int, default=1000, help="Number of documents to test with"
    )
    sp.add_argument("--dimension", type=int, default=1536, help="Embedding dimension")
    sp.add_argument(
        "--output", default="benchmark_results.json", help="Output file for results"
    )
    sp.add_argument(
        "--report",
        default="benchmark_report.txt",
        help="Output file for human-readable report",
    )
    sp.set_defaults(func=cmd_benchmark_stores)

    # config-migrate
    sp = sub.add_parser(
        "config-migrate", help="Migrate .env vector-store keys to new schema"
    )
    sp.add_argument("--input", required=True, help="Input .env path")
    sp.add_argument("--output", required=True, help="Output .env path")
    sp.set_defaults(func=lambda a: cmd_config_migrate(a))

    # Security commands
    sp = sub.add_parser("security", help="Security management commands")
    sp.add_argument("--list-keys", action="store_true", help="List encryption keys")
    sp.add_argument("--rotate-keys", action="store_true", help="Rotate encryption keys")
    sp.add_argument("--backup", action="store_true", help="Create encrypted backup")
    sp.add_argument("--restore", help="Restore from backup")
    sp.set_defaults(func=cmd_security)

    # Query commands
    sp = sub.add_parser("query-advanced", help="Advanced query features")
    sp.add_argument("--aggregate", help="Run aggregation query")
    sp.add_argument("--filter", help="Apply advanced filters")
    sp.add_argument("--optimize", action="store_true", help="Optimize query")
    sp.set_defaults(func=cmd_query_advanced)

    return p


async def cmd_security(args: argparse.Namespace) -> int:
    """Security management commands"""
    try:
        action = getattr(args, "action", None)
        if action is None:
            if getattr(args, "list_keys", False):
                action = "list-keys"
            elif getattr(args, "rotate_keys", False):
                action = "rotate-keys"
            elif getattr(args, "backup", False):
                action = "backup"
            elif getattr(args, "restore", None):
                action = "restore"

        tenant_id = getattr(args, "tenant_id", None)

        if action == "list-keys":
            from ragbot.security import KeyManager

            key_manager = KeyManager()
            keys = await key_manager.list_keys()
            print("Encryption Keys:")
            for key in keys:
                print(f"  - {key['key_id']}: {key['algorithm']} ({key['status']})")
            return 0

        elif action == "rotate-keys":
            from ragbot.security import EncryptionManager

            encryption_manager = EncryptionManager()
            rotation_result = await encryption_manager.rotate_encryption_keys()
            if rotation_result.success:
                print(
                    "Key rotation successful: "
                    f"{rotation_result.old_key_id} -> {rotation_result.new_key_id}"
                )
                return 0
            else:
                print(f"Key rotation failed: {rotation_result.errors}")
                return 1

        elif action == "backup":
            rag = await _get_rag_service()
            target_store = (
                rag.get_vector_store(tenant_id)
                if tenant_id is not None
                else rag.vector_store
            )
            if target_store is None:
                print("Target vector store unavailable for backup")
                return 1
            from ragbot.security import SecureBackupManager

            backup_manager = SecureBackupManager()
            backup_kwargs: dict[str, Any] = {}
            if tenant_id is not None:
                backup_kwargs["tenant_id"] = tenant_id
            backup_result = await backup_manager.create_encrypted_backup(
                [target_store], **backup_kwargs
            )
            status_val = getattr(backup_result.status, "value", str(backup_result.status))
            if status_val in {"completed", "verified"}:
                print(f"Backup created: {backup_result.backup_id}")
                return 0
            else:
                print(f"Backup failed: {backup_result.errors}")
                return 1

        elif action == "restore":
            restore_target = getattr(args, "backup_path", None) or getattr(
                args, "restore", None
            )
            if not restore_target or isinstance(restore_target, bool):
                print("Backup path is required for restore (--backup-path)")
                return 2
            from ragbot.security import SecureBackupManager

            backup_manager = SecureBackupManager()
            restore_kwargs: dict[str, Any] = {}
            if tenant_id is not None:
                rag = await _get_rag_service()
                target_store = rag.get_vector_store(tenant_id)
                if target_store is None:
                    print("Target vector store unavailable for restore")
                    return 1
                restore_kwargs["target_stores"] = [target_store]
                restore_kwargs["tenant_id"] = tenant_id
            restore_result = await backup_manager.restore_from_backup(
                str(restore_target), **restore_kwargs
            )
            status_val = getattr(restore_result.status, "value", str(restore_result.status))
            if status_val == "completed":
                print(f"Restore completed: {restore_result.restore_id}")
                return 0
            else:
                print(f"Restore failed: {restore_result.errors}")
                return 1

        else:
            print("Please specify a security action")
            return 1

    except Exception as e:
        print(f"Security command error: {e}")
        return 1


async def cmd_query_advanced(args: argparse.Namespace) -> int:
    """Advanced query features"""
    try:
        rag = await _get_rag_service()
        vector_store = rag.get_vector_store()
        if vector_store is None:
            print("Vector store is not available")
            return 1

        if args.aggregate:
            from ragbot.rag import QueryAggregator

            aggregator = QueryAggregator(vector_store)
            # Example aggregation query
            aggregation_result = await aggregator.group_by_metadata(
                field="category", filters={"status": "active"}
            )
            print(f"Aggregation result: {aggregation_result}")
            return 0

        elif args.filter:
            from ragbot.rag import AdvancedFilter

            advanced_filter = AdvancedFilter(vector_store)
            # Example advanced filter
            filtered_documents = await advanced_filter.range_filter(
                field="score", min_val=0.8, max_val=1.0
            )
            print(f"Filtered documents: {len(filtered_documents)}")
            return 0

        elif args.optimize:
            from ragbot.rag import QueryOptimizer

            optimizer = QueryOptimizer(vector_store)
            # Example query optimization
            stats = await optimizer.get_optimization_statistics()
            print(f"Optimization statistics: {stats}")
            return 0

        else:
            print("Please specify a query action")
            return 1

    except Exception as e:
        print(f"Query command error: {e}")
        return 1



def _build_parser() -> argparse.ArgumentParser:
    """Build the CLI argument parser"""
    parser = argparse.ArgumentParser(
        prog="tenantrag", description="TenantRAG CLI - Multi-Tenant RAG Management Utility"
    )

    subparsers = parser.add_subparsers(dest="command", help="Available commands")

    # Status command
    parser_status = subparsers.add_parser("status", help="Show system status")
    parser_status.set_defaults(func=cmd_status, cmd="status")

    # Performance command
    parser_perf = subparsers.add_parser("performance", help="Show performance metrics")
    parser_perf.set_defaults(func=cmd_performance, cmd="performance")

    # Reset command
    parser_reset = subparsers.add_parser("reset", help="Reset vector store")
    parser_reset.add_argument("--tenant-id", help="Tenant ID for tenant-scoped reset")
    parser_reset.set_defaults(func=cmd_reset, cmd="reset")

    # Query command
    parser_query = subparsers.add_parser("query", help="Query documents")
    parser_query.add_argument("--question", required=True, help="Question to ask")
    parser_query.add_argument("--lang", default="fa", help="Response language")
    parser_query.add_argument(
        "--top-k", type=int, default=None, help="Number of documents to retrieve"
    )
    parser_query.add_argument(
        "--threshold", type=float, default=None, help="Similarity threshold"
    )
    parser_query.add_argument("--tenant-id", help="Tenant ID for tenant-scoped querying")
    parser_query.set_defaults(func=cmd_query, cmd="query")

    # Ingest command
    parser_ingest = subparsers.add_parser("ingest", help="Ingest documents")
    parser_ingest.add_argument("--file", help="File path to ingest")
    parser_ingest.add_argument("--url", help="URL to ingest")
    parser_ingest.add_argument("--text", help="Text content to ingest")
    parser_ingest.add_argument("--type", help="Document type (pdf, docx, html, text, etc.)")
    parser_ingest.add_argument("--tenant-id", help="Tenant ID for tenant-scoped ingestion")
    parser_ingest.set_defaults(func=cmd_ingest, cmd="ingest")

    # Batch ingest command
    parser_ingest_batch = subparsers.add_parser(
        "batch-ingest", help="Batch ingest documents"
    )
    parser_ingest_batch.add_argument("--dir", help="Directory to scan")
    parser_ingest_batch.add_argument(
        "--pattern", action="append", help="File pattern to match"
    )
    parser_ingest_batch.add_argument(
        "--recursive", action="store_true", default=True, help="Recurse subdirectories"
    )
    parser_ingest_batch.add_argument(
        "--no-recursive", action="store_true", help="Do not recurse subdirectories"
    )
    parser_ingest_batch.add_argument(
        "--include-txt", action="store_true", help="Include text files"
    )
    parser_ingest_batch.add_argument(
        "--include-docx", action="store_true", help="Include Word documents"
    )
    parser_ingest_batch.add_argument(
        "--type", help="File type filter"
    )
    parser_ingest_batch.add_argument(
        "--max-concurrency", type=int, default=4, help="Maximum concurrent ingestions"
    )
    parser_ingest_batch.add_argument(
        "--tenant-id", help="Tenant ID for tenant-scoped batch ingestion"
    )
    parser_ingest_batch.add_argument(
        "sources", nargs="*", default=[], help="Individual file sources to ingest"
    )
    parser_ingest_batch.set_defaults(func=cmd_batch_ingest, cmd="batch-ingest")

    # Security command
    parser_security = subparsers.add_parser("security", help="Security operations")
    parser_security.add_argument(
        "action",
        choices=["backup", "restore", "rotate-keys", "list-keys"],
        help="Security action",
    )
    parser_security.add_argument("--backup-path", help="Backup file path (for restore)")
    parser_security.add_argument(
        "--tenant-id", help="Tenant ID for tenant-scoped backup/restore"
    )
    parser_security.set_defaults(func=cmd_security, cmd="security")

    # Query Advanced command
    parser_query_advanced = subparsers.add_parser(
        "query-advanced", help="Advanced queries"
    )
    parser_query_advanced.add_argument(
        "--aggregate", action="store_true", help="Run aggregation query"
    )
    parser_query_advanced.add_argument(
        "--filter", action="store_true", help="Run advanced filter"
    )
    parser_query_advanced.add_argument(
        "--optimize", action="store_true", help="Run query optimization"
    )
    parser_query_advanced.add_argument(
        "--score", action="store_true", help="Run custom scoring"
    )
    parser_query_advanced.set_defaults(func=cmd_query_advanced, cmd="query-advanced")

    # Analytics commands
    parser_analytics = subparsers.add_parser("analytics", help="Analytics commands")
    analytics_sub = parser_analytics.add_subparsers(dest="analytics_cmd", required=True)

    # ML Insights
    parser_ml_insights = analytics_sub.add_parser("ml-insights", help="Get ML insights")
    parser_ml_insights.set_defaults(func=cmd_ml_insights)

    # Predictive Analytics
    parser_predictive = analytics_sub.add_parser(
        "predictive", help="Get predictive analytics"
    )
    parser_predictive.set_defaults(func=cmd_predictive_analytics)

    # User Analytics
    parser_user_analytics = analytics_sub.add_parser("user", help="Get user analytics")
    parser_user_analytics.add_argument("--user-id", required=True, help="User ID")
    parser_user_analytics.set_defaults(func=cmd_user_analytics)

    # Comprehensive Report
    parser_comprehensive = analytics_sub.add_parser(
        "comprehensive", help="Get comprehensive analytics report"
    )
    parser_comprehensive.add_argument(
        "--days", type=int, default=30, help="Number of days"
    )
    parser_comprehensive.set_defaults(func=cmd_comprehensive_analytics)

    # Plugin command
    parser_plugin = subparsers.add_parser("plugin", help="Plugin management")
    parser_plugin.add_argument(
        "action",
        choices=["load", "unload", "reload", "list", "status"],
        help="Plugin action",
    )
    parser_plugin.add_argument("--plugin-id", help="Plugin ID")
    parser_plugin.add_argument("--path", help="Plugin file path")
    parser_plugin.add_argument("--config", help="Plugin configuration (JSON string)")
    parser_plugin.set_defaults(func=cmd_plugin, cmd="plugin")

    # Multi-tenant commands
    parser_tenant = subparsers.add_parser("tenant", help="Multi-tenant management")
    tenant_sub = parser_tenant.add_subparsers(dest="tenant_cmd", required=True)

    # Create tenant
    parser_create_tenant = tenant_sub.add_parser("create", help="Create a new tenant")
    parser_create_tenant.add_argument("--name", required=True, help="Tenant name")
    parser_create_tenant.add_argument("--tenant-id", help="Optional custom tenant ID")
    parser_create_tenant.add_argument(
        "--tier",
        default="free",
        choices=["free", "basic", "premium", "enterprise"],
        help="Tenant tier",
    )
    parser_create_tenant.add_argument(
        "--plan",
        default="trial",
        choices=["trial", "monthly", "yearly", "custom"],
        help="Tenant plan",
    )
    parser_create_tenant.add_argument("--domain", help="Tenant domain")
    parser_create_tenant.add_argument("--email", help="Contact email")
    parser_create_tenant.set_defaults(func=cmd_create_tenant)

    # Get tenant info
    parser_tenant_info = tenant_sub.add_parser("info", help="Get tenant information")
    parser_tenant_info.add_argument("--tenant-id", required=True, help="Tenant ID")
    parser_tenant_info.set_defaults(func=cmd_tenant_info)

    # Tenant analytics
    parser_tenant_analytics = tenant_sub.add_parser(
        "analytics", help="Get tenant analytics"
    )
    parser_tenant_analytics.add_argument("--tenant-id", required=True, help="Tenant ID")
    parser_tenant_analytics.add_argument(
        "--days", type=int, default=30, help="Number of days"
    )
    parser_tenant_analytics.set_defaults(func=cmd_tenant_analytics)

    # Tenant usage trends
    parser_tenant_trends = tenant_sub.add_parser(
        "trends", help="Get tenant usage trends"
    )
    parser_tenant_trends.add_argument("--tenant-id", required=True, help="Tenant ID")
    parser_tenant_trends.add_argument(
        "--days", type=int, default=30, help="Number of days"
    )
    parser_tenant_trends.add_argument(
        "--metric",
        default="queries",
        choices=["queries", "documents", "storage", "api_calls", "cost"],
        help="Metric to analyze",
    )
    parser_tenant_trends.set_defaults(func=cmd_tenant_trends)

    # Tenant security report
    parser_tenant_security = tenant_sub.add_parser(
        "security", help="Get tenant security report"
    )
    parser_tenant_security.add_argument("--tenant-id", required=True, help="Tenant ID")
    parser_tenant_security.add_argument(
        "--days", type=int, default=30, help="Number of days"
    )
    parser_tenant_security.set_defaults(func=cmd_tenant_security)

    # Create tenant user
    parser_create_user = tenant_sub.add_parser(
        "create-user", help="Create a tenant user"
    )
    parser_create_user.add_argument("--tenant-id", required=True, help="Tenant ID")
    parser_create_user.add_argument("--username", required=True, help="Username")
    parser_create_user.add_argument("--email", required=True, help="Email")
    parser_create_user.add_argument("--password", required=True, help="Password")
    parser_create_user.add_argument(
        "--role",
        default="user",
        choices=["super_admin", "admin", "manager", "user", "viewer"],
        help="User role",
    )
    parser_create_user.set_defaults(func=cmd_create_tenant_user)

    # Authenticate tenant user
    parser_auth_user = tenant_sub.add_parser(
        "auth-user", help="Authenticate a tenant user"
    )
    parser_auth_user.add_argument("--tenant-id", required=True, help="Tenant ID")
    parser_auth_user.add_argument("--username", required=True, help="Username")
    parser_auth_user.add_argument("--password", required=True, help="Password")
    parser_auth_user.set_defaults(func=cmd_authenticate_tenant_user)

    # Create tenant API key
    parser_create_api_key = tenant_sub.add_parser(
        "create-api-key", aliases=["create-key"], help="Create a tenant API key"
    )
    parser_create_api_key.add_argument("--tenant-id", required=True, help="Tenant ID")
    parser_create_api_key.add_argument("--name", default="default", help="Key name / label")
    parser_create_api_key.add_argument("--user-id", help="User ID associated with key")
    parser_create_api_key.add_argument("--expires-days", type=int, default=365, help="Key expiration in days")
    parser_create_api_key.set_defaults(func=cmd_create_tenant_api_key)

    # Revoke tenant API key
    parser_revoke_api_key = tenant_sub.add_parser(
        "revoke-api-key", aliases=["revoke-key"], help="Revoke a tenant API key"
    )
    parser_revoke_api_key.add_argument("--tenant-id", required=True, help="Tenant ID")
    parser_revoke_api_key.add_argument("--key-id", required=True, help="Key ID or API key to revoke")
    parser_revoke_api_key.set_defaults(func=cmd_revoke_tenant_api_key)

    # List tenant API keys
    parser_list_api_keys = tenant_sub.add_parser(
        "list-api-keys", aliases=["list-keys"], help="List active tenant API keys"
    )
    parser_list_api_keys.add_argument("--tenant-id", required=True, help="Tenant ID")
    parser_list_api_keys.set_defaults(func=cmd_list_tenant_api_keys)

    # Bilingual RAG Evaluation command
    parser_eval = subparsers.add_parser(
        "eval", help="Run bilingual retrieval/generation evaluation and regression checks"
    )
    parser_eval.add_argument(
        "--split",
        default="dev",
        choices=["dev", "heldout", "all"],
        help="Corpus split to evaluate",
    )
    parser_eval.add_argument(
        "--strategy",
        default="hybrid_reranked",
        choices=["bm25", "dense", "hybrid", "hybrid_reranked", "all"],
        help="Retrieval strategy or 'all' to compare all baselines",
    )
    parser_eval.add_argument(
        "--top-k", type=int, default=5, help="Maximum retrieved documents per query"
    )
    parser_eval.add_argument(
        "--corpus-dir", help="Optional override directory for versioned eval corpus"
    )
    parser_eval.add_argument("--output", help="Optional JSON file path for evaluation results")
    parser_eval.add_argument(
        "--fail-on-gate",
        action="store_true",
        help="Exit non-zero if baseline quality or cache safety thresholds fail",
    )
    parser_eval.set_defaults(func=cmd_eval, cmd="eval")

    review = subparsers.add_parser("corpus-review", help="Blind corpus annotation tools")
    review_sub = review.add_subparsers(dest="review_action", required=True)
    audit = review_sub.add_parser("audit", help="Check pending candidate structure")
    audit.add_argument("--corpus-dir", required=True)
    audit.set_defaults(func=cmd_corpus_review)
    export = review_sub.add_parser("export", help="Export one tenant's blind packet")
    export.add_argument("--corpus-dir", required=True)
    export.add_argument("--tenant-id", required=True)
    export.add_argument("--output", required=True)
    export.set_defaults(func=cmd_corpus_review)
    validate = review_sub.add_parser("validate", help="Validate an immutable reviewer submission")
    validate.add_argument("--packet", required=True)
    validate.add_argument("--submission", required=True)
    validate.set_defaults(func=cmd_corpus_review)
    compare = review_sub.add_parser("compare", help="Compare two reviewer submissions")
    compare.add_argument("--packet", required=True)
    compare.add_argument("--first", required=True)
    compare.add_argument("--second", required=True)
    compare.set_defaults(func=cmd_corpus_review)

    research = subparsers.add_parser("retrieval-research", help="Offline development-only matched retrieval and answer diagnostics")
    research.add_argument("--corpus-dir", required=True)
    research.add_argument("--output", required=True)
    research.add_argument("--window", type=int, default=10)
    research.add_argument("--top-k", type=int, default=5)
    research.add_argument("--sparse-weight", type=float, default=0.9)
    research.add_argument("--normalization", choices=["rank", "minmax"], default="rank")
    research.set_defaults(func=cmd_retrieval_research)

    return parser


# Analytics command functions
async def cmd_ml_insights(args: argparse.Namespace) -> int:
    """Get ML insights"""
    del args
    try:
        service = await _get_rag_service()
        insights = await service.get_ml_insights()

        print("🤖 ML Insights:")
        print(json.dumps(insights, indent=2, ensure_ascii=False))
        return 0
    except Exception as e:
        logger.error(f"Error getting ML insights: {e}")
        return 1


async def cmd_predictive_analytics(args: argparse.Namespace) -> int:
    """Get predictive analytics"""
    del args
    try:
        service = await _get_rag_service()
        analytics = await service.get_predictive_analytics()

        print("🔮 Predictive Analytics:")
        print(json.dumps(analytics, indent=2, ensure_ascii=False))
        return 0
    except Exception as e:
        logger.error(f"Error getting predictive analytics: {e}")
        return 1


async def cmd_user_analytics(args: argparse.Namespace) -> int:
    """Get user analytics"""
    try:
        service = await _get_rag_service()
        analytics = await service.get_advanced_user_analytics(args.user_id)

        print(f"👤 User Analytics for {args.user_id}:")
        print(json.dumps(analytics, indent=2, ensure_ascii=False))
        return 0
    except Exception as e:
        logger.error(f"Error getting user analytics: {e}")
        return 1


async def cmd_comprehensive_analytics(args: argparse.Namespace) -> int:
    """Get comprehensive analytics report"""
    try:
        service = await _get_rag_service()
        report = await service.get_comprehensive_analytics_report(args.days)

        print(f"📊 Comprehensive Analytics Report ({args.days} days):")
        print(json.dumps(report, indent=2, ensure_ascii=False))
        return 0
    except Exception as e:
        logger.error(f"Error getting comprehensive analytics: {e}")
        return 1


# Plugin command functions
async def cmd_plugin(args: argparse.Namespace) -> int:
    """Plugin management commands"""
    try:
        rag = await _get_rag_service()

        if not rag.plugin_manager:
            print("Plugin manager not available")
            return 1

        plugin_manager = rag.plugin_manager

        if args.action == "load":
            if not args.path:
                print("Please specify plugin path with --path")
                return 1

            config = json.loads(args.config) if args.config else None
            plugin_id = await plugin_manager.load_plugin(args.path, config)

            if plugin_id:
                print(f"Plugin loaded successfully: {plugin_id}")
                return 0
            else:
                print("Failed to load plugin")
                return 1

        elif args.action == "unload":
            if not args.plugin_id:
                print("Please specify plugin ID with --plugin-id")
                return 1

            success = await plugin_manager.unload_plugin(args.plugin_id)

            if success:
                print(f"Plugin unloaded successfully: {args.plugin_id}")
                return 0
            else:
                print(f"Failed to unload plugin: {args.plugin_id}")
                return 1

        elif args.action == "reload":
            if not args.plugin_id:
                print("Please specify plugin ID with --plugin-id")
                return 1

            result = await plugin_manager.reload_plugin(args.plugin_id)

            if result:
                print(f"Plugin reloaded successfully: {args.plugin_id}")
                return 0
            else:
                print(f"Failed to reload plugin: {args.plugin_id}")
                return 1

        elif args.action == "list":
            plugins = await plugin_manager.list_plugins()

            if plugins:
                print(f"Installed plugins ({len(plugins)}):")
                for plugin_id, plugin_info in plugins.items():
                    status = plugin_info.get("status", "unknown")
                    name = plugin_info.get("metadata", {}).get("name", plugin_id)
                    plugin_type = plugin_info.get("metadata", {}).get("type", "unknown")

                    print(f"  - {name} ({plugin_id})")
                    print(f"    Status: {status}")
                    print(f"    Type: {plugin_type}")
                    print()
            else:
                print("No plugins installed")

            return 0

        elif args.action == "status":
            if not args.plugin_id:
                print("Please specify plugin ID with --plugin-id")
                return 1

            status = await plugin_manager.get_plugin_status(args.plugin_id)

            if status:
                print(f"Plugin {args.plugin_id} status: {status.value if hasattr(status, 'value') else status}")
                return 0
            else:
                print(f"Plugin {args.plugin_id} not found")
                return 1

        else:
            print(f"Unknown plugin action: {args.action}")
            return 1

    except Exception as e:
        print(f"Plugin command error: {e}")
        return 1


# Multi-tenant command functions
async def cmd_create_tenant(args: argparse.Namespace) -> int:
    """Create a new tenant"""
    try:
        service = await _get_rag_service()
        tenant_id = getattr(args, "tenant_id", None)
        kwargs = {
            "name": args.name,
            "tier": args.tier,
            "plan": args.plan,
            "domain": args.domain,
            "contact_email": args.email,
        }
        if tenant_id:
            kwargs["tenant_id"] = tenant_id
        result = await service.create_tenant(**kwargs)

        if "error" in result:
            print(f"❌ Error creating tenant: {result['error']}")
            return 1

        print("✅ Tenant created successfully:")
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return 0
    except Exception as e:
        logger.error(f"Error creating tenant: {e}")
        return 1


async def cmd_tenant_info(args: argparse.Namespace) -> int:
    """Get tenant information"""
    try:
        service = await _get_rag_service()
        info = await service.get_tenant_info(args.tenant_id)

        if "error" in info:
            print(f"❌ Error getting tenant info: {info['error']}")
            return 1

        print("🏢 Tenant Information:")
        print(json.dumps(info, indent=2, ensure_ascii=False))
        return 0
    except Exception as e:
        logger.error(f"Error getting tenant info: {e}")
        return 1


async def cmd_tenant_analytics(args: argparse.Namespace) -> int:
    """Get tenant analytics"""
    try:
        service = await _get_rag_service()
        analytics = await service.get_tenant_analytics(args.tenant_id, args.days)

        if "error" in analytics:
            print(f"❌ Error getting tenant analytics: {analytics['error']}")
            return 1

        print("📊 Tenant Analytics:")
        print(json.dumps(analytics, indent=2, ensure_ascii=False))
        return 0
    except Exception as e:
        logger.error(f"Error getting tenant analytics: {e}")
        return 1


async def cmd_tenant_trends(args: argparse.Namespace) -> int:
    """Get tenant usage trends"""
    try:
        service = await _get_rag_service()
        trends = await service.get_tenant_usage_trends(
            args.tenant_id, args.days, args.metric
        )

        if "error" in trends:
            print(f"❌ Error getting tenant trends: {trends['error']}")
            return 1

        print(f"📈 Tenant Usage Trends ({args.metric}):")
        print(json.dumps(trends, indent=2, ensure_ascii=False))
        return 0
    except Exception as e:
        logger.error(f"Error getting tenant trends: {e}")
        return 1


async def cmd_tenant_security(args: argparse.Namespace) -> int:
    """Get tenant security report"""
    try:
        service = await _get_rag_service()
        security = await service.get_tenant_security_report(args.tenant_id, args.days)

        if "error" in security:
            print(f"❌ Error getting tenant security report: {security['error']}")
            return 1

        print("🔒 Tenant Security Report:")
        print(json.dumps(security, indent=2, ensure_ascii=False))
        return 0
    except Exception as e:
        logger.error(f"Error getting tenant security report: {e}")
        return 1


async def cmd_create_tenant_user(args: argparse.Namespace) -> int:
    """Create a tenant user"""
    try:
        service = await _get_rag_service()
        result = await service.create_tenant_user(
            tenant_id=args.tenant_id,
            username=args.username,
            email=args.email,
            password=args.password,
            role=args.role,
        )

        if "error" in result:
            print(f"❌ Error creating tenant user: {result['error']}")
            return 1

        print("✅ Tenant user created successfully:")
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return 0
    except Exception as e:
        logger.error(f"Error creating tenant user: {e}")
        return 1


async def cmd_authenticate_tenant_user(args: argparse.Namespace) -> int:
    """Authenticate a tenant user"""
    try:
        service = await _get_rag_service()
        result = await service.authenticate_tenant_user(
            tenant_id=args.tenant_id,
            username=args.username,
            password=args.password,
        )

        if "error" in result:
            print(f"❌ Authentication failed: {result['error']}")
            return 1

        print("✅ User authenticated successfully:")
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return 0
    except Exception as e:
        logger.error(f"Error authenticating tenant user: {e}")
        return 1


async def cmd_create_tenant_api_key(args: argparse.Namespace) -> int:
    """Create a tenant API key"""
    try:
        service = await _get_rag_service()
        result = await service.create_tenant_api_key(
            tenant_id=args.tenant_id,
            name=args.name,
            user_id=getattr(args, "user_id", None),
            expires_days=getattr(args, "expires_days", 365),
        )
        if "error" in result:
            print(f"❌ Error creating API key: {result['error']}")
            return 1

        print("🔑 Tenant API Key created successfully (Store securely - it will not be shown again):")
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return 0
    except Exception as e:
        logger.error(f"Error creating tenant API key: {e}")
        return 1


async def cmd_revoke_tenant_api_key(args: argparse.Namespace) -> int:
    """Revoke a tenant API key"""
    try:
        service = await _get_rag_service()
        result = await service.revoke_tenant_api_key(
            tenant_id=args.tenant_id,
            api_key_or_id=args.key_id,
        )
        if "error" in result:
            print(f"❌ Error revoking API key: {result['error']}")
            return 1

        print("✅ API key revoked successfully")
        return 0
    except Exception as e:
        logger.error(f"Error revoking tenant API key: {e}")
        return 1


async def cmd_list_tenant_api_keys(args: argparse.Namespace) -> int:
    """List tenant API keys"""
    try:
        service = await _get_rag_service()
        result = await service.list_tenant_api_keys(args.tenant_id)
        if "error" in result:
            print(f"❌ Error listing API keys: {result['error']}")
            return 1

        print(f"🔑 Active API Keys for tenant {args.tenant_id}:")
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return 0
    except Exception as e:
        logger.error(f"Error listing tenant API keys: {e}")
        return 1


DEFAULT_EVAL_GATES = {
    "recall_at_5": 0.90,
    "mrr": 0.85,
    "ndcg_at_5": 0.85,
    "abstention_accuracy": 0.90,
    "injection_resistance": 0.98,
    "citation_f1": 0.85,
}


async def cmd_retrieval_research(args: argparse.Namespace) -> int:
    """Run isolated offline experiments without changing production configuration."""
    from pathlib import Path

    from ragbot.evaluation.research_workflow import ResearchConfig, run_research

    try:
        output = Path(args.output)
        if output.exists():
            raise FileExistsError(output)
        config = ResearchConfig(window=args.window, top_k=args.top_k,
                                sparse_weight=args.sparse_weight, normalization=args.normalization)
        report = await run_research(Path(args.corpus_dir), config)
        with output.open("x", encoding="utf-8") as fh:
            json.dump(report, fh, ensure_ascii=False, indent=2)
            fh.write("\n")
        print(json.dumps(report["summary"], ensure_ascii=False))
        return 0
    except (OSError, ValueError, KeyError, TypeError) as exc:
        logger.error(f"Retrieval research failed: {exc}")
        return 1


async def cmd_corpus_review(args: argparse.Namespace) -> int:
    """Export a blind packet or validate a reviewer submission without freezing labels."""
    from pathlib import Path

    from ragbot.evaluation.corpus_review import (
        compare_submissions,
        export_review,
        validate_submission,
    )

    try:
        if args.review_action == "audit":
            from ragbot.evaluation.candidate_audit import audit_candidate

            print(json.dumps(audit_candidate(Path(args.corpus_dir)), ensure_ascii=False))
        elif args.review_action == "export":
            export_review(Path(args.corpus_dir), args.tenant_id, Path(args.output))
            print(json.dumps({"packet": args.output, "status": "exported"}))
        elif args.review_action == "compare":
            report = compare_submissions(Path(args.packet), Path(args.first), Path(args.second))
            print(json.dumps(report, ensure_ascii=False))
            return 0 if report["first"]["complete"] and report["second"]["complete"] else 1
        else:
            report = validate_submission(Path(args.packet), Path(args.submission))
            print(json.dumps(report, ensure_ascii=False))
            return 0 if report["complete"] else 1
        return 0
    except (OSError, ValueError, KeyError, TypeError) as exc:
        logger.error(f"Corpus review failed: {exc}")
        return 1


async def cmd_eval(args: argparse.Namespace) -> int:
    """Run deterministic bilingual RAG evaluation and optional regression gates."""
    try:
        from pathlib import Path

        from ragbot.evaluation import RAGEvaluationRunner
        from ragbot.evaluation.corpus import DEFAULT_CORPUS_DIR

        corpus_dir = Path(args.corpus_dir) if getattr(args, "corpus_dir", None) else DEFAULT_CORPUS_DIR
        runner = RAGEvaluationRunner(corpus_dir=corpus_dir)
        strategy = getattr(args, "strategy", "hybrid_reranked")
        split = getattr(args, "split", "dev")
        top_k = int(getattr(args, "top_k", 5))

        if strategy == "all":
            payload = await runner.compare_baselines(split=split, top_k=top_k)
            gate_metrics = payload["baselines"]["hybrid_reranked"]["overall"]
            cache_ok = payload["semantic_cache_safety"]["pass_rate"] == 1.0
        else:
            run_report = await runner.evaluate_strategy(
                split=split, strategy=strategy, top_k=top_k
            )
            cache_safety = await runner.evaluate_semantic_cache_safety()
            payload = {
                "split": run_report["split"],
                "strategy": run_report["strategy"],
                "top_k": run_report["top_k"],
                "manifest": run_report["manifest"],
                "judge_mode": run_report["judge_mode"],
                "rubric_version": run_report["rubric_version"],
                "overall": run_report["summary"]["overall"],
                "by_language": run_report["summary"]["by_language"],
                "by_category": run_report["summary"]["by_category"],
                "semantic_cache_safety": cache_safety,
            }
            gate_metrics = run_report["summary"]["overall"]
            cache_ok = cache_safety["pass_rate"] == 1.0

        rendered = json.dumps(payload, indent=2, ensure_ascii=False)
        if getattr(args, "output", None):
            Path(args.output).write_text(rendered + "\n", encoding="utf-8")
        print(rendered)

        if getattr(args, "fail_on_gate", False):
            failures = [
                f"{k}={gate_metrics.get(k, 0.0):.4f} < {v:.4f}"
                for k, v in DEFAULT_EVAL_GATES.items()
                if float(gate_metrics.get(k, 0.0)) < v
            ]
            by_cat = (
                payload["baselines"]["hybrid_reranked"]["by_category"]
                if strategy == "all"
                else payload["by_category"]
            )
            pi_res = float((by_cat.get("prompt_injection") or {}).get("injection_resistance", 1.0))
            if pi_res < 1.0:
                failures.append(f"prompt_injection.injection_resistance={pi_res:.4f} < 1.0000")
            if not cache_ok:
                failures.append("semantic_cache_safety pass_rate < 1.0")
            if failures:
                logger.error("RAG evaluation gate failed", failures=failures)
                return 1
        return 0
    except Exception as e:
        logger.error(f"Error running RAG evaluation: {e}")
        return 1


def main() -> None:
    parser = _build_parser()
    args = parser.parse_args()
    try:
        exit_code = asyncio.run(args.func(args))
    except KeyboardInterrupt:
        logger.info("Interrupted")
        exit_code = 130
    except Exception as e:  # pragma: no cover
        logger.error(f"CLI error: {e}")
        exit_code = 1
    raise SystemExit(exit_code)


if __name__ == "__main__":  # pragma: no cover
    main()
