"""Run the real Qdrant network matrix on Windows/WSL with a disposable server.

Explicit opt-in. Downloads an official pinned archive and verifies its digest.
Only loopback, disposable storage, synthetic collections; no Docker or user DB.
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import os
import pathlib
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
import uuid
from collections import OrderedDict
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable

URL = "https://github.com/qdrant/qdrant/releases/download/v1.19.2/qdrant-x86_64-unknown-linux-musl.tar.gz"
DIGEST = "50b253243309ed0ae50a19f678f0d0adcc4f0b567b3bd2c5c0c7e02fa8404bb6"


def linux_path(path: pathlib.Path) -> str:
    return "/mnt/" + path.drive[0].lower() + "/" + "/".join(path.parts[1:])


async def restart_probe(stop: Callable[[], None], start: Callable[[], None]) -> None:
    from ragbot.configs.settings import settings
    from ragbot.rag.exceptions import TenantStorageError
    from ragbot.rag.store.base import VectorDocument
    from ragbot.services.rag_service import RAGService

    settings.multi_tenant.enabled = True
    settings.vector_db = "qdrant"
    settings.store.qdrant_path = None
    settings.store.qdrant_url = "http://127.0.0.1:16333"
    settings.store.qdrant_timeout = 2
    settings.store.qdrant_vector_size = 384

    def service():
        obj = RAGService.__new__(RAGService)
        obj.vector_store = None
        obj.semantic_cache = None
        obj.cache = None
        obj.advanced_retriever = None
        obj._tenant_vector_stores = OrderedDict()
        obj._tenant_retrievers = OrderedDict()
        obj._max_cached_tenant_stores = 8
        return obj

    namespace = "restart_" + uuid.uuid4().hex
    ta, tb = namespace + "_a", namespace + "_b"
    svc = service()
    alpha, beta = svc.get_vector_store(ta), svc.get_vector_store(tb)
    vec = [1.0] + [0.0] * 383
    reopened = []
    try:
        for tenant, store in ((ta, alpha), (tb, beta)):
            await store.add_documents([
                VectorDocument(id="same", content=tenant, embedding=vec,
                               metadata={"tenant_id": tenant, "source": "same.txt"})
            ])
            assert store.get_document_count() == 1
        assert (await alpha.health_check())["status"] == "healthy"
        stop()
        assert (await alpha.health_check())["status"] == "unhealthy"
        try:
            await alpha.search(vec)
        except Exception:
            pass
        else:
            raise AssertionError("Search silently succeeded while server was stopped")
        try:
            service().get_vector_store(ta)
        except TenantStorageError:
            pass
        else:
            raise AssertionError("Factory silently fell back during outage")
        start()
        svc2 = service()
        for tenant in (ta, tb):
            store = svc2.get_vector_store(tenant)
            reopened.append(store)
            assert store.get_document_count() == 1
            result = await store.search(vec, top_k=5, filters={"tenant_id": tenant})
            assert [(d.id, d.content) for d in result.documents] == [("same", tenant)]
            foreign = tb if tenant == ta else ta
            assert not (await store.search(vec, filters={"tenant_id": foreign})).documents
        await reopened[0].delete_documents(["same"])
        assert reopened[0].get_document_count() == 0
        assert reopened[1].get_document_count() == 1
        assert await svc2.reset_store(tb)
        empty = svc2.get_vector_store(tb)
        reopened.append(empty)
        assert not (await empty.search(vec)).documents
        print("QDRANT_RESTART_PASS: outage readiness, strict factory, two same IDs, filters, durable restart, delete/reset", flush=True)
    finally:
        for store in [alpha, beta, *reopened]:
            store.client.close()


def run(distro: str) -> None:
    if sys.platform != "win32":
        raise RuntimeError("This runner requires Windows with WSL")
    for port in (16333, 16334):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", port))
    wsl = ["wsl", "-d", distro, "--exec"]
    work = "/tmp/tenantrag-qdrant-" + uuid.uuid4().hex
    repo = pathlib.Path(__file__).resolve().parents[2]
    with tempfile.TemporaryDirectory(prefix="tenantrag-qdrant-probe-") as tmp:
        root = pathlib.Path(tmp)
        archive = root / "qdrant.tar.gz"
        with urllib.request.urlopen(URL, timeout=30) as response, archive.open("xb") as file:
            file.write(response.read(40 * 1024 * 1024 + 1))
        if archive.stat().st_size > 40 * 1024 * 1024 or hashlib.sha256(archive.read_bytes()).hexdigest() != DIGEST:
            raise ValueError("Unexpected release archive")
        print("Verified official archive", DIGEST, flush=True)
        setup = root / "setup.sh"
        setup.write_text(f"""set -eu
