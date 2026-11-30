#!/usr/bin/env bash
# W0-6 (B1-S7a, B1-S7b): the day slots (I-9) end to end on ONE throwaway lake, the access canary's
# output governance.access_canary__base.events, every build the dbt wrapper built from this tree
# (scripts/lib/run-path-lib.sh's build), deploy's views steps run by deploy.py's own functions
# (sync_views, its slots half and drop_slots) in the lake's tools container, maintain's expiry by
# maintain.py's own expire_snapshots in compose's Spark image:
#
#   bash scripts/verify/as-of-slots.sh <release dir>      # KEEP=1 keeps the scratch directory
#
# <release dir> is a release of this tree (`make release`, or spine-e2e's scratch one). Beside it the
# script compiles R2, the tree with one more canary column `extra`, and R0, the tree compiled as
# before I-9 (views.json without `slots`, no slot view's file), as every release before this batch
# is. OLD_TAG (default v3.0.0-alpha.7-rc.3) names the release line whose drift check claim 7 runs.
# Today's slot is I = model.slot_of(today, UTC); J and K are the slots of two and four days ago.
#
# Claims, one PASS or FAIL line each, a FAIL stops the run (the later ones build on the lake it left):
#   1 a publish moves `audited`, slot I's tag and its marker asof_I_<today> to the tested snapshot in
#     its one tag commit, its audited run record names it, the marker is the slot's one, and a second
#     publish the same day moves them again; slot J (a publish of two days ago, planted on run1's
#     audited snapshot as that publish would have left it) stays; the wrapper made both slot views
#   2 each canary reader reads slot view I exactly as the reader view (one snapshot, one policy);
#     slot view J serves run1's rows under the same policy evaluated now: the full reader run1's rows,
#     the scoped reader north alone, the delayed reader its note masked and no row younger than the
#     delay; FOR VERSION AS OF on a slot view is an error (NOT_SUPPORTED)
#   3 the drift check over the whole release, every tag and slot tag held to the run records: clean
#   4 maintain's expiry at a 1-day retention two days on keeps every slot ref on its snapshot and
#     every slot view's rows; INFO: what it did to the snapshot count and to the snapshot log
#   5 deploy's views steps across a column change (R2 adds extra): each view and slot view over its
#     own snapshot's columns of the contract, so no extra until a publish of R2 holds it; run3 (R2)
#     widens the reader view and slot I, slot J stays without; the drift check clean
#   6 slot J moved by an unrecorded commit (onto a snapshot the builder made, no publish tested) is
#     drift, named; moved back, clean
#   7 (a) to R0, a release before I-9: no slot view left, every asof_ tag where it was, run4's build
#     (R0) exits 0 with its reconcile's drift clean, and OLD_TAG's own drift check over R0 clean
#   8 (b) back to the release: a slot view exactly where the tag holds a snapshot an audited run
#     record names (I and J), none for slot K planted on a snapshot no publish tested; that tag is
#     drift until removed
#   9 (c) and (d) the rollback a failed deploy of the release makes (to R0, its plan's source the
#     attempt) drops every slot view, each step run a second time changes nothing, and forward again,
#     twice, makes I and J once more
#  10 (B1-S9) a slot past its life, planted as a publish of nine days ago left it (its marker
#     today - 9): run6's build passes and its reconcile makes no view for it; its view put back as it
#     stood the day it crossed the bound is pending to the drift check, never drift; the canary's own
#     maintain.py drops the view, then the tag and marker; a read of it fails closed; the reader view,
#     slots I and J and their refs untouched; the drift check clean; a second maintain ages nothing
#
# Exit 0 only when every claim passed: the last line `as-of-slots: 10 PASS, 0 FAIL in <n> s`. One
# container job (rp_start's guard); the lake, the image and the scratch directory go in the trap.
# Until B1-S2's rules name each slot view, claims 2, 5, 8 and 9 fail on a refused slot view.
set -uo pipefail
# shellcheck source=scripts/lib/run-path-lib.sh
. "$(dirname "$0")/../lib/run-path-lib.sh"
rp_start as-of-slots "${1:-}" 10
OLD_TAG=${OLD_TAG:-v3.0.0-alpha.7-rc.3}
CANARY=governance.access-canary

