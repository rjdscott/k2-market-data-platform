"""The catalog site: one static HTML page per product of a release, plus an index (plan 003, "The
catalog site, first version"; W3-9, W3-10).

    python k2site.py --release /k2/releases/<id> --out /site [--no-facts] [--strict]

Read-only and generated: the release's compiled/catalog/ documents (catalog-product.schema.json)
and the run-time facts svc.catalog may read through Trino (read_facts): each output's tested
snapshot from its base's `t$refs`, when the run records first saw that snapshot, each product's
newest runs and the inputs its newest build read, the newest dbt invocation's tests from
governance.quality_results, query counts from governance.query_usage and the last run's
OpenLineage jobs from governance.lineage_events. No external asset, no credential: every value is
HTML-escaped and only an https: or site-relative URL becomes a link.

Each page section is one function (`_sec_*`). Rendering is pure (`render`): the same release,
facts and generated-at time give the same bytes.

Phase 006 (docs/development/phase-001-interfaces.md, I-6): `render` also writes search.html
(every product, table, column and join key, linked, whole without script; search.py), search.js
(the site's one script, loaded by search.html alone, same origin, written from search.SCRIPT, no
network), and run-facts.json (I-4's file, which k2-api's lineage route reads); each page gains,
after its tables, a lineage diagram of each of its catalog document's closures (inline SVG,
lineage_svg.py), its quality (each test's newest status by name, the last runs' outcomes) and its
usage (its query count over 30 days, a count and never an identity), and its status the snapshots
the newest build read. Every page's nav links the search page. `/catalog/` is served with
`script-src 'self'`. `publish` writes a fresh tree under <out>, then renames a symlink
<out>/current onto it, so a reader sees the old site or the new one and never half of one; a
mounted volume root cannot itself be renamed, which is why the swap is one level down. The
server serves <out>/current/.

Ships in the release (k2gen model.PLATFORM_CODE), so the generator always matches the documents
it renders: /k2/releases/<id>/platform/platform/catalog-site/k2site.py.
"""

import argparse
import html
import json
import os
import re
import shutil
import sys
import tempfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "runs"))  # beside it in a release too
import k2runs  # noqa: E402
import lineage_svg  # noqa: E402  (beside this file, in the release too)
import search  # noqa: E402

USER = "svc.catalog"
PASSWORD_FILE = "/run/k2-secrets/catalog.password"  # k2gen.model.password_mount("svc.catalog")
CA_FILE = "/run/k2-secrets/tls/ca.pem"  # as k2runs.connect
TIMEOUT_S = 30  # each query: Trino's query_max_run_time and the client's HTTP timeout
CATALOG_INDEX = "compiled/catalog/index.json"  # k2gen.model.CATALOG_INDEX
VIEWS = "compiled/trino/views.json"  # k2gen.model.VIEWS: each reader view's base
RUNS = '"governance"."run_records"."run_record"'  # svc.catalog's exact table rule in rules.json
TESTS = '"governance"."quality_results"."test_results"'  # likewise; the reader view
USAGE = '"governance"."query_usage"."query_usage"'  # I-2's reader view, svc.catalog's rule (B1-U6)
EVENTS = '"governance"."lineage_events"."run_event"'  # I-4's reader view, likewise
USAGE_DAYS = 30  # the page's query count covers this many days before generation (I-6)
PRINCIPALS = "documents/contracts/access/principals.yaml"  # k2gen.model.DOCUMENTS_DIR / model.PRINCIPALS
PLATFORM_OWN = re.compile(r"(dbt_|pub_).*|k2_release_[0-9a-f]{12}")  # I-2: the platform's own by name, as deploy's
MANIFEST = "manifest.json"  # the release's id, for the run-facts file
RUN_WINDOW_DAYS = 35  # ponytail: runs older than this are not read; widen when a product runs less than monthly
BUILDS = 5  # the last runs' outcomes a page lists (I-6)
NOT_YET = {"TABLE_NOT_FOUND", "SCHEMA_NOT_FOUND"}  # a base before its first build, as k2-api reads it
REF_TYPE = {"audited": "TAG", "main": "BRANCH"}  # k2gen.model.tested_ref, as `$refs` types it
POLICY_KINDS = ("delay", "mask", "rowScope")  # k2-v2.schema.json#/$defs/rolePolicy; a new one fails the tests
CURRENT = "current"  # the symlink the server reads through
SEARCH, SCRIPT = "search.html", "search.js"  # the search page and the one script, which it alone loads (I-6)
TREE = "tree-"  # each generated tree's name prefix
NAME = re.compile(r"[a-z][a-z0-9_]*")
BASE_SUFFIX = "__base"  # k2gen.model.BASE_SUFFIX: a base namespace's name ends in it, never shown
RELATIVE = re.compile(r"(\.\./)*[a-z0-9][a-z0-9._/-]*")  # a site-relative path this module writes; no scheme

# --- run-time facts ------------------------------------------------------------------------------


class FactsUnavailable(Exception):
    """A facts read that failed: Trino's error name when it answered (`answered`, e.g.
    EXCEEDED_TIME_LIMIT), the transport's error type when it did not; never a credential or a query."""

    def __init__(self, reason: str, answered: bool = False) -> None:
        super().__init__(reason)
        self.answered = answered


def connect() -> Any:
    """An HTTPS connection as svc.catalog, with k2runs' environment names and file paths."""
    import trino  # lazily: rendering needs only the standard library

    try:
        with open(PASSWORD_FILE) as f:
            password = f.read().strip()
        host, port = os.environ["K2_TRINO_HOST"], int(os.environ["K2_TRINO_INTERNAL_PORT"])
    except (OSError, KeyError, ValueError) as e:
        raise FactsUnavailable(f"Trino not asked: no connection settings ({type(e).__name__})") from None
    return trino.dbapi.connect(
        host=host, port=port, user=USER, auth=trino.auth.BasicAuthentication(USER, password),
        http_scheme="https", verify=CA_FILE, source="k2site", timezone="UTC", request_timeout=TIMEOUT_S,
        legacy_prepared_statements=False, session_properties={"query_max_run_time": f"{TIMEOUT_S}s"})


def _rows(conn: Any, sql: str, params: list[Any]) -> list[list[Any]] | None:
    """The rows, or None for a table not built yet; any other failure is FactsUnavailable."""
    import requests
    import trino

    try:
        cur = conn.cursor()
        cur.execute(sql, params)
        return [list(r) for r in cur.fetchall()]
    except trino.exceptions.TrinoQueryError as e:  # Trino answered: the query failed there, by name, never its message
        if e.error_name in NOT_YET:
            return None
        raise FactsUnavailable(f"a query failed in Trino ({e.error_name})", answered=True) from None
    except (trino.exceptions.Error, trino.exceptions.HttpError, requests.RequestException, OSError) as e:
        raise FactsUnavailable(f"Trino did not answer ({type(e).__name__})") from None


def _quoted(relation: str, suffix: str = "") -> str:
    """`a.b.c` as `"a"."b"."c"`; with `$refs`, that table's metadata table. Names come from the
    release and are held to the catalog's grammar, since a name cannot be a bound value."""
    parts = relation.split(".")
    if len(parts) != 3 or not all(NAME.fullmatch(p) for p in parts):
        raise ValueError(f"{relation!r} is not <catalog>.<schema>.<table>")
    return f'"{parts[0]}"."{parts[1]}"."{parts[2]}{suffix}"'


