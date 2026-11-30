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
# I-2). The run, in order: the lake up with no host named redpanda; a stand-in container
# answering to redpanda with nothing on 9092, Trino restarted; the stand-in replaced by a broker
# with the usage topic at docker/redpanda/init.sh's settings; Trino restarted with the broker up;
# the probes; the broker stopped; started. Then the topic is read whole,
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
# Then `usage-listener: <n> PASS, <m> FAIL in <s> s`; exit 0 only on 3 PASS. The run is a slot job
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
import json, sys, time
from collections import Counter
from pathlib import Path

USER = "svc.catalog"  # a service the release declares: its password file is the lake's
SOURCE = "usage-listener"  # X-Trino-Source, which I-2 keeps: no marker in it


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
    out, t0 = {"queryId": None, "error": None, "start": time.time()}, time.monotonic()
    req = urllib.request.Request(f"{env['trino']}/v1/statement", sql.encode(), h)
    try:
        while req is not None:
            with urllib.request.urlopen(req, context=ctx, timeout=30) as r:
                doc = json.load(r)
            out["queryId"] = out["queryId"] or doc.get("id")
            if "error" in doc:
                out["error"] = doc["error"].get("errorName", "ERROR")
                break
            req = urllib.request.Request(doc["nextUri"], headers=h) if doc.get("nextUri") else None
    except (OSError, ValueError) as x:
        out["error"] = type(x).__name__
    out["seconds"], out["end"] = round(time.monotonic() - t0, 3), time.time()
    return out


def probe(cmd, label, *args):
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
    elif cmd == "queries":  # n marked queries, gap seconds apart
        n, gap = int(args[0]), float(args[1])
        rows = []
        for i in range(n):
            rows.append(statement(env, USER, f"SELECT 'k2usage-q-{token}-{label}-{i}' AS probe", marks))
            time.sleep(gap)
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
    f = facts(d)
    num = lambda k, default=-1: int(f.get(k, default))
    answered = lambda rows: bool(rows) and all(r.get("error") is None for r in rows)
    got = lambda rows: [r for r in rows if r.get("queryId") in ids]
    slowest = lambda rows: max((r["seconds"] for r in rows), default=None)
    says = lambda rows: "answered" if answered(rows) else f"NOT answered ({[r.get('error') for r in rows] or 'not run'})"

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
docker stop -t 10 "$RPC" >/dev/null; echo "$P: broker stopped"                    # 3
probe queries c3 20 0.5
fact maxblock "$(logged 'max\.block\.ms *[=:] *1000([^0-9]|$)')"
fact maxblock_default "$(logged 'max\.block\.ms *[=:] *60000')"
docker start "$RPC" >/dev/null
rp_wait && sleep 30  # late deliveries
consume || echo "$P: the topic could not be read: $(tail -2 "$U/consume.err")"

judge claims "$U" "$STATE/releases/$ID/compiled/trino/etc/event-listener.properties" | tee "$U/claims"
pass=$(grep -c '^PASS' "$U/claims"); fail=$(grep -c '^FAIL' "$U/claims")
echo "$P: $pass PASS, $fail FAIL in $((SECONDS - T0)) s"
[ "$pass" = 3 ] && [ "$fail" = 0 ]
