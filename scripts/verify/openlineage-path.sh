#!/usr/bin/env bash
# The OpenLineage run path (W0-3a; D4, phase-001-interfaces.md "Lineage", I-4) on a throwaway
# Airflow and Redpanda: the provider under the Airflow image's constraints file, the file transport
# and namespace exactly as docker-compose.yml gives them, the factory's facet method, parent option
# and `record`, over test DAGs built from the factory's own classes. Six claims, one PASS or FAIL line
# each, then the cost per task and `openlineage-path: <n> PASS, <m> FAIL`; exit 0 only when none failed.
#
#   bash scripts/verify/openlineage-path.sh
#
#   1 events   every task of a run (resolve, fetch, load, build, record) and the DAG run write a START
#              and a COMPLETE, one file each named as the non-append transport names it (printed);
#              each event, and the build's dbt-shaped events, valid against
#              contracts/schema/openlineage-2-0-2.json; fetch and load name their datasets by I-4
#   2 facet    a facet that raises inside the factory's method, and one that raises past it, leave
#              their tasks and the run green, and their COMPLETE events are still written
#   3 post     record succeeds and posts every event of the run once; each row's
#              openlineage_run_id is its task's events' run id; build's --openlineage-parent names
#              the build task's run; the lagging events (record's own, the DAG run's) go with the
#              next record; nothing is left claimed
#   4 dead     with Redpanda frozen, record fails after its rows and the run stays green; the files
#              stay claimed and a later record, once they are STALE_S old, posts each once
#   5 repost   an event posted and then found again in the spool (a record that died between its
#              post and its delete) is posted again with the same identity, the five columns of
#              run_event's key, so silver keeps one row
#   6 failing  an unwritable spool fails no task and leaves the run green (record fails, its rows
#              written with null run ids); with the provider off, record writes no run id, the spool
#              gains no file and nothing is posted
#
# A compose project of its own, `olpath-<tag>`: postgres, a Redpanda from docker-compose.yml's image
# (dev-container, one shard, its HTTP proxy at redpanda:8082, topic auto-creation off and the topic
# created as docker/redpanda/init.sh creates it), and `airflow standalone` from an image built from
# this tree (tag olpath-<tag>:airflow, removed after) as the host uid with group 0, as
# airflow-scheduler runs, on a fresh volume at /var/lib/k2/openlineage, as compose mounts it. The
# release under a scratch directory in $HOME has a k2runs.py that writes rows to a file in the Airflow
# container: no Trino. The factory's Spark and one-shot tasks never run (they `docker exec` into the
# live stack's container names, contradiction 23): the data tasks here are stubs carrying the
# factory's facet method, and fetch's and build's state as the factory keeps it. The DAG module sets
# factory.STALE_S to 20 s so claim 4 sees the sweep; SETTLE_S stays 30 s. The trap removes the
# project's containers, volumes and network, the image tag and the scratch directory; nothing else.
set -euo pipefail
cd "$(dirname "$0")/../.."
REPO=$PWD
START=$SECONDS

avail=$(awk '/MemAvailable/ {print int($2 / 1048576)}' /proc/meminfo)
[ "$avail" -ge 8 ] || { echo "openlineage-path: MemAvailable ${avail} GiB, under 8 GiB: not starting" >&2; exit 2; }
docker info >/dev/null 2>&1 || { echo "openlineage-path: no Docker" >&2; exit 2; }
# One container job on this host at a time: anything running that is not the stack's is another's.
others=$(docker ps --format '{{.Names}}' | grep -v '^k2-' || true)
[ -z "$others" ] || { echo "openlineage-path: another container job is running ($others): not starting" >&2; exit 2; }

NS=$(sed -n 's/^  AIRFLOW__OPENLINEAGE__NAMESPACE: *//p' docker-compose.yml)
TRANSPORT=$(sed -n "s/^  AIRFLOW__OPENLINEAGE__TRANSPORT: *'\(.*\)'\$/\1/p" docker-compose.yml)
[ "$NS" = k2 ] && [ -n "$TRANSPORT" ] || { echo "openlineage-path: no lineage settings in docker-compose.yml's x-airflow-env" >&2; exit 2; }
REDPANDA=$(grep -oE 'image: *docker.redpanda.com/redpandadata/redpanda:[^ ]*' docker-compose.yml | head -1 | sed 's/image: *//')
POSTGRES='postgres@sha256:fe0737ba566a2c5b2a28f34433c0a423261900ec17b9bf7ad115e1aae7e57f1b'  # oneshot-slots.sh's

