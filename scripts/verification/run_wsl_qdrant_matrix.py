"""Run the real Qdrant network matrix on Windows/WSL with a disposable server.

Explicit opt-in. Downloads an official pinned archive and verifies its digest.
Only loopback, disposable storage, synthetic collections; no Docker or user DB.
"""
from __future__ import annotations

import argparse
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

URL = "https://github.com/qdrant/qdrant/releases/download/v1.19.2/qdrant-x86_64-unknown-linux-musl.tar.gz"
DIGEST = "50b253243309ed0ae50a19f678f0d0adcc4f0b567b3bd2c5c0c7e02fa8404bb6"


def linux_path(path: pathlib.Path) -> str:
    return "/mnt/" + path.drive[0].lower() + "/" + "/".join(path.parts[1:])


def run(distro: str) -> None:
    if sys.platform != "win32":
        raise RuntimeError("This runner requires Windows with WSL")
    for port in (16333, 16334):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", port))
    wsl = ["wsl", "-d", distro, "--exec"]
    work = "/tmp/tenantrag-qdrant-" + uuid.uuid4().hex
    with tempfile.TemporaryDirectory(prefix="tenantrag-qdrant-probe-") as tmp:
        root = pathlib.Path(tmp)
        archive = root / "qdrant.tar.gz"
        with urllib.request.urlopen(URL, timeout=30) as response, archive.open("xb") as file:
            file.write(response.read(40 * 1024 * 1024 + 1))
        if archive.stat().st_size > 40 * 1024 * 1024 or hashlib.sha256(archive.read_bytes()).hexdigest() != DIGEST:
            raise ValueError("Unexpected release archive")
        print("Verified official archive", DIGEST, flush=True)
        shell = root / "probe.sh"
        shell.write_text(f"""set -eu
d={work}
mkdir "$d"
trap 'rm -rf -- "$d"' EXIT
cd "$d"
tar -xzf '{linux_path(archive)}'
export QDRANT__SERVICE__HOST=127.0.0.1 QDRANT__SERVICE__HTTP_PORT=16333 QDRANT__SERVICE__GRPC_PORT=16334 QDRANT__STORAGE__STORAGE_PATH="$d/storage" QDRANT__TELEMETRY_DISABLED=true
timeout 100 ./qdrant &
pid=$!
echo "$pid" > "$d/pid"
wait "$pid"
""", encoding="utf-8", newline="\n")
        with (root / "server.log").open("w+b") as log:
            proc = subprocess.Popen([*wsl, "bash", linux_path(shell)], stdout=log, stderr=subprocess.STDOUT)
            try:
                for _ in range(40):
                    if proc.poll() is not None:
                        raise RuntimeError("Qdrant process exited")
                    try:
                        with urllib.request.urlopen("http://127.0.0.1:16333/readyz", timeout=1) as resp:
                            if resp.status == 200:
                                break
                    except OSError:
                        time.sleep(.5)
                else:
                    raise RuntimeError("Loopback server not ready")
                print("Qdrant server ready", flush=True)
                env = {**os.environ, "TEST_QDRANT_URL": "http://127.0.0.1:16333"}
                subprocess.run([sys.executable, "-m", "pytest",
                                "tests/integration/test_live_tenant_backend_matrix.py",
                                "-q", "--no-cov", "--tb=short", "--show-capture=no"],
                               env=env, timeout=60, check=True)
            finally:
                stop = root / "stop.sh"
                stop.write_text(f"""d={work}
if [ -f "$d/pid" ]; then
 p=$(cat "$d/pid")
 if [ "$(readlink /proc/$p/cwd 2>/dev/null)" = "$d" ]; then kill -TERM "$p" || true; fi
fi
""", encoding="utf-8", newline="\n")
                subprocess.run([*wsl, "bash", linux_path(stop)], timeout=10, check=False)
                try:
                    proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    proc.terminate()
                    proc.wait(timeout=5)
                log.seek(0)
                print(log.read().decode(errors="replace")[-2000:])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--distro", default="Ubuntu-22.04")
    run(parser.parse_args().distro)
