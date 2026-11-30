#!/usr/bin/env bash
# A key's rotation and revocation reach k2-api within the 10 s bound, and the key record holds both
# (R2; docs/development/phase-001-interfaces.md, "REST complete", I-5):
#
#   bash scripts/verify/key-rotation.sh <release dir>   # a throwaway lake and k2-api (prefix key-rotation), its
#                                                       # own ${K2_SECRETS} and releases root, removed after
#   bash scripts/verify/key-rotation.sh --live          # the running k2-api on 127.0.0.1:${K2_API_PORT:-8095}, the
#                                                       # operator's ${K2_SECRETS} and ${K2_RELEASES}, on the access
#                                                       # canary's full reader's key, issued again at the end
#
# Every change is the operator's own command, `make api-key` and `make api-key-revoke`; k2-api is asked
# GET /v1/products/governance/access-canary with each key (401 for a key it does not hold) by a poller
# started before the change, in the lake's tools container (live: on the host), told the keys on its
# stdin as each command exits and polling every 0.25 s from then. Claims, one PASS or FAIL line each:
#   1 key 1 answers 200 (on the throwaway first revoked from the lake and issued by `make api-key TO_FILE=1`)
#   2 `make api-key TO_FILE=1 ROTATE=1`: key 1 401 and key 2 200 within 10 s of its exit, the delay printed
#   3 `make api-key-revoke`: key 2 401 within 10 s of its exit, the delay printed
#   4 the key record: this run's lines for the principal, in order, issue, rotate and revoke among them
#     (throwaway: revoke issue rotate revoke; live: rotate revoke issue), I-5's fields exactly, the
#     operator the host user and the time this run's
#   5 no line of the key record holds a key of this run or the sha256 of one
# A key is read from its file into this shell and told to the poller and the checker on stdin: never on
# a command line, in the environment or printed.
set -uo pipefail
cd "$(dirname "$0")/../.." || exit 2
REPO=$PWD L=scripts/lib/throwaway-lake.sh P=key-rotation PR=p.canary-full BOUND=10 N=0 T0=$SECONDS
ROUTE=/v1/products/governance/access-canary
say() { N=$((N + 1)); echo "$1 $N $2" | tee -a "$CLAIMS"; }
finish() {
  local pass fail
  pass=$(grep -c '^PASS' "$CLAIMS"); fail=$(grep -c '^FAIL' "$CLAIMS")
  echo "key-rotation: $pass PASS, $fail FAIL in $((SECONDS - T0)) s"
  [ "$fail" = 0 ] && [ "$pass" = 5 ]
  exit $?
}
CLAIMS=$(mktemp) LAKE=
# shellcheck disable=SC2317  # run by the EXIT trap
cleanup() { [ -z "$LAKE" ] || bash "$L" down "$P" >/dev/null 2>&1; rm -f "$CLAIMS" "$CLAIMS.poll" "$CLAIMS.up" "$CLAIMS.record"; }
trap cleanup EXIT

if [ "${1:-}" = --live ]; then
  SECRETS=${K2_SECRETS:-$HOME/k2-secrets} ROOT=${K2_RELEASES:-$HOME/k2-releases}
  URL=http://127.0.0.1:${K2_API_PORT:-8095}$ROUTE
  POLL=(python3 -I -c)
else
  REL=$(cd "${1:?usage: $0 <release dir> | --live}" && pwd) || exit 2
  [ -f "$REL/manifest.json" ] || { echo "$P: $REL is not a compiled release" >&2; exit 2; }
  others=$(docker ps --format '{{.Names}}' | grep -v '^k2-'; docker ps --format '{{.Names}}' | grep '^k2-rehearsal')
  [ -z "$others" ] || { echo "$P: another container job is running ($others): not starting" >&2; exit 2; }
  LAKE=1
  bash "$L" up "$P" "$REL" > "$CLAIMS.up" 2>&1 || { tail -20 "$CLAIMS.up" >&2; echo "$P: the throwaway lake did not start" >&2; exit 2; }
  STATE=$(bash "$L" state "$P")
  SECRETS=$STATE/secrets/k2 ROOT=$STATE/releases  # the lake's own: the record goes to its releases root
  URL=http://k2-api:8095$ROUTE
  POLL=(bash "$L" py "$P" -c)
fi
LOG=$ROOT/key-log.jsonl
KEY=$SECRETS/api-keys/$PR.key
step() {  # step <make target and variables>: the operator's command on this run's secrets and releases root; a failure stops the run
  local out
  out=$(K2_SECRETS=$SECRETS K2_RELEASES=$ROOT make -s --no-print-directory -C "$REPO" "$@" PRINCIPAL=$PR 2>&1 >/dev/null) \
    || { say FAIL "make $* PRINCIPAL=$PR: $(tail -1 <<< "$out")"; finish; }
}

# The poller: one JSON line in ({"expect": [[key, status], ...]}), one out ({"held", "seconds", "got"}), never a key.
# shellcheck disable=SC2016  # Python, not shell
POLLER='
import json, sys, time, urllib.error, urllib.request
url, bound = sys.argv[1], float(sys.argv[2])
def status(key):
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"Authorization": "Bearer " + key}), timeout=5) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code
    except OSError:
        return 0
