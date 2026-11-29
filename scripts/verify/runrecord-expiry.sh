#!/usr/bin/env bash
# The run records' expiry (2026-11-29: unexpired, their snapshot list took Lakekeeper to its memory
# limit) on ONE throwaway lake (prefix rr-expiry), with <release>'s own code, every task in the shape
# docker/airflow/dags/factory.py gives it (scripts/lib/run-path-lib.sh):
#
#   bash scripts/verify/runrecord-expiry.sh <release dir>     # KEEP=1 keeps the scratch directory
#
# Claims, one PASS or FAIL line each (scripts/lib/runrecord_expiry_probe.py), a FAIL stops the run:
#   1 60 run-record rows as svc.runs and 4 holds rows as svc.operator, one INSERT each, as every run
#     and every hold writes them: one snapshot each, beside the empty one Trino's CREATE TABLE commits
#   2 maintain.py as the factory runs it for governance.quality-results (its argv, the maintenance
#     key) exits 0 with both tables in its pass and expires none of their snapshots: each is younger
#     than maintain.IN_FLIGHT
#   3 maintain's expiry (maintain.expire_snapshots over the release's pipeline.json and retention.json,
#     the maintenance key) two hours on: each table down to its newest snapshot, main where it was,
#     every row still there, read through Spark and through Trino
#   4 a following row as svc.runs records and reads back
set -uo pipefail
# shellcheck source=scripts/lib/run-path-lib.sh
. "$(dirname "$0")/../lib/run-path-lib.sh"
rp_start rr-expiry "${1:-}" 4
QR=governance.quality-results
rr() { bash "$L" py "$P" scripts/lib/runrecord_expiry_probe.py "$@"; }

rp_lake
out=$(rr write 60 2>&1); claimed write "$out" $?
TP=$QR task "$ID" rr-1 maintain
out=$(rr maintain rr-1 2>&1); claimed maintain "$out" $?
docker exec -i -w "/k2/releases/$ID/platform/docker/lake" "$SPARK" python3 - "$ID" > "$RP/expire.out" 2> "$RP/expire.err" <<'PY'
import json, sys
from datetime import timedelta

import connector as C
import maintain as M
from spark_conf import lake_session

root = f"/k2/releases/{sys.argv[1]}/compiled"
p = json.load(open(f"{root}/products/governance.quality-results/pipeline.json"))
retention = json.load(open(f"{root}/lake/retention.json"))
spark = lake_session("rr-expiry", key=M.PASS_KEYS["maintain"], catalogs=["governance_build"])
lake = M.MaintainLake(spark)

def state(t):
    return {"snapshots": lake.snapshot_count(t), "rows": spark.sql(f"SELECT count(*) FROM {C.rel(t)}").collect()[0][0],
            "main": lake.refs(t).get("main")}

before = {t: state(t) for t in p["maintain"]["platform"]}
code, expired, unbuilt = M.expire_snapshots(p, retention, lake, C.now() + timedelta(hours=2))
after = {t: state(t) for t in p["maintain"]["platform"]}
spark.stop()
print(json.dumps({"code": code, "expired": expired, "unbuilt": unbuilt, "before": before, "after": after}))
PY
echo "$P: the expiry two hours on exit $?"
out=$(rr expire 2>&1); claimed expire "$out" $?
out=$(rr again 2>&1); claimed again "$out" $?
finish
