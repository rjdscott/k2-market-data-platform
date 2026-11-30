#!/usr/bin/env bash
# W0-3b (phases 006 and 007, step B1-O2): the build's OpenLineage path (I-4, contingency C2: the
# plain dbt build, then openlineage-dbt's artifact processor in a child the wrapper forks and kills
# at its bound, docker/dbt-runner/k2_dbt.py lineage()) in the dbt-runner image built from this tree,
# run as the one-shot operator runs it (run-path-lib.sh's build(), with --openlineage-parent), on ONE
# throwaway lake (prefix dbt-ol-path). The product is governance.access-canary (seeds only, no
# input), from <release> and from a release of this tree whose seed repeats one key, so its
# k2_unique_key test fails.
#
#   bash scripts/verify/dbt-ol-path.sh <release dir>     # KEEP=1 keeps the scratch directory
#
# <release dir> is the one run-path.sh takes. Six builds: ol-0 <release> without the option (the
# first publish), ol-1 with it, ol-2p the failing release without it, ol-2 with it, ol-3 <release>
# with it and the openlineage package hidden under an empty tmpfs, ol-4 <release> without it again.
# Claims, one PASS or FAIL line each, then `dbt-ol-path: <n> PASS, <m> FAIL in <s> s`; a FAIL stops
# the run:
#   1 valid    ol-1 exits 0 as ol-0 did, its result line otherwise ol-0's, and publishes (audited on
#              main); its `openlineage` events each valid against contracts/schema/openlineage-2-0-2.json
#              (tests/test_openlineage_schema.py's own checker): the dbt command's START and COMPLETE,
#              job k2 access_canary.build.dbt, under the build task's run (the option's), each node's
#              event under the command's run, the outputs named trino://trino:8443 and their build
#              relations; its audited rows' openlineage_run_id the command's run, its started rows' null
#   2 failing  ol-2 exits 1 as ol-2p does, `audited` where ol-1 left it; its events valid, with the
#              command's FAIL and a test node's FAIL; its rolled_back rows name the command's run
#   3 emitter  ol-3, the package gone: exits 0 as ol-0 did and publishes, its line's `openlineage` [],
#              its log saying why, no row naming a run
# INFO: each option build's events and their bytes in the result line, and each build's wall time
# (ol-1 against ol-4: what the option costs a build).
#
# One container job (run-path-lib.sh's guards); a killed run leaves the lake to
# `bash scripts/lib/throwaway-lake.sh down dbt-ol-path` and the image to `docker rmi dbt-runner:dbt-ol-path`.
set -uo pipefail
# shellcheck source=scripts/lib/run-path-lib.sh
. "$(dirname "$0")/../lib/run-path-lib.sh"
rp_start dbt-ol-path "${1:-}" 3
AC=governance.access-canary
HIDE=/opt/k2/dbt-venv/lib/python3.12/site-packages/openlineage  # docker/dbt-runner/Dockerfile's venv, Python 3.12
rp_fail_release "$(cat <<'PY'
import sys
from pathlib import Path
p = Path(sys.argv[1]) / "contracts/governance/access-canary/seeds/event_offsets.csv"
rows = p.read_text()
assert rows.endswith("\n") and "\n1,north," in rows, "event_offsets.csv has no key (1, north) to repeat: move the plant"
p.write_text(rows + "1,north,ol-path-failed,1440\n")
PY
)"

