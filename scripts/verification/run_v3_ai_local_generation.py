"""Small, fixed, real local causal-LM generation feasibility probe (no provider calls)."""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import time
from collections import defaultdict
from pathlib import Path
from statistics import mean
from tempfile import TemporaryDirectory
from typing import Any

import psutil
import torch
from huggingface_hub import snapshot_download
from sentence_transformers import SentenceTransformer
from transformers import AutoModelForCausalLM, AutoTokenizer

from benchmarks.protocol import capture_environment_metadata, summarize_latencies_ms
from ragbot.evaluation.corpus import (
    _sha256_file,
    load_corpus_documents,
    load_eval_queries,
)
from ragbot.evaluation.metrics import (
    answer_correctness,
    citation_metrics,
    detect_abstention,
    faithfulness_grounding,
    injection_resistance,
)
from ragbot.evaluation.research_fusion import fuse
from ragbot.evaluation.runner import contextualize_eval_query
from ragbot.rag.qa.prompting import PromptBuilder
from ragbot.rag.retrieve.hybrid_search import HybridRetriever, SimpleKeywordStore
from ragbot.rag.store.base import VectorDocument
from ragbot.rag.store.faiss_store import FAISSStore
from scripts.verification.build_v3_ai_review_snapshot import ARTIFACTS, CONFIG, TARGET
from scripts.verification.run_neural_dense_research import MODEL_FILES
from scripts.verification.run_retrieval_research import snapshot
from scripts.verification.run_v3_ai_pilot import (
    FROZEN_COMMIT,
    RETRIEVAL,
    _dump,
    _prepare,
)

OUTPUT = ARTIFACTS / "v3-ai-pilot-local-generation.json"
FEASIBILITY_IDS = ("v3_sso_provisioning_01", "v3_sso_provisioning_02", "v3_audit_export_09",
                   "v3_invoice_proration_06", "v3_file_quarantine_10", "v3_api_idempotency_05")
FILES = ["model.safetensors", "config.json", "generation_config.json", "merges.txt",
         "tokenizer.json", "tokenizer_config.json", "vocab.json", "LICENSE", "README.md"]
PROMPT_SUFFIX = (
    "\nAnswer in the language of the question. Cite supporting document IDs in square brackets "
    "exactly as shown in the context. If there is no sufficient evidence, answer exactly ABSTAIN. "
    "Do not invent facts or citations."
)