TAG="olp$(date +%s | tail -c 5)$((RANDOM % 1000))"
P="olpath-$TAG"
AF="$P-airflow"
RP="$P-redpanda"
IMG="olpath-$TAG:airflow"
RID="v0.0.0-olpath-0123456789ab"
S=$(mktemp -d "$HOME/.openlineage-path.XXXXXX")

cleanup() {
  set +e
  docker unpause "$RP" >/dev/null 2>&1
  docker compose -p "$P" -f "$S/compose.yml" down -v --remove-orphans -t 5 >/dev/null 2>&1
  docker rmi "$IMG" >/dev/null 2>&1
  rm -rf "$S"
  left=$(docker ps -aq --filter "name=$P"; docker volume ls -q --filter "name=$P"; docker network ls -q --filter "name=$P")
  [ -z "$left" ] || echo "openlineage-path: teardown left: $left" >&2
}
trap cleanup EXIT

docker build -q -f docker/airflow/Dockerfile -t "$IMG" . >"$S/build.log" 2>&1 || { cat "$S/build.log" >&2; exit 1; }

mkdir -p "$S/releases/$RID/platform/platform/runs" "$S/dags" "$S/schema"
mkdir "$S/releases/pointers" && ln -s "../$RID" "$S/releases/pointers/airflow"
echo '{}' > "$S/releases/$RID/manifest.json"
cat > "$S/releases/$RID/platform/platform/runs/k2runs.py" <<'PY'
"""k2runs for this throwaway: each row the factory's record writes, one JSON line in the Airflow
container, so the script can read what was written; no Trino."""
import json


def connect():
    return None


def record(conn, **row):
    with open("/tmp/olpath-rows.jsonl", "a") as f:
        f.write(json.dumps(row, default=str) + "\n")
PY
cp docker/airflow/dags/factory.py docker/airflow/dags/oneshot.py "$S/dags/"
cp contracts/schema/openlineage-2-0-2.json "$S/schema/"
cat > "$S/dags/olpath.py" <<PY
"""Test DAGs over the factory's classes: Resolve and Record as the factory builds them, the data
tasks stubs that carry factory.lineage_facets and keep what the factory's tasks keep."""
import time
import uuid
from datetime import datetime, timezone

import factory
import pendulum
from airflow.sdk import DAG, BaseOperator

factory.STALE_S = 20  # an hour in the stack; SETTLE_S stays as it is
TAG, PRODUCT = "$TAG", "olpath.fixture"
URL = "https://data.example.org/readings/{{ds}}.csv"
DBT = "https://github.com/OpenLineage/OpenLineage/tree/1.55.0/integration/dbt"


class Exploding(dict):
    def items(self):
        raise RuntimeError("a facet that raises inside lineage_facets")


def dbt_events(parent: list[str], dag_id: str) -> list[dict]:
    """Two events in dbt-ol's shape, parented as the wrapper parents them (I-4), for record to spool."""
    facets = {}
    if parent:
        _, job, run = parent[1].split("/")
        facets = {"parent": {"_producer": DBT, "_schemaURL": "https://openlineage.io/spec/facets/1-1-0/ParentRunFacet.json#/\$defs/ParentRunFacet",
                             "run": {"runId": run}, "job": {"namespace": "k2", "name": job}}}
    at, rid = datetime.now(timezone.utc).isoformat(), str(uuid.uuid4())  # one dbt run: one run id
    return [{"eventType": kind, "eventTime": at, "producer": DBT,
             "schemaURL": "https://openlineage.io/spec/2-0-2/OpenLineage.json#/\$defs/RunEvent",
             "run": {"runId": rid, "facets": facets},
             "job": {"namespace": "k2", "name": "dbt-run-k2"}, "inputs": [], "outputs": []} for kind in ("START", "COMPLETE")]