d={work}
mkdir "$d"
cd "$d"
tar -xzf '{linux_path(archive)}'
""", encoding="utf-8", newline="\n")
        shell = root / "probe.sh"
        shell.write_text(f"""set -eu
d={work}
cd "$d"
export QDRANT__SERVICE__HOST=127.0.0.1 QDRANT__SERVICE__HTTP_PORT=16333 QDRANT__SERVICE__GRPC_PORT=16334 QDRANT__STORAGE__STORAGE_PATH="$d/storage" QDRANT__TELEMETRY_DISABLED=true
timeout 120 ./qdrant &
pid=$!
echo "$pid" > "$d/pid"
wait "$pid"
""", encoding="utf-8", newline="\n")
        stop_script = root / "stop.sh"
        stop_script.write_text(f"""d={work}
if [ -f "$d/pid" ]; then
 p=$(cat "$d/pid")
 if [ "$(readlink /proc/$p/cwd 2>/dev/null)" = "$d" ]; then kill -TERM "$p" || true; fi
fi
""", encoding="utf-8", newline="\n")
        cleanup = root / "cleanup.sh"
        cleanup.write_text(f"rm -rf -- '{work}'\n", encoding="utf-8", newline="\n")
        subprocess.run([*wsl, "bash", linux_path(setup)], timeout=15, check=True)
        with (root / "server.log").open("w+b") as log:
            proc = None

            def start_server() -> None:
                nonlocal proc
                assert proc is None or proc.poll() is not None
                proc = subprocess.Popen([*wsl, "bash", linux_path(shell)], stdout=log, stderr=subprocess.STDOUT)
                for _ in range(40):
                    if proc.poll() is not None:
                        raise RuntimeError("Qdrant process exited")
                    try:
                        with urllib.request.urlopen("http://127.0.0.1:16333/readyz", timeout=1) as resp:
                            if resp.status == 200:
                                print("Qdrant server ready", flush=True)
                                return
                    except OSError:
                        time.sleep(.5)
                raise RuntimeError("Loopback server not ready")

            def stop_server() -> None:
                if proc is None or proc.poll() is not None:
                    return
                subprocess.run([*wsl, "bash", linux_path(stop_script)], timeout=10, check=True)
                try:
                    proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    proc.terminate()
                    proc.wait(timeout=5)
                # Refuse to mistake a still-running server for outage.
                try:
                    with urllib.request.urlopen("http://127.0.0.1:16333/readyz", timeout=1):
                        raise RuntimeError("Server still responding after stop")
                except OSError:
                    pass

            try:
                start_server()
                env = {**os.environ, "TEST_QDRANT_URL": "http://127.0.0.1:16333"}
                subprocess.run([sys.executable, "-m", "pytest",
                                "tests/integration/test_live_tenant_backend_matrix.py",
                                "-q", "--no-cov", "--tb=short", "--show-capture=no"],
                               env=env, cwd=repo, timeout=60, check=True)
                # Run the restart probe against the same disposable storage.
                sys.path.insert(0, str(repo))
                old_cwd = pathlib.Path.cwd()
                os.chdir(root)
                try:
                    asyncio.run(restart_probe(stop_server, start_server))
                finally:
                    # Windows cannot remove a temporary directory with open
                    # Loguru file sinks from this stand-alone probe process.
                    from ragbot.outputs.logger import loguru_logger

                    loguru_logger.remove()
                    os.chdir(old_cwd)
            finally:
                stop_server()
                subprocess.run([*wsl, "bash", linux_path(cleanup)], timeout=15, check=True)
                log.seek(0)
                print(log.read().decode(errors="replace")[-2000:])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--distro", default="Ubuntu-22.04")
    run(parser.parse_args().distro)