def load(release: Path) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    index = json.loads((release / CATALOG_INDEX).read_text())
    docs = [json.loads((release / f"compiled/catalog/products/{e['id']}.json").read_text()) for e in index["products"]]
    return index, docs


def read_facts(conn: Any, release: Path) -> dict[str, Any]:
    """Every fact the pages show, read as svc.catalog with bound values. A product never built has
    no entry in `outputs` with a snapshot; Trino unreachable raises FactsUnavailable. Per product
    (I-6): `lastRun`, the newest run of the window; `builds`, its newest BUILDS runs, newest first,
    each {runId, at, ok, failedTasks}, a run of the product's DAG whichever tasks it has; `tests`, the
    newest dbt invocation's counts by status, and `testsByName`, its tests [{name, status, failures}]
    sorted by name, never a test's message; `inputsRead`, the inputs the newest build's `started`
    rows name, or None without a build; `usage`, I-2's query count over USAGE_DAYS by counted
    principals, in total and per output table, or None while the view is not built; `jobs`, the newest
    OpenLineage event of each job of the run lastRun names. Counts only: no principal leaves here.

    Each group (publishes, runs, tests, usage, jobs) is read alone: a query Trino answers with an
    error (EXCEEDED_TIME_LIMIT, say) leaves that group's facts unknown, named with the error in
    `missing` (jobs with runs, whose run ids it needs), and the others are read."""
    _, docs = load(release)
    bases = {v["relation"]: v["base"] for v in json.loads((release / VIEWS).read_text())["views"]}
    ids = [d["id"] for d in docs]
    products: dict[str, dict[str, Any]] = {pid: {"outputs": {}, "lastRun": None, "tests": None, "state": None, "gaps": [],
                                                 "testsByName": [], "builds": [], "inputsRead": None, "usage": None,
                                                 "jobs": []} for pid in ids}
    missing: dict[str, str] = {}
    ol: dict[str, str] = {}

    def read(group: str, work: Any) -> None:
        try:
            work()
        except FactsUnavailable as e:
            if not e.answered:  # Trino did not answer: every other group would wait on it as long
                raise
            missing[group] = str(e)

    read("publishes", lambda: publishes(conn, docs, bases, products))
    read("runs", lambda: ol.update(runs(conn, ids, products)))
    read("tests", lambda: tests(conn, ids, products))
    read("usage", lambda: [products[pid].update(usage=used) for pid, used in usage(conn, release, docs).items()])
    if "runs" in missing:
        missing["jobs"] = missing["runs"]
    else:
        read("jobs", lambda: [products[pid].update(jobs=found) for pid, found in jobs(conn, ol).items()])
    return {"available": True, "products": products, "missing": missing}


def publishes(conn: Any, docs: list[dict[str, Any]], bases: dict[str, str], products: dict[str, dict[str, Any]]) -> None:
    """Each output's tested snapshot, from its base's `t$refs`, and when the run records first saw it,
    in one read for every output, not one per output: each read of the run records costs a third of a
    second or more however few rows it matches (32 outputs took 11 s, 2026-12-02)."""
    for doc in docs:
        for out in doc["outputs"]:
            if not out["relation"] or not out["testedRef"]:
                continue
            base = bases[out["relation"]] if out["build"] in ("dbt", "code") else out["relation"]
            ref = out["testedRef"]
            got = _rows(conn, f'SELECT "snapshot_id" FROM {_quoted(base, "$refs")} WHERE "name" = ? AND "type" = ?',
                        [ref, REF_TYPE[ref]])
            products[doc["id"]]["outputs"][out["contractId"]] = {"snapshot": got[0][0] if got else None, "publishedAt": None}
    snaps = sorted({o["snapshot"] for pf in products.values() for o in pf["outputs"].values() if o["snapshot"] is not None})
    if not snaps:
        return
    seen = _rows(conn, f'SELECT "product_id", "snapshot_after", min("recorded_at") FROM {RUNS} '
                       f'WHERE "snapshot_after" IN ({", ".join("?" * len(snaps))}) AND "event" IN (\'audited\', \'passed\') '
                       'GROUP BY "product_id", "snapshot_after"', snaps)
    first = {(pid, snap): at for pid, snap, at in seen or []}
    for pid, pf in products.items():
        for out in pf["outputs"].values():
            out["publishedAt"] = first.get((pid, out["snapshot"]))


def runs(conn: Any, ids: list[str], products: dict[str, dict[str, Any]]) -> dict[str, str]:
    """Each product's newest BUILDS runs of the window, newest first, lastRun with lastOkAt; its newest
    build's state and inputs, from that run's build rows alone; its offset gaps. Returns the
    OpenLineage run ids of each lastRun's records, mapped to the product, for jobs()."""
    marks = ", ".join("?" * len(ids))
    window = f"\"product_id\" IN ({marks}) AND \"recorded_at\" > current_timestamp - INTERVAL '{RUN_WINDOW_DAYS}' DAY"
    got = _rows(conn, f"""WITH runs AS (
  SELECT "product_id", "run_id", max("recorded_at") AS at,
         count_if("event" IN ('failed', 'rolled_back')) = 0 AS ok,
         coalesce(array_join(array_sort(array_distinct(
           array_agg("task") FILTER (WHERE "event" IN ('failed', 'rolled_back')))), ', '), '') AS failed,
         array_distinct(array_agg("openlineage_run_id") FILTER (WHERE "openlineage_run_id" IS NOT NULL)) AS ol
  FROM {RUNS} WHERE {window}
  GROUP BY "product_id", "run_id"),
ranked AS (
  SELECT *, row_number() OVER (PARTITION BY "product_id" ORDER BY at DESC, "run_id" DESC) AS n,
         max(CASE WHEN ok THEN at END) OVER (PARTITION BY "product_id") AS last_ok
  FROM runs)
SELECT "product_id", "run_id", at, ok, failed, last_ok, ol FROM ranked WHERE n <= {BUILDS} ORDER BY "product_id", n""", ids)
    found: dict[str, str] = {}
    for pid, run_id, at, ok, failed, last_ok, ol in got or []:  # each product's newest run first
        run = {"runId": run_id, "at": at, "ok": ok, "failedTasks": failed}
        if products[pid]["lastRun"] is None:
            products[pid]["lastRun"] = run | {"lastOkAt": last_ok}
            found.update(dict.fromkeys(ol or [], pid))
        products[pid]["builds"].append(run)
    recs = _rows(conn, f"""SELECT "product_id", "run_id", "task", "event", "recorded_at", "inputs", "detail" FROM (
  SELECT *, max_by("run_id", CASE WHEN "task" = 'build' THEN "recorded_at" END) OVER (PARTITION BY "product_id") AS newest_build
  FROM {RUNS} WHERE {window} AND ("task" = 'build' OR "event" = 'offset_gap'))
WHERE "event" = 'offset_gap' OR "run_id" = newest_build""", ids)  # the newest build's rows: all state() and inputs_read() read
    by: dict[str, list[dict[str, Any]]] = {}
    for pid, *cells in recs or []:
        by.setdefault(pid, []).append(dict(zip(("run_id", "task", "event", "recorded_at", "inputs", "detail"), cells)))
    for pid, rows in by.items():
        products[pid]["gaps"] = k2runs.offset_gaps(rows)
        if any(r["task"] == "build" for r in rows):
            products[pid]["state"] = k2runs.state(rows)
            products[pid]["inputsRead"] = inputs_read(rows)
    return found


