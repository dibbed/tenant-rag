#!/usr/bin/env bash
# Dedicated synthetic PostgreSQL/FAISS service process-kill lane.
set -euo pipefail
umask 077
: "${GITHUB_ACTIONS:?}" "${GITHUB_SHA:?}" "${RUNNER_TEMP:?}" "${CRASH_PG_CONTAINER:?}"
test "$GITHUB_ACTIONS" = true
repo="$(git rev-parse --show-toplevel)"
test "$(git rev-parse HEAD)" = "$GITHUB_SHA"
work="$(mktemp -d "$RUNNER_TEMP/phase7-crash-XXXXXX")"
trap 'rm -rf -- "$work"' EXIT
report="$repo/verification-reports/phase7-crash"
mkdir -p "$report" "$work/cases" "$work/run" "$work/bin"
python="$repo/.venv/bin/python"
export CUDA_VISIBLE_DEVICES="" HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 OMP_NUM_THREADS=2 MKL_NUM_THREADS=2 TOKENIZERS_PARALLELISM=false ENABLE_REDIS=false TESTING=true
unset PYTHONPATH TEST_DATABASE_URL TEST_REDIS_URL TEST_QDRANT_URL UV_PROJECT_ENVIRONMENT
export PGHOST=127.0.0.1 PGPORT=5432 PGUSER=postgres PGPASSWORD=postgres
for tool in pg_dump pg_restore; do
  cat > "$work/bin/$tool" <<EOF
#!/usr/bin/env bash
exec docker exec -i -e PGHOST -e PGPORT -e PGUSER -e PGPASSWORD -e PGSSLMODE "\$CRASH_PG_CONTAINER" $tool "\$@"
EOF
  chmod 700 "$work/bin/$tool"
done
export PATH="$work/bin:$PATH"
pg() { docker exec -i "$CRASH_PG_CONTAINER" "$@"; }
owner_password="$("$python" -c 'import secrets; print(secrets.token_hex(24))')"
app_password="$("$python" -c 'import secrets; print(secrets.token_hex(24))')"
printf '::add-mask::%s\n' "$owner_password" "$app_password"
pg psql -X -U postgres -d postgres -v ON_ERROR_STOP=1 -v owner_password="$owner_password" -v app_password="$app_password" <<'SQL'
CREATE ROLE crash_owner LOGIN PASSWORD :'owner_password' NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
CREATE ROLE crash_app LOGIN PASSWORD :'app_password' NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
GRANT SET ON PARAMETER "app.is_system_admin" TO crash_owner;
CREATE DATABASE phase7_crash OWNER crash_owner;
SQL
cd "$work/run"
export DATA_DIR="$work/run/data" STORE_PATH="$work/run/store"
DATABASE_URL="postgresql+asyncpg://crash_owner:$owner_password@127.0.0.1:5432/phase7_crash" "$python" - "$repo/migrations" <<'PY'
import pathlib,sys
import ragbot
from alembic import command
from alembic.config import Config
assert pathlib.Path(ragbot.__file__).resolve().is_relative_to(pathlib.Path(sys.prefix).resolve())
cfg=Config()
cfg.set_main_option("script_location",sys.argv[1])
command.upgrade(cfg,"head")
PY
pg psql -X -U postgres -d phase7_crash -v ON_ERROR_STOP=1 <<'SQL'
GRANT USAGE ON SCHEMA public TO crash_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO crash_app;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO crash_app;
GRANT EXECUTE ON FUNCTION public.lookup_api_key_auth(text) TO crash_app;
GRANT EXECUTE ON FUNCTION public.lookup_session_auth(text) TO crash_app;
GRANT EXECUTE ON FUNCTION public.list_tenant_ids_admin(boolean) TO crash_app;
GRANT EXECUTE ON FUNCTION public.deactivate_expired_api_keys_admin(timestamptz) TO crash_app;
GRANT EXECUTE ON FUNCTION public.delete_expired_sessions_admin(timestamptz) TO crash_app;
SQL
pg psql -X -U postgres -d phase7_crash -At -v ON_ERROR_STOP=1 <<'SQL' > "$report/durability.tsv"
SELECT name,setting FROM pg_settings WHERE name IN ('server_version','fsync','synchronous_commit','full_page_writes') ORDER BY name;
SQL
"$python" - "$report/durability.tsv" <<'PY'
import pathlib,sys
s=dict(line.split("|",1) for line in pathlib.Path(sys.argv[1]).read_text().splitlines())
assert s["server_version"].startswith("17.")
assert all(s[k]=="on" for k in ("fsync","synchronous_commit","full_page_writes"))
PY
pg psql -X -U postgres -d postgres -v ON_ERROR_STOP=1 -c 'CREATE DATABASE phase7_crash_template WITH TEMPLATE phase7_crash OWNER crash_owner'
export DATABASE_URL="postgresql+asyncpg://crash_app:$app_password@127.0.0.1:5432/phase7_crash"
"$python" "$repo/scripts/verification/phase7/verify_mutation_crashes.py" "$work/cases" "$report/crash-report.json"

"$python" "$repo/scripts/verification/phase7/verify_pending_reconciliation.py" "$work/reconciliation" "$report/reconciliation-report.json"
