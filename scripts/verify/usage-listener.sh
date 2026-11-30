#!/usr/bin/env bash
# W0-1 (phases 006 and 007, steps B1-U3a and B1-U3b): Trino 484's Kafka event listener as B1-U2
# compiles it (compiled/trino/etc/event-listener.properties and its client file), proven on ONE
# throwaway lake (prefix usage-listener) started from a release of this tree, with a broker of its
# own that this script starts, stops and kills (never K2_THROWAWAY_REDPANDA, which starts one while
# Trino starts, so the listener's state at start would be a race):
#
#   bash scripts/verify/usage-listener.sh <release dir>     # KEEP=1 keeps <state>/usage (the topic's bytes)
#
# <release dir> is a sealed release (`bash scripts/verify/ci-validate.sh <out>` prints one). Each
# claim settles what Trino 484's docs could not (docs/development/phase-001-interfaces.md, "Usage",
# I-2). The run, in order: the lake up with no host named redpanda; the release's products staged
# (scripts/access_verify.py stage, so the REST read below reads a real view); a stand-in container
# answering to redpanda with nothing on 9092, Trino restarted; the stand-in replaced by a broker
# with the usage topic at docker/redpanda/init.sh's settings; Trino restarted with the broker up;
# the probes; the broker stopped; started; killed mid-run; started. Then the topic is read whole,
# every record's bytes, and each claim prints one PASS or FAIL line:
#   1 the plugin is in the image (/usr/lib/trino/plugin/kafka-event-listener); Trino started with
#     the broker up logs no failed initialisation and delivers each probe query's event
#   2 Trino starts and serves (SELECT 1) when redpanda does not resolve, and when it resolves with
#     nothing listening, each start logging the publisher's failed initialisation
#     (terminate-on-initialization-failure=false); then the state: a query once a broker is up is
#     delivered (retrying) or never (off until the next start), printed
#   3 a query never waits on a down broker: the listener live (claim 1's events), the broker
#     stopped, 20 queries each answered under 2 s; the client file's max.block.ms=1000 is in the
#     producer's logged config and Kafka's default 60000 is not
#   4 only I-2's fields leave Trino: every record keyless, its value {eventPayload, eventMetadata:
#     {}}, every leaf path one I-2 keeps; an excluded name at any depth is omitted or null (printed
#     which, `query` deciding, since it is never empty), never a value; no probe's query text, user
#     agent, client info, client tags or trace token, no client address (the tools and k2-api
#     containers'), no k2-api user agent (python) or statement text (EXECUTE IMMEDIATE) anywhere in
#     the topic's bytes; the walk covered a failed query and a read with inputs; the shapes of
#     inputs[].columns and of the times printed (I-2 leaves both to this run)
#   5 k2-api's read for the first `via: rest` row, one page that holds the table (limit 10000, as
#     access_verify reads a whole table: more rows than `limit` is 422 result_too_large until I-5's
#     cursor, services/k2-api/k2api/app.py), answered 200: an event with the caller as context.user
#     and svc.api as context.principal, source k2-api, and no k2-api event with another principal
#   6 a down broker never fails or slows a query, and the producer delivers again once it is back:
#     after claim 3's stop, a probe query every 10 s until one's event lands, within 300 s (more
#     than the producer's default 120 s delivery timeout), the delay from the broker's answer
#     printed and each earlier probe counted delivered late or lost; then the broker killed
#     (SIGKILL) during 40 queries and started 10 s later: every query answered, each under 2 s,
#     events there before the kill (the listener was live), events of the queries answered in the
#     outage counted delivered late or lost. INFO lines: bytes per event (n, median, mean, max) and
#     the exception classes Trino logged for the producer, the mechanism of any loss. What it does
#     not prove: that no event is lost (claim 3's stop loses them; the soak's landing measures it)
#   7 the guard fires when the listener is off: the release's compiled usage_events_recent test
#     (query_usage's contract, severity error), run on Trino as dbt_query_usage exactly as dbt's
#     k2_quality wraps it, over a table of the createTimes on the topic: empty, it passes; the
#     events as the listener delivered them pass; the same events 3 hours older (no event for 3
#     hours, which claim 2 shows a start without the broker leaves) fail the build. That Trino
#     starts after redpanda-init made the topic is tests/test_usage_guard.py's (compose)
# Then `usage-listener: <n> PASS, <m> FAIL in <s> s`; exit 0 only on 7 PASS. The run is a slot job
# (about 15 minutes): refused while another container job runs or under 10 GiB available (Trino,
# k2-api and the broker beside the lake). A killed run leaves the lake to
# `bash scripts/lib/throwaway-lake.sh down usage-listener`.
set -uo pipefail
cd "$(dirname "$0")/../.." || exit 2
P=usage-listener
L=scripts/lib/throwaway-lake.sh
NET=$P-net LABEL=k2.throwaway=$P TRINO=$P-trino TOOLS=$P-tools RPC=$P-redpanda
TOPIC=k2.governance.query-usage  # I-2; created here as docker/redpanda/init.sh creates it
RETENTION_MS=$(sed -n 's/^GOVERNANCE_RETENTION_MS=//p' docker/redpanda/init.sh)
RETENTION_BYTES=$(sed -n 's/^GOVERNANCE_RETENTION_BYTES=//p' docker/redpanda/init.sh)
UV_IMAGE=$(sed -n 's/^UV_IMAGE=//p' "$L")
die() { echo "$P: $*" >&2; exit 2; }
image() { grep -oE "image: *$1[^ ]*" docker-compose.yml | head -1 | sed 's/image: *//'; }
RP_IMAGE=$(image 'docker.redpanda.com/redpandadata/redpanda:')

