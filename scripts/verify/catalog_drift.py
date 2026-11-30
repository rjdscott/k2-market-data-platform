#!/usr/bin/env python3
"""The catalog drift check (ADR-061 part 6, step S20): the catalog as its REST API shows it,
against what one release generates. Run from inside the catalog's network, the only place its API
answers once the fence is up (ADR-059 part 7): the `tools` one-shot, or a throwaway lake's tools
container (scripts/lib/throwaway-lake.sh py).

    catalog_drift.py --release <release dir> [--left-by <release dir>]... [--catalog <uri>] [--out <result.json>]

<uri> defaults to $K2_CATALOG_URI, else http://lakekeeper:8181/catalog. What the release generates:

- the namespaces of every warehouse its storage plan lists (compiled/lake/storage-plan.json), and
  nothing else;
- the tables of each namespace: every location of compiled/lake/retention.json, and each dbt or
  code product's seed tables in its base namespace (model.dbt_seed), and there the one table its
  build writes beside its outputs, RESULTS_TABLE (dbt/macros/k2_results.sql), which may be absent;
  nothing else, so a table planted in a reader namespace, or beside the bases, is named; and each
  an Iceberg TABLE: a view
  at a base's name (a builder owns every name of its base namespace, so it can drop the table and
  create one) is named, since Trino ignores the view SQL's `FOR VERSION AS OF 'audited'` on a
  view and readers would be served its rows (the review of S12, C1);
- the views of compiled/trino/views.json, each with one representation, in the `trino` dialect, its
  SQL equal token for token (Trino stores it reformatted, so a column aliased past its mask, the
  review of S12's M1, is a difference) to what the release's lake emitter generates
  (generated_sql, never a text written here) over the contract's
  columns that the tagged snapshot holds (ADR-061 part 5; while a publish is between its two
  statements, the columns main holds as well), and `trino.run-as-owner` (a definer view) equal to
  the product's publisher; nothing else, so a planted view is named whatever owner it claims;
- each day-slot view of views.json's `slots` (I-9) held to the same, over the columns its slot's
  tag `asof_<i>` holds; PENDING while its base holds no such tag (the view then fails closed at
  its guard: a base a full refresh or a restore recreated has lost its slots);
- each such view's base carrying an `audited` tag (a tag, not a branch) on a snapshot that was
  once the table's own main (in its snapshot log) and whose manifest list lies under the table's
  own location, so a snapshot grafted from another table is named. A product whose outputs have
  neither a tag nor a view has not published yet: PENDING, not drift; anything it does hold is
  still checked. Each tag must equal its table's newest audited run record (newest_audited, read
  as svc.runs; the run records name the table where the builder writes it,
  <domain>_build.<fence>__base.<table>), so a tag moved by anyone but a recorded publish is named.
  drift() is given that reader by the dbt wrapper's reconcile (docker/dbt-runner/k2_dbt.py), which
  checks its own product's namespaces only (drift's `only`: a product running beside it is
  mid-change for a moment), and the CLI's --runs gives one as svc.runs (runs_readers); run without one, each tag prints a SKIP line saying so,
  never a pass, and every namespace of the release is checked;
- on a base with day slots, every ref named `asof_*` one of I-9's two forms: a slot's tag
  `asof_<i>` (a tag, its files the table's own) on a snapshot some audited run record of the base
  names (audited_snapshots, the same reader's; SKIP without it), PENDING while no marker names its
  day; or that slot's one marker `asof_<i>_<yyyymmdd>`, a tag on the slot tag's snapshot, dated a
  real UTC day of slot i (model.slot_of) no later than today.

--left-by names a release deployed or attempted since the one that is live (scripts/deploy.py's
left_by(), from the deploy log; $K2_DRIFT_LEFT_BY, comma-separated, when none is given, so the
live access suite's drift row sees the same). Its ddl step is additive and nothing undoes it
(ADR-058 drops nothing), so after a rollback the namespaces it made are still there. A namespace
--release does not declare and a --left-by release does (same warehouse and name) is a LEFT line,
not drift, and so is each table and view in it that the same release declares (a table as a table,
a view as a view with the same owner, read from its compiled files alone: this image's k2gen may
not read a newer release's documents); anything else in it, and anything undeclared in a namespace
of --release (a table planted beside a live base), is still DRIFT, but for one case: a table a
--left-by release declares in a namespace --release declares too (the holds table it added beside
the run record) is LEFT while no table rule of --release grants a privilege on it, read from its own
rules.json. Safe because the live rules name relations by exact name (emit/trino_rules.exact) and
default deny: no rule of a release names a namespace it does not declare, so under it no principal
reads what is LEFT; a builder's rules cover its whole base namespace, so a table left there is DRIFT.

Exits 0 when the catalog equals the release (PENDING, SKIP and LEFT lines allowed), 1 naming every
difference on a DRIFT line, 2 when the catalog cannot be reached or a release cannot be read.
The JSON result, for the deploy record, is {release, catalog, at, exit, differences, pending,
skipped, left}. Stdlib and k2gen only; no secret is involved, since the catalog has no authentication.
"""

