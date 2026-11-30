#!/usr/bin/env bash
# B1-T4a (plan 006's exit: "a query by a test principal appears in usage within one tick"): a test
# principal's query in governance.query-usage's query_usage after one run of its DAG.
#
#   bash scripts/verify/usage-tick.sh [<release dir>]   a throwaway lake (prefix usage-tick) from <release
#                                                        dir>, default the live release (pointers/trino)
#   bash scripts/verify/usage-tick.sh --live             the live stack
#
# Throwaway: run-path.sh's claim 23 alone (scripts/lib/run-path-lib.sh rp_usage), on a lake with a
# Redpanda up before Trino: the canary built through the wrapper, so its view is published; p.canary-full
# reads it once, the query's text carrying a marker; its completed event in k2.governance.query-usage
# within 60 s; query-usage's load, audit, publish and build, the release's own; query_usage holds the
# query id, p.canary-full, FINISHED, reading access_canary.events as product access-canary; no landed
# record holds the marker. A slot job (about 10 minutes): run-path-lib.sh's guards.
#
# --live, read-only but for the one manual run of DAG query_usage the soak counts (B1-D2): refused (exit 2)
# while the DAG is paused or the stack's Trino or scheduler is not running. p.canary-full reads the
# canary's view once over HTTPS on localhost:${K2_TRINO_PORT:-8443} (its password file under
# ${K2_SECRETS:-~/k2-secrets}/principals, read by scripts/access_verify.py's client, never printed); after
# the listener's 10 s request timeout and 5 s more, `airflow dags trigger query_usage` in
# k2-airflow-scheduler, its run waited for (20 minutes at most) by `airflow dags list-runs`; then
# governance.query_usage.query_usage read as svc.catalog, the read-only identity whose rule names it.
#
# Lines: `PASS|FAIL <n> <claim>: <detail>`, `INFO ...`, then `usage-tick: <n> PASS, <m> FAIL`; exit 0
# only when every claim passed; 2 refused before the query.
set -uo pipefail
if [ "${1:-}" != --live ]; then
  # shellcheck source=scripts/lib/run-path-lib.sh
  . "$(dirname "$0")/../lib/run-path-lib.sh"
  rel=${1:-$(readlink -f "${K2_RELEASES:-$HOME/k2-releases}/pointers/trino" 2>/dev/null)}
  rp_start usage-tick "$rel" 1
  rp_image
  export K2_THROWAWAY_REDPANDA=1
  rp_lake
  build "$ID" governance.access-canary ut-canary  # the canary's view, which the test principal reads
  rp_usage ut-usage
  finish
fi

cd "$(dirname "$0")/../.." || exit 2
DAG=query_usage SCHED=k2-airflow-scheduler WAIT_S=1200
refuse() { echo "usage-tick: REFUSED: $*" >&2; exit 2; }
for c in k2-trino "$SCHED"; do
  [ "$(docker inspect -f '{{.State.Running}}' "$c" 2>/dev/null)" = true ] || refuse "$c is not running"
done
paused=$(docker exec "$SCHED" airflow dags list -o json 2>/dev/null | python3 -c '
import json, sys
print(next((str(d["is_paused"]) for d in json.loads((lambda t: t[max(t.find("[{"), 0):])(sys.stdin.read())) if d["dag_id"] == sys.argv[1]), "missing"))' "$DAG") \
  || refuse "airflow dags list did not answer"
[ "$paused" = False ] || refuse "DAG $DAG is ${paused/True/paused}: unpause it first (B1-D1)"

# The one query, its id and marker on stdout: "<query id> <marker> <error>"
read -r qid marker qerror < <(python3 - <<'PY'
import sys, uuid
sys.path[:0] = ["scripts", "scripts/lib"]
import governance_probe as gp
from access_verify import connect  # the access suite's client: HTTPS, each password read from its file
marker = f"usage-tick-{uuid.uuid4().hex[:12]}"
try:
    trino, _ = connect(None)
    qid, _ = gp.query_id(trino, "p.canary-full", f"SELECT count(*) FROM governance.access_canary.events WHERE region <> '{marker}'")
    print(qid, marker, "-")
except Exception as e:  # noqa: BLE001 - said on the claim's line
    print("-", marker, f"{type(e).__name__}:{str(e)[:120]}".replace(" ", "_"))
PY
)
[ "${qid:--}" != - ] || { echo "FAIL 1 the test principal's query: ${qerror:-no answer}"; echo "usage-tick: 0 PASS, 1 FAIL"; exit 1; }
echo "INFO p.canary-full's query $qid ran; the listener delivers within its 10 s request timeout"
sleep 15

run=manual__usage_tick_$(date -u +%Y%m%dT%H%M%SZ)
docker exec "$SCHED" airflow dags trigger "$DAG" -r "$run" >/dev/null 2>&1 || { echo "FAIL 1 airflow dags trigger $DAG -r $run"; echo "usage-tick: 0 PASS, 1 FAIL"; exit 1; }
echo "INFO the one manual run of $DAG: $run"
t0=$SECONDS state=queued
while [ $((SECONDS - t0)) -lt "$WAIT_S" ]; do
  state=$(docker exec "$SCHED" airflow dags list-runs "$DAG" -o json 2>/dev/null | python3 -c '
import json, sys
print(next((r["state"] for r in json.loads((lambda t: t[max(t.find("[{"), 0):])(sys.stdin.read())) if r["run_id"] == sys.argv[1]), "missing"))' "$run" 2>/dev/null) || state=unread
  case $state in success|failed) break ;; esac
  sleep 15
done

python3 - "$qid" "$marker" "$run" "$state" "$((SECONDS - t0))" <<'PY'
import sys
sys.path[:0] = ["scripts", "scripts/lib"]
from access_verify import connect
qid, marker, run, state, took = sys.argv[1:]
lines = []
lines.append((state == "success", f"run {run} of query_usage: {state} after {took} s"))
trino, _ = connect(None)
a = trino.run("svc.catalog", "SELECT session_user, query_state, schema_name, table_name, product FROM governance.query_usage.query_usage "
                             f"WHERE query_id = '{qid}'")
rows = [dict(zip(("session_user", "query_state", "schema_name", "table_name", "product"), r)) for r in a.rows]
lines.append((not a.error and bool(rows) and all(r["session_user"] == "p.canary-full" and r["query_state"] == "FINISHED" for r in rows)
               and any((r["schema_name"], r["table_name"], r["product"]) == ("access_canary__base", "events", "access-canary") for r in rows),
               f"query_usage's rows of {qid} as svc.catalog: {a.says() if a.error else rows[:3]}"))
for n, (ok, detail) in enumerate(lines, 1):
    print(f"{'PASS' if ok else 'FAIL'} {n} {detail}")
bad = sum(not ok for ok, _ in lines)
print(f"usage-tick: {len(lines) - bad} PASS, {bad} FAIL")
sys.exit(1 if bad else 0)
PY