aos_release() {  # aos_release <name> <patch> [noslots]: a release of this tree under $W/<name>, its id in $W/<name>/id
  local d=$W/$1 git
  mkdir -p "$d/clone"
  git ls-files -co --exclude-standard -z | xargs -0 cp --parents -t "$d/clone"
  (cd "$d/clone" && "$2") || die "the patch $2 no longer applies to this tree"
  [ -f "$W/images.json" ] || python3 - docker-compose.yml > "$W/images.json" <<'PY'
import json, re, sys
names = re.findall(r"^  ([a-z][a-z0-9-]*):\n", open(sys.argv[1]).read(), re.M)
print(json.dumps({n: "as-of-slots/placeholder@sha256:" + "0" * 64 for n in names}))
PY
  git=(git -C "$d/clone" -c user.name=as-of-slots -c user.email=as-of-slots@example.org)
  { "${git[@]}" init -q -b main && "${git[@]}" add -A && "${git[@]}" commit -q -m "$P: $1" &&
    "${git[@]}" tag -a "v0.0.0-asof.$1" -m "$P"; } || die "the tree of $1 did not commit"
  uv run --project "$REPO/platform/k2gen" --locked -q k2gen docset --tag "v0.0.0-asof.$1" --repo "$d/clone" --out "$d/set" \
    >> "$W/compile.log" 2>&1 || die "the document set of $1 did not build ($W/compile.log)"
  # noslots: k2gen's own release, its lake emitter writing what it wrote before I-9
  uv run --project "$REPO/platform/k2gen" --locked -q python - "${3:-slots}" release --set "$d/set" --previous none \
    --images "$W/images.json" --out "$d/releases" 2>> "$W/compile.log" <<'PY' | tail -1 | xargs basename > "$d/id"
import json, sys
from k2gen import cli, model
from k2gen.emit import lake
if sys.argv.pop(1) == "noslots":
    real = lake.emit
    def emit(m):
        out = real(m)
        doc = json.loads(out[model.VIEWS])
        del doc["slots"]
        out[model.VIEWS] = json.dumps(doc, indent=2, sort_keys=True) + "\n"
        return {p: t for p, t in out.items() if "__asof_" not in p}
    lake.emit = emit
sys.exit(cli.main(sys.argv[1:]))
PY
  if [ ! -s "$d/id" ] || [ ! -d "$d/releases/$(cat "$d/id")" ]; then tail -20 "$W/compile.log" >&2; die "release $1 did not compile"; fi
}
# shellcheck disable=SC2317  # both called by name, as aos_release's second argument
patch_none() { :; }
# shellcheck disable=SC2317
patch_extra() {  # one more canary column, extra varchar, which the model fills
  python3 - <<'PY'
from pathlib import Path
c = Path("contracts/governance/access-canary/events.odcs.yaml")
text = c.read_text()
column = ("      - name: extra\n        physicalType: varchar\n        required: false\n"
          "        description: A column scripts/verify/as-of-slots.sh adds.\n")
assert text.count("\nroles:\n") == 1
c.write_text(text.replace("\nroles:\n", "\n" + column + "roles:\n"))
m = Path("contracts/governance/access-canary/models/events.sql")
sql = m.read_text()
assert sql.count("\nfrom ") == 1
m.write_text(sql.replace("\nfrom ", ",\n  cast('as-of-extra' as varchar) as extra\nfrom "))
PY
}
aos_release r2 patch_extra && aos_release r0 patch_none noslots
ID2=$(cat "$W/r2/id") ID0=$(cat "$W/r0/id")
RP_MORE="r2 r0"
echo "$P: releases $ID (the release), $ID2 (R2, extra), $ID0 (R0, before I-9)"
rp_image
rp_lake
# deploy.py and what it loads beside it, for its views steps in the tools container (/work/x), and
# OLD_TAG's drift check (/work/aos/old_catalog_drift.py)
for f in scripts/deploy.py scripts/principal-secret.py scripts/verify/catalog_drift.py docker/tools/k2tools.py platform/runs/k2runs.py; do
  mkdir -p "$STATE/x/$(dirname "$f")" && cp "$f" "$STATE/x/$f"
