#!/usr/bin/env bash
# Disposable GitHub Actions runner and dedicated service container only.
set -euo pipefail
umask 077
: "${GITHUB_ACTIONS:?}" "${PG_CONTAINER:?}" "${LEGACY_VERSION:?}" "${GITHUB_SHA:?}" "${RUNNER_TEMP:?}"
case "$LEGACY_VERSION" in
  1.0.0) old_sha=6ca0099601ba5cabd6c58e8a20a5bf781c0c2d84; wheel_sha=540adf22f008c81d32fb031de8a0b8ae5084dc99f918fc171ef81eaa2a45ac8f ;;
  2.0.0b1) old_sha=cc823f348ff36fea8a0f3bd2fdc1f32d2924812a; wheel_sha=301dcdd6db11b6bf2f7b7031ea938a3aa8b8c71bae9ffc753101ee3bd8caa7b9 ;;
  *) exit 2 ;;
esac
repo="$(git rev-parse --show-toplevel)"
test "$(git rev-parse HEAD)" = "$GITHUB_SHA"
work="$(mktemp -d "$RUNNER_TEMP/phase7-upgrade-XXXXXX")"
trap 'rm -rf -- "$work"' EXIT
report="$repo/verification-reports/phase7-upgrade"
mkdir -p "$report" "$work/legacy" "$work/candidate" "$work/run"
export CUDA_VISIBLE_DEVICES="" HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 OMP_NUM_THREADS=2 TOKENIZERS_PARALLELISM=false ENABLE_REDIS=false TESTING=true
unset PYTHONPATH UV_PROJECT_ENVIRONMENT TEST_DATABASE_URL TEST_REDIS_URL TEST_QDRANT_URL
git -C "$repo" archive "$old_sha" | tar -x -C "$work/legacy"
git -C "$repo" archive "$GITHUB_SHA" | tar -x -C "$work/candidate"
python - "$work" "$LEGACY_VERSION" "$wheel_sha" "$report" <<'PY'
import hashlib, json, pathlib, sys, urllib.request
work, version, expected, report = sys.argv[1:]
data = json.load(urllib.request.urlopen(f"https://pypi.org/pypi/tenant-rag/{version}/json", timeout=30))
wheel = next(f for f in data["urls"] if f["filename"] == f"tenant_rag-{version}-py3-none-any.whl")
raw = urllib.request.urlopen(wheel["url"], timeout=60).read()
assert hashlib.sha256(raw).hexdigest() == wheel["digests"]["sha256"] == expected
assert len(raw) == wheel["size"]
pathlib.Path(work, wheel["filename"]).write_bytes(raw)
pathlib.Path(report, "distribution.json").write_text(json.dumps({"version":version,"sha256":expected,"size":len(raw),"url":wheel["url"]},indent=2)+"\n")
PY
# Independently installed locked environments; no historical package serves real traffic.
uv sync --project "$work/legacy" --frozen --no-dev --no-install-project --python 3.12
uv pip install --python "$work/legacy/.venv/bin/python" --no-deps "$work/tenant_rag-$LEGACY_VERSION-py3-none-any.whl"
uv pip check --python "$work/legacy/.venv/bin/python"
uv sync --project "$work/candidate" --frozen --no-dev --no-editable --python 3.12
uv pip check --python "$work/candidate/.venv/bin/python"
old="$work/legacy/.venv/bin/python"
new="$work/candidate/.venv/bin/python"
candidate_version="$("$new" -c 'import importlib.metadata; print(importlib.metadata.version("tenant-rag"))')"
pg() { docker exec -i "$PG_CONTAINER" "$@"; }
owner_password="$(python -c 'import secrets; print(secrets.token_hex(24))')"
app_password="$(python -c 'import secrets; print(secrets.token_hex(24))')"
printf '::add-mask::%s\n' "$owner_password" "$app_password"
pg psql -X -U postgres -d postgres -v ON_ERROR_STOP=1 -v owner_password="$owner_password" -v app_password="$app_password" <<'SQL'
CREATE ROLE upgrade_owner LOGIN PASSWORD :'owner_password' NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
CREATE ROLE upgrade_app LOGIN PASSWORD :'app_password' NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
-- PostgreSQL requires this explicit privilege to bind a custom GUC to a function.
GRANT SET ON PARAMETER "app.is_system_admin" TO upgrade_owner;
CREATE DATABASE phase7_source OWNER upgrade_owner;
CREATE DATABASE phase7_target OWNER upgrade_owner;
CREATE DATABASE phase7_fresh OWNER upgrade_owner;
CREATE DATABASE phase7_future OWNER upgrade_owner;
SQL
owner_url() { printf 'postgresql+asyncpg://upgrade_owner:%s@127.0.0.1:5432/%s' "$owner_password" "$1"; }
app_url() { printf 'postgresql+asyncpg://upgrade_app:%s@127.0.0.1:5432/%s' "$app_password" "$1"; }
upgrade() {
  DATABASE_URL="$(owner_url "$3")" "$1" - "$2/migrations" <<'PY'
import pathlib, sys
import ragbot
from alembic import command
from alembic.config import Config
assert pathlib.Path(ragbot.__file__).resolve().is_relative_to(pathlib.Path(sys.prefix).resolve())
cfg = Config()
cfg.set_main_option("script_location",sys.argv[1])
command.upgrade(cfg,"head")
PY
}
grant_runtime() {
  pg psql -X -U postgres -d "$1" -v ON_ERROR_STOP=1 <<'SQL'
GRANT USAGE ON SCHEMA public TO upgrade_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO upgrade_app;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO upgrade_app;
GRANT EXECUTE ON FUNCTION public.lookup_api_key_auth(text) TO upgrade_app;
GRANT EXECUTE ON FUNCTION public.lookup_session_auth(text) TO upgrade_app;
GRANT EXECUTE ON FUNCTION public.list_tenant_ids_admin(boolean) TO upgrade_app;
GRANT EXECUTE ON FUNCTION public.deactivate_expired_api_keys_admin(timestamptz) TO upgrade_app;
GRANT EXECUTE ON FUNCTION public.delete_expired_sessions_admin(timestamptz) TO upgrade_app;
SQL
}
cd "$work/run"
export DATA_DIR="$work/run/data" STORE_PATH="$work/run/store"
fixture="$repo/scripts/verification/phase7/verify_upgrade_fixture.py"
catalog() {
  pg psql -X -U postgres -d "$1" -At -v ON_ERROR_STOP=1 <<'SQL'
SELECT 'constraint', c.relname, k.conname, k.contype, k.convalidated, pg_get_constraintdef(k.oid)
FROM pg_constraint k JOIN pg_class c ON c.oid=k.conrelid
WHERE c.relnamespace='public'::regnamespace AND c.relname IN
('tenants','tenant_users','tenant_api_keys','tenant_quotas','tenant_usage','tenant_audit_logs','tenant_sessions')
ORDER BY c.relname,k.conname;
SELECT 'index', t.relname, i.relname, x.indisvalid, x.indisready, pg_get_indexdef(x.indexrelid)
FROM pg_index x JOIN pg_class t ON t.oid=x.indrelid JOIN pg_class i ON i.oid=x.indexrelid
WHERE t.relnamespace='public'::regnamespace AND t.relname IN
('tenants','tenant_users','tenant_api_keys','tenant_quotas','tenant_usage','tenant_audit_logs','tenant_sessions')
ORDER BY t.relname,i.relname;
SQL
}
upgrade "$old" "$work/legacy" phase7_source
grant_runtime phase7_source
catalog phase7_source > "$report/source-catalog.txt"
python - "$report/source-catalog.txt" <<'PY'
import collections,pathlib,sys
rows=[line.split("|") for line in pathlib.Path(sys.argv[1]).read_text().splitlines()]
constraints=[r for r in rows if r[0]=="constraint"]
indexes=[r for r in rows if r[0]=="index"]
assert collections.Counter(r[3] for r in constraints)=={"p":7,"f":8,"c":14,"u":3}
assert len(indexes)==16 and all(r[3:5]==["t","t"] for r in indexes)
assert all(r[4]=="t" for r in constraints)
PY
DATABASE_URL="$(app_url phase7_source)" "$old" "$fixture" --mode seed --version "$LEGACY_VERSION" --root "$work/original" --private "$work/private.json" --report "$report/baseline.json"
# Quiesced source; old process exited. Never overwrite source.
db_digest() {
  pg psql -X -U postgres -d "$1" -At -v ON_ERROR_STOP=1 <<'SQL' | sha256sum | cut -d' ' -f1
SELECT 'tenants', to_jsonb(t) FROM tenants t ORDER BY to_jsonb(t)::text;
SELECT 'tenant_users', to_jsonb(t) FROM tenant_users t ORDER BY to_jsonb(t)::text;
SELECT 'tenant_api_keys', to_jsonb(t) FROM tenant_api_keys t ORDER BY to_jsonb(t)::text;
SELECT 'tenant_quotas', to_jsonb(t) FROM tenant_quotas t ORDER BY to_jsonb(t)::text;
SELECT 'tenant_usage', to_jsonb(t) FROM tenant_usage t ORDER BY to_jsonb(t)::text;
SELECT 'tenant_audit_logs', to_jsonb(t) FROM tenant_audit_logs t ORDER BY to_jsonb(t)::text;
SELECT 'tenant_sessions', to_jsonb(t) FROM tenant_sessions t ORDER BY to_jsonb(t)::text;
SQL
}
source_db_digest="$(db_digest phase7_source)"

