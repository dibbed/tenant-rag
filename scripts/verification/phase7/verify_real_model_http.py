"""Opt-in real ST + HF local model smoke through managed TCP HTTP.

Use only a fresh disposable PostgreSQL authority DB and verified local snapshots.
No cloud model call, no owner documents, no quality-acceptance claim.
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import importlib.metadata
import json
import os
import socket
import sys
import time
from pathlib import Path

import httpx
import uvicorn
from sqlalchemy.engine import make_url

from ragbot.api.app import create_app
from ragbot.configs.settings import settings
from ragbot.multi_tenant.models import TenantPlan, TenantTier
from ragbot.multi_tenant.tenant_auth import TenantAuth, UserRole
from ragbot.multi_tenant.tenant_manager import TenantManager

EMBED_REV = "614241f622f53c4eeff9890bdc4f31cfecc418b3"
GEN_REV = "7ae557604adf67be50417f59c2c2f167def9a775"
EMBED_FILES = {
    "config.json", "model.safetensors", "modules.json", "README.md",
    "sentence_bert_config.json", "sentencepiece.bpe.model",
    "special_tokens_map.json", "tokenizer_config.json", "tokenizer.json",
    "1_Pooling/config.json",
}
GEN_FILES = {
    "config.json", "generation_config.json", "LICENSE", "merges.txt",
    "model.safetensors", "README.md", "tokenizer_config.json", "tokenizer.json",
    "vocab.json",
}


def snapshot_manifest(path: Path, revision: str, expected: set[str]) -> dict:
    assert path.is_dir() and path.name == revision
    actual = {f.relative_to(path).as_posix() for f in path.rglob("*") if f.is_file()}
    assert actual == expected, (actual - expected, expected - actual)
    config = json.loads((path / "config.json").read_text(encoding="utf-8"))
    assert not config.get("auto_map")
    files = {}
    for name in sorted(expected):
        f = path / name
        with f.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        files[name] = {"size": f.stat().st_size, "sha256": digest}
    return {"revision": revision, "files": files, "declared_dtype": config.get("dtype", config.get("torch_dtype"))}


def deny_external_network(event, args):
    if event == "socket.connect":
        address = args[1]
        if isinstance(address, tuple) and address[0] not in {"127.0.0.1", "::1"}:
            raise OSError("Offline smoke forbids external connections")
    elif event == "socket.getaddrinfo" and args[0] not in {None, "localhost", "127.0.0.1", "::1"}:
        raise OSError("Offline smoke forbids external DNS")


async def run(output: Path) -> None:
    import torch

    url = make_url(os.environ["DATABASE_URL"])
    assert url.host == "127.0.0.1" and url.database == "phase7_authority"
    assert url.username == "authority_app" and url.port is not None and url.port >= 49152
    assert settings.multi_tenant.enabled and settings.embedding.provider == "sentence_transformers"
    assert settings.llm.provider == "hf_local" and settings.llm.hf_device == "cpu"
    assert not settings.enable_redis and not settings.plugins.enabled
    assert settings.llm.temperature == 0 and settings.llm.max_tokens == 32
    assert os.environ["HF_HUB_OFFLINE"] == os.environ["TRANSFORMERS_OFFLINE"] == "1"
    embed = Path(settings.embedding.model)
    gen = Path(settings.llm.hf_model or "")
    manifest = {
        "embedding": {"id": "intfloat/multilingual-e5-small", "license": "MIT", **snapshot_manifest(embed, EMBED_REV, EMBED_FILES)},
        "generator": {"id": "Qwen/Qwen2.5-0.5B-Instruct", "license": "Apache-2.0", **snapshot_manifest(gen, GEN_REV, GEN_FILES)},
    }
    # The pinned local model configs/weights are all conventional non-code files.
    sys.addaudithook(deny_external_network)
    torch.set_num_threads(2)
    torch.set_num_interop_threads(1)
    report = {
        "status": "in_progress", "models": manifest,
        "runtime": {p: importlib.metadata.version(p) for p in ("torch", "transformers", "sentence-transformers", "faiss-cpu", "uvicorn")},
        "cpu_threads": torch.get_num_threads(), "temperature": settings.llm.temperature,
        "max_new_tokens": settings.llm.max_tokens, "transport": "actual managed Uvicorn TCP lifespan",
        "scope": "Nominal smoke only, not quality gate; pinned local files, network denied, no external inference.",
        "cases": [],
    }

    def persist():
        output.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    persist()
    manager = TenantManager(settings)
    auth = TenantAuth(manager)
    keys = {}
    facts = {"model-alpha": ("Alpha fixture", "The Atlas room is assigned the code 7391."),
             "model-beta": ("Beta fixture", "The Atlas room is assigned the code 4826.")}
    try:
        for tenant in facts:
            await manager.create_tenant(name=tenant, tenant_id=tenant, tier=TenantTier.ENTERPRISE, plan=TenantPlan.TRIAL)
            ok, user, _ = await auth.create_user(tenant, "admin", f"{tenant}@example.test",
                                                "Disposable-Fixture-User!39", UserRole.ADMIN)
            assert ok and user
            ok, key, _ = await auth.create_api_key(tenant, user.user_id, name="model-smoke")
            assert ok and key
            keys[tenant] = key
    finally:
        await manager.aclose()
    app = create_app()
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, lifespan="on", access_log=False,
                                            log_config=None, host="127.0.0.1", port=port))
    task = asyncio.create_task(server.serve(sockets=[sock]))
    try:
        for _ in range(1200):
            if server.started:
                break
            assert not task.done(), "Managed startup failed"
            await asyncio.sleep(.05)
        assert server.started
        rag = app.state.rag_service
        assert rag.embedder.model_name == str(embed)
        assert rag.qa_chain.hf_model == str(gen)
        async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}", timeout=100, trust_env=False) as client:
            response = await client.get("/health/live")
            assert response.status_code == 200
            report["liveness"] = response.status_code
            assert (await client.post("/api/v1/query", json={"question": "Atlas code?"})).status_code == 401
            for tenant,(title, text) in facts.items():
                started = time.perf_counter()
                response = await client.post("/api/v1/documents/text", headers={"X-API-Key": keys[tenant]},
                                             json={"title": title, "text": text})
                body = response.json()
                report["cases"].append({"tenant": tenant, "operation": "ingest",
                                        "status": response.status_code, "body": body,
                                        "seconds": time.perf_counter()-started})
                persist()
                assert response.status_code == 200 and body["success"], "Real ingestion failed"
                assert body["chunks_created"] > 0
            for tenant,(title, _text) in facts.items():
                started = time.perf_counter()
                response = await client.post("/api/v1/query", headers={"X-API-Key": keys[tenant]},
                                             json={"question": "What is the Atlas room code?", "top_k": 1})
                body = response.json()
                report["cases"].append({"tenant": tenant, "operation": "query", "status": response.status_code,
                                        "body": body, "seconds": time.perf_counter()-started})
                persist()
                assert response.status_code == 200, "Real generation HTTP failure"
                assert body["answer"].strip() and body["metadata"]["tenant_id"] == tenant
                assert body["sources"] == [title]
                assert body["metadata"]["citations"][0]["source"] == title
                assert ("4826" if tenant == "model-alpha" else "7391") not in response.text
                assert rag.qa_chain._hf_pipeline is not None
            report["actual_dtype"] = str(rag.qa_chain._hf_pipeline.model.dtype)
            report["actual_device"] = str(rag.qa_chain._hf_pipeline.model.device)
            report["embedding_dimension"] = rag.embedder._model.get_sentence_embedding_dimension()
            assert report["embedding_dimension"] == 384
            assert report["actual_device"] == "cpu"
            # Readiness is evaluated after actual generation, not merely import.
            response = await client.get("/health", timeout=30)
            report["readiness"] = {"status": response.status_code, "body": response.json()}
            persist()
            assert response.status_code == 200, "Managed readiness failed"
        report["status"] = "pass"
        persist()
        print("REAL_MODEL_HTTP_SMOKE_PASS", flush=True)
    finally:
        server.should_exit = True
        await asyncio.wait_for(task, 30)
        sock.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    asyncio.run(run(parser.parse_args().output))