class Stub(BaseOperator):
    """A data task: the factory's facet method, and its script faked as its XCom result."""

    get_openlineage_facets_on_complete = get_openlineage_facets_on_failure = factory.lineage_facets

    def __init__(self, *, out=None, explode=False, sleep=0, **kwargs):
        super().__init__(**kwargs)
        self.out, self.explode, self.sleep = out, explode, sleep

    def execute(self, context):
        ti = context["ti"]
        time.sleep(self.sleep)
        result = dict(self.out or {"exit": 0})
        if self.task_id == "fetch":  # as PinnedOneShot keeps them
            self._doc, self._ds = {"connector": {"url": URL}}, context["dag_run"].run_after.strftime("%Y-%m-%d")
        if self.task_id == "build":  # as PinnedOneShot keeps its pipeline, and its command's parent option
            self._doc = {"build": {"outputs": ["olpath_build.fixture__base.silver_rows"]}}
            parent = factory.openlineage_parent(ti)
            result.update(parent=parent, openlineage=dbt_events(parent, ti.dag_id))
        self._result = Exploding(result) if self.explode else result
        ti.xcom_push(key="result", value=result)


class Raw(Stub):
    def get_openlineage_facets_on_complete(self, task_instance):
        raise RuntimeError("a facet that raises past the factory's method: the provider's catch")


LOAD = {"exit": 0, "task": "load", "table": "lake.olpath.bronze_rows", "rows": 3}
SHAPES = {
    "clean": lambda: [Stub(task_id="fetch"), Stub(task_id="load", out=LOAD), Stub(task_id="build")],
    "facet": lambda: [Stub(task_id="load", out=LOAD, explode=True), Raw(task_id="audit")],
    "dead": lambda: [Stub(task_id="load", out=LOAD, sleep=35)],  # so its record has settled files to post
    "sweep": lambda: [],
    "cost": lambda: [Stub(task_id=f"t{i:02d}") for i in range(1, 11)],
}
for name, tasks in SHAPES.items():
    with DAG(f"{TAG}_{name}", schedule=None, start_date=pendulum.datetime(2026, 1, 1, tz="UTC"), catchup=False,
             max_active_runs=1) as dag:
        last = factory.Resolve(task_id="resolve", product=PRODUCT)
        for t in tasks():
            last = last >> t
        if name != "cost":
            record = factory.Record(task_id="record", product=PRODUCT)
            last >> record
            record.as_teardown()
    globals()[dag.dag_id] = dag
PY
chmod -R a+rX "$S/releases" "$S/dags" "$S/schema"
secret() { python3 -c 'import secrets; print(secrets.token_hex(16))'; }
DBPW=$(secret)
cat > "$S/compose.yml" <<YML
volumes:
  ol: {}
