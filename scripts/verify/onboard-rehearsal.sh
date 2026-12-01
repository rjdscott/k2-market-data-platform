#!/usr/bin/env bash
# W4-5a (M6): one paged public-API product end to end on ONE throwaway lake (prefix onboard-rehearsal),
# from a release of this tree compiled here, before its branch deploys: the only proof of the paged
# path through docker/fetch/fetch.py and docker/lake/connector.py beyond their unit tests.
#
#   bash scripts/verify/onboard-rehearsal.sh <domain>.<product>     # macro-economy.world-gdp
#
# The product's tasks run in the shape docker/airflow/dags/factory.py gives them, each the release's own
# code (scripts/lib/run-path-lib.sh): fetch, load, audit, publish, build; a second run as the factory
# runs an unchanged fetch (exit 10 skips load, audit and publish; build runs). The fetch is real: the
# fetch image built from this tree, as oneshot.py runs it (read-only root, no capability, the release
# read-only, the DAG's spool directory alone, oneshots.json's limits), on an egress network of its own
# that nothing else joins, under fetch.py's own address guard, against the product's own url and
# params at its connector's pace (minIntervalS). Two differences from the stack: the spool is the
# lake's directory, bind-mounted, so the fetch runs as the host user (the image's 10002 could not write
# it), and the network is <prefix>-egress, not k2-egress.
#
# Claims, one PASS or FAIL line each, then `onboard-rehearsal: <n> PASS, <m> FAIL in <s> s`; a FAIL stops
# the run, since each claim builds on the lake the one before left:
#   1 the fetch exits 0 and walks every page, 1, 2, ... to the stop page (no records at `records`, one
#     page past the pages page 1 states), at most maxPages, each HTTP 200 from an allowed
#     host at a public address, its query the product's params and its page number, the pages at least
#     minIntervalS apart; every page states one total and the product's per_page; rows.jsonl holds the total
#   2 load lands each page but the stop page as its own object at its landing key, with its own
#     landing_files row; the stop page has neither; its rows staged on `audit` number the stated total
#   3 audit passes every declared check (its audit_checks rows); publish moves bronze main to the staged
#     snapshot, which holds the stated total; the build passes its tests (dq_test_results), each output
#     audited = main with one row per bronze business key, the stated total
#   4 every SQL row of the release's access expectations on the product's reader views holds: a reader
#     reads every row with exactly its visible columns (p.analyst-a, for world-gdp), a denied principal is
#     refused (p.canary-full)
#   5 a second run with nothing changed: the fetch exits 10 and spools nothing, no landing object or
#     landing_files row, bronze unmoved; the build passes with the same rows, audited = main
#   6 the catalog site the release's own generator renders (--no-facts) has the product's page, and
#     scripts/verify/catalog-site.sh passes it
#
# Nothing fetched is printed or kept: the lines name counts, pages, checks, exits and snapshot ids, and the
# spool, the landing and the task logs die with the throwaway (KEEP is ignored here).
# One container job (run-path-lib.sh's guards); a killed run leaves the lake to
# `bash scripts/lib/throwaway-lake.sh down onboard-rehearsal`, the network to `docker network rm
# onboard-rehearsal-egress` and the images to `docker rmi dbt-runner:onboard-rehearsal fetch:onboard-rehearsal`.
set -uo pipefail
# shellcheck source=scripts/lib/run-path-lib.sh
. "$(dirname "$0")/../lib/run-path-lib.sh"
PRODUCT=${1:?usage: $0 <domain>.<product>, a public-api product with pagination page (macro-economy.world-gdp)}
# shellcheck disable=SC2034  # read by run-path-lib.sh's rp_cleanup: nothing fetched outlives the throwaway
KEEP=
P=onboard-rehearsal W=$(mktemp -d "$HOME/.k2-onboard-release.XXXXXX")  # the release's scratch, before rp_start's
C=$W
trap 'chmod -R u+w "$C"; rm -rf "$C"' EXIT
rp_fail_release 'pass' base  # no plant: a release of this tree
IDB=$IDF IDF=
rp_start "$P" "$C/base/releases/$IDB" 6
EGRESS=$P-egress FETCH_IMAGE=fetch:$P
trap 'rp_cleanup; docker network rm "$EGRESS" >/dev/null 2>&1; docker rmi -f "$FETCH_IMAGE" >/dev/null 2>&1; chmod -R u+w "$C"; rm -rf "$C"' EXIT
read -r DAG FETCH_CPUS FETCH_MEMORY FETCH_TIMEOUT < <(python3 - "$REL" "$PRODUCT" <<'PY'
import json, sys
from pathlib import Path
r, product = Path(sys.argv[1]), sys.argv[2]
f = r / "compiled/products" / product / "pipeline.json"
doc = json.loads(f.read_text()) if f.is_file() else {}
c, k = doc.get("connector") or {}, json.loads((r / "compiled/oneshots.json").read_text())["oneshots"]["fetch"]
if (c.get("kind"), c.get("pagination")) == ("public-api", "page"):  # factory.FETCH_TIMEOUT unless the product's timeoutMinutes
    print(doc["dagId"], k["cpus"], k["memory"], 60 * doc["schedule"].get("timeoutMinutes", 10))
PY
)
[ -n "${DAG:-}" ] || die "$PRODUCT is not a public-api product with pagination page in release $ID"

