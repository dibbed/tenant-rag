#!/usr/bin/env bash
# Real PostgreSQL + FAISS recovery drill; disposable hosted runner only.
set -euo pipefail
umask 077
: "${GITHUB_ACTIONS:?}" "${GITHUB_SHA:?}" "${RUNNER_TEMP:?}" "${SNAPSHOT_PG_CONTAINER:?}"
repo="$(git rev-parse --show-toplevel)"
test "$(git rev-parse HEAD)" = "$GITHUB_SHA"
work="$(mktemp -d "$RUNNER_TEMP/phase7-recovery-XXXXXX")"
trap 'rm -rf -- "$work"' EXIT
report="$repo/verification-reports/phase7-recovery"
capacity="${PHASE7_RECOVERY_NEAR_CAP:-false}"
case "$capacity" in true|false) ;; *) echo "Invalid recovery capacity mode" >&2; exit 2 ;; esac
if [[ "$capacity" == true ]]; then
  # The CI runner is disposable. Reserve headroom for capture, encrypted
  # envelope, independent verification and two restored candidates.
  python - "$work" <<'PY'
import pathlib,shutil,sys
assert shutil.disk_usage(pathlib.Path(sys.argv[1])).free >= 12*1024**3, "Near-capacity drill needs 12 GiB free"
PY
fi
mkdir -p "$report" "$work/bin" "$work/source/data" "$work/source/داده" "$work/source/documents" "$work/staging" "$work/run"
python="$repo/.venv/bin/python"
export CUDA_VISIBLE_DEVICES="" HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 OMP_NUM_THREADS=2 MKL_NUM_THREADS=2 TOKENIZERS_PARALLELISM=false ENABLE_REDIS=false TESTING=true
unset PYTHONPATH TEST_DATABASE_URL TEST_REDIS_URL TEST_QDRANT_URL UV_PROJECT_ENVIRONMENT
export PGHOST=127.0.0.1 PGPORT=5432 PGUSER=postgres PGPASSWORD=postgres
# Actual PG17 tools inside the pinned service; stdin/stdout only. The wrapper
# does not modify the command arguments or use a different database.
for tool in pg_dump pg_restore; do
  cat > "$work/bin/$tool" <<EOF
#!/usr/bin/env bash
exec docker exec -i -e PGHOST -e PGPORT -e PGUSER -e PGPASSWORD -e PGSSLMODE "\$SNAPSHOT_PG_CONTAINER" $tool "\$@"
EOF
  chmod 700 "$work/bin/$tool"
