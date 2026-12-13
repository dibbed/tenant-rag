#!/usr/bin/env bash
# Independent historical locked environments; never serve traffic or open services.
set -euo pipefail
umask 077
: "${GITHUB_ACTIONS:?}" "${GITHUB_SHA:?}" "${RUNNER_TEMP:?}"
repo="$(git rev-parse --show-toplevel)"
test "$(git rev-parse HEAD)" = "$GITHUB_SHA"
work="$(mktemp -d "$RUNNER_TEMP/phase7-contract-XXXXXX")"
trap 'rm -rf -- "$work"' EXIT
report="$repo/verification-reports/phase7-contract"
mkdir -p "$report" "$work/run"
export CUDA_VISIBLE_DEVICES="" HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1
export TOKENIZERS_PARALLELISM=false ENABLE_REDIS=false REDIS_ENABLED=false
export TESTING=true ENVIRONMENT=development ALLOW_ANONYMOUS=false MULTI_TENANT_ENABLED=false
export VECTOR_DB=faiss PYTHON_DOTENV_DISABLED=1
unset PYTHONPATH UV_PROJECT_ENVIRONMENT TEST_DATABASE_URL TEST_REDIS_URL TEST_QDRANT_URL DATABASE_URL SECURITY_RATE_LIMIT_STORAGE_URL
export DATA_DIR="$work/run/data" STORE_PATH="$work/run/store" HF_HOME="$work/run/hf"
capture="$repo/scripts/verification/phase7/capture_api_cli_contract.py"
for version in 1.0.0 2.0.0b1 candidate; do
    case "$version" in
      1.0.0) sha=6ca0099601ba5cabd6c58e8a20a5bf781c0c2d84; digest=540adf22f008c81d32fb031de8a0b8ae5084dc99f918fc171ef81eaa2a45ac8f ;;
      2.0.0b1) sha=cc823f348ff36fea8a0f3bd2fdc1f32d2924812a; digest=301dcdd6db11b6bf2f7b7031ea938a3aa8b8c71bae9ffc753101ee3bd8caa7b9 ;;
      candidate) sha="$GITHUB_SHA"; digest="" ;;
    esac
    mkdir "$work/$version"
    git -C "$repo" archive "$sha" | tar -x -C "$work/$version"
    if [[ "$version" == candidate ]]; then
        uv sync --project "$work/$version" --frozen --no-dev --no-editable --python 3.12
        expected="$("$work/$version/.venv/bin/python" -I -c 'import importlib.metadata as m; print(m.version("tenant-rag"))')"
    else
        python - "$work" "$version" "$digest" <<'PY'
import hashlib, json, pathlib, sys, urllib.request
work, version, digest = sys.argv[1:]
with urllib.request.urlopen(f"https://pypi.org/pypi/tenant-rag/{version}/json", timeout=30) as response:
    metadata = json.load(response)
wheel = next(f for f in metadata["urls"] if f["filename"] == f"tenant_rag-{version}-py3-none-any.whl")
assert not wheel["yanked"]
with urllib.request.urlopen(wheel["url"], timeout=60) as response:
    raw = response.read()
assert len(raw) == wheel["size"]
assert hashlib.sha256(raw).hexdigest() == wheel["digests"]["sha256"] == digest
pathlib.Path(work, wheel["filename"]).write_bytes(raw)
PY
        uv sync --project "$work/$version" --frozen --no-dev --no-install-project --python 3.12
        uv pip install --python "$work/$version/.venv/bin/python" --no-deps "$work/tenant_rag-$version-py3-none-any.whl"
        expected="$version"
    fi
    uv pip check --python "$work/$version/.venv/bin/python"
    mkdir "$work/run/$version"
    (
        cd "$work/run/$version"
        "$work/$version/.venv/bin/python" -I "$capture" --version "$expected" --source-sha "$sha" --output "$report/$version"
    )
    # Avoid three simultaneous full dependency trees on a small runner.
    rm -rf -- "$work/$version"
done
python "$repo/scripts/verification/phase7/compare_api_cli_contract.py" "$report"