rp_fetch() {  # rp_fetch <run>: the product's fetch one-shot, as factory.PinnedOneShot and oneshot.py run it
  local t0; t0=$(date +%s.%N)
  # oneshot.py's helper makes /spool/<dagId> in a container first; here the tools one, as the host user,
  # so the Spark container sees the directory as it sees every spool entry run-path.sh writes
  bash "$L" py "$P" -c 'import os, sys; os.makedirs(sys.argv[1], exist_ok=True)' "/work/spool/$DAG" || die "no spool directory $DAG"
  K2_RELEASE=$ID timeout "$FETCH_TIMEOUT" docker run --rm --name "$P-fetch-$DAG" --label "k2.throwaway=$P" --pull never \
    --read-only --tmpfs /tmp:rw,noexec,nosuid,size=64m --cap-drop ALL --security-opt no-new-privileges --pids-limit 256 \
    --user "$(id -u):$(id -g)" --cpus "$FETCH_CPUS" --memory "$FETCH_MEMORY" --network "$EGRESS" -e K2_RELEASE \
    --mount "type=bind,source=$STATE/releases/$ID,target=/k2/releases/$ID,readonly" \
    --mount "type=bind,source=$STATE/spool/$DAG,target=/spool/$DAG" \
    "$FETCH_IMAGE" k2-fetch --release "$ID" --product "$PRODUCT" --run-id "$DAG/$1" --ds "$(date -u +%F)" \
    > "$RP/$1.fetch.out" 2> "$RP/$1.fetch.err"
  echo $? > "$RP/$1.fetch.rc"
  timed "$1.fetch" "$t0"
  echo "$P: $1 fetch exit $(cat "$RP/$1.fetch.rc")"
}
oprobe() { bash "$L" py "$P" - "$1" "$ID" "$PRODUCT" "${@:2}" <<< "$OPROBE"; }  # oprobe <state|claim> [args]: OPROBE below
oclaim() {  # oclaim <name> [runs]: the probe's one line, numbered; a FAIL stops the run
  local out code
  out=$(oprobe claim "$@" 2>&1)
  code=$?
  claimed "$1" "$out" $code
}
rp_site() {  # claim 6: the release's own generator (no Trino: --no-facts), then catalog-site.sh's check of every page
  local page out code
  page=$(python3 -c 'import json, sys; d = json.load(open(sys.argv[1])); print(d["domain"] + "/" + d["name"] + "/index.html")' \
    "$REL/compiled/catalog/products/$PRODUCT.json")
  python3 "$REL/platform/platform/catalog-site/k2site.py" --release "$REL" --out "$W/site" --no-facts > "$W/site.log" 2>&1
  out=$(bash scripts/verify/catalog-site.sh "$REL" "$W/site/current" 2>&1)
  code=$?
  if [ "$code" = 0 ] && [ -f "$W/site/current/$page" ]; then
    out="$out"$'\n'"PASS the release's catalog site has the product's page, $page: $(tail -1 <<< "$out")"
  else
    code=1 out="$out"$'\n'"FAIL the release's catalog site: $page $([ -f "$W/site/current/$page" ] && echo present || echo missing); $(tail -1 <<< "$out")"
  fi
  claimed site "$out" $code
}