pg pg_dump -U postgres -Fc phase7_source > "$work/pre-upgrade.dump"
sha256sum "$work/pre-upgrade.dump" | cut -d' ' -f1 > "$report/database-dump.sha256"
pg pg_restore -U postgres --role=upgrade_owner --no-owner --exit-on-error --single-transaction -d phase7_target < "$work/pre-upgrade.dump"
test "$(db_digest phase7_target)" = "$source_db_digest"
cp -a "$work/original" "$work/migrated"
DATABASE_URL="$(app_url phase7_target)" "$new" "$fixture" --mode interrupt --version "$candidate_version" --root "$work/original" --private "$work/interruption" --report "$report/interruption.json"

( cd "$work/original"; find . -type f -print0 | sort -z | xargs -0 sha256sum ) > "$work/source-before.sha256"
upgrade "$new" "$work/candidate" phase7_target
upgrade "$new" "$work/candidate" phase7_target
grant_runtime phase7_target
catalog phase7_target > "$report/target-catalog.txt"
cmp "$report/source-catalog.txt" "$report/target-catalog.txt"
DATABASE_URL="$(app_url phase7_target)" "$new" "$fixture" --mode verify --version "$candidate_version" --root "$work/migrated" --private "$work/private.json" --report "$report/target.json"
( cd "$work/original"; sha256sum --check "$work/source-before.sha256" )
test "$(db_digest phase7_source)" = "$source_db_digest"
printf '%s\n' "$source_db_digest" > "$report/source-row-digest.sha256"
upgrade "$new" "$work/candidate" phase7_fresh
grant_runtime phase7_fresh
catalog phase7_fresh > "$report/fresh-catalog.txt"
cmp "$report/source-catalog.txt" "$report/fresh-catalog.txt"
DATABASE_URL="$(app_url phase7_fresh)" "$new" "$fixture" --mode fresh --version "$candidate_version" --root "$work/fresh" --private "$work/unused" --report "$report/fresh.json"
upgrade "$new" "$work/candidate" phase7_future
pg psql -X -U postgres -d phase7_future -v ON_ERROR_STOP=1 -c "UPDATE alembic_version SET version_num='phase7_unknown_future'"
if upgrade "$new" "$work/candidate" phase7_future; then
  echo "unexpected acceptance of unknown revision" >&2; exit 1