done
export PATH="$work/bin:$PATH"
pg() { docker exec -i "$SNAPSHOT_PG_CONTAINER" "$@"; }
owner_password="$("$python" -c 'import secrets; print(secrets.token_hex(24))')"
app_password="$("$python" -c 'import secrets; print(secrets.token_hex(24))')"
printf '::add-mask::%s\n' "$owner_password" "$app_password"
pg psql -X -U postgres -d postgres -v ON_ERROR_STOP=1 -v owner_password="$owner_password" -v app_password="$app_password" <<'SQL'
CREATE ROLE upgrade_owner LOGIN PASSWORD :'owner_password' NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
CREATE ROLE upgrade_app LOGIN PASSWORD :'app_password' NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
GRANT SET ON PARAMETER "app.is_system_admin" TO upgrade_owner;
CREATE DATABASE snap_source OWNER upgrade_owner;
CREATE DATABASE snap_target OWNER upgrade_owner;
CREATE DATABASE snap_bad OWNER upgrade_owner;
CREATE DATABASE snap_partial OWNER upgrade_owner;
CREATE DATABASE snap_open OWNER upgrade_owner;
CREATE DATABASE snap_ready OWNER upgrade_owner;
CREATE DATABASE snap_tamper OWNER upgrade_owner;
REVOKE CONNECT ON DATABASE snap_target, snap_bad, snap_partial, snap_ready, snap_tamper FROM PUBLIC, upgrade_app;
SQL
owner_url() { printf 'postgresql+asyncpg://upgrade_owner:%s@127.0.0.1:5432/%s' "$owner_password" "$1"; }
app_url() { printf 'postgresql+asyncpg://upgrade_app:%s@127.0.0.1:5432/%s' "$app_password" "$1"; }
cd "$work/run"
export DATA_DIR="$work/source/data" STORE_PATH="$work/source/داده"
DATABASE_URL="$(owner_url snap_source)" "$python" - "$repo/migrations" <<'PY'
import pathlib,sys
import ragbot
from alembic import command
from alembic.config import Config
assert pathlib.Path(ragbot.__file__).resolve().is_relative_to(pathlib.Path(sys.prefix).resolve())
cfg=Config()
cfg.set_main_option("script_location",sys.argv[1])
command.upgrade(cfg,"head")
PY
pg psql -X -U postgres -d snap_source -v ON_ERROR_STOP=1 <<'SQL'
GRANT USAGE ON SCHEMA public TO upgrade_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO upgrade_app;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO upgrade_app;
GRANT EXECUTE ON FUNCTION public.lookup_api_key_auth(text) TO upgrade_app;
GRANT EXECUTE ON FUNCTION public.lookup_session_auth(text) TO upgrade_app;
GRANT EXECUTE ON FUNCTION public.list_tenant_ids_admin(boolean) TO upgrade_app;
GRANT EXECUTE ON FUNCTION public.deactivate_expired_api_keys_admin(timestamptz) TO upgrade_app;
GRANT EXECUTE ON FUNCTION public.delete_expired_sessions_admin(timestamptz) TO upgrade_app;
SQL
version="$("$python" -c 'import importlib.metadata; print(importlib.metadata.version("tenant-rag"))')"
fixture="$repo/scripts/verification/phase7/verify_upgrade_fixture.py"
DATABASE_URL="$(app_url snap_source)" "$python" "$fixture" --mode seed --version "$version" --root "$work/source" --private "$work/private.json" --report "$report/baseline.json"
printf 'alpha English\nسند فارسی\n' > "$work/source/documents/alpha.txt"
printf 'beta English\n' > "$work/source/documents/beta.txt"
printf 'stale derived cache should not be recovered\n' > "$work/source/data/stale-cache.json"
scale="$repo/scripts/verification/phase7/verify_recovery_scale.py"
DATABASE_URL="$(app_url snap_source)" "$python" "$scale" --mode seed --vector-root "$work/source/داده" --sources "$work/source/documents" --private "$work/scale-private.json" --report "$report/scale-baseline.json"
if [[ "$capacity" == true ]]; then
  # Preserve the source count and indexed fixture. Extend one synthetic
  # original-source file with deterministic sparse bytes for transport load;
  # this does not increase the number of embedded chunks or model dimensions.
  "$python" - "$work/source/documents/alpha.txt" <<'PY'
import pathlib,sys
from ragbot.security.snapshot_bundle import MAX_PAYLOAD,MAX_MANIFEST,CHUNK
path=pathlib.Path(sys.argv[1])
with path.open("r+b") as handle:
    handle.truncate(MAX_PAYLOAD-MAX_MANIFEST-CHUNK)
PY
fi