done
mkdir -p "$STATE/aos"
git show "$OLD_TAG:scripts/verify/catalog_drift.py" > "$STATE/aos/old_catalog_drift.py" 2>/dev/null \
  || die "no scripts/verify/catalog_drift.py at $OLD_TAG"

cat > "$W/aos.py" <<'PY'
"""as-of-slots.sh's tools side: every read and write of the lake, and each claim's line."""
import importlib.util, json, os, re, subprocess, sys, time
from datetime import datetime, timedelta, timezone
from pathlib import Path
sys.path[:0] = ["/src/scripts", "/src/scripts/verify"]
import access_verify as av
import catalog_drift as cd
from k2gen import model
from k2gen.emit import lake
from k2gen.model import quote_relation, sql_literal

trino, env = av.connect(Path("/work/env.json"))
LK = f"{env['lakekeeper']}/catalog"
D, RP = Path("/work/aos"), Path("/work/rp")
WH, NS, BNS, T = "governance", "access_canary", "access_canary__base", "events"
VIEW, BASE, RECORD_NAME = f"{WH}.{NS}.{T}", f"{WH}.{BNS}.{T}", f"{WH}_build.{BNS}.{T}"
BUILDER, PUB = "dbt_access_canary", "pub_access_canary"
RECORDS = "governance_build.run_records.run_record"
FULL, DELAYED, SCOPED = "p.canary-full", "p.canary-delayed", "p.canary-scoped"
TODAY = datetime.now(timezone.utc).date()
I, J, K = (model.slot_of(TODAY - timedelta(days=d)) for d in (0, 2, 4))
RULES_WAIT = 15  # three of Trino's 5 s rule refreshes (deploy.REFRESH_S)
cmd, args = sys.argv[1], sys.argv[2:]


def say(passed, text):
    print(f"{'PASS' if passed else 'FAIL'} {text}")
    sys.exit(0 if passed else 1)


def save(name, doc):
    (D / f"{name}.json").write_text(json.dumps(doc, indent=1, default=str))


def load(name):
    return json.loads((D / f"{name}.json").read_text())


def meta():
    return cd.Catalog(LK, WH).table(BNS, T) or {}


def refs():
    return {n: [r["type"], r["snapshot-id"]] for n, r in (meta().get("refs") or {}).items()}


def slot_refs():
    return {n: r for n, r in refs().items() if n.startswith("asof_")}


def commit(updates, requirements=()):
    st, doc = cd.call("POST", f"{cd.Catalog(LK, WH).base}/namespaces/{BNS}/tables/{T}",
                      {"requirements": list(requirements), "updates": updates})
    assert st == 200, f"commit {updates}: HTTP {st} {doc}"


def set_tags(sid, *names):
    commit([{"action": "set-snapshot-ref", "ref-name": n, "type": "tag", "snapshot-id": sid} for n in names])


def remove_refs(*names):
    commit([{"action": "remove-snapshot-ref", "ref-name": n} for n in names])


def newest_audited(table):
    r = trino.ok("svc.runs", f"SELECT snapshot_after FROM {RECORDS} WHERE table_name = {sql_literal(table)} "
                             "AND event = 'audited' AND snapshot_after IS NOT NULL ORDER BY recorded_at DESC LIMIT 1")
    return int(r[0][0]) if r else None


def audited_snapshots(table):
    return {int(r[0]) for r in trino.ok("svc.runs", f"SELECT DISTINCT snapshot_after FROM {RECORDS} WHERE table_name = "
                                                    f"{sql_literal(table)} AND event = 'audited' AND snapshot_after IS NOT NULL")}


def run_audited(run):
    """The snapshot run <run>'s audited record names."""
    r = trino.ok("svc.runs", f"SELECT snapshot_after FROM {RECORDS} WHERE run_id = {sql_literal('access_canary/' + run)} "
                             f"AND event = 'audited' AND table_name = {sql_literal(RECORD_NAME)}")
    return int(r[0][0]) if r else None


def drift(rid):
    return cd.drift(LK, cd.expected(Path("/work/releases") / rid), newest_audited=newest_audited,
                    audited_snapshots=audited_snapshots, left=[])


