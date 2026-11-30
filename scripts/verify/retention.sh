#!/usr/bin/env bash
# Retention as code (plan 006: compiled/lake/retention.json's days, applied by maintain) on ONE throwaway
# lake (prefix retention), with <release>'s own maintain code, docker/lake/maintain.py under its platform/,
# on a fixture table no product holds, at one day's retention; nothing of the live deploy:
#
#   bash scripts/verify/retention.sh <release dir>     # KEEP=1 keeps the scratch directory
#
# Claims, one PASS or FAIL line each (scripts/lib/retention_probe.py), a FAIL stops the run:
#   1 the fixture lake.retention_probe.fixture: three INSERTs by Spark on its own key, three snapshots
#   2 maintain.maintain at the real now, on the maintenance key, the fixture a product's one table at
#     one day: exit 0, none of its snapshots expired, each younger than the day
#   3 maintain.maintain two days on: its two old snapshots expired and the newest kept, main where it
#     was, every row there
#   4 that pass's run record, its detail maintain's result as the factory's record task writes it (as
#     svc.runs), names the fixture and its two expired snapshots
set -uo pipefail
# shellcheck source=scripts/lib/run-path-lib.sh
. "$(dirname "$0")/../lib/run-path-lib.sh"
rp_start retention "${1:-}" 4
rt() { bash "$L" py "$P" scripts/lib/retention_probe.py "$@"; }
spark() {  # spark <label> [args]: Python on stdin in the Spark container, in the release's docker/lake; output under $RP
  local label=$1; shift
  docker exec -i -w "/k2/releases/$ID/platform/docker/lake" "$SPARK" python3 - "$@" > "$RP/$label.out" 2> "$RP/$label.err"
  echo "$P: $label exit $?"
}

rp_lake
spark fixture <<'PY'
import json

import connector as C
import maintain as M
from spark_conf import lake_session

T = "lake.retention_probe.fixture"
spark = lake_session("retention-fixture", driver_memory="512m")  # Spark's own key: it writes warehouse k2
spark.sql("CREATE NAMESPACE IF NOT EXISTS lake.retention_probe")
spark.sql(f"CREATE TABLE {C.rel(T)} (id bigint) USING iceberg")
for i in range(3):  # one INSERT, one snapshot
    spark.sql(f"INSERT INTO {C.rel(T)} VALUES ({i})")
lake = M.MaintainLake(spark)
print(json.dumps({"snapshots": lake.snapshot_count(T), "rows": spark.sql(f"SELECT count(*) FROM {C.rel(T)}").collect()[0][0],
                  "main": lake.refs(T).get("main")}))
spark.stop()
PY
out=$(rt fixture 2>&1); claimed fixture "$out" $?
spark maintain <<'PY'
import json
from datetime import timedelta

import connector as C
import maintain as M
from spark_conf import lake_session

T = "lake.retention_probe.fixture"
pipeline = {"product": "retention.fixture", "build": {"outputs": [T]}}  # the fixture as a product's one table
retention = {M.retention_key(T): 1}  # retention.json's shape: one day
spark = lake_session("retention-maintain", key=M.PASS_KEYS["maintain"], catalogs=["lake"])
lake = M.MaintainLake(spark)

def state():
    return {"snapshots": lake.snapshot_count(T), "rows": spark.sql(f"SELECT count(*) FROM {C.rel(T)}").collect()[0][0],
            "main": lake.refs(T).get("main")}

out = {}
for name, at in (("young", C.now()), ("aged", C.now() + timedelta(days=2))):
    if name == "aged":  # Iceberg refuses an orphan cut-off under 24 hours old, which a clock set forward gives; expiry is the claim here
        lake.remove_orphans = lambda r, text: 0
    before = state()
    code, result = M.maintain(pipeline, retention, lake, None, at)
    out[name] = {"code": code, "result": result, "before": before, "after": state()}
spark.stop()
print(json.dumps(out, default=str))
PY
out=$(rt young 2>&1); claimed young "$out" $?
out=$(rt aged 2>&1); claimed aged "$out" $?
out=$(rt record 2>&1); claimed record "$out" $?
finish