def tests(conn: Any, ids: list[str], products: dict[str, dict[str, Any]]) -> None:
    """Each product's newest dbt invocation: its counts by status and its tests by name."""
    marks = ", ".join("?" * len(ids))
    got = _rows(conn, f"""WITH newest AS (
  SELECT "product_id", max_by("dbt_invocation_id", "run_started_at") AS inv, max("run_started_at") AS at
  FROM {TESTS} WHERE "product_id" IN ({marks}) GROUP BY "product_id")
SELECT t."product_id", n.inv, n.at, t."test_name", t."status", t."failures"
FROM {TESTS} t JOIN newest n ON t."product_id" = n."product_id" AND t."dbt_invocation_id" = n.inv""", ids)  # never "message": a unit test's diff holds rows
    for pid, inv, at, name, status, failures in got or []:
        entry = products[pid]["tests"] or {"invocation": inv, "at": at, "counts": {}}
        entry["counts"][status] = entry["counts"].get(status, 0) + 1
        products[pid]["tests"] = entry
        products[pid]["testsByName"].append({"name": name, "status": status, "failures": failures})
    for pf in products.values():
        pf["testsByName"].sort(key=lambda t: (t["name"] or "", t["status"] or ""))


def _json(value: Any) -> Any:
    """A JSON text column as its value; text that is not JSON as None."""
    if not isinstance(value, str):
        return value
    try:
        return json.loads(value)
    except ValueError:
        return None