from __future__ import annotations

import argparse
import inspect
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import defaultdict
from collections.abc import Callable, Collection
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

OWNER_PROPERTY = "trino.run-as-owner"  # where Trino's Iceberg REST views keep a definer view's owner
CATALOG_URI = "http://lakekeeper:8181/catalog"  # emit/trino_etc.CATALOG_URI, Lakekeeper's name on k2-catalog
RESULTS_TABLE = "dq_test_results"  # dbt/macros/k2_results.sql: the builder's test results, beside its outputs
LEFT_ENV = "K2_DRIFT_LEFT_BY"  # --left-by's default, comma-separated release directories
NOTHING_READS = ("nothing reads it under the live rules: they name relations by exact name and deny the rest, "
                 "and no rule of the live release names a namespace it does not declare")
NOT_NAMED = ("no table rule of the live release grants a privilege on it (rules name relations by exact name and "
             "deny the rest), so no principal reads it")
_TOKEN = re.compile(r"'(?:[^']|'')*'|\"(?:[^\"]|\"\")*\"|[A-Za-z0-9_$]+|\S")
_MARKER = re.compile(r"(asof_[0-9]+)_([0-9]{8})")  # a day slot's marker, model.slot_marker (I-9)


class Unreachable(Exception):
    """No HTTP answer: refused, no route, timed out, or the name does not resolve."""