fi
test "$(pg psql -X -U postgres -d phase7_future -Atc 'SELECT version_num FROM alembic_version')" = phase7_unknown_future
for db in phase7_source phase7_target phase7_fresh; do
  test "$(pg psql -X -U postgres -d "$db" -Atc 'SELECT version_num FROM alembic_version')" = phase5_0005
done
python - "$report" "$GITHUB_SHA" "$old_sha" "$LEGACY_VERSION" "$candidate_version" <<'PY'
import json,pathlib,sys
report,sha,old_sha,old,new=sys.argv[1:]
p=pathlib.Path(report)
assert all(json.loads((p/f"{n}.json").read_text())["status"]=="pass" for n in ("baseline","target","fresh","interruption"))
assert json.loads((p/"baseline.json").read_text())["defaults"] == json.loads((p/"target.json").read_text())["defaults"] == json.loads((p/"fresh.json").read_text())["defaults"]
(p/"verification.json").write_text(json.dumps({"status":"pass","source_sha":sha,"legacy_source_sha":old_sha,"legacy_version":old,"candidate_version":new,"schema_head":"phase5_0005","original_vector_hashes_unchanged":True,"original_db_rows_unchanged":True,"restored_db_rows_equal_before_candidate":True,"repeat_upgrade":"pass","catalog_constraints":32,"catalog_indexes":16,"catalog_exact_match":True,"interruption_and_fresh_copy_retry":"pass","unknown_future_revision":"refused","runtime_role":"non-owner NOBYPASSRLS","scope":"isolated public-wheel upgrade and PostgreSQL clone, synthetic application tenant/auth and FAISS library data; crash/restore acceptance separate"},indent=2)+"\n")
PY