def views():
    """Each view of the reader namespace: its columns, from its stored SQL, and its owner."""
    c, out = cd.Catalog(LK, WH), {}
    for v in sorted(c.views(NS)):
        s = cd.view_state(c.view(NS, v) or {})
        head = re.split(r"(?i)\bFROM\b", s["sql"][0], maxsplit=1)[0]
        out[v] = {"columns": re.findall(r'"([a-z0-9_]+)"', head), "owner": s["owner"]}
    return out


def read(user, name):
    a = trino.run(user, f"SELECT * FROM {quote_relation(f'{WH}.{NS}.{name}')}")
    if a.error:
        return {"error": f"{a.error}: {a.message[:160]}"}
    cols = [c for c, _ in a.columns]
    return {"columns": cols, "rows": sorted([[str(x) for x in r] for r in a.rows])}


def state(name):
    save(name, {"at": datetime.now(timezone.utc).isoformat(), "refs": refs(), "views": views(), "log": [e["snapshot-id"] for e in meta().get("snapshot-log", [])],
                "snapshots": [s["snapshot-id"] for s in meta().get("snapshots", [])],
                "reads": {u: {v: read(u, v) for v in views()} for u in (FULL, DELAYED, SCOPED)}})


def load_deploy():
    spec = importlib.util.spec_from_file_location("deploy", "/work/x/scripts/deploy.py")
    deploy = importlib.util.module_from_spec(spec)
    sys.modules["deploy"] = deploy
    spec.loader.exec_module(deploy)
    deploy.CATALOG_URI = LK
    # each release's statements from its own k2gen in its tools image: here every release is this tree's
    deploy.statements = lambda ctx, rel, v, old, new: lake.view_update(v, old, new)

    def tools(ctx, rel, *argv, mounts=(), entry="k2tools"):  # DROP_SLOTS, here, with the checkout's catalog_drift
        assert entry == "python3" and argv[0] == "-c", argv[:1]
        r = subprocess.run([sys.executable, *argv], capture_output=True, text=True, env={**os.environ, "PYTHONPATH": "/src/scripts/verify"})
        if r.returncode:
            raise deploy.Failed(r.stderr[-400:])
        return r.stdout

    deploy.tools = tools
    ctx = deploy.Ctx(root=Path("/work/releases"), secrets=Path("/work/secrets/k2"), home=Path("/work/x"), project="as-of-slots",
                     trino=env["trino"], operator="as-of-slots", faults=set(), tmp=Path("/tmp"), say=lambda line: None)
    return deploy, ctx


def swap(rid):
    """deploy's swap (A1): a new relative symlink renamed over the pointer, inside the container."""
    ptr = Path("/work/releases/pointers")
    tmp = ptr / f".trino.{os.getpid()}"
    tmp.unlink(missing_ok=True)
    tmp.symlink_to(f"../{rid}")
    os.replace(tmp, ptr / "trino")


def steps(label, target, *sources, phases=("narrow", "swap", "widen")):
    """deploy's views steps toward `target` from `sources`, as converge runs them (views-narrow, the swap,
    rules-loaded's wait, views-widen), deploy.py's own sync_views; the lines and the state after."""
    lines, error = [], None
    try:  # any failure, the setup's included, is the claim's to name: the state is saved whatever happens
        deploy, ctx = load_deploy()
        # Each release read and checked against its manifest (k2gen.release.read), not deploy.open_release, which
        # also asks every file of the live root to be unwritable: a copy under the lake's state is writable here.
        t, srcs = deploy.k2release.read(Path("/work/releases") / target), [deploy.k2release.read(Path("/work/releases") / s) for s in sources]
        p = deploy.Plan(t, srcs, [], [], False, [], [deploy.views_of(t)[r] for r in sorted(deploy.views_of(t))], [])
        for phase in phases:
            if phase == "swap":
                swap(target)
                time.sleep(RULES_WAIT)
            else:
                lines += deploy.sync_views(ctx, p, phase)
    except Exception as e:
        error = f"{type(e).__name__}: {e}"
    state(label)
    doc = load(label)
    save(label, {**doc, "lines": [x for x in lines if "asof" in x or "slot" in x], "error": error})


def rc(run):
    return (RP / f"{run}.build.rc").read_text().strip()