def call(method: str, url: str, body: object = None, timeout: float = 10) -> tuple[int, dict[str, Any]]:
    req = urllib.request.Request(url, None if body is None else json.dumps(body).encode(), method=method,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
            return r.status, json.loads(raw) if raw else {}
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            return e.code, json.loads(raw)
        except ValueError:
            return e.code, {}
    except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as e:
        raise Unreachable(str(getattr(e, "reason", e))) from None


class Catalog:
    """One warehouse through the Iceberg REST API."""

    def __init__(self, uri: str, warehouse: str):
        st, cfg = call("GET", f"{uri.rstrip('/')}/v1/config?warehouse={urllib.parse.quote(warehouse)}")
        if st != 200:
            raise Unreachable(f"config of warehouse {warehouse}: HTTP {st}")
        self.base = f"{uri.rstrip('/')}/v1/{cfg['defaults']['prefix']}"

    def _list(self, path: str, key: str) -> list[Any]:
        """Every page of a listing: a plant past the first page is still found."""
        out: list[Any] = []
        token = None
        while True:
            st, doc = call("GET", f"{self.base}/{path}" + (f"?pageToken={urllib.parse.quote(token)}" if token else ""))
            if st != 200:
                raise Unreachable(f"GET {path}: HTTP {st}")
            out += doc.get(key, [])
            token = doc.get("next-page-token")
            if not token:
                return out

    def namespaces(self) -> list[str]:
        return [".".join(ns) for ns in self._list("namespaces", "namespaces")]

    def tables(self, ns: str) -> list[str]:
        return [i["name"] for i in self._list(f"namespaces/{ns}/tables", "identifiers")]

    def views(self, ns: str) -> list[str]:
        return [i["name"] for i in self._list(f"namespaces/{ns}/views", "identifiers")]

    def table(self, ns: str, t: str) -> dict[str, Any] | None:
        st, doc = call("GET", f"{self.base}/namespaces/{ns}/tables/{t}")
        return doc["metadata"] if st == 200 else None

    def view(self, ns: str, v: str) -> dict[str, Any] | None:
        st, doc = call("GET", f"{self.base}/namespaces/{ns}/views/{v}")
        return doc["metadata"] if st == 200 else None


def tokens(sql: str) -> list[str]:
    """SQL as a token list: identifiers folded to lower case whether quoted or not (Trino folds
    both), keywords likewise, string literals exact. Trino stores a view's SQL reformatted, so
    only this comparison is fair."""
    out = []
    for t in _TOKEN.findall(sql):
        if t.startswith('"'):
            out.append(t[1:-1].replace('""', '"').lower())
        elif t.startswith("'"):
            out.append(t)
        else:
            out.append(t.lower())
    return _flat(_canon(_nest(out))) if out.count("(") == out.count(")") else out


# Trino stores a view's SQL with a pair of parentheses around every comparison, AND, OR and EXISTS
# predicate (`WHERE (EXISTS (SELECT 1 ... WHERE (("name" = 'audited') AND ("type" = 'TAG'))))` for the
# generated `WHERE EXISTS (SELECT 1 ... WHERE "name" = 'audited' AND "type" = 'TAG')`, the guarded view
# of the review of S12). Both sides are compared after dropping, innermost first, exactly the pairs
# whose removal cannot change a meaning: a pair that opens a group or follows WHERE, AND, OR or NOT,
# holds no top-level comma (an IN list) and no top-level AND or OR unless it is the whole of what it
# ends (a WHERE's predicate). A function's or a subquery's parentheses always stay.
_OPENS_EXPRESSION = {None, "where", "and", "or", "not"}


def _nest(toks: list[str]) -> list[Any]:
    stack: list[list[Any]] = [[]]
    for t in toks:
        if t == "(":
            stack.append([])
        elif t == ")" and len(stack) > 1:
            group = stack.pop()
            stack[-1].append(group)
        else:
            stack[-1].append(t)
    return stack[0]


def _canon(items: list[Any]) -> list[Any]:
    done = [_canon(x) if isinstance(x, list) else x for x in items]
    out: list[Any] = []
    for k, x in enumerate(done):
        if isinstance(x, list):
            prev = out[-1] if out else None
            top = {t for t in x if isinstance(t, str)}
            whole = k == len(done) - 1
            if (not isinstance(prev, list) and prev in _OPENS_EXPRESSION and "," not in top
                    and (not top & {"and", "or"} or whole)):
                out.extend(x)
                continue
        out.append(x)
    return out


def _flat(items: list[Any]) -> list[str]:
    return [t for x in items for t in (["(", *_flat(x), ")"] if isinstance(x, list) else [x])]


def view_state(meta: dict[str, Any]) -> dict[str, Any]:
    """A view's current version as the drift check compares it."""
    v = next(x for x in meta["versions"] if x["version-id"] == meta["current-version-id"])
    return {"owner": (meta.get("properties") or {}).get(OWNER_PROPERTY),
            "dialects": sorted(r.get("dialect", "") for r in v["representations"]),
            "sql": [r["sql"] for r in v["representations"]]}


def columns_at(meta: dict[str, Any], snapshot_id: int) -> list[str]:
    """The column names of one snapshot's schema."""
    snap = next(s for s in meta.get("snapshots", []) if s["snapshot-id"] == snapshot_id)
    sid = snap.get("schema-id", meta["current-schema-id"])
    return [f["name"] for f in next(s for s in meta["schemas"] if s["schema-id"] == sid)["fields"]]


def tag_problems(meta: dict[str, Any], tag: str, logged: bool = True) -> list[str]:
    """What is wrong with `tag` on a base table: absent, not a tag, or on a snapshot this table
    never had as its main (logged: in its snapshot log) or whose files are another table's (a
    graft). A day slot's tag is not held to the log: the Iceberg table spec drops every log entry
    before an expired snapshot, so a slot some days old leaves the log while its tag keeps the
    snapshot; its run records hold it instead (I-9)."""
    ref = (meta.get("refs") or {}).get(tag)
    if ref is None:
        return [f"no {tag!r} tag"]
    sid = ref["snapshot-id"]
    out = [] if ref.get("type") == "tag" else [f"{tag!r} is a {ref.get('type')}, not a tag"]
    snap = next((s for s in meta.get("snapshots", []) if s["snapshot-id"] == sid), None)
    if snap is None:
        return [*out, f"{tag!r} names snapshot {sid}, which the table does not hold"]
    if logged and sid not in {e["snapshot-id"] for e in meta.get("snapshot-log", [])}:
        out.append(f"{tag!r} names snapshot {sid}, never this table's main (not in its snapshot log): a moved or grafted tag")
    location = meta["location"].rstrip("/") + "/"
    if not str(snap.get("manifest-list", "")).startswith(location):
        out.append(f"{tag!r} names snapshot {sid}, whose manifest list is outside the table's location {location}: "
                   "another table's snapshot, grafted")
    return out


def generated_sql(view: Any, columns: list[str], tagged: int) -> str:
    """The view's SQL as the release's own lake emitter generates it for these columns and this
    tagged snapshot: the one place this check meets the emitter, so the generated shape (ADR-061
    part 1, and the fail-closed form the review of S12 asks for) can change without this check."""
    from k2gen.emit import lake
    # ponytail: an emitter that pins the view by snapshot id takes it as a third argument; any other
    # change of view_sql's signature lands on this one line.
    if len(inspect.signature(lake.view_sql).parameters) > 2:
        return str(lake.view_sql(view, columns, tagged))  # type: ignore[call-arg]
    return lake.view_sql(view, columns)


def expected(release: Path) -> dict[str, Any]:
    """What the release generates, read from its own compiled files and documents."""
    from k2gen import docset, model

    compiled = {p: json.loads((release / p).read_text()) for p in (model.STORAGE_PLAN, model.RETENTION, model.VIEWS)}
    m = model.load(docset.read(release / model.DOCUMENTS_DIR))
    warehouse_of = {model.reader_catalog(d.name): model.warehouse(d.name) for d in m.domains}
    namespaces = {w["name"]: set(w["namespaces"]) for w in compiled[model.STORAGE_PLAN]["warehouses"]}
    tables: dict[tuple[str, str], set[str]] = defaultdict(set)
    for location in compiled[model.RETENTION]:
        w, ns, t = location.split(".")
        tables[w, ns].add(t)
    pending_tables: dict[tuple[str, str], set[str]] = defaultdict(set)  # what a product creates at its first build
    results: set[tuple[str, str]] = set()  # the base namespaces RESULTS_TABLE may sit in
    for p in m.products:
        if any(t.build.kind in ("dbt", "code") for t in p.tables):
            results.add((model.warehouse(p.domain), model.base_namespace(p.name)))
            for path in p.seeds:  # <stem>.csv: the table model.dbt_seed aliases to <stem>
                key = (model.warehouse(p.domain), model.base_namespace(p.name))
                tables[key].add(path.removesuffix(".csv"))
                pending_tables[key].add(path.removesuffix(".csv"))
    views: dict[tuple[str, str], dict[str, Any]] = defaultdict(dict)
    slots: dict[tuple[str, str], dict[str, Any]] = defaultdict(dict)  # I-9's day-slot views, keyed as views are
    listed = compiled[model.VIEWS]
    for out, entries in ((views, listed["views"]), (slots, listed.get("slots", []))):  # a release before I-9 has no slots
        for v in entries:
            # deploy runs this file from its checkout with the release's own k2gen, whose View may predate the
            # slot fields (a rollback to a release before I-9): a reader view is built from its four alone
            slot = (v["slot"], v["slotOf"]) if out is slots else ()
            view = model.View(v["relation"], v["base"], tuple(v["columns"]), v["owner"], *slot)
            catalog, ns, name = view.relation.split(".")
            _, base_ns, base_t = view.base.split(".")
            record = f"{model.build_catalog(catalog)}.{base_ns}.{base_t}"  # where the builder writes it (catalog is a fence)
            out[warehouse_of[catalog], ns][name] = {"view": view, "base": (base_ns, base_t), "record": record}
            if out is views:
                pending_tables[warehouse_of[catalog], base_ns].add(base_t)
            else:
                out[warehouse_of[catalog], ns][name]["tag"] = model.slot_tag(view.slot)
    return {"namespaces": namespaces, "tables": tables, "views": views, "slots": slots, "pending_tables": pending_tables,
            "results": results, "sql": generated_sql, "release": release.name, "reached": rule_reach(release)}


def rule_reach(release: Path) -> Callable[[str, str, str], bool]:
    """reached(warehouse, namespace, table): True when a table rule of the release's own rules grants any
    privilege on that relation through any Trino catalog over the warehouse (compiled/trino/etc/catalog,
    each file's iceberg.rest-catalog.warehouse); a field a rule leaves out matches everything, as Trino
    reads it."""
    rules = json.loads((release / "compiled/trino/rules.json").read_text()).get("tables") or []
    catalogs: dict[str, set[str]] = defaultdict(set)
    for f in (release / "compiled/trino/etc/catalog").glob("*.properties"):
        if m := re.search(r"(?m)^iceberg\.rest-catalog\.warehouse=(\S+)$", f.read_text()):
            catalogs[m[1]].add(f.stem)

    def reached(w: str, ns: str, t: str) -> bool:
        return any(r.get("privileges") and re.fullmatch(r.get("schema", ".*"), ns) and re.fullmatch(r.get("table", ".*"), t)
                   and any(re.fullmatch(r.get("catalog", ".*"), c) for c in catalogs[w]) for r in rules)
    return reached


def left_by(release: Path) -> dict[str, Any]:
    """What a release declares, from its compiled files alone: its namespaces, its tables (each
    retention location, seeds' and bases' included, each view's base, RESULTS_TABLE in each base
    namespace) and its views with their owners, each keyed (warehouse, namespace[, name])."""
    from k2gen import model

    def read(path: str, none: Any) -> Any:  # a release from before the file declares none of what it lists
        return json.loads((release / path).read_text()) if (release / path).is_file() else none

    if not (release / "manifest.json").is_file():
        raise ValueError(f"--left-by {release}: not a release directory")
    listed = read(model.VIEWS, {"views": []})
    views = listed["views"] + listed.get("slots", [])  # a day slot's view (I-9) is LEFT as a reader view is
    namespaces ={(w["name"], ns) for w in read(model.STORAGE_PLAN, {"warehouses": []})["warehouses"] for ns in w["namespaces"]}
    tables = {tuple(x.split(".")) for x in read(model.RETENTION, {})} | {tuple(v["base"].split(".")) for v in views}
    tables |= {(w, ns, RESULTS_TABLE) for w, ns in namespaces if ns.endswith(model.BASE_SUFFIX)}
    return {"id": release.name, "namespaces": namespaces, "tables": tables,
            "views": {tuple(v["relation"].split(".")): v["owner"] for v in views}}


def drift(uri: str, want: dict[str, Any], newest_audited: Callable[[str], int | None] | None = None,
          only: Collection[tuple[str, str]] | None = None, left: list[dict[str, Any]] | None = None,
          audited_snapshots: Callable[[str], set[int]] | None = None, today: date | None = None) -> dict[str, list[str]]:
    """Every difference between the catalog and `want` (expected()), as named lines. With
    newest_audited (a table's newest audited run record, k2runs.newest_audited), each tag is held
    to it; without, each tag is a SKIP line. `only` limits the check to those (warehouse,
    namespace) pairs: the dbt wrapper's own product's reader and base namespaces, since another
    product's run, concurrent with it, plants dbt's transient tables in its base namespace, moves
    its tags before their audited rows and holds its views narrowed between the tag commit and the
    widen, each a difference here for that moment. None checks the whole release (release-verify). `left`: left_by() of each release deployed
    or attempted since the live one; None reads them from $K2_DRIFT_LEFT_BY. With audited_snapshots
    (every snapshot a table's audited run records name, k2runs.audited_snapshots), each day slot's
    tag is held to them; without, each is a SKIP line. `today`, the UTC date no marker may pass,
    defaults to the clock's."""
    found: dict[str, list[str]] = {"differences": [], "pending": [], "skipped": [], "left": []}
    reach = want.get("reached") or (lambda w, ns, t: True)  # unknown rules: every relation reached, so never LEFT
    if left is None:
        left = [left_by(Path(p)) for p in os.environ.get(LEFT_ENV, "").split(",") if p]
    today = today or datetime.now(timezone.utc).date()
    slotted = {(sw, spec["base"]) for (sw, _), specs in want.get("slots", {}).items() for spec in specs.values()}

    def diff(line: str) -> None:
        found["differences"].append(line)

    def leave(kind: str, name: str, by: str, why: str = NOTHING_READS) -> None:
        found["left"].append(f"LEFT {kind} {name}: declared by {by}, a release deployed or attempted since the one "
                             f"that is live; {why}")

    def left_namespace(cat: Catalog, w: str, ns: str) -> None:
        """A namespace only a --left-by release declares: each table and view in it LEFT when one of
        those releases declares it as that kind (a view with the same owner), else DRIFT."""
        by = [x for x in left if (w, ns) in x["namespaces"]]
        if not by:
            diff(f"DRIFT namespace {w}.{ns}: the release declares no such namespace")
            return
        leave("namespace", f"{w}.{ns}", by[0]["id"])
        for t in sorted(cat.tables(ns)):
            if who := next((x["id"] for x in by if (w, ns, t) in x["tables"]), None):
                leave("table", f"{w}.{ns}.{t}", who)
            else:
                diff(f"DRIFT table {w}.{ns}.{t}: in {w}.{ns}, which {by[0]['id']} left, and no release declares such a table")
        for v in sorted(cat.views(ns)):
            owner = ((cat.view(ns, v) or {}).get("properties") or {}).get(OWNER_PROPERTY)
            if who := next((x["id"] for x in by if (w, ns, v) in x["views"] and x["views"][w, ns, v] == owner), None):
                leave("view", f"{w}.{ns}.{v}", who, f"its owner {owner} and its readers' groups are in no rule of the live "
                      f"release, so no reader can select from it ({NOTHING_READS})")
            else:
                diff(f"DRIFT view {w}.{ns}.{v}: in {w}.{ns}, which {by[0]['id']} left, and no release declares such a view "
                     f"(it claims owner {owner!r})")

    def mine(w: str, ns: str) -> bool:
        return only is None or (w, ns) in only

    def definer(view: Any, s: dict[str, Any]) -> None:
        if s["owner"] != view.owner:
            diff(f"DRIFT view {view.relation}: {OWNER_PROPERTY} {s['owner']!r}, the release says {view.owner!r}"
                 + ("" if s["owner"] else " (an invoker view, or none)"))
        if s["dialects"] != ["trino"]:
            diff(f"DRIFT view {view.relation}: representations {s['dialects']}, the release says one, ['trino']")

    def sql_matches(view: Any, s: dict[str, Any], meta: dict[str, Any], sid: int) -> None:
        """The view's SQL is the release's over the contract's columns snapshot `sid` (its tag's)
        holds, or, while a publish is between its two statements, those main holds as well."""
        tagged = columns_at(meta, sid)
        main = (meta.get("refs") or {}).get("main")
        allowed = [want["sql"](view, [c for c in view.columns if c in tagged], sid)]
        if main:
            on_main = columns_at(meta, main["snapshot-id"])
            mid = [c for c in view.columns if c in tagged and c in on_main]
            if mid:
                allowed.append(want["sql"](view, mid, sid))
        if not any(tokens(sql) == tokens(a) for sql in s["sql"][:1] for a in allowed) or len(s["sql"]) != 1:
            diff(f"DRIFT view {view.relation}: SQL {' | '.join(s['sql'])!r}, the release says {allowed[0]!r}")

    def slot_refs(where: str, meta: dict[str, Any], record: str) -> None:
        """I-9: each `asof_` ref of a base with day slots is a slot's tag `asof_<i>`, on a snapshot an
        audited run record of the base names, or that slot's one marker `asof_<i>_<yyyymmdd>`, on the
        tag's snapshot, dated a real day of slot i no later than today. Reached only for a release
        with slots, whose k2gen has I-9's names."""
        from k2gen import model

        refs = meta.get("refs") or {}
        tags = {model.slot_tag(i): i for i in range(model.ASOF_SLOTS)}
        markers: dict[int, list[str]] = defaultdict(list)
        recorded: set[int] | None = None
        for name in sorted(r for r in refs if r.startswith("asof_")):
            sid, m = refs[name]["snapshot-id"], _MARKER.fullmatch(name)
            if name in tags:
                for problem in tag_problems(meta, name, logged=False):
                    diff(f"DRIFT tag {where}: {problem}")
                if audited_snapshots is None:
                    found["skipped"].append(f"SKIP tag {where} {name} = {sid} against its audited run records: no "
                                            "audited-snapshots reader given (k2runs.audited_snapshots)")
                    continue
                recorded = audited_snapshots(record) if recorded is None else recorded
                if sid not in recorded:
                    diff(f"DRIFT tag {where} {name} = {sid}: no audited run record of {record} names that snapshot; "
                         "a slot no recorded publish moved")
            elif m and m[1] in tags:
                i, slot = tags[m[1]], refs.get(m[1])
                markers[i].append(name)
                if refs[name].get("type") != "tag":
                    diff(f"DRIFT tag {where}: {name!r} is a {refs[name].get('type')}, not a tag")
                try:
                    day = date(int(m[2][:4]), int(m[2][4:6]), int(m[2][6:]))
                except ValueError:
                    diff(f"DRIFT tag {where}: marker {name!r}: {m[2]} is not a real day")
                else:
                    if model.slot_of(day) != i:
                        diff(f"DRIFT tag {where}: marker {name!r}: {day} is a day of slot {model.slot_of(day)}, not {i}")
                    if day > today:
                        diff(f"DRIFT tag {where}: marker {name!r}: {day} is after today, {today}")
                if slot is None:
                    diff(f"DRIFT tag {where}: marker {name!r} with no slot tag {m[1]}")
                elif slot["snapshot-id"] != sid:
                    diff(f"DRIFT tag {where}: marker {name!r} on snapshot {sid}, its slot tag {m[1]} on {slot['snapshot-id']}")
            else:
                diff(f"DRIFT tag {where}: {name!r} is neither a day slot's tag (asof_<i>, i from 0 to {model.ASOF_SLOTS - 1}) "
                     "nor its marker (asof_<i>_<yyyymmdd>)")
        for tag, i in tags.items():
            if len(markers[i]) > 1:
                diff(f"DRIFT tag {where}: slot {i} has {len(markers[i])} markers ({', '.join(markers[i])}); a slot holds one day")
            elif tag in refs and not markers[i]:
                found["pending"].append(f"PENDING tag {where} {tag}: no marker names the day it holds, so k2-api never picks it")

    for w in sorted(want["namespaces"]):
        if only is not None and w not in {x for x, _ in only}:
            continue
        cat = Catalog(uri, w)
        present = set(cat.namespaces())
        for ns in sorted(present - want["namespaces"][w]) if only is None else ():
            left_namespace(cat, w, ns)
        for ns in sorted(ns for ns in want["namespaces"][w] - present if mine(w, ns)):
            diff(f"DRIFT namespace {w}.{ns}: missing; the release's storage plan declares it")
        # A product has published once any of its outputs carries a tag or a view.
        products: dict[str, list[tuple[str, str, dict[str, Any]]]] = defaultdict(list)
        for (vw, ns), vs in want["views"].items():
            if vw == w:
                for name, spec in vs.items():
                    if mine(w, ns) and mine(w, spec["base"][0]):
                        products[spec["base"][0]].append((ns, name, spec))
        metas = {(spec["base"]): cat.table(*spec["base"]) if spec["base"][0] in present else None
                 for outs in products.values() for _, _, spec in outs}
        published = {base_ns: any(((metas[spec["base"]] or {}).get("refs") or {}).get("audited")
                                  or (ns in present and name in cat.views(ns)) for ns, name, spec in outs)
                     for base_ns, outs in products.items()}
        for ns in sorted(ns for ns in present & want["namespaces"][w] if mine(w, ns)):
            here, listed = set(cat.tables(ns)), set(cat.views(ns))
            expect = want["tables"].get((w, ns), set())
            reader = ns in {n for (vw, n) in want["views"] if vw == w}
            for t in sorted(here - expect - ({RESULTS_TABLE} if (w, ns) in want["results"] else set())):
                where = "a reader namespace, which holds views only" if reader else "a namespace of the release"
                # A platform table a release since the live one added (the holds beside the run record): its
                # namespace is the live release's too, so LEFT only while no rule of the live release reaches it.
                if (who := next((x["id"] for x in left if (w, ns, t) in x["tables"]), None)) and not reach(w, ns, t):
                    leave("table", f"{w}.{ns}.{t}", who, f"in {where}, and {NOT_NAMED}")
                    continue
                diff(f"DRIFT table {w}.{ns}.{t}: in {where}, and the release declares no such table"
                     + (f" ({who} does, and a rule of the live release reaches it)" if who else ""))
            for t in sorted(expect - here):
                if t in listed:
                    diff(f"DRIFT base {w}.{ns}.{t}: a VIEW where the release's TABLE must be, so a reader view over it "
                         "serves the view's rows, not the tagged snapshot's (review of S12, C1)")
                elif ns in published and not published[ns] and t in want["pending_tables"].get((w, ns), set()):
                    found["pending"].append(f"PENDING table {w}.{ns}.{t}: its product has not published yet")
                else:
                    diff(f"DRIFT table {w}.{ns}.{t}: missing; the release declares it")
            expect_views = want["views"].get((w, ns), {})
            expect_slots = want.get("slots", {}).get((w, ns), {})
            for v in sorted(listed - expect_views.keys() - expect_slots.keys() - expect):
                meta = cat.view(ns, v) or {}
                owner = (meta.get("properties") or {}).get(OWNER_PROPERTY)
                diff(f"DRIFT view {w}.{ns}.{v}: the release declares no such view (it claims owner {owner!r})")
            for name, spec in sorted(expect_views.items()):
                view, (base_ns, base_t) = spec["view"], spec["base"]
                if name not in listed:
                    if not published.get(base_ns, True):
                        found["pending"].append(f"PENDING view {view.relation}: its product has not published yet")
                    else:
                        diff(f"DRIFT view {view.relation} ({w}.{ns}.{name}): missing; its product has published")
                    continue
                s = view_state(cat.view(ns, name) or {})
                definer(view, s)
                meta = metas.get((base_ns, base_t))
                tag = ((meta or {}).get("refs") or {}).get("audited")
                if not meta or not tag:
                    diff(f"DRIFT view {view.relation}: its base {w}.{base_ns}.{base_t} has no audited tag to read")
                    continue
                sql_matches(view, s, meta, tag["snapshot-id"])
            # A day slot's view (I-9): checked as a reader view is, over its own tag. Without the tag it
            # fails closed at its guard (a base a full refresh or a restore recreated has lost its slots).
            for name, spec in sorted(expect_slots.items()):
                view, (base_ns, base_t) = spec["view"], spec["base"]
                meta = metas.get((base_ns, base_t))
                tag = ((meta or {}).get("refs") or {}).get(spec["tag"])
                if not meta or not tag:
                    found["pending"].append(f"PENDING view {view.relation}: its base {w}.{base_ns}.{base_t} holds no "
                                            f"{spec['tag']} tag, so the view fails closed at its guard")
                    continue
                # reached only for a release with slots, whose k2gen has I-9's names
                from k2gen import model

                days = [d for r, ref in meta["refs"].items() if (d := model.marker_day(r)) and d[0] == view.slot
                        and ref["snapshot-id"] == tag["snapshot-id"]]
                if days and model.slot_stale(max(days)[1], today):
                    # B1-S9: past its life, maintain drops the view then the refs, and nothing makes the view again
                    found["pending"].append(f"PENDING view {view.relation}: its day {max(days)[1]} is more than "
                                            f"{model.ASOF_MAX_AGE_DAYS} days before {today}; maintain drops the slot")
                    if name not in listed:
                        continue
                if not any(c in columns_at(meta, tag["snapshot-id"]) for c in view.columns):
                    # No view of the contract can read this snapshot (create_view refuses one of no column), and a
                    # view standing here selects only columns the release's rules no longer name.
                    why = f"{spec['tag']}'s snapshot {tag['snapshot-id']} holds no column of the contract"
                    if name in listed:
                        diff(f"DRIFT view {view.relation}: {why}, so no view of that slot may stand")
                    else:
                        found["pending"].append(f"PENDING view {view.relation}: {why}; the slot's next publish moves it")
                    continue
                if name not in listed:
                    diff(f"DRIFT view {view.relation} ({w}.{ns}.{name}): missing; its base holds its slot's tag {spec['tag']}")
                    continue
                s = view_state(cat.view(ns, name) or {})
                definer(view, s)
                sql_matches(view, s, meta, tag["snapshot-id"])
        for base_ns, outs in sorted(products.items()):
            for _, _, spec in outs:
                meta, (_, base_t) = metas[spec["base"]], spec["base"]
                where = f"{w}.{base_ns}.{base_t}"
                if meta is None:
                    continue  # missing table: named above, or pending
                tag = (meta.get("refs") or {}).get("audited")
                if not tag and not published[base_ns]:
                    found["pending"].append(f"PENDING tag {where} audited: its product has not published yet")
                    continue
                for problem in tag_problems(meta, "audited"):
                    diff(f"DRIFT tag {where}: {problem}")
                if not tag:
                    continue
                if newest_audited is None:
                    found["skipped"].append(f"SKIP tag {where} audited = {tag['snapshot-id']} against its newest audited "
                                            "run record: no run-records reader given (the dbt wrapper's reconcile gives one)")
                elif (recorded := newest_audited(spec["record"])) != tag["snapshot-id"]:
                    diff(f"DRIFT tag {where} audited = {tag['snapshot-id']}: the newest audited run record of "
                         f"{spec['record']} says {recorded}; a tag no recorded publish moved")
        for base_ns, outs in sorted(products.items()):  # the day slots' refs, on each base the release gives slots
            for _, _, spec in outs:
                if (w, spec["base"]) in slotted and metas[spec["base"]] is not None:
                    slot_refs(f"{w}.{base_ns}.{spec['base'][1]}", metas[spec["base"]], spec["record"])
    return found


def runs_readers(password_file: str = "/run/k2-secrets/runs.password",
                 ca: str = "/run/k2-secrets/tls/ca.pem") -> dict[str, Callable[[str], Any]]:
    """--runs: drift()'s newest_audited and audited_snapshots as svc.runs (k2runs, platform/runs
    beside scripts/ in the tools image), on $K2_TRINO_HOST:$K2_TRINO_INTERNAL_PORT, so each tag is
    held to its run records (audit MED 19) and each day slot's tag to them (I-9)."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "platform" / "runs"))
    import k2runs
    conn = k2runs.connect(user=os.environ.get("K2_RUNS_USER", "svc.runs"), password_file=password_file, ca=ca)
    return {"newest_audited": lambda table: k2runs.newest_audited(conn, table),
            "audited_snapshots": lambda table: k2runs.audited_snapshots(conn, table)}


def runs_reader(password_file: str = "/run/k2-secrets/runs.password",
                ca: str = "/run/k2-secrets/tls/ca.pem") -> Callable[[str], int | None]:
    """newest_audited alone, as runs_readers() reads it (scripts/restore.py's)."""
    return runs_readers(password_file, ca)["newest_audited"]


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--release", required=True, type=Path, help="a compiled release directory (a pointer resolves once)")
    ap.add_argument("--left-by", action="append", type=Path, help="a release deployed or attempted since the live one "
                    f"(repeatable; default ${LEFT_ENV}, comma-separated)")
    ap.add_argument("--catalog", default=os.environ.get("K2_CATALOG_URI", CATALOG_URI), help="the catalog's REST root, .../catalog")
    ap.add_argument("--out", type=Path, help="write the JSON result here")
    ap.add_argument("--runs", action="store_true", help="hold each audited tag to its newest audited run record, and each "
                    "day slot's tag to its audited run records, read as svc.runs ($K2_TRINO_HOST, $K2_TRINO_INTERNAL_PORT, "
                    "/run/k2-secrets/runs.password); without it each such tag is a SKIP line")
    a = ap.parse_args(argv)
    release = a.release.resolve()
    result: dict[str, Any] = {"release": release.name, "catalog": a.catalog, "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    try:
        found = drift(a.catalog, expected(release), **(runs_readers() if a.runs else {}),
                      left=None if a.left_by is None else [left_by(p.resolve()) for p in a.left_by])
    except Unreachable as e:
        print(f"catalog_drift: the catalog is unreachable at {a.catalog}: {e}", file=sys.stderr)
        found, result["error"] = {"differences": [], "pending": [], "skipped": [], "left": []}, f"unreachable: {e}"
        code = 2
    except (OSError, ValueError, KeyError) as e:
        print(f"catalog_drift: cannot read release {release}: {e}", file=sys.stderr)
        found, result["error"] = {"differences": [], "pending": [], "skipped": [], "left": []}, f"release: {e}"
        code = 2
    else:
        for line in found["differences"] + found["pending"] + found["skipped"] + found["left"]:
            print(line)
        n = len(found["differences"])
        print(f"catalog_drift: {release.name}: " + (f"{n} difference(s)" if n else "clean, the catalog equals the release")
              + f"; {len(found['pending'])} pending, {len(found['skipped'])} skipped, {len(found['left'])} left")
        code = 1 if n else 0
    if a.out:
        a.out.parent.mkdir(parents=True, exist_ok=True)
        a.out.write_text(json.dumps({**result, "exit": code, **found}, indent=2) + "\n")
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
