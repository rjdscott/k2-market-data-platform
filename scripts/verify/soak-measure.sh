#!/usr/bin/env bash
# The soak's daily measurement (B1-T2; the breakdown's "The soak", "Measured daily"), against the LIVE
# stack, read-only, by the operator: run it at the clock's start (day 0) and once a day after.
#
#   bash scripts/verify/soak-measure.sh <the clock's start, UTC, e.g. 2026-11-30T16:30:00Z>
#
# One line per reading, `soak-measure: <reading> <subject> <values>`, ending ` ACTION <why>` when it
# crosses its threshold; then `soak-measure: <n> ACTION, <m> REFUSED`. Exits: 0 nothing crossed; 1 an
# ACTION; 2 a reading could not be taken (REFUSED), which is never a pass.
#
# Readings and thresholds:
#   snapshots <wh>.<ns>.<table> <n>   every table of every warehouse of the live release's storage plan,
#       its snapshot count. ACTION over (the longest retention of compiled/lake/retention.json + 1, the
#       day between two daily maintains) x 288 (one commit per five-minute run): today (7 + 1) x 288 =
#       2304, so a table over it is not expiring as its retention says.
#   landing k2.<ns>.<table> bytes=<n> per_day=<n>   each landing table of warehouse k2, its size at main
#       (summary total-files-size) and its rise per day over main's last day of snapshots. ACTION over
#       2 GiB a month (71582788 bytes a day), contingent question C3's line for the usage and lineage
#       landings. Every Kafka landing is kept (owner, 2026-11-28), so Kraken's over it is a question for
#       the owner, not a fault.
#   run-record files=<n> per_day=<n>   governance.run_records.run_record's data files at main (summary
#       total-data-files), never compacted (CHANGELOG.md, Known and open), and their rise per day over its
#       snapshots (expired hourly, so about an hour, scaled). ACTION over 14000 a day: twice the about
#       7,000 the DAG schedules write, so a writer beyond the schedules.
#   lakekeeper mem=<used> (<pct> of its limit) restarts=<n> started=<UTC> oom=<bool>   ACTION at 80% of its
#       memory limit (a climb seen before the kill at 100%), on OOMKilled, or when it started after the
#       clock's start (restarted or recreated: a data-path event, the breakdown's "Data path" (a)).
#   failed <hour UTC> <n> <dag.task,...>   Airflow's failed task instances per hour since the clock's
#       start; then `failed since <start> <n>`. ACTION on any: each is a soaked task's failure
#       (AirflowTaskFailed fires on it, docker/prometheus/rules/airflow-alerts.yml).
#
# The commands it runs, every one a read:
#   readlink -f ${K2_RELEASES:-~/k2-releases}/pointers/trino, and the release's manifest.json and
#     compiled/lake/{storage-plan,retention}.json read on the host;
#   docker inspect of k2-lakekeeper (its compose project label, RestartCount, State.StartedAt,
#     State.OOMKilled) and docker stats --no-stream of it (MemUsage, MemPerc);
#   docker run --rm of the live release's tools image (manifest images.tools) on <project>_k2-catalog
#     alone, read-only root filesystem, no secret, the release and this checkout's scripts/ mounted
#     read-only: GETs of Lakekeeper's Iceberg REST API (config, namespaces, tables, each table's
#     metadata) through scripts/verify/catalog_drift.py's client, Lakekeeper having no authentication
#     and no host port (ADR-059 part 7);
#   docker exec k2-prefect-db psql -U "$POSTGRES_USER" -d airflow, the user from that container's own
#     environment, in a read-only session (default_transaction_read_only), one SELECT on task_instance.
# No secret is read, passed or printed; nothing is written but the one-shot's container, removed.
set -uo pipefail
cd "$(dirname "$0")/../.." || exit 2
SINCE=${1:-}
[[ "$SINCE" =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$ ]] \
  || { echo "usage: soak-measure.sh <the clock's start, UTC, YYYY-MM-DDTHH:MM:SSZ>" >&2; exit 2; }