print("ready", flush=True)
for line in sys.stdin:
    want, t0 = json.loads(line)["expect"], time.monotonic()
    while True:
        got = [status(k) for k, _ in want]
        seconds = time.monotonic() - t0
        if got == [s for _, s in want] or seconds > bound:
            break
        time.sleep(0.25)
    print(json.dumps({"held": got == [s for _, s in want], "seconds": round(seconds, 2), "got": got}), flush=True)
'
coproc POLLER_P { "${POLL[@]}" "$POLLER" "$URL" "$BOUND" 2> "$CLAIMS.poll"; }
ready=
read -r -t 120 -u "${POLLER_P[0]}" ready
[ "$ready" = ready ] || { echo "$P: the poller did not start: $(tail -3 "$CLAIMS.poll")" >&2; exit 2; }
ask() {  # ask <key> <status> [<key> <status>]: sets `answer`, the poller's line once each key answers its status, and `s`, its seconds when it held
  local expect="" sep=""
  while [ $# -gt 0 ]; do expect+="${sep}[\"$1\", $2]"; sep=", "; shift 2; done
  printf '{"expect": [%s]}\n' "$expect" >&"${POLLER_P[1]}"  # in this shell: a subshell has no coprocess descriptors
  answer=
  read -r -t $((BOUND + 30)) -u "${POLLER_P[0]}" answer
  s=$(python3 -I -c 'import json, sys; a = json.loads(sys.argv[1]); print(a["seconds"] if a["held"] else "")' "$answer" 2>/dev/null)
}

before=$( [ -f "$LOG" ] && wc -l < "$LOG" || echo 0)
keys=()
if [ "${1:-}" != --live ]; then  # the lake's key for the principal (its own api_key, unrecorded) goes, then the operator issues one
  keys+=("$(cat "$KEY")")
  step api-key-revoke
  step api-key TO_FILE=1
fi
[ -f "$KEY" ] || { say FAIL "no $KEY: make api-key PRINCIPAL=$PR TO_FILE=1 makes the access suite's key"; finish; }
k1=$(cat "$KEY"); keys+=("$k1")
ask "$k1" 200
if [ -n "$s" ]; then say PASS "key 1 answers 200 at GET $ROUTE: $answer"; else say FAIL "key 1: expected 200: $answer"; finish; fi

step api-key TO_FILE=1 ROTATE=1
k2=$(cat "$KEY"); keys+=("$k2")
ask "$k1" 401 "$k2" 200
if [ -n "$s" ]; then say PASS "rotation: key 1 401 and key 2 200 $s s after make api-key ROTATE=1 exited (bound $BOUND s): $answer"
else say FAIL "rotation: key 1 not 401 and key 2 200 within $BOUND s: $answer"; fi

step api-key-revoke
ask "$k2" 401
if [ -n "$s" ]; then say PASS "revocation: key 2 401 $s s after make api-key-revoke exited (bound $BOUND s): $answer"
else say FAIL "revocation: key 2 not 401 within $BOUND s: $answer"; fi
if [ "${1:-}" = --live ]; then  # the live access suite's key back, as the runbook issues it
  step api-key TO_FILE=1
  expected="rotate revoke issue"
else
  expected="revoke issue rotate revoke"
fi
# The record: claims 4 and 5, from the lines this run appended; the keys on stdin, never in argv.
printf '%s\n' "${keys[@]}" | python3 -I -c '
import getpass, hashlib, json, re, sys
log, before, principal, expected = sys.argv[1], int(sys.argv[2]), sys.argv[3], sys.argv[4].split()
keys = [k for k in sys.stdin.read().split() if k]
lines = open(log).read().splitlines()[before:]
rows = [json.loads(x) for x in lines]
mine = [r for r in rows if r.get("principal") == principal]
fields = {"at", "principal", "kind", "action", "operator", "toFile"}
shape = all(set(r) == fields and r["kind"] == "api-key" and r["operator"] == getpass.getuser()
            and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{6}Z", r["at"]) for r in mine)
got = [r["action"] for r in mine]
ok = got == expected and shape and {"issue", "rotate", "revoke"} <= set(got)
print(("PASS" if ok else "FAIL") + f" the key record: {len(mine)} line(s) for {principal} this run, {got} (expected {expected}), "
      f"I-5 fields, the operator the host user" + ("" if shape else "; a line differs from I-5"))
secret = [k for k in keys + [hashlib.sha256(k.encode()).hexdigest() for k in keys] if any(k in x for x in lines)]
print(("FAIL" if secret or not keys else "PASS") + f" no key of this run ({len(keys)}) nor its sha256 in the {len(lines)} new line(s) of the record"
      + (f": {len(secret)} found" if secret else ""))
' "$LOG" "$before" "$PR" "$expected" > "$CLAIMS.record" 2>&1
while read -r verdict text; do
  case $verdict in PASS|FAIL) say "$verdict" "$text" ;; *) say FAIL "the record check: $verdict $text" ;; esac
done < "$CLAIMS.record"
finish
