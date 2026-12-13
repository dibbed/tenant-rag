#!/usr/bin/env bash
# Dedicated CI service only. Never run against an operator database.
set -euo pipefail
umask 077
: "${GITHUB_ACTIONS:?}" "${GITHUB_SHA:?}" "${PG_CONTAINER:?}" "${RUNNER_TEMP:?}"
test "$GITHUB_ACTIONS" = true
repo="$(git rev-parse --show-toplevel)"
test "$(git rev-parse HEAD)" = "$GITHUB_SHA"
work="$(mktemp -d "$RUNNER_TEMP/phase7-authority-XXXXXX")"
trap 'rm -rf -- "$work"' EXIT
report="$repo/verification-reports/phase7-authority"
mkdir -p "$report" "$work/run"
python="$repo/.venv/bin/python"
export TESTING=true ENVIRONMENT=production ALLOW_ANONYMOUS=false MULTI_TENANT_ENABLED=true
export ENABLE_REDIS=false REDIS_ENABLED=false VECTOR_DB=faiss LOG_LEVEL=WARNING
export SECURITY_RATE_LIMIT_REQUESTS=1000 HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1
export CUDA_VISIBLE_DEVICES="" PYTHON_DOTENV_DISABLED=1
export DATA_DIR="$work/run/data" STORE_PATH="$work/run/store"
unset PYTHONPATH TEST_DATABASE_URL TEST_REDIS_URL TEST_QDRANT_URL SECURITY_RATE_LIMIT_STORAGE_URL
pg() { docker exec -i "$PG_CONTAINER" "$@"; }
migrator_password="$("$python" -c 'import secrets; print(secrets.token_hex(24))')"
app_password="$("$python" -c 'import secrets; print(secrets.token_hex(24))')"
printf '::add-mask::%s\n' "$migrator_password" "$app_password"
pg psql -X -U postgres -d postgres -v ON_ERROR_STOP=1 -v migrator_password="$migrator_password" -v app_password="$app_password" <<'SQL'
CREATE ROLE authority_owner NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
CREATE ROLE authority_migrator LOGIN PASSWORD :'migrator_password' NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOBYPASSRLS;
CREATE ROLE authority_app LOGIN PASSWORD :'app_password' NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOBYPASSRLS;
GRANT authority_owner TO authority_migrator WITH INHERIT FALSE, SET TRUE;
GRANT SET ON PARAMETER "app.is_system_admin" TO authority_owner;
CREATE DATABASE phase7_authority OWNER authority_owner;
ALTER ROLE authority_migrator IN DATABASE phase7_authority SET role = 'authority_owner';
CREATE DATABASE phase7_regression OWNER postgres;
SQL
login="$(pg env PGPASSWORD="$migrator_password" psql -X -h 127.0.0.1 -U authority_migrator -d phase7_authority -At -c "SELECT current_user||':'||session_user")"
test "$login" = authority_owner:authority_migrator
cd "$work/run"
export DATABASE_URL="postgresql+asyncpg://authority_migrator:$migrator_password@127.0.0.1:5432/phase7_authority"
"$python" -I - "$repo/migrations" <<'PY'
import sys
from alembic import command
from alembic.config import Config
cfg = Config()
cfg.set_main_option("script_location", sys.argv[1])
command.upgrade(cfg, "head")
PY
pg psql -X -U postgres -d phase7_authority -v ON_ERROR_STOP=1 <<'SQL'
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO authority_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO authority_app;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO authority_app;
GRANT EXECUTE ON FUNCTION public.lookup_api_key_auth(text) TO authority_app;
GRANT EXECUTE ON FUNCTION public.lookup_session_auth(text) TO authority_app;
GRANT EXECUTE ON FUNCTION public.list_tenant_ids_admin(boolean) TO authority_app;
GRANT EXECUTE ON FUNCTION public.deactivate_expired_api_keys_admin(timestamptz) TO authority_app;
GRANT EXECUTE ON FUNCTION public.delete_expired_sessions_admin(timestamptz) TO authority_app;
SQL
export DATABASE_URL="postgresql+asyncpg://authority_app:$app_password@127.0.0.1:5432/phase7_authority"
"$python" -I "$repo/scripts/verification/phase7/verify_postgres_authority.py" --output "$report/authority.json"
# The older 23-test suite uses a superuser harness plus SET LOCAL ROLE.
# Run it on a separate disposable database; it complements, not replaces,
# the actual non-owner login-role proof above.
export DATABASE_URL="postgresql+asyncpg://postgres:postgres@127.0.0.1:5432/phase7_regression"
export TEST_DATABASE_URL="$DATABASE_URL"
"$python" -I - "$repo/migrations" <<'PY'
import sys
from alembic import command
from alembic.config import Config
cfg = Config()
cfg.set_main_option("script_location", sys.argv[1])
command.upgrade(cfg, "head")
PY
cd "$repo"
set +e
"$python" -m pytest -q --no-cov --tb=short tests/postgres/test_phase5_postgres.py --junitxml="$work/postgres.xml"
status=$?
set -e
"$python" - "$work/postgres.xml" "$report/regression.json" "$status" <<'PY'
import json, os, pathlib, sys, xml.etree.ElementTree as ET
source, target, status = sys.argv[1:]
suite=next(ET.parse(source).getroot().iter("testsuite"))
counts={key:int(suite.attrib[key]) for key in ("tests","failures","errors","skipped")}
passed=int(status)==0 and counts=={"tests":23,"failures":0,"errors":0,"skipped":0}
pathlib.Path(target).write_text(json.dumps({"status":"pass" if passed else "fail","source_sha":os.environ["GITHUB_SHA"],"counts":counts},indent=2)+"\n")
assert passed, "PostgreSQL regression incomplete or failed"
PY