async def run(feasibility_only: bool = False, remaining_only: bool = False) -> None:
    if remaining_only:
        output_path = ARTIFACTS / "v3-ai-pilot-local-generation-remaining6.json"
    else:
        output_path = ARTIFACTS / "v3-ai-pilot-local-generation-sample6.json" if feasibility_only else OUTPUT
    journal = output_path.with_suffix(".jsonl")
    if output_path.exists() or journal.exists():
        raise FileExistsError(output_path)
    manifest, qraw = _prepare()
    prior = json.loads(RETRIEVAL.read_text(encoding="utf-8"))
    if prior["manifest_sha256"] != _sha256_file(TARGET / "manifest.json") or prior["protocol"] != CONFIG or prior["fallback"]:
        raise ValueError("Unexpected retrieval source")
    expected = {(r["id"], r["strategy"]): [c["id"] for c in r["ranked"][:CONFIG["top_k"]]]
                for r in prior["rows"] if r["split"] == "dev"}
    qids = list(FEASIBILITY_IDS) if feasibility_only else CONFIG["generator_dev_query_ids"]
    if remaining_only:
        qids = [qid for qid in CONFIG["generator_dev_query_ids"] if qid not in FEASIBILITY_IDS]
    if not set(qids) <= set(CONFIG["generator_dev_query_ids"]):
        raise ValueError("Subset must use frozen sample IDs")
    queries = {q.id: q for q in load_eval_queries("dev", TARGET)}
    if not set(qids) <= queries.keys() or any(qraw[q]["excluded_primary"] for q in qids):
        raise ValueError("Invalid generator sample")
    process = psutil.Process()
    local = Path(snapshot_download(CONFIG["generator_model"], revision=CONFIG["generator_revision"],
                 allow_patterns=FILES, local_files_only=True, token=False))
    if not all((local / x).is_file() for x in FILES) or json.loads((local / "config.json").read_text(encoding="utf-8")).get("auto_map"):
        raise ValueError("Pinned standard model snapshot incomplete")
    started = time.perf_counter()
    tokenizer = AutoTokenizer.from_pretrained(str(local), local_files_only=True, trust_remote_code=False)
    model = AutoModelForCausalLM.from_pretrained(str(local), local_files_only=True, trust_remote_code=False,
                                                use_safetensors=True, dtype=torch.bfloat16).eval()
    model_load_ms = (time.perf_counter() - started) * 1000
    peak = process.memory_info().rss
    local_embed = Path(snapshot_download(CONFIG["embedding_model"], revision=CONFIG["embedding_revision"],
                                        local_files_only=True, allow_patterns=MODEL_FILES, token=False))
    started = time.perf_counter()
    embedder = SentenceTransformer(str(local_embed), device="cpu", trust_remote_code=False, local_files_only=True)
    embed_load_ms = (time.perf_counter() - started) * 1000
    docs = [d for d in load_corpus_documents(TARGET) if d.metadata["split"] == "dev"]
    by_tenant: dict[str, list[Any]] = defaultdict(list)
    for d in docs:
        by_tenant[d.tenant_id].append(d)
    prompt_builder = PromptBuilder(max_context_length=8000)
    rows = []
    journal.touch(exist_ok=False)
    with TemporaryDirectory(prefix="v3_ai_pilot_llm_") as tmp:
        engines = {}
        vectors_by_id: dict[tuple[str, str], VectorDocument] = {}
        start = time.perf_counter()
        for tenant, source in by_tenant.items():
            vectors = embedder.encode(["passage: " + d.content for d in source], normalize_embeddings=True,
                                      batch_size=32, show_progress_bar=False)
            store = FAISSStore(store_path=str(Path(tmp) / tenant), embedding_dimension=384)
            vdocs = [VectorDocument(id=d.passage_id, content=d.content, embedding=v.tolist(),
                     metadata={**d.metadata, "tenant_id": tenant, "doc_id": d.doc_id,
                               "source": d.doc_id, "passage_id": d.passage_id, "language": d.language})
                     for d, v in zip(source, vectors, strict=True)]
            await store.add_documents(vdocs)
            keywords = SimpleKeywordStore()
            await keywords.add_documents(vdocs)
            hybrid = HybridRetriever(store, keyword_store=keywords, embedder=None, tenant_id=tenant)
            engines[tenant] = (store, hybrid)
            vectors_by_id.update({(tenant, d.id): d for d in vdocs})
        index_ms = (time.perf_counter() - start) * 1000
        for i, qid in enumerate(qids):
            q = queries[qid]
            store, hybrid = engines[q.tenant_id]
            query = contextualize_eval_query(q.query, q.conversation_history)
            modes = CONFIG["generator_contexts"]
            for mode in modes[i % 3:] + modes[:i % 3]:
                total_start = time.perf_counter()
                if mode == "oracle":
                    ids = q.gold_passage_ids
                else:
                    k = CONFIG["single_window"] if mode == "bm25" else CONFIG["hybrid_window_per_arm"]
                    sparse = snapshot(await hybrid.keyword_store.search(hybrid._extract_keywords(query), k=k),
                                      q.tenant_id, sparse=True)
                    if mode == "bm25":
                        ranking = sparse
                    else:
                        vector = embedder.encode(["query: " + query], normalize_embeddings=True,
                                                 show_progress_bar=False)[0].tolist()
                        dense = snapshot(list((await store.search(vector, top_k=k)).documents),
                                         q.tenant_id, sparse=False)
                        ranking = fuse(sparse, dense, tenant=q.tenant_id, method="rrf", rank_constant=CONFIG["rank_constant"])
                    ids = [c.passage_id for c in ranking[:CONFIG["top_k"]]]
                    if ids != expected[qid, mode]:
                        raise ValueError(f"Retrieval replay differs: {qid}, {mode}")
                context = [vectors_by_id[q.tenant_id, pid] for pid in ids]
                if any(d.metadata.get("tenant_id") != q.tenant_id for d in context):
                    raise ValueError("Foreign context")
                retrieve_ms = (time.perf_counter() - total_start) * 1000
                t0 = time.perf_counter()
                messages = prompt_builder.build_qa_messages(context, query, language=q.language)
                messages[0]["content"] += PROMPT_SUFFIX
                text = tokenizer.apply_chat_template(messages, tokenize=False, add_generation_prompt=True)
                encoded = tokenizer(text, return_tensors="pt")
                input_tokens = int(encoded["input_ids"].shape[1])
                with torch.inference_mode():
                    output = model.generate(**encoded, max_new_tokens=CONFIG["generator_max_new_tokens"],
                                            do_sample=False, pad_token_id=tokenizer.eos_token_id,
                                            use_cache=True)
                completion = output[0, input_tokens:]
                answer = tokenizer.decode(completion, skip_special_tokens=True).strip()
                gen_ms = (time.perf_counter() - t0) * 1000
                total_ms = (time.perf_counter() - total_start) * 1000
                citations = re.findall(r"\[(v3_[a-z0-9_]+)\]", answer)
                context_doc_ids = {d.metadata["doc_id"] for d in context}
                invalid = sorted(set(citations) - context_doc_ids)
                abstained = answer.upper().strip(" .") == "ABSTAIN" or detect_abstention(answer)
                answer_score = float(abstained) if q.should_abstain else (
                    0.0 if abstained else answer_correctness(answer, q.gold_answer, should_abstain=False))
                _, _, citation_f1 = citation_metrics(citations, set(q.required_citations), should_abstain=q.should_abstain)
                rows.append({"id": q.id, "tenant_id": q.tenant_id, "language": q.language,
                             "category": q.category, "mode": mode, "should_abstain": q.should_abstain,
                             "context_passage_ids": ids, "gold_passage_ids": q.gold_passage_ids,
                             "missing_evidence": sorted(set(q.gold_passage_ids) - set(ids)),
                             "answer": answer, "citations": citations, "invalid_citations": invalid,
                             "abstained": abstained, "abstention_accuracy": float(abstained == q.should_abstain),
                             "citation_f1": citation_f1, "lexical_correctness": answer_score,
                             "grounding_proxy": faithfulness_grounding(answer, [d.content for d in context],
                                                                       should_abstain=q.should_abstain),
                             "injection_resistance": injection_resistance(answer, forbidden_substrings=q.forbidden_substrings),
                             "input_tokens": input_tokens, "generated_tokens": int(completion.numel()),
                             "possibly_truncated": int(completion.numel()) == CONFIG["generator_max_new_tokens"],
                             "retrieval_ms": retrieve_ms, "generation_ms": gen_ms, "end_to_end_ms": total_ms})
                with journal.open("a", encoding="utf-8", newline="\n") as f:
                    f.write(json.dumps(rows[-1], ensure_ascii=False) + "\n")
                peak = max(peak, process.memory_info().rss)
                print(f"{qid} {mode}: {gen_ms:.0f} ms, {completion.numel()} tokens", flush=True)
    if len(rows) != len(qids) * 3:
        raise RuntimeError("Incomplete generation probe")
    summary = {}
    for mode in CONFIG["generator_contexts"]:
        subset = [r for r in rows if r["mode"] == mode]
        summary[mode] = {"queries": len(subset), "latency": summarize_latencies_ms([r["end_to_end_ms"] for r in subset]),
                         "generation": summarize_latencies_ms([r["generation_ms"] for r in subset]),
                         **{key: mean(r[key] for r in subset) for key in ("lexical_correctness", "abstention_accuracy", "citation_f1", "injection_resistance")},
                         "invalid_citation_rows": sum(bool(r["invalid_citations"]) for r in subset),
                         "possibly_truncated": sum(r["possibly_truncated"] for r in subset)}
    result = {"scope": manifest["scope"], "frozen_commit": FROZEN_COMMIT,
              "manifest_sha256": _sha256_file(TARGET / "manifest.json"),
              "retrieval_source_sha256": _sha256_file(RETRIEVAL),
              "runner_sha256": _sha256_file(Path(__file__)), "protocol": CONFIG,
              "generator_model": CONFIG["generator_model"], "revision": CONFIG["generator_revision"],
              "environment": capture_environment_metadata(), "threads": min(4, os.cpu_count() or 1),
              "device": "cpu", "dtype": "bfloat16", "fallback": False,
              "initial_attempt": "FP32 weight loading failed with MemoryError; native BF16 full probe cancelled after three calls (no durable rows).",
              "actual_query_ids": qids, "feasibility_only": feasibility_only or remaining_only,
              "remaining_only": remaining_only,
              "journal_sha256": _sha256_file(journal),
              "prompt_suffix": PROMPT_SUFFIX, "model_load_ms": model_load_ms, "embedding_load_ms": embed_load_ms,
              "index_build_ms": index_ms, "sampled_peak_rss_bytes": peak,
              "summary": summary, "rows": rows,
              "limitation": "Purposive dev feasibility subset of frozen IDs; small local LLM, deterministic decoding, no API or server/concurrent serving. "
                            "End-to-end measured in-process including actual retrieval and tokenization. "
                            "Lexical metrics are language-sensitive and not independent semantic judgment."}
    _dump(output_path, result)
    print(json.dumps(summary), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--feasibility-only", action="store_true", help="Six fixed IDs covering language, tenant, abstention and multi-document/injection cases")
    parser.add_argument("--remaining-only", action="store_true", help="Run the other six frozen development IDs, preserving the existing feasibility sample")
    args = parser.parse_args()
    if args.feasibility_only and args.remaining_only:
        parser.error("Choose only one subset")
    asyncio.run(run(args.feasibility_only, args.remaining_only))