def slot_views(doc):
    return sorted(v for v in doc["views"] if "__asof_" in v)


def sv(i):
    return f"{T}__asof_{i}"


def builder_snapshot():
    """A snapshot no publish tested: one row INSERTed as the builder, then main back on `audited`."""
    trino.ok(BUILDER, f"INSERT INTO {quote_relation(RECORD_NAME)} (id, region, note, event_ts) VALUES "
                      "(9001, 'north', 'as-of-unrecorded', current_timestamp)")
    sid = refs()["main"][1]
    trino.ok(BUILDER, f"ALTER TABLE {quote_relation(RECORD_NAME)} EXECUTE rollback_to_snapshot({int(refs()['audited'][1])})")
    return sid


if cmd == "plant-past":  # slot J as a publish two days ago left it: on run1's audited snapshot, under its marker
    sid = run_audited("run1")
    assert sid is not None and not any(n.startswith(f"asof_{J}") for n in refs()), refs()
    set_tags(sid, model.slot_tag(J), model.slot_marker(J, TODAY - timedelta(days=2)))
elif cmd == "state":
    state(args[0])
elif cmd == "drift":
    save(f"drift-{args[1]}", drift(args[0]))
elif cmd == "steps":  # steps <label> <target> <source> [...]
    steps(args[0], *args[1:])
elif cmd == "twice":  # twice <label> <target> <source> [...]: the same steps run again on what the first left
    steps(args[0], *args[1:])
    steps(args[0] + "-again", *args[1:])
elif cmd == "tamper":  # slot J onto a snapshot no publish tested, then the drift check, then back
    before = refs()[model.slot_tag(J)][1]
    set_tags(builder_snapshot(), model.slot_tag(J), *(n for n in refs() if n.startswith(f"asof_{J}_")))
    moved = drift(args[0])
    set_tags(before, model.slot_tag(J), *(n for n in refs() if n.startswith(f"asof_{J}_")))
    save("tamper", {"moved": moved, "back": drift(args[0])})
elif cmd == "plant-unaudited":  # slot K and its marker on a snapshot no publish tested
    set_tags(builder_snapshot(), model.slot_tag(K), model.slot_marker(K, TODAY - timedelta(days=4)))
elif cmd == "unplant":
    found = drift(args[0])
    remove_refs(*(n for n in refs() if n == model.slot_tag(K) or n.startswith(f"asof_{K}_")))
    save("unplant", {"planted": found, "removed": drift(args[0])})
elif cmd == "olddrift":  # OLD_TAG's own drift check over a release before I-9
    spec = importlib.util.spec_from_file_location("old_catalog_drift", D / "old_catalog_drift.py")
    old = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(old)
    save("olddrift", old.drift(LK, old.expected(Path("/work/releases") / args[0]), newest_audited=newest_audited))
elif cmd == "policy":  # slot view J under its reader view's policy, evaluated now (I-9): counted as each reader
    rel = quote_relation(f"{WH}.{NS}.{sv(J)}")

    def count(user, where):
        a = trino.run(user, f"SELECT count(*) FROM {rel} WHERE {where}")
        return f"{a.error}: {a.message[:120]}" if a.error else int(a.rows[0][0])

    save("policy", {"young": count(DELAYED, "event_ts > current_timestamp - INTERVAL '20' MINUTE"),
                    "note": count(DELAYED, "note IS NOT NULL"), "delayed_rows": count(DELAYED, "true"),
                    "scoped_out": count(SCOPED, "region <> 'north'")})
elif cmd == "versioned":  # FOR VERSION AS OF on a slot view, and on the reader view, as the full reader
    save("versioned", {v: av.unsupported(trino.run(FULL, f"SELECT * FROM {quote_relation(f'{WH}.{NS}.{v}')} FOR VERSION AS OF 1"))[0]
                       for v in (T, sv(I), sv(J))})
elif cmd == "plant-stale":  # a slot of nine days ago, as its publish left it: on run1's audited snapshot
    day = TODAY - timedelta(days=9)
    k, sid = model.slot_of(day), run_audited("run1")
    assert k not in (I, J) and not any(n.startswith(f"asof_{k}") for n in refs()), refs()
    set_tags(sid, model.slot_tag(k), model.slot_marker(k, day))
    save("stale-planted", {"k": k, "sid": sid})