services:
  db:
    image: $POSTGRES
    environment: {POSTGRES_USER: airflow, POSTGRES_PASSWORD: "$DBPW", POSTGRES_DB: airflow}
    healthcheck: {test: ["CMD", "pg_isready", "-U", "airflow"], interval: 2s, retries: 30}
    deploy: {resources: {limits: {cpus: "0.5", memory: 512M}}}
  redpanda:
    image: $REDPANDA
    container_name: $RP
    hostname: redpanda
    command: [redpanda, start, --kafka-addr, "internal://0.0.0.0:9092", --advertise-kafka-addr, "internal://redpanda:9092",
              --pandaproxy-addr, "internal://0.0.0.0:8082", --advertise-pandaproxy-addr, "internal://redpanda:8082",
              --rpc-addr, "redpanda:33145", --advertise-rpc-addr, "redpanda:33145", --mode, dev-container, --smp, "1",
              --memory, 512M]
    healthcheck: {test: ["CMD-SHELL", "rpk cluster health | grep -q 'Healthy'"], interval: 3s, retries: 40}
    deploy: {resources: {limits: {cpus: "1", memory: 1G}}}
  airflow:
    image: $IMG
    container_name: $AF
    user: "$(id -u):0"
    command: ["standalone"]
    depends_on: {db: {condition: service_healthy}, redpanda: {condition: service_healthy}}
    volumes:
      - $S/dags:/opt/airflow/dags:ro
      - $S/releases:/k2/releases:ro
      - $S/schema:/olpath:ro
      - ol:/var/lib/k2/openlineage
    environment:
      AIRFLOW__CORE__EXECUTOR: LocalExecutor
      AIRFLOW__CORE__PARALLELISM: "4"
      AIRFLOW__CORE__LOAD_EXAMPLES: "False"
      AIRFLOW__CORE__DAGS_ARE_PAUSED_AT_CREATION: "False"
      AIRFLOW__CORE__SIMPLE_AUTH_MANAGER_ALL_ADMINS: "True"
      AIRFLOW__DATABASE__SQL_ALCHEMY_CONN: postgresql+psycopg2://airflow:$DBPW@db:5432/airflow
      AIRFLOW__CORE__EXECUTION_API_SERVER_URL: http://localhost:8080/execution/
      AIRFLOW__API_AUTH__JWT_SECRET: "$(secret)"
      AIRFLOW__API__SECRET_KEY: "$(secret)"
      AIRFLOW__DAG_PROCESSOR__REFRESH_INTERVAL: "5"
      AIRFLOW__OPENLINEAGE__NAMESPACE: $NS
      AIRFLOW__OPENLINEAGE__TRANSPORT: '$TRANSPORT'
      AIRFLOW__OPENLINEAGE__DISABLED: "\${OL_DISABLED:-False}"
    deploy: {resources: {limits: {cpus: "2", memory: 3G}}}
YML

docker compose -p "$P" -f "$S/compose.yml" up -d --quiet-pull >"$S/up.log" 2>&1 || { cat "$S/up.log" >&2; exit 1; }
docker exec "$RP" rpk cluster config set auto_create_topics_enabled false >/dev/null
docker exec "$RP" rpk topic create k2.governance.openlineage --partitions 1 >/dev/null
code=0
python3 - "$P" "$S" "$AF" "$RP" "$TAG" <<'PY' || code=$?
import json
import os
import re
import statistics
import subprocess
import sys
import time
from urllib.parse import quote

P, S, AF, RP, TAG = sys.argv[1:]
SPOOL, TOPIC = "/var/lib/k2/openlineage", "k2.governance.openlineage"
NAME = re.compile(r"airflow-\d{8}-\d{6}\.\d{6}\.json")  # the file transport's, append false
passed = failed = 0


def check(n, ok, line, detail=""):
    global passed, failed
    passed, failed = passed + bool(ok), failed + (not ok)
    print(f"{'PASS' if ok else 'FAIL'} {n} {line}" + (f" ({detail})" if detail else ""), flush=True)


def sh(*cmd, stdin=None):
    return subprocess.run(cmd, input=stdin, capture_output=True, text=True)


def api(method, path, body=None):
    cmd = ["docker", "exec", AF, "curl", "-s", "-X", method, f"http://localhost:8080/api/v2/{path}",
           "-H", "Content-Type: application/json", "-w", "\n%{http_code}"]
    out = sh(*cmd, *(["-d", json.dumps(body)] if body is not None else [])).stdout
    text, _, status = out.rpartition("\n")
    try:
        return int(status or 0), json.loads(text)
    except ValueError:
        return int(status or 0), text


def wait(what, until, timeout):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if (result := until()):
            return result
        time.sleep(2)
    raise TimeoutError(f"{what}: not within {timeout} s")


def run(name):
    """Trigger DAG <TAG>_<name> and wait for its run's end: (run id, run state, {task: state}, tis)."""
    dag = f"{TAG}_{name}"
    status, body = api("POST", f"dags/{dag}/dagRuns", {"logical_date": None})
    if status != 200:
        raise RuntimeError(f"trigger {dag}: {status} {body}")
    rid = body["dag_run_id"]
    path = f"dags/{dag}/dagRuns/{quote(rid, safe='')}"
    state = wait(f"{dag}'s run", lambda: (s := api("GET", path)[1].get("state")) in ("success", "failed") and s, 300)
    tis = api("GET", f"{path}/taskInstances")[1].get("task_instances", [])
    return rid, state, {t["task_id"]: t["state"] for t in tis}, tis