OPROBE=$(cat <<'PY'
"""onboard-rehearsal.sh's reads and claims, in the throwaway lake's tools container: /work the lake's
state, /work/rp the run's files, /work/spool what the fetch one-shot wrote.

    - state <release id> <product> <run>           refs and counts after the run, to rp/state-<run>.json
    - claim <release id> <product> <name> [runs]   one PASS or FAIL line; exit 1 on a FAIL

Every line names counts, pages, checks, exits or snapshot ids: never a fetched value."""
import functools
import ipaddress
import json
import sys
import urllib.parse
from datetime import datetime
from pathlib import Path

sys.path[:0] = ["/src/scripts", "/src/scripts/verify"]
import access_verify as av  # noqa: E402
import catalog_drift as cd  # noqa: E402
from k2gen import docset, model  # noqa: E402
from k2gen.model import sql_literal  # noqa: E402

WORK = Path("/work")
RP, SPOOL = WORK / "rp", WORK / "spool"
cmd, rid, product, *args = sys.argv[1:]
release = WORK / "releases" / rid
p = json.loads((release / model.pipeline_path(product)).read_text())
c, dag, [bronze], outputs, BUILDER = p["connector"], p["dagId"], p["bronze"], p["build"]["outputs"], p["build"]["writer"]
sys.path.insert(0, str(release / "platform/docker/lake"))
import connector  # noqa: E402  the release's own: its landing key and check names
KEY = [k for k in bronze["key"] if k not in (connector.LINEAGE, connector.FETCHED_AT)]  # a row across fetches
KEY_SQL = ", ".join(f'"{k}"' for k in KEY)  # quoted: year is a keyword in Trino's grammar


@functools.cache
def lake():  # (Trino as any principal, env.json); only the reads that need the lake connect
    return av.connect(WORK / "env.json")


def refs(rel):  # a table's refs by the catalog, `lake.` being warehouse k2
    catalog, ns, t = rel.split(".")
    meta = cd.Catalog(f"{lake()[1]['lakekeeper']}/catalog", "k2" if catalog == "lake" else catalog.removesuffix("_build")).table(ns, t) or {}
    return {n: r["snapshot-id"] for n, r in (meta.get("refs") or {}).items()}


def count(sql, user=BUILDER):
    a = lake()[0].run(user, sql)
    return None if a.error else a.rows[0][0]


def text(label, ext="out"):
    f = RP / f"{label}.{ext}"
    return f.read_text(errors="replace") if f.exists() else ""


def rc(label):
    t = text(label, "rc").strip()
    return int(t) if t else None


def result(label):  # the last stdout line: a Spark task's result, the build's XCom line
    lines = [x for x in text(label).splitlines() if x.strip()]
    try:
        return json.loads(lines[-1])
    except (ValueError, IndexError):
        return {}


REASONS = ("fetch failed", "fetch refused", "load refused", "audit refused", "publish refused", "k2-dbt:")


def task(label, want=0):  # its exit and the platform's own refusal line (hosts, keys, ids); never a parse message, which may quote the page
    got, said = rc(label), next((x.strip() for x in reversed(text(label, "err").splitlines()) if x.strip().startswith(REASONS)), "")
    said = "the parse failed" if label.endswith(".fetch") and got == 30 else said[:200]
    failed = result(label).get("failed") if isinstance(result(label), dict) else None
    return got == want, f"{label} exit {got} (want {want}){': ' + said if said else ''}{f'; failed checks {failed}' if failed else ''}"


def tagged(r):
    return r.get("main") is not None and r.get("audited") == r.get("main")


def state(run):
    return json.loads((RP / f"state-{run}.json").read_text())


def facts(run):  # landing_files and audit_checks of the product, read by Spark after the run
    return json.loads([x for x in text(f"facts-{run}").splitlines() if x.strip()][-1])


def objects(run):  # k2-landing's keys after the run (mc ls --json)
    return sorted(json.loads(x)["key"] for x in text(f"objects-{run}", "json").splitlines() if x.strip())


def fetched(run):  # the run's spool entry and fetch.json's pages
    entry = SPOOL / dag / run
    f = entry / "fetch.json"
    return entry, (json.loads(f.read_text()).get("pages") or []) if f.exists() else []


def page(entry, pg):  # a spooled page as [metadata, records], or None
    try:
        doc = json.loads((entry / pg["raw"]).read_bytes())
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return doc if isinstance(doc, list) and len(doc) == 2 and isinstance(doc[0], dict) else None


def stated(run):  # the publisher's total, page 1's metadata
    entry, pages = fetched(run)
    doc = page(entry, pages[0]) if pages else None
    return doc[0].get("total") if doc else None


def public(address):
    try:
        return ipaddress.ip_address(address).is_global
    except ValueError:
        return False


def verdict(title, checks, good):
    bad = [d for ok, d in checks if not ok]
    print(f"{'FAIL' if bad else 'PASS'} {title}: {bad[0] if bad else good}", flush=True)
    sys.exit(1 if bad else 0)


if cmd == "state":
    t = bronze["table"]
    (RP / f"state-{args[0]}.json").write_text(json.dumps({
        "bronze": refs(t), "landing": refs(p["landing"]["log"]),
        "bronze_rows": count(f"SELECT count(*) FROM {t}"),
        "bronze_keys": count(f"SELECT count(*) FROM (SELECT DISTINCT {KEY_SQL} FROM {t})"),
        "outputs": {o: {"refs": refs(o), "rows": count(f"SELECT count(*) FROM {o}")} for o in outputs}}, indent=1))
    sys.exit(0)
name = args[0]
if name == "fetch":
    run = args[1]
    entry, pages = fetched(run)
    docs = [page(entry, pg) for pg in pages]
    metas, held = [d[0] if d else {} for d in docs], [len(d[1] or []) if d else None for d in docs]
    n, first = len(pages), (metas or [{}])[0]
    total, per_page = first.get("total"), first.get("per_page")
    at = [datetime.fromisoformat(pg["fetchedAt"]) for pg in pages]
    gaps = [(b - a).total_seconds() for a, b in zip(at, at[1:])]
    params = {k: [v] for k, v in c.get("params", {}).items()}
    queries = [urllib.parse.parse_qs(urllib.parse.urlsplit(pg.get("url", "")).query) for pg in pages]
    rows = (entry / "rows.jsonl").read_text().splitlines() if (entry / "rows.jsonl").exists() else None
    verdict(f"the fetch walks every page to the stop page, at the connector's pace, from {', '.join(c['allowHosts'])}", [
        task(f"{run}.fetch"),
        (2 <= n <= c["maxPages"] and [pg.get("page") for pg in pages] == list(range(1, n + 1)),
         f"{n} pages listed (maxPages {c['maxPages']}), numbered {[pg.get('page') for pg in pages]}"),
        (all(docs) and all(pg.get("raw") == f"raw.{pg['page']}.json" for pg in pages),
         f"pages not spooled as [metadata, records] (a DAG's first fetch keeps every page): {[pg.get('page') for pg, d in zip(pages, docs) if not d]}"),
        (all(pg.get("httpStatus") == 200 and urllib.parse.urlsplit(pg.get("finalUrl", "")).hostname in c["allowHosts"]
             and public(pg.get("address") or "") for pg in pages), "a page is not HTTP 200 from an allowed host at a public address"),
        (queries == [{**params, "page": [str(i)]} for i in range(1, n + 1)], "a page's query is not the product's params and its page number"),
        (all(g >= c["minIntervalS"] for g in gaps), f"pages {min(gaps, default=0):.2f} s apart at the least, minIntervalS {c['minIntervalS']}"),
        (n >= 2 and all(held[:-1]) and held[-1] == 0 and first.get("pages") == n - 1,
         f"records a page {held}; page 1 states {first.get('pages')} pages"),
        (type(total) is int and str(per_page) == c.get("params", {}).get("per_page")
         and all((m.get("total"), m.get("per_page")) == (total, per_page) for m in metas),
         f"page 1 states total {total} and per_page {per_page} (the product's {c.get('params', {}).get('per_page')}); "
         f"the pages state {sorted({(m.get('total'), m.get('per_page')) for m in metas}, key=str)}"),
        (rows is not None and len(rows) == total, f"rows.jsonl {None if rows is None else len(rows)} rows, the stated total {total}")],
        f"{n} pages, {n - 1} with records and page {n} the stop page (none at {c['records']}); {sum(pg['bytes'] for pg in pages)} bytes; "
        f"at least {min(gaps, default=0):.1f} s apart (minIntervalS {c['minIntervalS']}), {(at[-1] - at[0]).total_seconds() if at else 0:.0f} s "
        f"first to last; {len(rows or [])} rows, the stated total")
elif name == "load":
    run = args[1]
    _, pages = fetched(run)
    *walked, stop = pages or [{}]
    load, f, keys, total = result(f"{run}.load"), facts(run), objects(run), stated(run)
    want = sorted(connector.object_key(p, pg, pg["sha256"]) for pg in walked)
    mine = [k for k in keys if k.startswith(p["landing"]["prefix"])]
    landed = [r for r in f["landing"] if r[2] == f"{dag}/{run}"]  # object_key, sha256, batch_id, parsed
    verdict("load lands each page but the stop page as its own object with its own landing_files row, and stages every row", [
        task(f"{run}.load"),
        (load.get("pages") == [pg["page"] for pg in walked] and load.get("stopPage") == stop.get("page"),
         f"load's pages {load.get('pages')} and stop page {load.get('stopPage')}, fetch.json's {[pg['page'] for pg in walked]} and {stop.get('page')}"),
        (mine == want, f"k2-landing holds {len(mine)} objects of the product, {len(set(mine) & set(want))} of them the {len(want)} pages' keys"),
        (not any(stop.get("sha256", "-") in k for k in keys) and stop.get("sha256") not in {r[1] for r in f["landing"]},
         f"the stop page, page {stop.get('page')}, has an object or a landing_files row"),
        (sorted(r[1] for r in landed) == sorted(pg["sha256"] for pg in walked) and all(r[3] is True for r in landed),
         f"{len(landed)} landing_files rows of the batch for {len(walked)} pages, parsed {sorted({r[3] for r in landed}, key=str)}"),
        (load.get("rows") == total, f"{load.get('rows')} rows staged on audit, the stated total {total}")],
        f"{len(want)} objects and {len(landed)} landing_files rows, one per page; page {stop.get('page')}, the stop page, neither; "
        f"{load.get('rows')} rows staged on audit, the stated total")
elif name == "build":
    run = args[1]
    s, f, total = state(run), facts(run), stated(run)
    load, pub, xcom = result(f"{run}.load"), result(f"{run}.publish"), result(f"{run}.build")
    checked, want = {r[1]: r[2] for r in f["checks"] if r[0] == f"{dag}/{run}"}, connector.check_names(bronze)
    tests = {}
    for ns in sorted({o.rsplit(".", 1)[0] for o in outputs}):
        a = lake()[0].run(BUILDER, f"SELECT status, count(*) FROM {ns}.{model.TEST_RESULTS} WHERE run_id = {sql_literal(f'{dag}/{run}')} GROUP BY status")
        tests[ns] = a.says() if a.error else dict(a.rows)
    verdict("audit passes every declared check, publish moves bronze main, the build passes its tests and publishes", [
        task(f"{run}.audit"),
        (sorted(checked) == sorted(want) and all(checked.values()),
         f"audit_checks of the batch: failed {sorted(k for k, v in checked.items() if not v)}, missing {sorted(set(want) - set(checked))}"),
        task(f"{run}.publish"),
        (s["bronze"].get("main") == load.get("snapshotAfter") == pub.get("snapshotAfter") is not None
         and pub.get("snapshotBefore") != pub.get("snapshotAfter"),
         f"bronze refs {s['bronze']}; load staged {load.get('snapshotAfter')}; publish {pub.get('snapshotBefore')} -> {pub.get('snapshotAfter')}"),
        (s["bronze_rows"] == total, f"bronze main holds {s['bronze_rows']} rows, the stated total {total}"),
        task(f"{run}.build"),
        (xcom.get("exit") == 0, f"the build's XCom line exit {xcom.get('exit')}"),
        (all(tagged(s["outputs"][o]["refs"]) for o in outputs), f"outputs' refs {[s['outputs'][o]['refs'] for o in outputs]}"),
        (bool(tests) and all(isinstance(t, dict) and set(t) == {"pass"} for t in tests.values()), f"{model.TEST_RESULTS} of the run {tests}"),
        (all(s["outputs"][o]["rows"] == s["bronze_keys"] == total for o in outputs),
         f"output rows {[s['outputs'][o]['rows'] for o in outputs]}, bronze's distinct ({', '.join(KEY)}) {s['bronze_keys']}, the stated total {total}")],
        f"{len(checked)} checks passed; bronze main {s['bronze'].get('main')} holds {s['bronze_rows']} rows; "
        f"{sum(sum(t.values()) for t in tests.values() if isinstance(t, dict))} tests passed; {', '.join(o.split('.')[-1] for o in outputs)} "
        f"audited = main, one row per ({', '.join(KEY)}), the stated total")
elif name == "readers":
    s, trino = state(args[1]), lake()[0]
    rows_of = {o.split(".", 1)[1]: s["outputs"][o]["rows"] for o in outputs}  # <namespace>.<table> -> rows
    readers = {v["relation"]: rows_of[v["base"].split(".", 1)[1]] for v in json.loads((release / model.VIEWS).read_text())["views"]
               if v["base"].split(".", 1)[1] in rows_of}
    m = model.load(docset.read(release / "documents"))
    rows = [e for e in m.expectations if isinstance(e, (model.TableExpectation, model.DeniedExpectation))
            and e.table in readers and "sql" in e.via]
    checks, done = [(bool(rows), f"no SQL row of the release's access expectations names {sorted(readers)}")], []
    for e in rows:
        if isinstance(e, model.DeniedExpectation):
            a = trino.run(e.principal, f"SELECT count(*) FROM {e.table}")
            checks.append((a.error == av.DENIED, f"{e.principal} on {e.table}: {a.says()}, want {av.DENIED}"))
            done.append(f"{e.principal} refused")
        else:
            cols, n = trino.run(e.principal, f"SELECT * FROM {e.table} LIMIT 0"), count(f"SELECT count(*) FROM {e.table}", e.principal)
            seen = sorted(x for x, _ in cols.columns)
            checks.append((not cols.error and seen == sorted(e.visible) and n == readers[e.table] > 0,
                           f"{e.principal} on {e.table}: {cols.says()}, columns {seen}, {n} rows of {readers[e.table]}"))
            done.append(f"{e.principal} reads {n} rows, its {len(seen)} visible columns")
    verdict(f"the release's SQL access rows on {', '.join(sorted(readers))} hold", checks, "; ".join(done))
elif name == "again":
    first, run = args[1], args[2]
    a, b, xcom = state(first), state(run), result(f"{run}.build")
    entry, pages = fetched(run)
    verdict("a second run with nothing changed lands nothing new and fails nothing", [
        (not entry.exists(), f"{sum(1 for pg in pages if pg.get('raw'))} of {len(pages)} pages spooled again: the answer changed since {first}"),
        task(f"{run}.fetch", 10),
        (objects(run) == objects(first), f"k2-landing {len(objects(run))} objects, {len(objects(first))} after {first}"),
        (b["landing"] == a["landing"], f"landing_files refs {a['landing']} -> {b['landing']}"),
        (b["bronze"] == a["bronze"] and b["bronze_rows"] == a["bronze_rows"],
         f"bronze refs {a['bronze']} -> {b['bronze']}, rows {a['bronze_rows']} -> {b['bronze_rows']}"),
        task(f"{run}.build"),
        (xcom.get("exit") == 0, f"the build's XCom line exit {xcom.get('exit')}"),
        (all(b["outputs"][o]["rows"] == a["outputs"][o]["rows"] and tagged(b["outputs"][o]["refs"]) for o in outputs),
         f"outputs {[(a['outputs'][o]['rows'], b['outputs'][o]['rows'], b['outputs'][o]['refs']) for o in outputs]} (rows before, after; refs)")],
        f"fetch exit 10, nothing spooled; {len(objects(run))} objects, landing_files and bronze main {b['bronze'].get('main')} as before; "
        f"the build passed, {[b['outputs'][o]['rows'] for o in outputs]} rows as before, audited = main")
else:
    sys.exit(f"no claim {name}")
PY
)