elif cmd == "stand-stale":  # its view, as it stood the day the slot crossed the bound
    k, sid = load("stale-planted")["k"], load("stale-planted")["sid"]
    entry = next(s for s in json.loads((Path("/work/releases") / args[0] / model.VIEWS).read_text())["slots"]
                 if s["slotOf"] == VIEW and s["slot"] == k)
    v = model.View(entry["relation"], entry["base"], tuple(entry["columns"]), entry["owner"], k, VIEW)
    trino.ok(PUB, lake.create_view(v, cd.columns_at(meta(), sid)))
    save("stale-before", {"k": k, "refs": refs(), "views": views(), "drift": drift(args[0])})
elif cmd == "aged":  # aged <release> <label>: after a maintain
    k = load("stale-before")["k"]
    a = trino.run(FULL, f"SELECT * FROM {quote_relation(f'{WH}.{NS}.{sv(k)}')}")
    save(f"aged-{args[1]}", {"refs": refs(), "views": views(), "drift": drift(args[0]), "read": f"{a.error}: {a.message[:120]}"})
elif cmd == "claim":
    name = args[0]
    tag_i, mark_i = model.slot_tag(I), model.slot_marker(I, TODAY)
    if name == "publish":
        one, two = load("run1"), load("run2")
        r1, r2, s1, s2 = run_audited("run1"), run_audited("run2"), one["refs"], two["refs"]
        marks = [n for n in s2 if n.startswith(f"asof_{I}_")]
        ok = (rc("run1") == rc("run2") == "0" and r1 and r2 and r1 != r2
              and s1["audited"][1] == s1[tag_i][1] == s1[mark_i][1] == r1
              and s2["audited"][1] == s2[tag_i][1] == s2[mark_i][1] == r2 and marks == [mark_i]
              and all(s2[n] == ["tag", r2] for n in (tag_i, mark_i))
              and s2[model.slot_tag(J)][1] == r1 and {sv(I), sv(J)} <= set(two["views"]))
        say(ok, f"publish: run1 and run2 each moved audited, {tag_i} and {mark_i} onto its tested snapshot ({r1}, then {r2}), "
            f"each its audited record's, {mark_i} slot {I}'s one marker; slot {J} (two days ago) stayed on {r1}; "
            f"slot views {I} and {J} made by the wrapper")
    elif name == "reads":
        one, two, ver = load("run1"), load("run2"), load("versioned")
        same = all(two["reads"][u][sv(I)] == two["reads"][u][T] and "error" not in two["reads"][u][T] for u in (FULL, DELAYED, SCOPED))
        j_full = two["reads"][FULL][sv(J)] == one["reads"][FULL][T]
        pol = load("policy")
        j_scoped = two["reads"][SCOPED][sv(J)].get("columns") == one["reads"][SCOPED][T].get("columns") and pol["scoped_out"] == 0
        j_delayed = (two["reads"][DELAYED][sv(J)].get("columns") == two["reads"][DELAYED][T].get("columns")
                     and pol["young"] == 0 and pol["note"] == 0 and isinstance(pol["delayed_rows"], int))
        say(same and j_full and j_scoped and j_delayed and all(ver.values()),
            f"reads: slot view {I} read as the reader view by each canary reader; slot view {J} run1's rows to the full reader, "
            f"north alone to the scoped one, note masked and nothing younger than 20 minutes to the delayed one ({load('policy')}); "
            f"FOR VERSION AS OF an error on {sorted(ver)}: {ver}")
    elif name == "drift":
        found = load(f"drift-{args[1]}")
        say(found["differences"] == [], f"drift ({args[1]}): {len(found['differences'])} difference(s) {found['differences'][:3]}, "
            f"{len(found['pending'])} pending, {len(found['skipped'])} skipped")
    elif name == "maintain":
        lines = (RP / "expire.out").read_text().strip().splitlines()
        got = json.loads(lines[-1]) if lines else {}
        before, after = load("pre-expire"), load("post-expire")
        kept = before["refs"] == after["refs"] and all(n in after["refs"] for n in (tag_i, model.slot_tag(J)))
        same = after["reads"][FULL][sv(J)] == before["reads"][FULL][sv(J)] and after["reads"][FULL][sv(I)] == before["reads"][FULL][sv(I)]
        print(f"INFO maintain: snapshots {len(before['snapshots'])} -> {len(after['snapshots'])}; snapshot log {before['log']} -> "
              f"{after['log']}; slot {J}'s snapshot {after['refs'][model.slot_tag(J)][1]} "
              f"{'still' if after['refs'][model.slot_tag(J)][1] in after['log'] else 'no longer'} in the log")
        say(got.get("code") == 0 and kept and same, f"maintain: exit {got.get('code')}, expired {got.get('expired')}, every slot ref "
            f"kept on its snapshot ({sorted(after['refs'])}), slot views {I} and {J} read the same rows")
    elif name == "column":
        dep, three, d3 = load("to-r2"), load("run3"), load("drift-run3")
        cols = lambda doc, v: doc["views"].get(v, {}).get("columns", [])
        ok = (dep["error"] is None and "extra" not in cols(dep, T) and "extra" not in cols(dep, sv(I)) and "extra" not in cols(dep, sv(J))
              and rc("run3") == "0" and "extra" in cols(three, T) and "extra" in cols(three, sv(I)) and "extra" not in cols(three, sv(J))
              and d3["differences"] == [])
        say(ok, f"column: deploy's views steps to R2 kept each view on its snapshot's columns ({dep['error'] or 'no error'}); run3 "
            f"exit {rc('run3')} widened the reader view and slot {I}, slot {J} stayed without extra; drift {d3['differences'][:2]}")
    elif name == "tamper":
        t = load("tamper")
        named = [d for d in t["moved"]["differences"] if f"asof_{J} = " in d and "no audited run record" in d]
        say(bool(named) and t["back"]["differences"] == [], f"tamper: slot {J} on an unrecorded snapshot named ({named[:1]}); moved back, "
            f"{len(t['back']['differences'])} difference(s)")
    elif name == "to-r0":
        dep, four, od = load("to-r0"), load("run4"), load("olddrift")
        asof = lambda doc: {k: v for k, v in doc["refs"].items() if k.startswith("asof_")}
        before = asof(load("run3"))
        ok = (dep["error"] is None and slot_views(dep) == [] and asof(dep) == asof(four) == before and before
              and rc("run4") == "0" and od["differences"] == [])
        say(ok, f"to-r0: deploy's views steps to a release before I-9 ({dep['error'] or 'no error'}) left slot views {slot_views(dep)}, "
            f"every asof_ tag where it was; run4 (R0) exit {rc('run4')}, its reconcile's drift clean; the old drift check: "
            f"{od['differences'][:2] or 'clean'}")
    elif name == "forward":
        dep, gone = load("forward"), load("unplant")
        named = [d for d in gone["planted"]["differences"] if f"asof_{K} = " in d]
        say(dep["error"] is None and slot_views(dep) == sorted([sv(I), sv(J)]) and named and gone["removed"]["differences"] == [],
            f"forward: deploy's views steps back to the release made slot views {slot_views(dep)} (the audited tags {I} and {J}), "
            f"none for slot {K} on an untested snapshot, which drift names ({named[:1]}); removed, clean")
    elif name == "aged":
        pre, first, again = load("stale-before"), load("aged-first"), load("aged-again")
        k = pre["k"]
        out = [json.loads(((RP / f).read_text().strip().splitlines() or ["{}"])[-1]) for f in ("run5.maintain.out", "run5.maintain.2.out")]
        keep = lambda doc: ({n: r for n, r in doc["refs"].items() if not n.startswith(f"asof_{k}")},
                            {v: d for v, d in doc["views"].items() if v != sv(k)})
        ok = (rc("run6") == "0" and sv(k) not in load("run6")["views"]
              and pre["drift"]["differences"] == [] and any(f"__asof_{k}: its day" in x for x in pre["drift"]["pending"])
              and sv(k) in pre["views"] and sv(k) not in first["views"] and not first["read"].startswith("None")
              and not any(n.startswith(f"asof_{k}") for n in first["refs"]) and keep(pre) == keep(first)
              and first["drift"]["differences"] == [] and out[0].get("exit") == 0
              and f"{WH}.{NS}.{sv(k)}" in out[0].get("slotsAged", {}).get("views", [])
              and out[1].get("exit") == 0 and out[1].get("slotsAged") == {"views": [], "refs": [], "moved": []}
              and (again["refs"], again["views"]) == (first["refs"], first["views"]))
        say(ok, f"aged: slot {k}, nine days old: run6 exit {rc('run6')}, its reconcile made no view; pending to the drift check "
            f"({len(pre['drift']['differences'])} difference(s)); "
            f"maintain dropped its view and refs ({out[0].get('slotsAged')}), its read fails ({first['read'][:60]}), the reader view "
            f"and slots {I} and {J} untouched, drift {first['drift']['differences'][:2] or 'clean'}; a second maintain: {out[1].get('slotsAged')}")
    elif name == "rollback":
        back, again, fwd, fwd2 = load("rollback"), load("rollback-again"), load("forward2"), load("forward2-again")
        ok = (all(d["error"] is None for d in (back, again, fwd, fwd2)) and slot_views(back) == slot_views(again) == []
              and back["refs"] == again["refs"] and slot_views(fwd) == slot_views(fwd2) == sorted([sv(I), sv(J)])
              and fwd["views"] == fwd2["views"])
        say(ok, f"rollback: the failed deploy's rollback to R0 dropped every slot view, a second run changed nothing; forward twice "
            f"made {slot_views(fwd)} and then nothing more")
    else:
        sys.exit(f"unknown claim {name!r}")