REL=$(cd "${1:?usage: $0 <release dir>}" && pwd) || exit 2
ID=$(basename "$REL")
for f in manifest.json compiled/trino/etc/event-listener.properties; do
  [ -f "$REL/$f" ] || die "$REL has no $f: not a release with Trino's event listener (B1-U2)"
done
for v in RETENTION_MS RETENTION_BYTES RP_IMAGE UV_IMAGE; do [ -n "${!v}" ] || die "$v: not found"; done
docker info >/dev/null 2>&1 || die "no Docker"
avail=$(awk '/MemAvailable/ {print int($2 / 1048576)}' /proc/meminfo)
[ "$avail" -ge 10 ] || die "MemAvailable ${avail} GiB, under 10 GiB: not starting"
others=$(docker ps --format '{{.Names}}' | grep -E -v '^k2-'; docker ps --format '{{.Names}}' | grep '^k2-rehearsal')
[ -z "$others" ] || die "another container job is running ($others): not starting"

STATE=$(bash "$L" state "$P") U=$STATE/usage T0=$SECONDS
cleanup() {
  if [ "${KEEP:-}" = 1 ] && [ -d "$U" ]; then
    k=$(mktemp -d "$HOME/.k2-$P.XXXXXX"); cp -a "$U" "$k/"; echo "$P: $U kept in $k"
  fi
  bash "$L" down "$P" >/dev/null 2>&1 || echo "$P: the lake did not come down: bash $L down $P" >&2
}
trap cleanup EXIT