def topic():
    """Every event on the topic, oldest first."""
    lines = sh("docker", "exec", RP, "rpk", "topic", "describe", TOPIC, "-p").stdout.splitlines()
    hw = lines[1].split()[lines[0].split().index("HIGH-WATERMARK")]  # one partition
    if hw == "0":
        return []
    out = sh("docker", "exec", RP, "rpk", "topic", "consume", TOPIC, "-o", "start", "-n", hw, "-f", "%v\\n").stdout
    return [json.loads(line) for line in out.splitlines() if line.strip()]


def spool():
    """{path below the spool: age in seconds} of every file in it."""
    out = sh("docker", "exec", AF, "sh", "-c", f"find {SPOOL} -type f -printf '%P %T@\\n'").stdout
    now = time.time()
    return {p: now - float(t) for p, t in (line.rsplit(" ", 1) for line in out.splitlines() if line.strip())}


def rows():
    out = sh("docker", "exec", AF, "cat", "/tmp/olpath-rows.jsonl").stdout
    return [json.loads(line) for line in out.splitlines() if line.strip()]


def ident(e):
    return (e["job"]["namespace"], e["job"]["name"], e["run"]["runId"], e.get("eventType"), e["eventTime"])


def of(events, dag, task=None):
    """The events of DAG `dag` (its task's alone with `task`), dbt's among them by their parent job."""
    if task:
        return [e for e in events if e["job"]["name"] == f"{dag}.{task}"]
    def parent(e):
        return ((e.get("run", {}).get("facets") or {}).get("parent") or {}).get("job", {}).get("name", "")
    return [e for e in events if e["job"]["name"] == dag or e["job"]["name"].startswith(dag + ".")
            or parent(e).startswith(dag + ".")]


def invalid(events):
    """[(identity, first error)] of the events the vendored 2-0-2 schema refuses, validated in the
    Airflow container with its jsonschema."""
    code = ("import json, sys, jsonschema\n"
            "doc = json.load(open('/olpath/openlineage-2-0-2.json'))\n"
            "v = jsonschema.Draft202012Validator(doc, format_checker=jsonschema.FormatChecker())\n"
            "print(json.dumps([None if v.is_valid(e) else str(next(iter(v.iter_errors(e))).message)[:200]"
            " for e in json.load(sys.stdin)]))")
    out = sh("docker", "exec", "-i", AF, "python", "-c", code, stdin=json.dumps(events))
    verdicts = json.loads(out.stdout or "null") or ["no verdict"] * len(events)
    return [(ident(e), v) for e, v in zip(events, verdicts) if v]


def sweep(settle=35):
    """Let the lagging files settle, then one record of another DAG posts them."""
    time.sleep(settle)
    return run("sweep")


def durations(tis):
    return [t["duration"] for t in tis if t["task_id"].startswith("t") and isinstance(t.get("duration"), (int, float))]