else:
    sys.exit(f"unknown command {cmd!r}")
PY
aos() { bash "$L" py "$P" - "$@" < "$W/aos.py"; }
c() {  # c <claim> [args]: the probe's claim line, numbered; a FAIL stops the run
  local out code
  out=$(aos claim "$@" 2>&1); code=$?
  claimed "$1" "$out" $code
}
spark_expire() {  # maintain's expire_snapshots for the canary, the base at a 1-day retention, two days on
  docker exec -i -w "/k2/releases/$ID/platform/docker/lake" "$SPARK" python3 - "$ID" > "$RP/expire.out" 2> "$RP/expire.err" <<'PY'
import json, sys
from datetime import timedelta

import connector as C
import maintain as M
from spark_conf import lake_session

root = f"/k2/releases/{sys.argv[1]}/compiled"
p = json.load(open(f"{root}/products/governance.access-canary/pipeline.json"))
retention = json.load(open(f"{root}/lake/retention.json"))
retention["governance.access_canary__base.events"] = 1
spark = lake_session("as-of-slots", key=M.PASS_KEYS["maintain"], catalogs=["governance_build"])
code, expired, unbuilt = M.expire_snapshots(p, retention, M.MaintainLake(spark), C.now() + timedelta(days=2))
spark.stop()
print(json.dumps({"code": code, "expired": expired, "unbuilt": unbuilt}))
PY
  echo "$P: maintain's expiry two days on exit $?"
}

build "$ID" "$CANARY" run1;  aos state run1 || die "no state after run1"
aos plant-past || die "slot J could not be planted"
build "$ID" "$CANARY" run2;  aos state run2; aos policy; aos versioned; aos drift "$ID" run2
c publish
c reads
c drift run2
aos state pre-expire; spark_expire; aos state post-expire
c maintain
aos steps to-r2 "$ID2" "$ID"
build "$ID2" "$CANARY" run3; aos state run3; aos drift "$ID2" run3
c column
aos tamper "$ID2"
c tamper
aos steps to-r0 "$ID0" "$ID2"
build "$ID0" "$CANARY" run4; aos state run4; aos olddrift "$ID0"
c to-r0
aos plant-unaudited
aos steps forward "$ID" "$ID0"; aos unplant "$ID"
c forward
aos twice rollback "$ID0" "$ID"
aos twice forward2 "$ID" "$ID0"
c rollback
aos plant-stale "$ID"
build "$ID" "$CANARY" run6; aos state run6
aos stand-stale "$ID"
TP=$CANARY task "$ID" run5 maintain
aos aged "$ID" first
TRY=2 TP=$CANARY task "$ID" run5 maintain
aos aged "$ID" again
c aged
finish