# The probe (tools container: k2gen importable, the lake's env.json at /work) and the judge (this
# host, the standard library alone), one program.
PROGRAM=$(cat <<'PY'
import json, re, statistics, sys, time
from collections import Counter
from pathlib import Path

USER = "svc.catalog"  # a service the release declares: its password file is the lake's
SOURCE = "usage-listener"  # X-Trino-Source, which I-2 keeps: no marker in it
# I-2's paths, under which every leaf of a record must lie ("What may leave Trino").
KEPT = ["eventMetadata"] + [f"eventPayload.{p}" for p in (
    *(f"metadata.{k}" for k in ("queryId", "transactionId", "updateType", "queryState")),
    *(f"context.{k}" for k in ("user", "originalUser", "principal", "enabledRoles", "groups", "clientCapabilities", "source",
                                "catalog", "schema", "resourceGroupId", "resourceEstimates", "serverVersion", "environment",
                                "queryType", "retryPolicy")),
    *(f"ioMetadata.inputs[].{k}" for k in ("connectorName", "catalogName", "catalogVersion", "schema", "table", "columns",
                                           "physicalInputBytes", "physicalInputRows")),
    "failureInfo.errorCode.code", "failureInfo.errorCode.name", "failureInfo.errorCode.type", "failureInfo.failureType",
    "createTime", "executionStartTime", "endTime")]


def facts(d):
    return dict(x.split("=", 1) for x in (Path(d) / "facts").read_text().splitlines() if "=" in x)


def statement(env, user, sql, extra):
    """One statement over Trino's client protocol, every request carrying `extra`: its query id,
    errorName (None when it answered) and wall time."""
    import base64, ssl, urllib.request
    sys.path.insert(0, "/src/scripts/lib")
    import lake_env
    ctx = ssl.create_default_context(cafile=env["ca"])
    auth = base64.b64encode(f"{user}:{lake_env.password(env, user)}".encode()).decode()
    h = {"Authorization": f"Basic {auth}", "X-Trino-User": user, **extra}
    out, t0 = {"queryId": None, "error": None, "start": time.time(), "rows": []}, time.monotonic()
    req = urllib.request.Request(f"{env['trino']}/v1/statement", sql.encode(), h)
    try:
        while req is not None:
            with urllib.request.urlopen(req, context=ctx, timeout=30) as r:
                doc = json.load(r)
            out["queryId"] = out["queryId"] or doc.get("id")
            out["rows"] += doc.get("data", [])
            if "error" in doc:
                out["error"] = doc["error"].get("errorName", "ERROR")
                break
            req = urllib.request.Request(doc["nextUri"], headers=h) if doc.get("nextUri") else None
    except (OSError, ValueError) as x:
        out["error"] = type(x).__name__
    out["seconds"], out["end"] = round(time.monotonic() - t0, 3), time.time()
    return out


def probe(cmd, label, *args):
    sys.path.insert(0, "/src/scripts")
    import access_verify as av
    from k2gen import model
    env = json.loads(Path("/work/env.json").read_text())
    token, out = facts("/work/usage")["token"], Path("/work/usage") / f"{label}.json"
    marks = {"User-Agent": f"k2usage-ua-{token}", "X-Trino-Source": SOURCE, "X-Trino-Client-Info": f"k2usage-info-{token}",
             "X-Trino-Client-Tags": f"k2usage-tag-{token}", "X-Trino-Trace-Token": f"k2usage-trace-{token}"}
    if cmd == "ready":  # Trino answers SELECT 1, within 300 s of a (re)start
        t0 = time.monotonic()
        while (r := statement(env, USER, "SELECT 1", {"X-Trino-Source": SOURCE}))["error"] and time.monotonic() - t0 < 300:
            time.sleep(2)
        r["startSeconds"] = round(time.monotonic() - t0, 1)
        rows = [r]
    elif cmd == "queries":  # n marked queries, gap seconds apart; `fail`: each refused (a bronze table, no rule)
        n, gap, fail = int(args[0]), float(args[1]), args[2:] == ("fail",)
        m = av.load(Path(env["release"]))
        bronze = next(model.input_relation(t) for p in sorted(m.products, key=lambda p: p.id) for t in p.tables
                      if t.build.kind == "connector")
        rows = []
        for i in range(n):
            sql = f"SELECT 'k2usage-q-{token}-{label}-{i}' AS probe" + (f" FROM {model.quote_relation(bronze)}" if fail else "")
            rows.append(statement(env, USER, sql, marks))
            time.sleep(gap)
    elif cmd == "rest":  # the first `via: rest` read row, through k2-api with its principal's key
        m = av.load(Path(env["release"]))
        e = next(e for e in m.expectations if isinstance(e, model.TableExpectation) and "rest" in e.via)
        path, _ = av.route(Path(env["release"]), e.table)
        t0 = time.monotonic()
        key = av.api_key(av.connect(Path("/work/env.json"))[1], e.principal) or ""
        status, body = av.api_get(av.API_URL + path, key, {"limit": str(av.REST_PAGE)})  # one page, the whole table
        rows = [{"principal": e.principal, "path": path, "status": status, "rows": len(body.get("rows", [])),
                 "error": body.get("error"), "seconds": round(time.monotonic() - t0, 3)}]
    elif cmd == "guard":  # the release's usage_events_recent on Trino, as the builder, over the topic's createTimes
        import re
        import yaml
        compiled = Path(env["release"]) / "compiled/dbt/models/governance/query_usage/_models.yml"
        (rule,) = [t["k2_quality"] for m in yaml.safe_load(compiled.read_text())["models"] for t in m.get("data_tests") or []
                   if isinstance(t, dict) and (t.get("k2_quality") or {}).get("name") == "usage_events_recent"]
        times = [t for r in records("/work/usage/topic.bin")
                 if isinstance(t := ((parse(r) or {}).get("eventPayload") or {}).get("createTime"), str) and re.fullmatch(r"[0-9TZ:.+-]+", t)]
        table, errors = '"governance_build"."query_usage__base"."k2_guard_probe"', []
        test = (f"SELECT count(*) FROM (SELECT metric_value FROM ({rule['arguments']['query'].replace('${table}', table)}) "
                f"AS k2_quality (metric_value) WHERE NOT coalesce({rule['arguments']['holds']}, false))")

        def sql(text):
            r = statement(env, "dbt_query_usage", text, {"X-Trino-Source": SOURCE})
            errors.extend([r["error"]] if r["error"] else [])
            return r["rows"][0][0] if r["rows"] else None

        def values(hours):
            return ", ".join(f"(cast(from_iso8601_timestamp_nanos('{t}') - interval '{hours}' hour as timestamp(6) with time zone))" for t in times)

        sql(f"CREATE TABLE {table} (created_at timestamp(6) with time zone)")
        empty = sql(test)
        if times:
            sql(f"INSERT INTO {table} VALUES {values(0)}")
        live = sql(test)
        sql(f"DELETE FROM {table}")
        if times:
            sql(f"INSERT INTO {table} VALUES {values(3)}")
        off = sql(test)
        sql(f"DROP TABLE {table}")
        rows = [{"severity": (rule.get("config") or {}).get("severity"), "events": len(times), "empty": empty, "live": live, "off": off,
                 "error": ",".join(errors) or None, "seconds": 0}]
    else:
        raise SystemExit(f"probe: no command {cmd}")
    out.write_text(json.dumps(rows))
    bad = [r for r in rows if r.get("error")]
    print(f"usage-listener: {label}: {len(rows)} {cmd}, {len(bad)} with an error {sorted({str(r['error']) for r in bad})}, "
          f"slowest {max(r['seconds'] for r in rows)} s")


def records(path):
    """rpk's `%p %o %K %V` header line, then the key and value bytes, then a newline, per record."""
    data, i, out = Path(path).read_bytes() if Path(path).is_file() else b"", 0, []
    while (j := data.find(b"\n", i)) > i:
        p, o, k, v = (int(x) for x in data[i:j].split())
        if len(data) < j + 2 + k + v:
            break  # a read cut short (rpk's timeout): the records before it stand
        out.append({"partition": p, "offset": o, "key": data[j + 1:j + 1 + k], "value": data[j + 1 + k:j + 1 + k + v]})
        i = j + 2 + k + v
    return out


def parse(r):
    try:
        e = json.loads(r["value"].decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None
    return e if isinstance(e, dict) else None


def qid(e):
    return (((e or {}).get("eventPayload") or {}).get("metadata") or {}).get("queryId")


def walk(v, path, leaves):
    """Every leaf of v as (path, value), a list's elements as `[]`; an empty container is a leaf."""
    if isinstance(v, dict) and v:
        for k, x in v.items():
            walk(x, f"{path}.{k}" if path else k, leaves)
    elif isinstance(v, list) and v:
        for x in v:
            walk(x, path + "[]", leaves)
    else:
        leaves.append((path, v))


def kept(path, value):
    for k in KEPT:
        if path == k or path.startswith((k + ".", k + "[]")):
            return True
        if (value is None or value in ({}, [])) and k.startswith((path + ".", path + "[]")):
            return True  # an absent part (failureInfo null) or an empty one (inputs []) of a kept path
    return False


def load(d, label):
    f = Path(d) / f"{label}.json"
    return json.loads(f.read_text()) if f.is_file() else []


def judge(cmd, d, *args):
    d = Path(d)
    recs = records(d / "topic.bin")
    events = [parse(r) for r in recs]
    ids = Counter(qid(e) for e in events if e)
    if cmd == "seen":  # every query of the label has its event on the topic
        rows = load(d, args[0])
        sys.exit(0 if rows and all(r["queryId"] in ids for r in rows) else 1)
    if cmd == "seen-any":  # some query of the recovery probes r0, r1, ... has its event on the topic
        rows = [r for x in sorted(d.glob("r[0-9]*.json")) for r in json.loads(x.read_text())]
        sys.exit(0 if any(r["queryId"] in ids for r in rows) else 1)
    f = facts(d)
    num = lambda k, default=-1: int(f.get(k, default))
    answered = lambda rows: bool(rows) and all(r.get("error") is None for r in rows)
    got = lambda rows: [r for r in rows if r.get("queryId") in ids]
    slowest = lambda rows: max((r["seconds"] for r in rows), default=None)
    says = lambda rows: "answered" if answered(rows) else f"NOT answered ({[r.get('error') for r in rows] or 'not run'})"
    ctx = lambda e: (e.get("eventPayload") or {}).get("context") or {}
    meta = lambda e: (e.get("eventPayload") or {}).get("metadata") or {}
    ins = lambda e: ((e.get("eventPayload") or {}).get("ioMetadata") or {}).get("inputs") or []

    def claim(n, ok, text):
        print(f"{'PASS' if ok else 'FAIL'} {n}: {text}", flush=True)

    c1, s2a, s2b, s2c, c3 = (load(d, x) for x in ("c1", "s2a", "s2b", "s2c", "c3"))
    plugins = f.get("plugins", "").split(",")
    fresh = num("failinit_s3") == num("failinit_s2", -2)
    claim(1, "kafka-event-listener" in plugins and fresh and answered(c1) and len(got(c1)) == len(c1),
          f"plugin kafka-event-listener {'in' if 'kafka-event-listener' in plugins else 'NOT in'} the image "
          f"({[x for x in plugins if 'event' in x]}); Trino started with the broker up and logged "
          f"{'no' if fresh else 'a'} failed initialisation ({f.get('loaded_s3', '?')} listener loads logged in all); "
          f"{len(got(c1))}/{len(c1)} probe queries' events on the topic")

    fa, fb = num("failinit_s1", 0), num("failinit_s2", 0)
    state = ("not run" if not answered(s2c) else "retrying: the query run once a broker was up reached the topic" if got(s2c)
             else "off until the next start: the query run once a broker was up never reached the topic")
    claim(2, answered(s2a) and answered(s2b) and fa >= 1 and fb >= fa + 1,
          f"redpanda unresolvable: SELECT 1 {says(s2a)}, failed initialisation logged {fa}x; redpanda resolving, nothing on "
          f"9092: restarted in {(s2b or [{}])[0].get('startSeconds')} s, SELECT 1 {says(s2b)}, logged {fb - fa}x; after: {state}")

    mb, md = num("maxblock", 0), num("maxblock_default", 0)
    live = f.get("live_c1") == "1"
    claim(3, live and answered(c3) and len(c3) == 20 and slowest(c3) < 2 and mb >= 1 and md == 0,
          f"listener live before the stop: {live}; broker stopped: {len(c3)} queries {says(c3)}, slowest {slowest(c3)} s "
          f"(bound 2 s); producer config max.block.ms=1000 logged {mb}x, the default 60000 {md}x; "
          f"{len(got(c3))}/{len(c3)} of their events reached the topic once the broker was back")

    excluded = re.search(r"^kafka-event-listener\.excluded-fields=(.*)$", Path(args[0]).read_text(), re.M).group(1).split(",")
    valid = [e for e in events if e]
    leaks, nulls, unexpected, shape = set(), Counter(), set(), set()
    for e in valid:
        leaves = []
        walk(e, "", leaves)
        if set(e) - {"eventPayload", "eventMetadata"} or e.get("eventMetadata") != {}:
            shape.add(f"top-level keys {sorted(e)}, eventMetadata {e.get('eventMetadata')!r}")
        for path, v in leaves:
            names = [x.removesuffix("[]") for x in path.split(".")]
            hit = next((n for n in names if n in excluded), None)
            if hit is not None:
                if v is None and names[-1] == hit:
                    nulls[hit] += 1
                else:
                    leaks.add(path)
            elif not kept(path, v):
                unexpected.add(path)
    marks = {"a probe's query text or header (k2usage-)": rb"k2usage-", "a user agent (python)": rb"(?i)python",
             "k2-api's statement text": rb"(?i)execute\s+immediate"}
    for k in ("ip_tools", "ip_api"):
        if f.get(k):
            marks[f"a client address ({k})"] = rb"(?<![0-9])" + re.escape(f[k]).encode() + rb"(?![0-9])"
    found = sorted({name for r in recs for name, rx in marks.items() if re.search(rx, r["key"] + b"\n" + r["value"])})
    failed_ev = [e for e in valid if meta(e).get("queryState") == "FAILED"
                 and (((e["eventPayload"].get("failureInfo") or {}).get("errorCode")) or {}).get("name")]
    read_ev = [e for e in valid if meta(e).get("queryState") == "FINISHED" and ins(e)]
    keyed = [r for r in recs if r["key"]]
    form = ("omitted: no excluded name in any event" if not nulls else f"sent as null: {sorted(nulls)}, where I-2 says omitted")
    q_null = "`query` present as null" if nulls.get("query") else "`query` absent"
    claim(4, bool(valid) and len(valid) == len(recs) and not keyed and not shape and not leaks and not unexpected
          and not found and bool(failed_ev) and bool(read_ev),
          f"{len(recs)} records, {len(recs) - len(valid)} not a JSON object, {len(keyed)} keyed; {sorted(shape) or 'every value {eventPayload, eventMetadata: {}}'}; "
          f"excluded fields {form} ({q_null}); excluded name with a value: {sorted(leaks) or 'none'}; leaf paths I-2 does not keep: "
          f"{sorted(unexpected) or 'none'}; in the bytes: {found or 'no marker, address, user agent or statement text'}; "
          f"walked {len(failed_ev)} failed and {len(read_ev)} read-with-inputs events")
    for e in failed_ev[:1]:
        fi = e["eventPayload"]["failureInfo"]
        print(f"INFO failed event: errorCode {fi.get('errorCode')}, failureType {fi.get('failureType')!r}")
    cols = Counter(type(c).__name__ + (str(sorted(c)) if isinstance(c, dict) else "") for e in read_ev for i in ins(e) for c in i.get("columns") or [])
    times = Counter(f"{k} {re.sub(r'[0-9]', 'n', str(v))} ({type(v).__name__})" for e in valid[:50]
                    for k, v in (e.get("eventPayload") or {}).items() if k.endswith("Time"))
    print(f"INFO inputs[].columns elements: {dict(cols) or 'no input listed a column'}; times: {sorted(times)}")

    rest = (load(d, "c5") or [{}])[0]
    caller = rest.get("principal")
    api = [e for e in valid if ctx(e).get("source") == "k2-api"]
    mine = [e for e in api if ctx(e).get("user") == caller]
    claim(5, rest.get("status") == 200 and any(ctx(e).get("principal") == "svc.api" and meta(e).get("queryState") == "FINISHED" for e in mine)
          and all(ctx(e).get("principal") == "svc.api" for e in api),
          f"GET {rest.get('path')} as {caller}: HTTP {rest.get('status')} ({rest.get('rows')} rows); {len(mine)} event(s) with user {caller}: principal "
          f"{sorted({str(ctx(e).get('principal')) for e in mine})}, originalUser {sorted({str(ctx(e).get('originalUser')) for e in mine})}, "
          f"state {sorted({str(meta(e).get('queryState')) for e in mine})}; k2-api events' principals {sorted({str(ctx(e).get('principal')) for e in api})}; "
          f"inputs {sorted({'.'.join(str(i.get(k)) for k in ('catalogName', 'schema', 'table')) for e in mine for i in ins(e)})}")

    c6 = load(d, "c6")
    kill_at, start_at = float(f.get("kill_at", "inf")), float(f.get("start_at", "inf"))
    before = [r for r in c6 if r["end"] < kill_at]
    outage = [r for r in c6 if kill_at <= r["end"] < start_at]
    after = [r for r in c6 if r["end"] >= start_at]
    sizes = [len(r["value"]) for r in recs]
    size = (f"n {len(sizes)}, median {statistics.median(sizes):.0f}, mean {statistics.mean(sizes):.0f}, max {max(sizes)}"
            if sizes else "no record")
    probes = [load(d, x.stem) for x in sorted(d.glob("r[0-9]*.json"), key=lambda x: int(x.stem[1:]))]
    first = next((i for i, rows in enumerate(probes) if got(rows)), None)
    earlier = probes[:first] if first is not None else probes
    late = sum(bool(got(rows)) for rows in earlier)
    stopped = float(f.get("back_at", "nan")) - float(f.get("stop_at", "nan"))
    recovered = f.get("recovered_s", "none")
    claim(6, recovered != "none" and answered(c6) and len(c6) == 40 and slowest(c6) < 2 and bool(got(before)) and bool(outage),
          f"after a {stopped:.0f} s stop, the first probe event landed {recovered} s after the broker answered again (probe "
          f"{'none' if first is None else first + 1} of {len(probes)}; the earlier probes' events: {late} delivered late, "
          f"{len(earlier) - late} lost); then killed for 10 s during {len(c6)} queries {says(c6)}, slowest {slowest(c6)} s (bound 2 s); "
          f"events before the kill {len(got(before))}/{len(before)}, of queries answered in the outage {len(got(outage))} delivered "
          f"late and {len(outage) - len(got(outage))} lost of {len(outage)}, after the broker's start {len(got(after))}/{len(after)}")
    print(f"INFO bytes per event: {size}")
    print(f"INFO the producer's exception classes in Trino's log (class:count): {f.get('producer_errors') or 'none'}")

    g = (load(d, "guard") or [{}])[0]
    verdict = lambda x: "passes" if x == 0 else "fails the build" if x == 1 else f"gave {x!r}"
    claim(7, g.get("severity") == "error" and (g.get("empty"), g.get("live"), g.get("off")) == (0, 0, 1) and g.get("events", 0) > 0
          and not g.get("error"),
          f"the release's usage_events_recent (severity {g.get('severity')}) on Trino as dbt_query_usage, as dbt's k2_quality wraps it: "
          f"over an empty table it {verdict(g.get('empty'))}; over the {g.get('events')} events the listener delivered it "
          f"{verdict(g.get('live'))}; over the same events 3 hours older (no event for 3 hours, as claim 2's listener left off) it "
          f"{verdict(g.get('off'))}"
          + (f"; errors {g['error']}" if g.get("error") else ""))


if __name__ == "__main__":
    (probe if sys.argv[1] == "probe" else judge)(*sys.argv[2:])
PY
)
probe() { bash "$L" py "$P" - probe "$@" <<< "$PROGRAM"; }  # in the tools container
judge() { python3 - judge "$@" <<< "$PROGRAM"; }            # on this host
fact() { echo "$1=$2" >> "$U/facts"; }
logged() { docker logs "$TRINO" 2>&1 | grep -cE -e "$1"; }  # every start's lines: the judge compares the counts
starts() {  # starts <label>: the cumulative counts after a (re)start
  fact "failinit_$1" "$(logged 'Failed to initialize Kafka publisher')"
  fact "loaded_$1" "$(logged 'Loaded event listener')"
}
now() { docker exec "$TOOLS" date +%s.%N; }  # the probes' clock
addr() { docker inspect -f "{{(index .NetworkSettings.Networks \"$NET\").IPAddress}}" "$1" 2>/dev/null; }
restart() { echo "$P: Trino restarted ($1)"; docker restart -t 30 "$TRINO" >/dev/null && probe ready "$1"; }
rp_wait() {  # the broker answers on its Kafka port within 90 s
  local t0=$SECONDS
  until docker exec "$RPC" rpk cluster info >/dev/null 2>&1; do
    [ $((SECONDS - t0)) -lt 90 ] || { echo "$P: the broker did not answer in 90 s"; return 1; }
    sleep 1
  done
}
rp_up() {  # throwaway-lake.sh's broker (compose's image, dev-container, one shard, redpanda:9092) and the usage topic
  docker run -d --label "$LABEL" --network "$NET" --network-alias redpanda --name "$RPC" --memory 1g --cpus 1 "$RP_IMAGE" \
    redpanda start --kafka-addr internal://0.0.0.0:9092 --advertise-kafka-addr internal://redpanda:9092 \
    --rpc-addr redpanda:33145 --advertise-rpc-addr redpanda:33145 --mode dev-container --smp 1 --memory 512M >/dev/null
  rp_wait || return 1
  docker exec "$RPC" rpk topic create "$TOPIC" --partitions 1 >/dev/null
  docker exec "$RPC" rpk topic alter-config "$TOPIC" --set "retention.ms=$RETENTION_MS" --set "retention.bytes=$RETENTION_BYTES" >/dev/null
  echo "$P: broker up, $TOPIC (1 partition)"
}
consume() {  # the topic whole: rpk's header line, then the key and value bytes, per record
  timeout 60 docker exec "$RPC" rpk topic consume "$TOPIC" -o :end -f '%p %o %K %V\n%k%v\n' > "$U/topic.bin" 2> "$U/consume.err"
}
recover() {  # recover <seconds>: a probe query r0, r1, ... every 10 s until one's event is on the topic
  local t0=$SECONDS i=0
  while [ $((SECONDS - t0)) -lt "$1" ]; do
    probe queries "r$i" 1 0 >> "$U/recover.log"
    if consume && judge seen-any "$U"; then
      fact recovered_s "$((SECONDS - t0))"; echo "$P: the producer delivered again, $((SECONDS - t0)) s after the broker answered"; return 0
    fi
    i=$((i + 1)); sleep 10
  done
  fact recovered_s none; echo "$P: no probe event in $1 s"
}
wait_events() {  # wait_events <label> <seconds>: until every query of <label> has its event on the topic
  local t0=$SECONDS
  while [ $((SECONDS - t0)) -lt "$2" ]; do
    consume && judge seen "$U" "$1" && { fact "live_$1" 1; return 0; }
    sleep 3
  done
  fact "live_$1" 0
  echo "$P: no event of $1 in $2 s"
}

echo "$P: the lake from $ID, no host named redpanda"
bash "$L" up "$P" "$REL" || die "the throwaway lake did not start"
mkdir -p "$U"
fact token "$(openssl rand -hex 6)"
fact plugins "$(docker exec "$TRINO" ls /usr/lib/trino/plugin | paste -sd, -)"
fact ip_tools "$(addr "$TOOLS")"
fact ip_api "$(addr "$P-k2-api")"
echo "$P: staging the release's products (scripts/access_verify.py stage)"
bash "$L" py "$P" scripts/access_verify.py stage --release "/work/releases/$ID" --env /work/env.json > "$U/stage.log" 2>&1 \
  || echo "$P: stage failed: $(tail -2 "$U/stage.log")"

probe ready s2a; starts s1                                                       # 2: no name
docker run -d --label "$LABEL" --network "$NET" --network-alias redpanda --name "$P-standin" --memory 64m --cpus 0.1 \
  --entrypoint sleep "$UV_IMAGE" infinity >/dev/null
restart s2b; starts s2                                                           # 2: a name, nothing listening
docker rm -f "$P-standin" >/dev/null
rp_up || die "the broker did not start"
probe queries s2c 1 0                                                            # 2: the state after
restart s3; starts s3                                                            # 1: the broker up
probe queries c1 3 0.2
wait_events c1 60
probe queries c4 2 0 fail                                                        # 4: a failed query
probe rest c5                                                                    # 5
fact stop_at "$(now)"; docker stop -t 10 "$RPC" >/dev/null; echo "$P: broker stopped"  # 3
probe queries c3 20 0.5
fact maxblock "$(logged 'max\.block\.ms *[=:] *1000([^0-9]|$)')"
fact maxblock_default "$(logged 'max\.block\.ms *[=:] *60000')"
docker start "$RPC" >/dev/null; rp_wait; fact back_at "$(now)"                    # 6
recover 300
probe queries c6 40 0.5 & bg=$!
sleep 5; fact kill_at "$(now)"; docker kill "$RPC" >/dev/null; echo "$P: broker killed"
sleep 10; fact start_at "$(now)"; docker start "$RPC" >/dev/null; echo "$P: broker started"
wait "$bg"
rp_wait && sleep 30  # late deliveries
consume || echo "$P: the topic could not be read: $(tail -2 "$U/consume.err")"
probe guard guard                                                                 # 7
fact producer_errors "$(docker logs "$TRINO" 2>&1 | grep -E 'WARN|ERROR' | grep -i kafka | grep -oE '[A-Za-z]+(Exception|Error)\b' \
  | sort | uniq -c | awk '{printf "%s%s:%s", NR > 1 ? "," : "", $2, $1}')"

judge claims "$U" "$STATE/releases/$ID/compiled/trino/etc/event-listener.properties" | tee "$U/claims"
pass=$(grep -c '^PASS' "$U/claims"); fail=$(grep -c '^FAIL' "$U/claims")
echo "$P: $pass PASS, $fail FAIL in $((SECONDS - T0)) s"
[ "$pass" = 7 ] && [ "$fail" = 0 ]