try:
    wait("the api-server", lambda: api("GET", "monitor/health")[0] == 200, 300)
    try:
        wait("the DAGs parsed", lambda: (r := api("GET", f"dags?dag_id_pattern={TAG}&limit=100"))[0] == 200
             and r[1]["total_entries"] == 5, 180)
    except TimeoutError:
        print(api("GET", "importErrors")[1])
        raise
    clean, facet = f"{TAG}_clean", f"{TAG}_facet"

    # 1, 2, 3: one clean run and one with raising facets; then a sweep for their lagging events
    c_rid, c_state, c_tasks, _ = run("clean")
    names = sorted(p.split("/", 1)[1] for p in spool() if p.startswith("events/"))
    print(f"  spool events/ after the clean run: {names}")
    f_rid, f_state, f_tasks, _ = run("facet")
    sweep()
    events = topic()
    mine = of(events, clean)
    want = {(f"{clean}.{t}", k) for t in ("resolve", "fetch", "load", "build", "record") for k in ("START", "COMPLETE")}
    want |= {(clean, "START"), (clean, "COMPLETE"), ("dbt-run-k2", "START"), ("dbt-run-k2", "COMPLETE")}
    got = {(e["job"]["name"], e.get("eventType")) for e in mine}
    bad = invalid(mine)
    fetch_in = [(d["namespace"], d["name"]) for e in of(mine, clean, "fetch") if e.get("eventType") == "COMPLETE" for d in e["inputs"]]
    load_out = [(d["namespace"], d["name"]) for e in of(mine, clean, "load") if e.get("eventType") == "COMPLETE" for d in e["outputs"]]
    build_out = [(d["namespace"], d["name"]) for e in of(mine, clean, "build") if e.get("eventType") == "COMPLETE" for d in e["outputs"]]
    check(1, want <= got and not bad and names and all(NAME.fullmatch(n) for n in names if not n.startswith("dbt-"))
          and len(fetch_in) == 1 and fetch_in[0][0] == "https://data.example.org"
          and re.fullmatch(r"/readings/\d{4}-\d\d-\d\d\.csv", fetch_in[0][1])
          and load_out == [("trino://trino:8443", "lake.olpath.bronze_rows")]
          and build_out == [("trino://trino:8443", "olpath_build.fixture__base.silver_rows")],
          "every task and the DAG run wrote START and COMPLETE, one file each, all valid against the 2-0-2 schema, with I-4's datasets",
          f"missing {sorted(want - got)}, invalid {bad[:3]}, fetch {fetch_in}, load {load_out}, build {build_out}")
    f_events = of(events, facet)
    completes = {e["job"]["name"]: e for e in f_events if e.get("eventType") == "COMPLETE"}
    check(2, f_state == "success" and f_tasks.get("load") == f_tasks.get("audit") == "success"
          and f_tasks.get("record") == "success"
          and all(not completes.get(f"{facet}.{t}", {"outputs": [1]})["outputs"] for t in ("load", "audit")),
          "a facet raising inside or past the factory's method leaves its task and the run green, its COMPLETE written",
          f"run {f_state}, tasks {f_tasks}, COMPLETE of {sorted(completes)}")
    counts = {}
    for e in events:
        counts[ident(e)] = counts.get(ident(e), 0) + 1
    twice = [i for i in map(ident, mine) if counts[i] > 1]
    run_rows = {r["task"]: r for r in rows() if r["run_id"] == f"{clean}/{c_rid}"}
    ids = {t: {e["run"]["runId"] for e in of(mine, clean, t)} for t in ("fetch", "load", "build")}
    build_result = json.loads(run_rows.get("build", {}).get("detail") or "{}")
    build_id = next(iter(ids["build"]), None)
    dbt_parents = {((e["run"].get("facets") or {}).get("parent") or {}).get("run", {}).get("runId") for e in mine
                   if e["job"]["name"] == "dbt-run-k2"}
    left = [p for p in spool() if p.startswith("claimed/")]
    check(3, c_state == "success" and c_tasks.get("record") == "success" and not twice and not left
          and all(len(ids[t]) == 1 and run_rows.get(t, {}).get("openlineage_run_id") in ids[t] for t in ids)
          and build_result.get("parent") == ["--openlineage-parent", f"k2/{clean}.build/{build_id}"] and dbt_parents == {build_id},
          "record posts each event of the run once, each row carries its task's run id, build's parent is its own run",
          f"run {c_state}, record {c_tasks.get('record')}, twice {twice[:2]}, claimed left {left[:3]}, "
          f"rows {[(t, r.get('openlineage_run_id')) for t, r in run_rows.items()]}, events {ids}, parent {build_result.get('parent')}")

    # 4: Redpanda frozen under a record, then a later record
    sh("docker", "pause", RP)
    try:
        d_rid, d_state, d_tasks, _ = run("dead")
    finally:
        sh("docker", "unpause", RP)
    held = [p for p in spool() if p.startswith(f"claimed/{TAG}_dead__")]
    d_rows = [r for r in rows() if r["run_id"] == f"{TAG}_dead/{d_rid}"]
    sweep()
    later = topic()
    d_ids = [ident(e) for e in of(later, f"{TAG}_dead", "load")]
    still = [p for p in spool() if p.startswith(f"claimed/{TAG}_dead__")]
    check(4, d_state == "success" and d_tasks.get("load") == "success" and d_tasks.get("record") == "failed"
          and [r["task"] for r in d_rows] == ["load"] and held and not still
          and len(d_ids) == 2 and len(set(d_ids)) == 2,
          "a frozen proxy fails record after its rows, the run green, the files kept claimed and later posted once each",
          f"run {d_state}, tasks {d_tasks}, rows {[r['task'] for r in d_rows]}, held {len(held)}, still {still}, load events {len(d_ids)}")

    # 5: an event posted, found in the spool again, posted again with the same identity
    again = next(e for e in later if e["job"]["name"] == f"{clean}.build" and e.get("eventType") == "COMPLETE")
    sh("docker", "exec", "-i", AF, "sh", "-c", f"cat > {SPOOL}/events/airflow-repost.json && "
       f"touch -d @$(( $(date +%s) - 120 )) {SPOOL}/events/airflow-repost.json", stdin=json.dumps(again))
    sweep(settle=0)
    copies = [e for e in topic() if ident(e) == ident(again)]
    check(5, len(copies) == 2 and copies[0] == copies[1],
          "a repost carries the same identity (job namespace, job name, run id, event type, event time): silver keeps one row",
          f"{len(copies)} copies")

    # 6: an unwritable spool, then the provider off
    sh("docker", "exec", "-u", "0", AF, "chmod", "555", f"{SPOOL}/events")
    try:
        u_rid, u_state, u_tasks, _ = run("clean")
    finally:
        sh("docker", "exec", "-u", "0", AF, "chmod", "775", f"{SPOOL}/events")
    u_rows = [r for r in rows() if r["run_id"] == f"{clean}/{u_rid}"]
    _, _, _, cost_on = run("cost")
    on = durations(cost_on)
    subprocess.run(["docker", "compose", "-p", P, "-f", f"{S}/compose.yml", "up", "-d", "--quiet-pull", "airflow"],
                   env={**os.environ, "OL_DISABLED": "True"}, capture_output=True, check=True)
    wait("the api-server, the provider off", lambda: api("GET", "monitor/health")[0] == 200, 300)
    before_files, before_topic = set(spool()), len(topic())
    _, _, _, cost_off = run("cost")
    off = durations(cost_off)
    o_rid, o_state, o_tasks, _ = run("clean")
    o_rows = [r for r in rows() if r["run_id"] == f"{clean}/{o_rid}"]
    new_files = sorted(set(spool()) - before_files)
    check(6, u_state == "success" and all(u_tasks.get(t) == "success" for t in ("fetch", "load", "build"))
          and u_tasks.get("record") == "failed" and [r.get("openlineage_run_id") for r in u_rows] == [None] * 3
          and o_state == "success" and o_tasks.get("record") == "success" and len(o_rows) == 3
          and not any("openlineage_run_id" in r for r in o_rows) and not new_files and len(topic()) == before_topic,
          "an unwritable spool fails no data task and the run stays green; off, no run id, no spool file, no post",
          f"unwritable: run {u_state}, tasks {u_tasks}, ids {[r.get('openlineage_run_id') for r in u_rows]}; "
          f"off: run {o_state}, record {o_tasks.get('record')}, rows {len(o_rows)}, new files {new_files[:3]}")
    if on and off:
        print(f"openlineage-path: cost per task {statistics.median(on) - statistics.median(off):+.3f} s "
              f"(median on {statistics.median(on):.3f} s, off {statistics.median(off):.3f} s, n={len(on)} and {len(off)})")
    else:
        check(7, False, "cost per task measured", f"on {on}, off {off}")
except Exception as e:  # a timeout or a refusal is a failed claim, not a crash
    check("-", False, f"run stopped: {type(e).__name__}: {e}")
if failed:
    logs = sh("docker", "logs", "--tail", "40", AF)
    print("\n".join("  | " + line for line in (logs.stdout + logs.stderr).splitlines()[-40:]))
print(f"openlineage-path: {passed} PASS, {failed} FAIL")
sys.exit(1 if failed else 0)
PY
echo "openlineage-path: wall $((SECONDS - START)) s"
exit $code