ROOT=${K2_RELEASES:-$HOME/k2-releases}
LAKEKEEPER=k2-lakekeeper POSTGRES=k2-prefect-db
MEM_PCT_MAX=80

actions=0 refused=0
say() {  # a reading: counts its ACTION
  echo "soak-measure: $*"
  case "$*" in *" ACTION "*) actions=$((actions + 1)) ;; esac
}
refuse() { echo "soak-measure: $1 REFUSED: $2"; refused=$((refused + 1)); }

# ---- the catalog: snapshots, landings, the run record --------------------------------------------
rel=$(readlink -f "$ROOT/pointers/trino" 2>/dev/null)
tools=$(python3 -c 'import json, sys; print(json.load(open(sys.argv[1]))["images"]["tools"])' "$rel/manifest.json" 2>/dev/null)
project=${K2_COMPOSE_PROJECT:-$(docker inspect "$LAKEKEEPER" --format '{{index .Config.Labels "com.docker.compose.project"}}' 2>/dev/null)}
if [ -z "$rel" ] || [ -z "$tools" ]; then
  refuse catalog "no live release with a tools image at $ROOT/pointers/trino"
elif [ -z "$project" ]; then
  refuse catalog "no compose project label on $LAKEKEEPER (set K2_COMPOSE_PROJECT)"
else
  # The program on stdin, not in an argument: the docker run line stays one shell word list, its image
  # the manifest's tools ref held in $tools (scripts/check-budget.py checks it where the manifest pins it).
  out=$(docker run -i --rm --network "${project}_k2-catalog" --read-only --memory 256m --cpus 0.5 \
    --user "$(id -u):$(id -g)" -v "$rel:/release:ro" -v "$PWD/scripts:/opt/k2/scripts:ro" "$tools" \
    python3 -B - /release 2>&1 <<'PY'
import json, sys, time
sys.path.insert(0, "/opt/k2/scripts")
from verify.catalog_drift import CATALOG_URI, Catalog, Unreachable

DAY_MS = 86_400_000
LANDING_DAY_MAX = 2 * 2**30 // 30  # C3: 2 GiB a month
RUNS_FILES_DAY_MAX = 14_000  # twice the about 7,000 a day the DAG schedules write
RUN_RECORD = ("governance", "run_records", "run_record")
release = sys.argv[1]
plan = json.load(open(f"{release}/compiled/lake/storage-plan.json"))
snapshots_max = (max(json.load(open(f"{release}/compiled/lake/retention.json")).values()) + 1) * 288
now = time.time() * 1000


def rise(meta, key):
    """(the summary value at main, its rise per day from the newest snapshot of main lineage a day old
    or older, else the oldest one left; None with one snapshot)."""
    by_id = {s["snapshot-id"]: s for s in meta.get("snapshots") or []}
    head = s = by_id.get(meta.get("current-snapshot-id"))
    if head is None:
        return 0, None
    base = head
    while s is not None:
        base = s
        if s["timestamp-ms"] <= now - DAY_MS:
            break
        s = by_id.get(s.get("parent-snapshot-id"))
    at_head, at_base = (int((x.get("summary") or {}).get(key, 0)) for x in (head, base))
    span = head["timestamp-ms"] - base["timestamp-ms"]
    return at_head, round((at_head - at_base) * DAY_MS / span) if span else None


for wh in (w["name"] for w in plan["warehouses"]):
    try:  # one warehouse unreachable leaves the others read
        cat = Catalog(CATALOG_URI, wh)
        for ns in sorted(cat.namespaces()):
            for t in sorted(cat.tables(ns)):
                meta = cat.table(ns, t)
                if meta is None:
                    print(f"REFUSED {wh}.{ns}.{t}: listed but not loadable")
                    continue
                n = len(meta.get("snapshots") or [])
                print(f"snapshots {wh}.{ns}.{t} {n}" + (f" ACTION over {snapshots_max}" if n > snapshots_max else ""))
                if wh == "k2" and t.startswith("landing"):
                    size, day = rise(meta, "total-files-size")
                    over = day is not None and day > LANDING_DAY_MAX
                    print(f"landing k2.{ns}.{t} bytes={size} per_day={day}" + (f" ACTION over {LANDING_DAY_MAX}" if over else ""))
                if (wh, ns, t) == RUN_RECORD:
                    files, day = rise(meta, "total-data-files")
                    over = day is not None and day > RUNS_FILES_DAY_MAX
                    print(f"run-record files={files} per_day={day}" + (f" ACTION over {RUNS_FILES_DAY_MAX}" if over else ""))
    except (Unreachable, OSError, KeyError, ValueError) as e:
        print(f"REFUSED catalog {wh}: {type(e).__name__}: {e}")
PY
  ) || refuse catalog "the tools one-shot exited $?: ${out##*$'\n'}"
  while IFS= read -r l; do
    case "$l" in
      "REFUSED "*) l=${l#REFUSED }; refuse "${l%%: *}" "${l#*: }" ;;
      snapshots\ *|landing\ *|run-record\ *) say "$l" ;;
    esac
  done <<< "$out"
  grep -q '^run-record ' <<< "$out" || refuse run-record "governance.run_records.run_record not in the catalog"