"$python" - "$work/key" <<'PY'
import os,pathlib,sys
p=pathlib.Path(sys.argv[1])
fd=os.open(p,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
with os.fdopen(fd,"wb") as f:f.write(os.urandom(32))
PY
common=(--confirm-quiesced --owner-role upgrade_owner --runtime-role upgrade_app
  --key-file "$work/key" --key-ref disposable-drill --revision "$GITHUB_SHA"
  --model fixture-fixed --model-revision synthetic-v1 --dimension 4 --staging "$work/staging")
capture=(--database snap_source --data-root "$work/source/data" --vector-root "$work/source/داده" --sources "$work/source/documents")
recover() { "$python" -m ragbot.security.maintenance_snapshot restore "${common[@]}" "$@"; }
# Verify refusal while an actual other process holds the API lock.
"$python" - "$work" <<'PY' &
import pathlib,sys,time
from ragbot.security.maintenance_snapshot import maintenance_fence
w=pathlib.Path(sys.argv[1])
with maintenance_fence(w/"source/data",w/"source/داده"):
 (w/"lock-ready").touch()
 deadline=time.monotonic()+60
 while not (w/"lock-release").exists():
  if time.monotonic()>deadline:raise RuntimeError("fixture lock timeout")
  time.sleep(0.05)
PY
lock_pid=$!
for i in $(seq 1 200); do test -f "$work/lock-ready" && break; sleep 0.1; done
test -f "$work/lock-ready"
if "$python" -m ragbot.security.maintenance_snapshot backup "${common[@]}" "${capture[@]}" --output "$work/locked.trag" > "$report/owner-refusal.json"; then
  touch "$work/lock-release"; wait "$lock_pid"; exit 1
fi
touch "$work/lock-release"; wait "$lock_pid"
test ! -e "$work/locked.trag"
# Capture before any restore. Original files and database must never change.
( cd "$work/source/داده"; find . -type f ! -name '.tenantrag-api-owner.lock' -print0 | sort -z | xargs -0 sha256sum ) > "$work/vector-before"
( cd "$work/source/documents"; find . -type f -print0 | sort -z | xargs -0 sha256sum ) > "$work/sources-before"
"$python" -m ragbot.security.maintenance_snapshot backup "${common[@]}" "${capture[@]}" --output "$work/snapshot.trag" > "$report/capture.json"
cat "$report/capture.json"
"$python" - "$report" "$capacity" <<'PY'
import json,pathlib,sys
from ragbot.security.snapshot_bundle import MAX_PAYLOAD
capture=json.loads((pathlib.Path(sys.argv[1])/"capture.json").read_text())
assert capture["bytes"]<=MAX_PAYLOAD
if sys.argv[2]=="true":
    assert capture["bytes"]>MAX_PAYLOAD*0.99
PY
sha256sum "$work/snapshot.trag" | cut -d' ' -f1 > "$report/envelope.sha256"
# Authenticate, compare source inventory to the actual live source, and retain
# only a sanitized manifest summary (no row data, secret values or raw backup).
"$python" - "$work" "$report" "$GITHUB_SHA" <<'PY'
import asyncio,json,pathlib,sys
from ragbot.security.maintenance_snapshot import Postgres
from ragbot.security.snapshot_bundle import open_snapshot,read_key
w,r,sha=pathlib.Path(sys.argv[1]),pathlib.Path(sys.argv[2]),sys.argv[3]
async def verify():
 with open_snapshot(w/"snapshot.trag",read_key(w/"key"),expected_revision=sha,work_dir=w/"staging") as (root,m):
  pg=Postgres("upgrade_owner","upgrade_app")
  conn=await pg.connect("snap_source")
  try:
   async with conn.transaction(isolation="repeatable_read"):
    actual=await pg.inventory(conn)
    assert actual=={k:v for k,v in m["database"].items() if k not in ("name","snapshot_point_utc","source_files")}
  finally:await conn.close()
  assert (root/"database.dump").read_bytes()[:5]==b"PGDMP"
  assert "sources/alpha.txt" in m["files"] and "sources/beta.txt" in m["files"]
  assert not any("stale-cache" in k for k in m["files"])
  (r/"manifest-summary.json").write_text(json.dumps({"format":m["format"],"generation":m["generation"],"schema_revision":m["schema_revision"],"source_revision":m["source_revision"],"scope":m["scope"],"tenant_count":len(m["database"]["tenants"]),"file_count":len(m["files"]),"vector_counts":{k:v["chunks"] for k,v in m["vectors"].items()},"files":m["files"],"snapshot_point_utc":m["database"]["snapshot_point_utc"]},indent=2)+"\n")
asyncio.run(verify())
PY
promote() { "$python" -m ragbot.security.maintenance_snapshot activate "${common[@]}" --confirm-verified-drill "$@"; }
if [[ "$capacity" == false ]]; then
# Negative restore must not create even the destination root or touch the DB.
"$python" - "$work" <<'PY'
import pathlib,sys
w=pathlib.Path(sys.argv[1])
raw=bytearray((w/"snapshot.trag").read_bytes());raw[50]^=1
(w/"corrupt.trag").write_bytes(raw)
PY
if recover --database snap_bad --input "$work/corrupt.trag" --destination "$work/corrupt-target" > "$report/corrupt-refusal.json"; then exit 1; fi
test ! -e "$work/corrupt-target"
test "$(pg psql -X -U postgres -d snap_bad -Atc "SELECT count(*) FROM pg_class WHERE relnamespace='public'::regnamespace")" = 0
if recover --database snap_source --input "$work/snapshot.trag" --destination "$work/same-db-target" > "$report/same-db-refusal.json"; then exit 1; fi
test ! -e "$work/same-db-target"
"$python" "$repo/scripts/verification/phase7/verify_recovery_faults.py" "$work" "$report" "$GITHUB_SHA"
recover --database snap_tamper --input "$work/snapshot.trag" --destination "$work/tampered-stage" > "$report/tamper-stage.json"
printf 'changed' >> "$work/tampered-stage/sources/alpha.txt"
if promote --database snap_tamper --input "$work/snapshot.trag" --destination "$work/tampered-stage" > "$report/activation-tamper-refusal.json"; then exit 1; fi
test -f "$work/tampered-stage/.tenantrag-recovery-pending"
test -f "$work/tampered-stage/vectors/.tenantrag-recovery-pending"
test "$(pg psql -X -U postgres -d postgres -Atc "SELECT has_database_privilege('upgrade_app','snap_tamper','CONNECT')")" = f

fi

# Actual restore to a fresh DB and fresh filesystem; no role or schema edits
# after restore may conceal ACL loss. The offline canary below intentionally
# performs mutations on this disposable candidate; it is not promoted live.
started="$("$python" -c 'import time;print(time.monotonic())')"
recover --database snap_target --input "$work/snapshot.trag" --destination "$work/restored" > "$report/restore.json"
cat "$report/restore.json"
test -f "$work/restored/.tenantrag-recovery-pending"
test -f "$work/restored/vectors/.tenantrag-recovery-pending"
test ! -e "$work/restored/stale-cache.json"
cmp "$work/source/documents/alpha.txt" "$work/restored/sources/alpha.txt"
cmp "$work/source/documents/beta.txt" "$work/restored/sources/beta.txt"
if [[ "$capacity" == false ]]; then
  if recover --database snap_target --input "$work/snapshot.trag" --destination "$work/restored" > "$report/existing-target-refusal.json"; then exit 1; fi
fi
# Only the disposable offline canary gets runtime CONNECT after staged verification.
pg psql -X -U postgres -d postgres -v ON_ERROR_STOP=1 -c 'GRANT CONNECT ON DATABASE snap_target TO upgrade_app'
DATABASE_URL="$(app_url snap_target)" DATA_DIR="$work/restored" STORE_PATH="$work/restored/vectors" "$python" "$fixture" --mode verify --version "$version" --root "$work/restored" --vector-root "$work/restored/vectors" --private "$work/private.json" --report "$report/canary.json"
DATABASE_URL="$(app_url snap_target)" DATA_DIR="$work/restored" STORE_PATH="$work/restored/vectors" "$python" "$scale" --mode verify --vector-root "$work/restored/vectors" --sources "$work/restored/sources" --private "$work/scale-private.json" --report "$report/scale-canary.json"
offline_finished="$("$python" -c 'import time;print(time.monotonic())')"
# A different, untouched restored candidate is activated only after the
# independent offline mutation/credential canary passed.
recover --database snap_ready --input "$work/snapshot.trag" --destination "$work/ready" > "$report/ready-stage.json"
if [[ "$capacity" == false ]]; then
  if "$python" -m ragbot.security.maintenance_snapshot activate "${common[@]}" --database snap_ready --input "$work/snapshot.trag" --destination "$work/ready" > "$report/activation-attestation-refusal.json"; then exit 1; fi
fi
promote --database snap_ready --input "$work/snapshot.trag" --destination "$work/ready" > "$report/activation.json"
test ! -e "$work/ready/.tenantrag-recovery-pending"
test ! -e "$work/ready/vectors/.tenantrag-recovery-pending"
test "$(pg psql -X -U postgres -d postgres -Atc "SELECT has_database_privilege('upgrade_app','snap_ready','CONNECT')")" = t
DATABASE_URL="$(app_url snap_ready)" DATA_DIR="$work/ready" STORE_PATH="$work/ready/vectors" "$python" "$repo/scripts/verification/phase7/verify_recovery_http.py" "$work/ready" "$work/private.json" "$work/scale-private.json" "$report/http-readiness.json"
"$python" - "$report" "$started" "$GITHUB_SHA" "$offline_finished" "$capacity" <<'PY'
import json,pathlib,sys,time
p=pathlib.Path(sys.argv[1]);elapsed=time.monotonic()-float(sys.argv[2]);offline=float(sys.argv[4])-float(sys.argv[2])
assert elapsed<=900
assert json.loads((p/"canary.json").read_text())["service_checks"]["status"]=="pass"
assert json.loads((p/"scale-canary.json").read_text())==json.loads((p/"scale-baseline.json").read_text())
m=json.loads((p/"manifest-summary.json").read_text())
assert m["tenant_count"]==10 and sum(m["vector_counts"].values())==2000
assert json.loads((p/"restore.json").read_text())["runtime_connect"]=="disabled"
if sys.argv[5]=="false":
    assert json.loads((p/"negative-drill.json").read_text())["status"]=="pass"
assert json.loads((p/"activation.json").read_text())["status"]=="activated-awaiting-service-check"
assert json.loads((p/"http-readiness.json").read_text())["status"]=="pass"
assert len(json.loads((p/"http-readiness.json").read_text())["tenant_http_queries"])==10
(p/"recovery-drill.json").write_text(json.dumps({"status":"pass","source_sha":sys.argv[3],"drill_seconds_including_offline_auth_retrieval_mutation":offline,"ready_seconds_including_fresh_activation_and_asgi_canaries":elapsed,"limit_seconds":900,"scope":"10 synthetic tenants, 1000 source IDs, 2000 chunks; offline clone plus fresh activated ASGI lifecycle and HTTP canaries, deterministic models","postgres":"17","actual_pg_dump_restore":True,"near_cap":sys.argv[5]=="true","encrypted_bytes":json.loads((p/"capture.json").read_text())["bytes"],"source_padding":"synthetic original-source sparse bytes" if sys.argv[5]=="true" else None},indent=2)+"\n")
PY
( cd "$work/source/داده"; sha256sum --check "$work/vector-before" )
( cd "$work/source/documents"; sha256sum --check "$work/sources-before" )
test "$(sha256sum "$work/snapshot.trag" | cut -d' ' -f1)" = "$(cat "$report/envelope.sha256")"
"$python" - "$work" "$report" "$GITHUB_SHA" <<'PY'
import asyncio,json,pathlib,sys
from ragbot.security.maintenance_snapshot import Postgres
from ragbot.security.snapshot_bundle import open_snapshot,read_key
w,r,sha=pathlib.Path(sys.argv[1]),pathlib.Path(sys.argv[2]),sys.argv[3]
async def verify():
 with open_snapshot(w/"snapshot.trag",read_key(w/"key"),expected_revision=sha,work_dir=w/"staging") as (_,m):
  pg=Postgres("upgrade_owner","upgrade_app")
  conn=await pg.connect("snap_source")
  try:
   async with conn.transaction(isolation="repeatable_read"):
    assert await pg.inventory(conn)=={k:v for k,v in m["database"].items() if k not in ("name","snapshot_point_utc","source_files")}
  finally:await conn.close()
asyncio.run(verify())
(p:=r/"source-preservation.json").write_text(json.dumps({"status":"pass","original_database_rows_catalog_unchanged":True,"original_vectors_sources_envelope_unchanged":True},indent=2)+"\n")
PY