olbuild() {  # olbuild <release id> <product> <run> [k2-dbt option ...]: run-path-lib.sh's build(), keep its flags in step; HIDE_OL=1 hides the package
  local id=$1 product=$2 run=$3 dag writer publisher cpus memory t0 hide=(); shift 3
  [ "${HIDE_OL:-}" = 1 ] && hide=(--mount "type=tmpfs,destination=$HIDE,tmpfs-size=1m")
  t0=$(date +%s.%N)
  read -r dag writer publisher cpus memory < <(python3 -c '
import json, sys
r, p = sys.argv[1], sys.argv[2]
doc, k = json.load(open(f"{r}/compiled/products/{p}/pipeline.json")), json.load(open(f"{r}/compiled/oneshots.json"))["oneshots"]["dbt-runner"]
print(doc["dagId"], doc["build"]["writer"], doc["build"]["publisher"], k["cpus"], k["memory"])' "$STATE/releases/$id" "$product")
  K2_RELEASE=$id K2_TRINO_USER=$writer K2_PUB_USER=$publisher timeout 900 docker run --rm --name "$P-dbt-runner-$dag" \
    --label "k2.throwaway=$P" --pull never --read-only --tmpfs /tmp:rw,noexec,nosuid,size=64m --cap-drop ALL \
    --security-opt no-new-privileges --pids-limit 256 --user "$(id -u):$(id -g)" --cpus "$cpus" --memory "$memory" --network "$NET" \
    -e K2_TRINO_HOST -e K2_TRINO_INTERNAL_PORT -e K2_TRINO_USER -e K2_PUB_USER -e K2_RUNS_USER -e K2_CATALOG_URI -e K2_RELEASE \
    --mount "type=bind,source=$STATE/releases/$id,target=/k2/releases/$id,readonly" \
    --mount "type=bind,source=$S/principals/$writer.password,target=/run/k2-secrets/builder.password,readonly" \
    --mount "type=bind,source=$S/principals/$publisher.password,target=/run/k2-secrets/publisher.password,readonly" \
    --mount "type=bind,source=$S/principals/svc.runs.password,target=/run/k2-secrets/runs.password,readonly" \
    --mount "type=bind,source=$S/tls/ca.pem,target=/run/k2-secrets/tls/ca.pem,readonly" "${hide[@]}" \
    "$IMAGE" k2-dbt build --release "$id" --product "$product" --run-id "$dag/$run" "$@" > "$RP/$run.build.out" 2> "$RP/$run.build.err"
  echo $? > "$RP/$run.build.rc"
  timed "$run.build" "$t0"
  echo "$P: $run build ($product, $id${*:+, $*}${HIDE_OL:+, the package hidden}) exit $(cat "$RP/$run.build.rc")"
}
ol() {  # ol <release id> <run>: olbuild with --openlineage-parent, a fresh run of the build task, kept in <run>.parent
  python3 -c 'import uuid; print(f"k2/access_canary.build/{uuid.uuid4()}")' > "$RP/$2.parent"
  olbuild "$1" "$AC" "$2" --openlineage-parent "$(cat "$RP/$2.parent")"
}
valid() {  # valid <run>: the run's events against the vendored schema, by tests/test_openlineage_schema.py's checker, to <run>.valid.json
  uv run --project platform/k2gen --locked -q python - "$RP/$1.build.out" "$RP/$1.valid.json" <<'PY' || die "$1: the schema check did not run"
import importlib.util, json, subprocess, sys
spec = importlib.util.spec_from_file_location("openlineage_schema", "tests/test_openlineage_schema.py")
checker = importlib.util.module_from_spec(spec)
spec.loader.exec_module(checker)
lines = [x for x in open(sys.argv[1]).read().splitlines() if x.strip()]
events = json.loads(lines[-1]).get("openlineage") if lines else None
events = events if isinstance(events, list) else []
out = subprocess.run([sys.executable, "-I", "-c", checker.VALIDATE, str(checker.SCHEMA)], input=json.dumps(events),
                     capture_output=True, text=True, check=True)
open(sys.argv[2], "w").write(out.stdout)
PY
}
CLAIMS=$(cat <<'PY'
# One claim over /work/rp: the builds' exits, result lines, logs and validity files, the run records
# (as svc.runs) and the outputs' refs (Lakekeeper). argv: <claim> <release id>.
import json, sys
from pathlib import Path
sys.path[:0] = ["/src/scripts", "/src/scripts/verify"]
import access_verify as av
import catalog_drift as cd

claim, rid = sys.argv[1], sys.argv[2]
rp, dag, records = Path("/work/rp"), "access_canary", "governance_build.run_records.run_record"
trino, env = av.connect(Path("/work/env.json"))
outputs = json.loads((Path("/work/releases") / rid / "compiled/products/governance.access-canary/pipeline.json").read_text())["build"]["outputs"]


def at(value, *keys):
    for key in keys:
        value = value.get(key) if isinstance(value, dict) else None
    return value


def built(run):
    """(exit, result line, the wrapper's log lines, the run's rows as (event, openlineage_run_id))"""
    lines = [x for x in (rp / f"{run}.build.out").read_text().splitlines() if x.strip()]
    log = [x for x in (rp / f"{run}.build.err").read_text().splitlines() if x.startswith("k2-dbt:")]
    rows = trino.ok("svc.runs", f"SELECT event, openlineage_run_id FROM {records} WHERE run_id = '{dag}/{run}' "
                                "AND task = 'build' ORDER BY recorded_at")
    return int((rp / f"{run}.build.rc").read_text()), json.loads(lines[-1]) if lines else {}, log, [tuple(r) for r in rows]


def heads():
    out = {}
    for rel in outputs:
        catalog, ns, table = rel.split(".")
        meta = cd.Catalog(f"{env['lakekeeper']}/catalog", catalog.removesuffix("_build")).table(ns, table) or {}
        out[rel] = {k: r["snapshot-id"] for k, r in (meta.get("refs") or {}).items()}
    return out


def lineage(run, terminal):
    """What is wrong with an option build's events, its command's run, and an INFO line."""
    _, xcom, _, rows = built(run)
    events, task = xcom.get("openlineage"), (rp / f"{run}.parent").read_text().strip().rsplit("/", 1)[1]
    if not isinstance(events, list) or not events:
        return [f"{run}: openlineage is {str(events)[:120]}"], None, ""
    bad, valid = [], json.loads((rp / f"{run}.valid.json").read_text())
    if [v for v in valid if v != {"whole": True, "errors": []}] or len(valid) != len(events):
        bad.append(f"{run}: an event is not valid OpenLineage 2-0-2: {next((v for v in valid if not v['whole']), valid)}"[:300])
    command = [e for e in events if at(e, "run", "facets", "parent", "run", "runId") == task]
    ids = {at(e, "run", "runId") for e in command}
    cid = ids.pop() if len(ids) == 1 else None
    if [e.get("eventType") for e in command] != ["START", terminal] or cid is None:
        bad.append(f"{run}: the events under the build task's run are {[(e.get('eventType'), at(e, 'run', 'runId')) for e in command]}")
    if {(at(e, "job", "namespace"), at(e, "job", "name")) for e in command} != {("k2", "access_canary.build.dbt")}:
        bad.append(f"{run}: the dbt command's job is {[e.get('job') for e in command][:1]}")
    nodes = [e for e in events if e not in command]
    if not nodes or any(at(e, "run", "facets", "parent", "run", "runId") != cid for e in nodes):
        bad.append(f"{run}: not every node's event hangs from the command's run {cid}")
    named = {(o.get("namespace"), o.get("name")) for e in nodes for o in e.get("outputs") or []}
    if missing := {("trino://trino:8443", rel) for rel in outputs} - named:
        bad.append(f"{run}: no node's event outputs {sorted(missing)}")
    if [r for r in rows if r[0] == "started" and r[1] is not None] or not [r for r in rows if r[0] != "started"] \
            or [r for r in rows if r[0] != "started" and r[1] != cid]:
        bad.append(f"{run}: its rows are {rows}, not started null and each later row the command's run {cid}")
    size = len(json.dumps(events, separators=(",", ":")))
    return bad, cid, f"INFO {run}: {len(events)} events, {size} bytes in the result line, {len(nodes)} of them the nodes'"


def times():
    for line in (rp / "times").read_text().splitlines():
        label, code, secs = line.split()
        print(f"INFO time {label} exit {code} {secs} s")


bad = []
if claim == "valid":
    base, (rc, xcom, _, rows) = built("ol-0"), built("ol-1")
    if (rc, base[0]) != (0, 0) or xcom.get("exit") != 0 or {k: v for k, v in xcom.items() if k != "openlineage"} != base[1]:
        bad.append(f"ol-1 exit {rc}, ol-0 exit {base[0]}; ol-1's line apart from openlineage {str({k: v for k, v in xcom.items() if k != 'openlineage'})[:160]}, ol-0's {base[1]}")
    more, cid, info = lineage("ol-1", "COMPLETE")
    h = heads()
    (rp / "heads-ol-1.json").write_text(json.dumps(h))
    if any(r.get("audited") is None or r.get("audited") != r.get("main") for r in h.values()):
        bad.append(f"ol-1 did not publish: refs {h}")
    bad += more
    print(info)
    print(f"{'FAIL' if bad else 'PASS'} valid: a build with --openlineage-parent exits and publishes as without it, its "
          f"events valid 2-0-2 under the build task's run, its audited rows naming the dbt command's run {cid}: {'; '.join(bad) or 'ok'}")
elif claim == "failing":
    (plain, _, _, _), (rc, xcom, _, _) = built("ol-2p"), built("ol-2")
    if (rc, plain, xcom.get("exit")) != (1, 1, 1):
        bad.append(f"ol-2 exit {rc} (its line {xcom.get('exit')}), ol-2p exit {plain}: not 1 as a failed test exits")
    more, cid, info = lineage("ol-2", "FAIL")
    tests = [at(e, "eventType") for e in xcom.get("openlineage") or [] if str(at(e, "job", "name")).endswith(".build.test")]
    if "FAIL" not in tests:
        bad.append(f"ol-2: no test node's FAIL among the events (the test nodes' {tests})")
    want, h = json.loads((rp / "heads-ol-1.json").read_text()), heads()
    if {r: v.get("audited") for r, v in h.items()} != {r: v.get("audited") for r, v in want.items()}:
        bad.append(f"ol-2 moved audited: {h}, ol-1 left {want}")
    bad += more
    print(info)
    print(f"{'FAIL' if bad else 'PASS'} failing: a failed test exits 1 with the option as without it, audited unmoved, its "
          f"events valid with the command's FAIL, its rolled_back rows naming the dbt command's run {cid}: {'; '.join(bad) or 'ok'}")
elif claim == "emitter":
    (base, line0, _, _), (rc, xcom, log, rows) = built("ol-0"), built("ol-3")
    if (rc, base, xcom.get("exit")) != (0, 0, 0) or xcom.get("openlineage") != []:
        bad.append(f"ol-3 exit {rc}, its line {str(xcom)[:160]}; ol-0 exit {base}")
    if not [x for x in log if "openlineage: ModuleNotFoundError" in x] or not [x for x in log if "the build goes on without its events" in x]:
        bad.append(f"ol-3's log does not say why there are no events: {[x for x in log if 'openlineage' in x][:3]}")
    if [r for r in rows if r[1] is not None] or not [r for r in rows if r[0] == "audited"]:
        bad.append(f"ol-3's rows are {rows}: not audited with no run named")
    h = heads()
    if any(r.get("audited") is None or r.get("audited") != r.get("main") for r in h.values()):
        bad.append(f"ol-3 did not publish: refs {h}")
    times()
    print(f"{'FAIL' if bad else 'PASS'} emitter: with the openlineage package gone a build exits 0 and publishes as without "
          f"the option, its line's openlineage [] and its log saying why: {'; '.join(bad) or 'ok'}")
else:
    sys.exit(f"no claim {claim}")
sys.exit(1 if bad else 0)
PY
)
olclaim() { claimed "$1" "$(bash "$L" py "$P" - "$1" "$ID" 2>&1 <<< "$CLAIMS")" $?; }

rp_image
rp_lake
olbuild "$ID" "$AC" ol-0
ol "$ID" ol-1
valid ol-1
olclaim valid
olbuild "$IDF" "$AC" ol-2p
ol "$IDF" ol-2
valid ol-2
olclaim failing
HIDE_OL=1 ol "$ID" ol-3
olbuild "$ID" "$AC" ol-4
olclaim emitter
finish