fi

# ---- the catalog service: memory, restarts --------------------------------------------------------
if read -r running restarts started oom < <(docker inspect "$LAKEKEEPER" \
     --format '{{.State.Running}} {{.RestartCount}} {{.State.StartedAt}} {{.State.OOMKilled}}' 2>/dev/null) \
   && read -r used pct < <(docker stats --no-stream --format '{{.MemUsage}} {{.MemPerc}}' "$LAKEKEEPER" 2>/dev/null | sed 's| / [^ ]*||'); then
  why=() whole=${pct%\%} && whole=${whole%%.*}
  [ "$running" = true ] || why+=("not running")
  [[ "$whole" =~ ^[0-9]+$ ]] && [ "$whole" -ge "$MEM_PCT_MAX" ] && why+=("at ${MEM_PCT_MAX}% of its memory limit or over")
  [ "$oom" = true ] && why+=("OOMKilled")
  [[ "${started:0:19}" > "${SINCE:0:19}" ]] && why+=("started after the clock's start")
  say "lakekeeper mem=$used ($pct of its limit) restarts=$restarts started=${started:0:19}Z oom=$oom${why:+ ACTION $(printf '%s; ' "${why[@]}" | sed 's/; $//')}"
else
  refuse lakekeeper "docker inspect or docker stats of $LAKEKEEPER gave nothing"
fi

# ---- Airflow: failed task instances per hour ------------------------------------------------------
SQL="SELECT to_char(date_trunc('hour', end_date AT TIME ZONE 'UTC'), 'YYYY-MM-DD\"T\"HH24\":00Z\"'), count(*),
       string_agg(DISTINCT dag_id || '.' || task_id, ',' ORDER BY dag_id || '.' || task_id)
     FROM task_instance WHERE state = 'failed' AND end_date >= TIMESTAMPTZ '$SINCE' GROUP BY 1 ORDER BY 1"
if failed=$(docker exec -e PGOPTIONS='-c default_transaction_read_only=on' "$POSTGRES" \
     sh -c 'psql -U "$POSTGRES_USER" -d airflow -v ON_ERROR_STOP=1 -AtF " " -c "$1"' sh "$SQL" 2>&1); then
  total=0
  while read -r hour n tasks; do
    [ -n "$hour" ] || continue
    total=$((total + n))
    say "failed $hour $n $tasks ACTION a soaked task failed"
  done <<< "$failed"
  say "failed since $SINCE $total"
else
  refuse failed "psql on $POSTGRES: ${failed##*$'\n'}"
fi

echo "soak-measure: $actions ACTION, $refused REFUSED"
[ "$refused" -eq 0 ] || exit 2
[ "$actions" -eq 0 ] || exit 1
exit 0