rp_image
docker build -q -f docker/fetch/Dockerfile -t "$FETCH_IMAGE" . > "$W/fetch-build.log" 2>&1 \
  || { tail -20 "$W/fetch-build.log" >&2; die "the fetch image did not build"; }
rp_lake
docker network create --label "k2.throwaway=$P" "$EGRESS" > /dev/null || die "network $EGRESS could not be made"
R1=onboard-1 R2=onboard-2
rp_fetch $R1
oclaim fetch $R1                                                              # 1
for t in load audit publish; do TP=$PRODUCT task "$ID" $R1 "$t"; done
objects $R1; TP=$PRODUCT spark_py facts facts-$R1
oclaim load $R1                                                               # 2
build "$ID" "$PRODUCT" $R1
oprobe state $R1 || die "the lake's state after $R1 could not be read"
oclaim build $R1                                                              # 3
oclaim readers $R1                                                            # 4
rp_fetch $R2
if [ "$(cat "$RP/$R2.fetch.rc")" != 10 ]; then  # factory: an unchanged fetch (exit 10) skips load, audit and publish
  for t in load audit publish; do TP=$PRODUCT task "$ID" $R2 "$t"; done
fi
build "$ID" "$PRODUCT" $R2
objects $R2
oprobe state $R2 || die "the lake's state after $R2 could not be read"
oclaim again $R1 $R2                                                          # 5
rp_site                                                                       # 6
while read -r label code secs; do echo "INFO time $label exit $code $secs s"; done < "$RP/times" | tee -a "$W/claims"
finish