def inputs_read(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The inputs of the newest build run's `started` rows (k2_dbt.py writes one per output, each
    listing every input), by contract id: snapshot as a decimal string, never the relation (I-4)."""
    builds = [r for r in rows if r["task"] == "build"]
    newest = max(builds, key=lambda r: r["recorded_at"])["run_id"]
    found: dict[str, dict[str, Any]] = {}
    for r in builds:
        if r["run_id"] == newest and r["event"] == "started":
            for i in _json(r["inputs"]) or []:
                snap = i.get("snapshot")
                found[i["contractId"]] = {"contractId": i["contractId"], "snapshot": None if snap is None else str(snap),
                                          "state": i.get("state"), "lagMinutes": i.get("lagMinutes")}
    return [found[c] for c in sorted(found)]


def service_principals(release: Path) -> set[str]:
    """The release's `kind: service` principals: the platform's own beside PLATFORM_OWN (I-2)."""
    import yaml  # lazily, as trino is: the tools image has it (k2gen's), rendering does not need it

    declared = yaml.safe_load((release / PRINCIPALS).read_bytes()) or {}
    return {x["id"] for x in declared.get("principals") or [] if x.get("kind") == "service"}


def usage(conn: Any, release: Path, docs: list[dict[str, Any]]) -> dict[str, dict[str, Any] | None]:
    """Per product, {queries30d, byTable}: distinct queries of it by a counted principal (a session
    user not the platform's own, I-2) over USAGE_DAYS, in total and per output table with a reader
    name; every product None while the view is not built. A query has one session user, so the
    per-user counts add up exactly; the users are dropped here, so no identity reaches a page."""
    own, names = service_principals(release), {d["name"]: d["id"] for d in docs}
    marks = ", ".join("?" * len(names))
    where = f'WHERE "product" IN ({marks}) AND "created_at" > current_timestamp - INTERVAL \'{USAGE_DAYS}\' DAY'
    totals = _rows(conn, f'SELECT "product", "session_user", count(DISTINCT "query_id") FROM {USAGE} {where} '
                         'GROUP BY "product", "session_user"', list(names))
    if totals is None:
        return dict.fromkeys(names.values())
    tables = _rows(conn, f'''SELECT "product", split_part("table_name", '$', 1), "session_user", count(DISTINCT "query_id")
FROM {USAGE} {where} GROUP BY "product", split_part("table_name", '$', 1), "session_user"''', list(names)) or []

    def counted(user: str) -> bool:
        return user not in own and not PLATFORM_OWN.fullmatch(user)

    out: dict[str, dict[str, Any] | None] = {d["id"]: {"queries30d": 0, "byTable": {o["contractId"]: 0 for o in d["outputs"] if o["relation"]}}
                                             for d in docs}
    for name, user, n in totals:
        if counted(user):
            out[names[name]]["queries30d"] += n  # type: ignore[index]
    for name, table, user, n in tables:
        cid = f"{names[name]}.{table}"
        if counted(user) and cid in out[names[name]]["byTable"]:  # type: ignore[index]
            out[names[name]]["byTable"][cid] += n  # type: ignore[index]
    return out


def jobs(conn: Any, of: dict[str, str]) -> dict[str, list[dict[str, Any]]]:
    """Per product: the newest event of each OpenLineage job (namespace, name) whose run or parent run
    is one of its run ids in `of` (each an openlineage_run_id of its lastRun's records, I-4, mapped to
    the product), sorted by namespace and name; none before the events are built. A job named after a
    base (dbt-ol names a model's job <catalog>.<base namespace>.<model>) is left out: the run-facts
    file holds no base name (I-4), and the job above it, the dbt command's, stands for its models."""
    if not of:
        return {}
    marks = ", ".join("?" * len(of))
    events = _rows(conn, f'SELECT "run_id", "parent_run_id", "job_namespace", "job_name", "event_type", "event_time" FROM {EVENTS} '
                         f'WHERE "run_id" IN ({marks}) OR "parent_run_id" IN ({marks})', [*of, *of]) or []
    newest: dict[str, dict[tuple[str, str], dict[str, Any]]] = {}
    for run_id, parent, namespace, name, kind, at in events:
        pid = of.get(run_id) or of.get(parent)
        if pid is None or BASE_SUFFIX in f"{namespace} {name}":
            continue
        seen = newest.setdefault(pid, {}).get((namespace, name))
        if seen is None or (at, kind, run_id) > (seen["eventTime"], seen["eventType"], seen["runId"]):
            newest[pid][(namespace, name)] = {"namespace": namespace, "name": name, "runId": run_id, "eventType": kind, "eventTime": at}
    return {pid: [found[k] for k in sorted(found)] for pid, found in newest.items()}


# --- words ---------------------------------------------------------------------------------------

e = html.escape  # quote=True: safe in text and in a double-quoted attribute


def when(t: datetime | None) -> str:
    return "never" if t is None else t.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def utc(t: datetime | None) -> str | None:
    """A time as the run-facts file writes it (I-4): UTC, ending Z."""
    return None if t is None else t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def listed(items: list[Any], conjunction: str = "and") -> str:
    words = [str(i) for i in items]
    return words[0] if len(words) == 1 else f"{', '.join(words[:-1])} {conjunction} {words[-1]}"


def safe_url(url: str) -> str | None:
    """An https: URL, a path on this server, or a relative path this module made; else None."""
    if url.startswith("https://") or (url.startswith("/") and not url.startswith("//")) or RELATIVE.fullmatch(url):
        return url
    return None


def link(url: str, text: str) -> str:
    """A link when the URL is safe; otherwise the text and the URL as plain text, never an href."""
    ok = safe_url(url)
    return f'<a href="{e(ok)}">{e(text)}</a>' if ok else f"{e(text)} (<code>{e(url)}</code>, not linked)"


def _field(spec: str, lo: int, hi: int) -> set[int]:
    out: set[int] = set()
    for part in spec.split(","):
        span, _, step = part.partition("/")
        if span == "*":
            a, b = lo, hi
        elif "-" in span:
            a, b = (int(x) for x in span.split("-"))
        else:
            a = b = int(span)
            b = hi if step else b
        out.update(range(a, b + 1, int(step or 1)))
    return out


def fires_before(cron: str, now: datetime, n: int = 2) -> list[datetime]:
    """The newest `n` times at or before `now` the five-field UTC cron fires, newest first."""
    mi, ho, dom, mon, dow = cron.split()
    minutes, hours = sorted(_field(mi, 0, 59), reverse=True), sorted(_field(ho, 0, 23), reverse=True)
    days, months, weekdays = _field(dom, 1, 31), _field(mon, 1, 12), {d % 7 for d in _field(dow, 0, 7)}
    found: list[datetime] = []
    day: date = now.date()
    for _ in range(400):
        on_dom, on_dow = day.day in days, (day.weekday() + 1) % 7 in weekdays
        matches = (on_dom and on_dow) if "*" in (dom, dow) else (on_dom or on_dow)  # cron's OR rule
        if day.month in months and matches:
            for h in hours:
                for m in minutes:
                    t = datetime(day.year, day.month, day.day, h, m, tzinfo=timezone.utc)
                    if t <= now:
                        found.append(t)
                        if len(found) == n:
                            return found
        day -= timedelta(days=1)
    return found


def freshness(doc: dict[str, Any], pf: dict[str, Any] | None, now: datetime) -> str:
    """The product against its schedule, from its newest run with no failed step."""
    if doc["status"] == "paused":
        return "Paused: nothing rebuilds it, so its data is stale by design."
    if doc["status"] == "retired":
        return "Retired: nothing rebuilds it."
    cron = doc.get("periodicity")
    if not cron:
        return "Nothing schedules this product, so freshness is not measured."
    last_ok = ((pf or {}).get("lastRun") or {}).get("lastOkAt")
    if last_ok is None:
        return f"No successful run recorded in the last {RUN_WINDOW_DAYS} days (schedule <code>{e(cron)}</code>, UTC)."
    fires = fires_before(cron, now)
    if not fires or last_ok >= fires[0]:
        return f"Current: the newest successful run finished {e(when(last_ok))}, after the run due {e(when(fires[0] if fires else None))}."
    if len(fires) > 1 and last_ok >= fires[1]:
        return (f"Due: the run due {e(when(fires[0]))} has not finished successfully yet; "
                f"the one before it finished {e(when(last_ok))}.")
    return (f"Late: the newest successful run finished {e(when(last_ok))}, before the runs due "
            f"{e(when(fires[1]))} and {e(when(fires[0]))}.")


def unread(facts: dict[str, Any], group: str) -> str | None:
    """Why a group of read_facts' facts is unknown (every group's when none was read), or None."""
    if not facts.get("available"):
        return str(facts.get("reason") or "not read")
    return (facts.get("missing") or {}).get(group)


def tests_badge(pf: dict[str, Any] | None, why: str | None) -> str:
    """Pass or fail in words, not only in colour; `why` the tests were not read, if they were not."""
    if why:
        return '<span class="badge none">tests: unknown</span>'
    counts = ((pf or {}).get("tests") or {}).get("counts") or {}
    bad = sum(n for s, n in counts.items() if s in ("fail", "error"))
    if bad:
        return f'<span class="badge fail">tests failing: {bad}</span>'
    if counts:
        return '<span class="badge pass">tests passing</span>'
    return '<span class="badge none">no test results</span>'


def state_badge(st: str | None) -> str:
    """The product's state in words, inputs named; None when it has never built."""
    if st is None:
        return '<span class="badge none">not built yet</span>'
    return f'<span class="badge {"pass" if st == "complete" else "fail"}">{e(st)}</span>'


def _gaps(gaps: list[dict[str, Any]] | None) -> str:
    """Offsets an accept-data-loss run gave up, newest first."""
    if not gaps:
        return ""
    items = []
    for g in gaps:
        spans = [f"partition {p['partition']} offsets {p['fromOffset']} to {p['toOffset']}" for p in g["partitions"]]
        items.append(f"<li>{e(when(g['at']))}: {e(listed(spans))}; reason: {e(g['reason'])}</li>")
    return "<h3>Offset gaps accepted</h3>\n<ul>\n" + "\n".join(items) + "\n</ul>\n"


def newest_publish(pf: dict[str, Any] | None) -> datetime | None:
    times = [o["publishedAt"] for o in ((pf or {}).get("outputs") or {}).values() if o.get("publishedAt")]
    return max(times) if times else None


def policy_words(policies: dict[str, Any], problems: list[str], where: str) -> list[str]:
    """What a role's reader sees, one clause per policy kind the schema allows; an unknown kind is
    a visible line and a problem, never dropped."""
    clauses = []
    if "rowScope" in policies:
        s = policies["rowScope"]
        clauses.append(f"only rows whose <code>{e(s['column'])}</code> is {e(listed(s['values'], 'or'))}")
    if "delay" in policies:
        d = policies["delay"]
        clauses.append(f"only rows whose <code>{e(d['column'])}</code> is at least {e(str(d['minutes']))} "
                       f"minute{'s' * (d['minutes'] != 1)} old")
    if "mask" in policies:
        cols = policies["mask"]
        clauses.append(f"column{'s' * (len(cols) != 1)} {listed([f'<code>{e(c)}</code>' for c in cols])} "
                       f"read{'s' * (len(cols) == 1)} as null")
    for kind in sorted(set(policies) - set(POLICY_KINDS)):
        problems.append(f"{where}: unrendered policy {kind}")
        clauses.append(f'<span class="unrendered">unrendered policy: {e(kind)}</span>')
    return clauses


def first_sentence(text: str, cap: int = 160) -> str:
    head = text.split(". ", 1)[0].rstrip(".") + "."
    return head if len(head) <= cap else head[:cap].rsplit(" ", 1)[0] + "..."


# --- page sections -------------------------------------------------------------------------------

CSS = """:root{color-scheme:light dark;--bg:#fff;--fg:#1b1f24;--muted:#57606a;--line:#d0d7de;--code:#f3f4f6;
--pass:#1a7f37;--fail:#cf222e;--none:#6e7781;--link:#0550ae}
@media (prefers-color-scheme:dark){:root{--bg:#0d1117;--fg:#e6edf3;--muted:#9da7b3;--line:#30363d;--code:#161b22;
--pass:#3fb950;--fail:#f85149;--none:#8b949e;--link:#79c0ff}}
body{background:var(--bg);color:var(--fg);font:16px/1.5 system-ui,sans-serif;max-width:60rem;margin:0 auto;padding:1rem}
a{color:var(--link)}h1,h2,h3{line-height:1.25}h2{border-bottom:1px solid var(--line);padding-bottom:.25rem;margin-top:2rem}
code,pre{background:var(--code);font:14px/1.4 ui-monospace,monospace;border-radius:4px}code{padding:0 .2rem}
pre{padding:.75rem;overflow-x:auto;white-space:pre-wrap}
table{border-collapse:collapse;width:100%;font-size:15px}th,td{border:1px solid var(--line);padding:.3rem .5rem;
text-align:left;vertical-align:top}.table-wrap{overflow-x:auto}dt{font-weight:600}dd{margin:0 0 .5rem 1rem}
.muted{color:var(--muted)}.badge{border:1px solid;border-radius:1rem;padding:0 .5rem;font-size:14px;white-space:nowrap}
.pass{color:var(--pass)}.fail{color:var(--fail)}.none{color:var(--none)}.unrendered{color:var(--fail);font-weight:600}
.facts-unavailable{border-left:4px solid var(--fail);padding-left:.75rem}"""


def page(title: str, body: str, root: str, script: str | None = None) -> str:
    """A page `root` (`` or `../../`) below the site's top; `script`, the one page that loads one."""
    loads = f'<script src="{e(script)}" defer></script>\n' if script else ""
    return (f'<!doctype html>\n<html lang="en">\n<head>\n<meta charset="utf-8">\n'
            f'<meta name="viewport" content="width=device-width, initial-scale=1">\n<title>{e(title)}</title>\n'
            f"<style>\n{CSS}\n</style>\n{loads}</head>\n<body>\n"
            f'<nav><a href="{e(root)}index.html">All products</a> | <a href="{e(root)}{SEARCH}">Search</a> | '
            f'<a href="/dbt-docs/">dbt docs</a></nav>\n'
            f"<main>\n{body}</main>\n</body>\n</html>\n")


def _dl(rows: list[tuple[str, str]]) -> str:
    """A definition list; each value is already HTML."""
    return "<dl>\n" + "".join(f"<dt>{e(k)}</dt><dd>{v}</dd>\n" for k, v in rows if v) + "</dl>\n"


def facts_notice(facts: dict[str, Any], now: datetime) -> str:
    if not facts.get("available"):
        return (f'<p class="facts-unavailable">Run-time facts unavailable at {e(when(now))}: {e(facts.get("reason", ""))}. '
                "The rest of this page is from the release and is current.</p>\n")
    if missing := facts.get("missing"):
        what = "; ".join(f"{group}: {why}" for group, why in sorted(missing.items()))
        return (f'<p class="facts-unavailable">Some run-time facts unavailable at {e(when(now))}, shown as unknown: '
                f"{e(what)}. The other facts were read then.</p>\n")
    return ""


def _sec_header(doc: dict[str, Any]) -> str:
    d, p = doc["domain"], doc["name"]
    rows = [("Owner", e(doc["owner"])), ("State", e(doc["status"])), ("Type", e(doc["type"])),
            ("Version", e(doc["version"])), ("Release tag", e(doc["tag"])),
            ("Catalog document", link(f"/v1/products/{d}/{p}", f"/v1/products/{d}/{p}"))]
    return f"<h1>{e(p)}</h1>\n<p class=\"muted\">Domain {e(d)}, product id <code>{e(doc['id'])}</code></p>\n{_dl(rows)}"


def _sec_description(doc: dict[str, Any]) -> str:
    out = f"<h2>Purpose</h2>\n<p>{e(doc['purpose'])}</p>\n"
    if doc.get("usage"):
        out += f"<h2>How to use it</h2>\n<p>{e(doc['usage'])}</p>\n"
    if doc.get("limitations"):
        out += f"<h2>Limitations</h2>\n<p>{e(doc['limitations'])}</p>\n"
    return out


def _sec_lifecycle(doc: dict[str, Any]) -> str:
    lc = doc.get("lifecycleChange")
    if not lc:
        return ""
    rows = [("State", e(doc["status"])), ("Since", e(lc["since"])), ("Why", e(lc["reason"])), ("Decided in", e(lc["decision"])),
            ("Successor", e(lc.get("successor", ""))), ("Sunset", e(lc.get("sunset", ""))), ("Resuming", e(lc.get("resume", "")))]
    return f"<h2>Lifecycle</h2>\n{_dl(rows)}"


def _sec_status(doc: dict[str, Any], facts: dict[str, Any], now: datetime) -> str:
    out = "<h2>Run-time status</h2>\n" + facts_notice(facts, now)
    if not facts.get("available"):
        return out
    pf = facts["products"].get(doc["id"])
    run = (pf or {}).get("lastRun")
    if run:
        outcome = "passed" if run["ok"] else f"failed at {e(run['failedTasks'] or 'a step')}"
        last = f"<code>{e(run['runId'])}</code>, finished {e(when(run['at']))}: {outcome}"
    else:
        last = f"no run recorded in the last {RUN_WINDOW_DAYS} days"
    tests = (pf or {}).get("tests")
    if tests:
        counts = ", ".join(f"{n} {e(s)}" for s, n in sorted(tests["counts"].items()))
        tested = f"{tests_badge(pf, None)} {counts} (dbt invocation <code>{e(tests['invocation'])}</code>, started {e(when(tests['at']))})"
    else:
        tested = tests_badge(pf, None)
    published = newest_publish(pf)

    def known(group: str, words: str) -> str:
        why = unread(facts, group)
        return f"unknown: {e(why)}" if why else words

    rows = [("State", known("runs", state_badge((pf or {}).get("state")))),
            ("Newest tested publish", known("publishes", e(when(published)) if published else "not yet published")),
            ("Last run", known("runs", last)), ("Tests, newest invocation", known("tests", tested)),
            ("Freshness", known("runs", freshness(doc, pf, now)))]
    ran = "" if unread(facts, "runs") else _inputs_read(pf) + _gaps((pf or {}).get("gaps"))
    return out + _dl(rows) + ran + f'<p class="muted">As read at {e(when(now))}.</p>\n'


def _inputs_read(pf: dict[str, Any] | None) -> str:
    """The snapshot of each input the newest build read, as its run records say (I-6)."""
    got = (pf or {}).get("inputsRead")
    if got is None:
        return ""
    if not got:
        return "<p>The newest build read no input.</p>\n"
    rows = [f"<tr><td><code>{e(i['contractId'])}</code></td><td>{e(i['snapshot'] or 'none: never published')}</td>"
            f"<td>{e(i['state'] or '')}</td><td>{'' if i['lagMinutes'] is None else e(str(i['lagMinutes']))}</td></tr>" for i in got]
    return ('<h3>Inputs the newest build read</h3>\n<div class="table-wrap"><table>\n<thead><tr><th scope="col">Input</th>'
            '<th scope="col">Snapshot</th><th scope="col">State</th><th scope="col">Lag, minutes</th></tr></thead>\n<tbody>\n'
            + "\n".join(rows) + "\n</tbody></table></div>\n")


def _sec_terms(doc: dict[str, Any]) -> str:
    rows = []
    if terms := doc.get("terms"):
        rows.append(("Redistribution", e(terms["redistribution"])))
        if terms.get("attribution"):
            rows.append(("Attribution", e(terms["attribution"])))
    else:
        rows.append(("Terms", "not recorded; the owner records them before any grant outside the owning team"))
    if doc.get("licence"):
        rows.append(("Licence", link(doc["licence"], doc["licence"])))
    for item in doc.get("links", []):
        rows.append((f"Link ({item['type']})", link(item["url"], item["url"]) + (f" {e(item['description'])}" if item.get("description") else "")))
    for s in doc.get("support", []):
        rows.append((f"Support ({s['channel']})", link(s["url"], s["url"]) + (f" {e(s['description'])}" if s.get("description") else "")))
    return f"<h2>Terms and licence</h2>\n{_dl(rows)}"


def _product_name(product: str, known: set[str]) -> str:
    """A product's id, linked to its page when the release has one."""
    d, p = product.split(".", 1)
    return link(f"../../{d}/{p}/index.html", product) if product in known else e(product)


def _sec_inputs(doc: dict[str, Any], known: set[str]) -> str:
    if not doc["inputs"]:
        return ""
    items = []
    for i in doc["inputs"]:
        product = i["contractId"].rsplit(".", 1)[0]
        name = _product_name(product, known)
        lag = f", at most {e(str(i['maxLagMinutes']))} minutes late" if i.get("maxLagMinutes") is not None else ""
        need = "required" if i["required"] else "optional"
        items.append(f"<li><code>{e(i['relation'])}</code> from {name} ({need}{lag})</li>")
    return "<h2>Inputs</h2>\n<ul>\n" + "\n".join(items) + "\n</ul>\n"


def _columns(out: dict[str, Any]) -> str:
    rows = []
    for c in out["columns"]:
        notes = [f"{k} {e(str(c[k]))}" for k in ("unit", "time", "logicalType", "classification") if c.get(k)]
        if c.get("unique"):
            notes.append("unique")
        notes += [f"references <code>{e(r['relation'])}.{e(r['column'])}</code>" + (f" as of {e(r['asOf'])} time" if r.get("asOf") else "")
                  for r in c.get("references", [])]
        key = f"yes ({c['primaryKeyPosition']})" if c["primaryKey"] and c.get("primaryKeyPosition") else ("yes" if c["primaryKey"] else "")
        extra = f'<br><span class="muted">{"; ".join(notes)}</span>' if notes else ""
        rows.append(f"<tr><th scope=\"row\"><code>{e(c['name'])}</code></th><td><code>{e(c['type'])}</code></td>"
                    f"<td>{key}</td><td>{'yes' if c['required'] else 'no'}</td><td>{e(c['description'])}{extra}</td></tr>")
    return ('<div class="table-wrap"><table>\n<caption class="muted">Columns, in order</caption>\n'
            '<thead><tr><th scope="col">Column</th><th scope="col">Type</th><th scope="col">Key</th>'
            '<th scope="col">Never null</th><th scope="col">Description</th></tr></thead>\n<tbody>\n'
            + "\n".join(rows) + "\n</tbody></table></div>\n")


def _keys(out: dict[str, Any]) -> str:
    key = sorted((c for c in out["columns"] if c["primaryKey"]), key=lambda c: c.get("primaryKeyPosition") or 0)
    if not key:
        return "<p>Key: none declared.</p>\n"
    names = [f"<code>{e(c['name'])}</code>" for c in key]
    return f"<p>Key: {listed(names)}{', in that order' if len(names) > 1 else ''}.</p>\n"


def _roles(out: dict[str, Any], problems: list[str]) -> str:
    if not out["roles"]:
        return "<p>Access: this table offers no reader role.</p>\n"
    items = []
    for r in out["roles"]:
        clauses = policy_words(r.get("policies") or {}, problems, f"{out['contractId']} role {r['role']}")
        sees = "; ".join(clauses) if clauses else "every row and column"
        holders = sorted(x["principal"] for x in out["readers"] if x["role"] == r["role"])
        held = f" Held by {listed([f'<code>{e(h)}</code>' for h in holders])}." if holders else " Held by no one yet."
        approvers = f" Requests approved by {e(r['approvers'])}." if r.get("approvers") else ""
        items.append(f"<li>Readers with role <code>{e(r['role'])}</code> see {sees}.{held}{approvers}</li>")
    return "<p>Access, by role:</p>\n<ul>\n" + "\n".join(items) + "\n</ul>\n"


def _how_to_read(doc: dict[str, Any], out: dict[str, Any]) -> str:
    if not out["relation"]:
        return ""
    table = out["contractId"].rsplit(".", 1)[1]
    route = f"/v1/data/{doc['domain']}/{doc['name']}/{table}?limit=10"
    return (f"<p>Read it in SQL through Trino:</p>\n<pre><code>SELECT * FROM {e(out['relation'])} LIMIT 10</code></pre>\n"
            f"<p>or over REST from k2-api, with your API key in the Authorization header:</p>\n"
            f"<pre><code>GET {e(route)}</code></pre>\n")


def _sec_table(doc: dict[str, Any], out: dict[str, Any], of: dict[str, Any] | None, why: str | None, problems: list[str]) -> str:
    table = out["contractId"].rsplit(".", 1)[1]
    head = f'<h3 id="{e(table)}">{e(table)}</h3>\n'
    if out["relation"]:
        head += f"<p>Reader name <code>{e(out['relation'])}</code></p>\n"
    head += f"<p>{e(out['purpose'])}</p>\n"
    if why:
        published = f"unknown: {e(why)}"
    elif out["relation"] and of and of.get("snapshot") is not None:
        published = f"{e(when(of.get('publishedAt')))}, snapshot <code>{e(str(of['snapshot']))}</code>"
    else:
        published = "not yet published"
    serves = out.get("serves")
    sla = "; ".join(f"{e(s['property'])} {e(str(s['value']))}{' ' + e(s['unit']) if s.get('unit') else ''}"
                    + (f" on <code>{e(s['element'])}</code>" if s.get("element") else "") for s in out.get("sla", []))
    rows = [("Layer", e(out["layer"])), ("Built by", e(out.get("build", ""))), ("Contract version", e(out["version"])),
            ("Contract", link(f"/v1/products/{doc['domain']}/{doc['name']}/contracts/{table}.odcs.yaml", f"{table}.odcs.yaml")),
            ("Newest tested publish", published if out["relation"] else ""),
            ("Tested snapshot", f"the <code>{e(out['testedRef'])}</code> ref" if out.get("testedRef") else ""),
            ("Served by", f"{e(serves['engine'])}, compose profile <code>{e(serves['profile'])}</code>, {e(serves['status'])}" if serves else ""),
            ("Partitioning", ", ".join(f"<code>{e(p)}</code>" for p in out.get("partitioning", []))),
            ("Retention", f"{out['retentionDays']} days" if out.get("retentionDays") else "the platform's 7-day floor"),
            ("Service level", sla),
            ("dbt model", link("/" + out["dbtDocs"], "this table on the dbt docs site") if out.get("dbtDocs") else "not built by dbt")]
    quality = "".join(f"<li><code>{e(q.get('name', q['type']))}</code>: {e(q.get('description', ''))}</li>\n" for q in out.get("quality", []))
    quality = f"<p>Quality rules:</p>\n<ul>\n{quality}</ul>\n" if quality else ""
    return head + _dl(rows) + _columns(out) + _keys(out) + _roles(out, problems) + quality + _how_to_read(doc, out)


def _sec_tables(doc: dict[str, Any], facts: dict[str, Any], problems: list[str]) -> str:
    pf = (facts.get("products") or {}).get(doc["id"]) or {}
    parts = [_sec_table(doc, o, (pf.get("outputs") or {}).get(o["contractId"]), unread(facts, "publishes"), problems)
             for o in sorted(doc["outputs"], key=lambda o: o["contractId"])]
    return "<h2>Tables</h2>\n" + "".join(parts)


def _sec_lineage(doc: dict[str, Any]) -> str:
    """Each closure of the catalog document as a diagram (I-4, I-6), upstream then downstream."""
    out, lin = '<h2 id="lineage">Lineage</h2>\n', doc.get("lineage") or {}
    if "up" not in lin:
        return out + "<p>Lineage not compiled for this release.</p>\n"
    model = ("model edges from the dbt manifest included" if lin["modelEdges"] == "compiled"
             else "model edges from the dbt manifest not compiled for this release")
    route = f"/v1/lineage/{doc['name']}?direction="
    out += (f"<p>Every table across products this product's tables are built from, and every table built from them: "
            f"edges from the products' ports and their models' reads, {model}. As JSON: "
            f"{link(route + 'up', 'upstream')}, {link(route + 'down', 'downstream')}.</p>\n")
    for side, title, none in (("up", "Upstream", "Nothing feeds this product's tables."),
                              ("down", "Downstream", "Nothing is built from this product's tables.")):
        closure = lin[side]
        drawn = f'<div class="table-wrap">\n{lineage_svg.svg(closure, doc["id"])}</div>\n' if closure["edges"] else f"<p>{none}</p>\n"
        out += f"<h3>{title}</h3>\n{drawn}"
    return out


def _not_read(facts: dict[str, Any], group: str) -> str:
    why = unread(facts, group)
    if not why:
        return ""
    return f'<p class="muted">Not read: {"run-time facts unavailable" if not facts.get("available") else e(why)} (see Run-time status).</p>\n'


def _sec_quality(doc: dict[str, Any], facts: dict[str, Any]) -> str:
    """The newest dbt invocation's tests by name and the last runs' outcomes (I-6); never a message."""
    out = '<h2 id="quality">Quality</h2>\n'
    if not facts.get("available"):
        return out + _not_read(facts, "tests")
    pf = facts["products"].get(doc["id"]) or {}
    tests, builds = pf.get("testsByName") or [], pf.get("builds") or []
    if unread(facts, "tests"):
        out += _not_read(facts, "tests")
    elif tests:
        inv = (pf.get("tests") or {}).get("invocation")
        rows = [f'<tr><td><code>{e(t["name"] or "")}</code></td><td>{e(t["status"] or "")}</td><td>{e(str(t["failures"]))}</td></tr>'
                for t in tests]
        out += (f'<div class="table-wrap"><table>\n<caption class="muted">Tests of the newest dbt invocation, <code>{e(inv or "")}</code>'
                '</caption>\n<thead><tr><th scope="col">Test</th><th scope="col">Status</th><th scope="col">Failures</th></tr></thead>\n'
                "<tbody>\n" + "\n".join(rows) + "\n</tbody></table></div>\n")
    else:
        out += "<p>No data yet: no test result recorded for this product.</p>\n"
    if unread(facts, "runs"):
        out += _not_read(facts, "runs")
    elif builds:
        rows = [f"<tr><td><code>{e(b['runId'])}</code></td><td>{e(when(b['at']))}</td>"
                f"<td>{'passed' if b['ok'] else 'failed at ' + e(b['failedTasks'] or 'a step')}</td></tr>" for b in builds]
        out += (f'<div class="table-wrap"><table>\n<caption class="muted">The last {len(builds)} runs, newest first</caption>\n'
                '<thead><tr><th scope="col">Run</th><th scope="col">Finished</th><th scope="col">Outcome</th></tr></thead>\n'
                "<tbody>\n" + "\n".join(rows) + "\n</tbody></table></div>\n")
    else:
        out += f"<p>No data yet: no run recorded in the last {RUN_WINDOW_DAYS} days.</p>\n"
    return out


def _sec_usage(doc: dict[str, Any], facts: dict[str, Any], now: datetime) -> str:
    """Queries of the product over USAGE_DAYS by readers outside the platform (I-2): counts, never who."""
    out = '<h2 id="usage">Usage</h2>\n'
    if unread(facts, "usage"):
        return out + _not_read(facts, "usage")
    used = (facts["products"].get(doc["id"]) or {}).get("usage")
    if used is None:
        return out + "<p>No data yet: the usage records (governance.query-usage) are not built yet.</p>\n"
    n = used["queries30d"]
    if not n:
        return out + f"<p>No data yet: no query of this product by a reader in the {USAGE_DAYS} days before {e(when(now))}.</p>\n"
    items = "".join(f"<li><code>{e(cid.rsplit('.', 1)[1])}</code>: {k}</li>\n" for cid, k in sorted(used["byTable"].items()))
    return (out + f"<p>{n} quer{'ies' if n != 1 else 'y'} of this product in the {USAGE_DAYS} days before {e(when(now))}, by "
            "readers other than the platform's own services: a count, never who. Per table (a query of two tables counts in each):</p>\n"
            f"<ul>\n{items}</ul>\n")


def _as_of(j: dict[str, Any]) -> str:
    """A join key's point in time in words (k2_as_of's two modes, phase-001-interfaces.md I-6)."""
    mode, col = j.get("asOf"), j.get("asOfColumn")
    if not mode:
        return ""
    if not col:  # a release compiled before phase 005 states the mode alone
        return f", as of {e(mode)} time"
    c = f"<code>{e(col)}</code>"
    words = {"valid": f"the version whose <code>valid_from</code> is at or before {c} and whose <code>valid_to</code> is after it",
             "known": f"the newest version recorded by {c}, so nothing recorded later is looked ahead to"}
    return f", as of {c} in {e(mode)} time" + (f": {words[mode]}" if mode in words else "")


def _sec_joinable(doc: dict[str, Any], known: set[str]) -> str:
    """Joinable to: per declared key, the other product's table and the columns to join on."""
    if not doc.get("joinKeys"):
        return ""
    items = []
    for j in doc["joinKeys"]:
        here, there = (j[k]["relation"].rsplit(".", 1)[1] for k in ("from", "to"))  # a reader name ends in its table
        of = f" of {_product_name(j['product'], known)}" if j.get("product") else ""  # absent before phase 005
        items.append(f"<li>Table <code>{e(there)}</code>{of}, read as <code>{e(j['to']['relation'])}</code>: join on "
                     f"<code>{e(here)}.{e(j['from']['column'])} = {e(there)}.{e(j['to']['column'])}</code>{_as_of(j)}.</li>")
    return "<h2>Joinable to</h2>\n<ul>\n" + "\n".join(items) + "\n</ul>\n"


def _sec_examples(doc: dict[str, Any]) -> str:
    if not doc.get("examples"):
        return ""
    items = [f"<p>{e(x['description'])}</p>\n<pre><code>{e(x['sql'])}</code></pre>\n" for x in doc["examples"]]
    return "<h2>Example queries</h2>\n" + "".join(items)


def _sec_dbt(doc: dict[str, Any]) -> str:
    models = [o for o in sorted(doc["outputs"], key=lambda o: o["contractId"]) if o.get("dbtDocs")]
    items = "".join(f"<li>{link('/' + o['dbtDocs'], o['contractId'].rsplit('.', 1)[1])}</li>\n" for o in models)
    body = f"<ul>\n{items}</ul>\n" if items else "<p>No table of this product is built by dbt.</p>\n"
    return f'<h2>Models on the dbt docs site</h2>\n<p><a href="/dbt-docs/">The dbt docs site</a> documents every model of the release.</p>\n{body}'


def product_page(doc: dict[str, Any], facts: dict[str, Any], now: datetime, known: set[str], problems: list[str]) -> str:
    body = (_sec_header(doc) + _sec_description(doc) + _sec_lifecycle(doc) + _sec_status(doc, facts, now)
            + _sec_terms(doc) + _sec_inputs(doc, known) + _sec_tables(doc, facts, problems)
            + _sec_lineage(doc) + _sec_quality(doc, facts) + _sec_usage(doc, facts, now)
            + _sec_joinable(doc, known) + _sec_examples(doc) + _sec_dbt(doc)
            + f'<p class="muted">Generated {e(when(now))} from release tag {e(doc["tag"])}.</p>\n')
    return page(f"{doc['name']}: K2 data product", body, "../../")


def index_page(index: dict[str, Any], docs: list[dict[str, Any]], facts: dict[str, Any], now: datetime) -> str:
    unpublished, untested = unread(facts, "publishes"), unread(facts, "tests")
    body = (f"<h1>K2 data products</h1>\n<p>Every product of release tag {e(index['tag'])}: what it is, who owns it "
            f"and whether its newest build passed its tests. Find any product, table, column or join key on the "
            f"{link(SEARCH, 'search page')}.</p>\n" + facts_notice(facts, now))
    for domain in sorted({d["domain"] for d in docs}):
        rows = []
        for doc in sorted((d for d in docs if d["domain"] == domain), key=lambda d: d["name"]):
            pf = (facts.get("products") or {}).get(doc["id"])
            newest = newest_publish(pf)
            published = when(newest) if newest else ("unknown" if unpublished else "not yet published"
                                                     if doc["status"] == "active" else f"not rebuilt ({doc['status']})")
            name = link(f"{doc['domain']}/{doc['name']}/index.html", doc["name"])
            rows.append(f'<tr><th scope="row">{name}</th>'
                        f"<td>{e(first_sentence(doc['purpose']))}</td><td>{e(doc['status'])}</td><td>{e(doc['owner'])}</td>"
                        f"<td>{e(published)}</td><td>{tests_badge(pf, untested)}</td></tr>")
        body += (f"<h2>{e(domain)}</h2>\n<div class=\"table-wrap\"><table>\n<thead><tr><th scope=\"col\">Product</th>"
                 '<th scope="col">Purpose</th><th scope="col">State</th><th scope="col">Owner</th>'
                 '<th scope="col">Newest tested publish</th><th scope="col">Tests</th></tr></thead>\n<tbody>\n'
                 + "\n".join(rows) + "\n</tbody></table></div>\n")
    body += f'<p class="muted">Generated {e(when(now))}.</p>\n'
    return page("K2 data products", body, "")


# --- the site ------------------------------------------------------------------------------------


def run_facts(release_id: str, facts: dict[str, Any], now: datetime) -> str:
    """I-4's run-facts file, which k2-api's lineage route serves beside each closure: per product its
    lastRun, inputsRead and jobs, times in UTC ending Z; `available` false and no product when the
    facts were not read (its runs or jobs among them). Built from facts that hold no principal, query or base name."""
    products: dict[str, Any] = {}
    available = not (unread(facts, "runs") or unread(facts, "jobs"))
    if available:
        for pid, pf in sorted(facts["products"].items()):
            run = pf.get("lastRun")
            products[pid] = {"lastRun": run and run | {"at": utc(run["at"]), "lastOkAt": utc(run.get("lastOkAt"))},
                             "inputsRead": pf.get("inputsRead"),
                             "jobs": [j | {"eventTime": utc(j["eventTime"])} for j in pf.get("jobs") or []]}
    return json.dumps({"schema": 1, "release": release_id, "generatedAt": utc(now), "available": available,
                       "products": products}, indent=2, sort_keys=True) + "\n"


def render(release: Path, facts: dict[str, Any], now: datetime) -> tuple[dict[str, str], list[str]]:
    """Every page by its path in the site, and the problems (an unrendered policy) found."""
    index, docs = load(release)
    known, problems = {d["id"] for d in docs}, []
    pages = {"index.html": index_page(index, docs, facts, now),
             SEARCH: page("Search: K2 data products", search.body(docs), "", script=SCRIPT), SCRIPT: search.SCRIPT,
             "run-facts.json": run_facts(json.loads((release / MANIFEST).read_text())["release"], facts, now)}
    for doc in docs:
        pages[f"{doc['domain']}/{doc['name']}/index.html"] = product_page(doc, facts, now, known, problems)
    return pages, problems


def publish(pages: dict[str, str], out: Path) -> Path:
    """Write a new tree beside the old, then rename the `current` symlink onto it (atomic on one
    filesystem); the tree before is kept for a reader mid-request, older ones are removed."""
    out.mkdir(parents=True, exist_ok=True)
    tree = Path(tempfile.mkdtemp(prefix=TREE, dir=out))
    for rel, text in sorted(pages.items()):
        path = tree / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        path.chmod(0o644)
    for d in [tree, *(p for p in tree.rglob("*") if p.is_dir())]:
        d.chmod(0o755)  # mkdtemp makes 0700; the server reads as another user
    current = out / CURRENT
    if current.exists() and not current.is_symlink():
        raise RuntimeError(f"{current} is not a symlink; move it away once, then rerun")
    previous = os.readlink(current) if current.is_symlink() else None
    staged = out / f".{CURRENT}.new"
    staged.unlink(missing_ok=True)
    staged.symlink_to(tree.name)  # relative, so it resolves under any mount point
    os.replace(staged, current)
    for old in out.glob(f"{TREE}*"):
        if old.name not in (tree.name, previous):
            shutil.rmtree(old)
    return tree


def generate(release: Path, facts: dict[str, Any], out: Path, now: datetime) -> list[str]:
    pages, problems = render(release, facts, now)
    publish(pages, out)
    return problems


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--release", type=Path, required=True, help="the release directory to render")
    ap.add_argument("--out", type=Path, required=True, help="the site root; the server serves <out>/current/")
    ap.add_argument("--no-facts", action="store_true", help="do not ask Trino; pages say the facts were not read")
    ap.add_argument("--strict", action="store_true", help="exit 1 when any of the run-time facts could not be read")
    args = ap.parse_args(argv)
    now = datetime.now(timezone.utc).replace(second=0, microsecond=0)
    if args.no_facts:
        facts: dict[str, Any] = {"available": False, "reason": "not read (--no-facts)"}
    else:
        try:
            facts = read_facts(connect(), args.release)
        except FactsUnavailable as err:
            facts = {"available": False, "reason": str(err)}
    problems = generate(args.release, facts, args.out, now)
    for p in problems:
        print(f"k2site: {p}", file=sys.stderr)
    missing = facts.get("missing") or {}
    said = (facts["reason"] if not facts["available"] else
            "read but " + "; ".join(f"{g}: {why}" for g, why in sorted(missing.items())) if missing else "read")
    print(f"k2site: wrote {args.out / CURRENT}; facts {said}")
    if problems:
        return 2
    return 1 if args.strict and (not facts["available"] or missing) else 0


if __name__ == "__main__":
    sys.exit(main())
