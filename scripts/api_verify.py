#!/usr/bin/env python3
"""api-verify (plan 007, steps W3-6a to W3-6c): a RUNNING k2-api answers every route of its own
OpenAPI document, and its data route agrees with SQL, as I-5 (docs/development/phase-001-interfaces.md,
"REST complete") freezes it. make api-verify drives it (mk/api.mk).

    api_verify.py run   --release <dir> --scope release|live [--env <env.json>]
    api_verify.py plant <release dir> <scratch dir>

Each check prints `PASS|FAIL|SKIP <n> <what>: <evidence>`, and the last line is
`api-verify: <p> PASS, <f> FAIL, <s> SKIP`. Exit 0 when none failed and one passed, 1 otherwise,
2 when k2-api or Trino does not answer. k2-api is $K2_API_URL (default http://k2-api:8095, its
name on the throwaway lake's network); Trino, the passwords and the key files are the access
suite's (scripts/access_verify.py connect), whose REST leg this imports and never edits (M12).

- Routes: /healthz, the document, /v1/release (the release's id), /v1/products (the index's ids);
  each product's page, each output's contract and its lineage both ways: 200, or 410 `retired` for
  a retired product, with K2-Product-State its index status; a retired product's data route 410
  too. Every path the served document lists must have been asked, the data route by the rows below.
- Every `via: rest` row of the release's expectations: its REST leg, access_verify.rest, equal to
  SQL as the same principal, skipped live as the access suite skips it.
- A retired product: in a release run there must be one, which `plant` puts in a scratch copy of
  the release (a copy of the first product's catalog document named FIXTURE, never a real product).
- A cursor walk, for each `via: rest` read row asserting rows whose output declares a key with
  every column required: about three pages, each `next` taken until null, the rows in order equal
  to SQL's `ORDER BY` the key, as the same principal.
- `as_of`: for each such row of a dbt or code output, `as_of=<yesterday>` answers 200, its rows
  equal to SQL on the slot view of the day it says was published, as the same principal. In a
  release run the day is planted first, as a publish yesterday would have left it (its slot tag,
  marker and slot view on the `audited` snapshot), then a failing build (rows written past every
  tag, no tag moved), so the answer must hold none of that build's rows. Live plants nothing.
"""

from __future__ import annotations

import argparse
import http.client
import json
import os
import shutil
import sys
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import access_verify as av  # noqa: E402  (imports k2gen only inside its functions)

INDEX = "compiled/catalog/index.json"  # k2gen.model.CATALOG_INDEX
FIXTURE = "retired-fixture"  # the planted product's name: no contract may declare it
STATE = "K2-Product-State"
DATA = "/v1/data/{domain}/{product}/{table}"


def api() -> str:
    return (os.environ.get("K2_API_URL") or av.API_URL).rstrip("/")


def get(path: str, key: str | None = None, query: dict[str, str] | None = None) -> tuple[int, str | None, bytes]:
    """(status, K2-Product-State, body) of one GET; status 0 when nothing answered."""
    url = api() + urllib.parse.quote(path) + (f"?{urllib.parse.urlencode(query)}" if query else "")
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {key}"} if key else {})
    try:
        with urllib.request.urlopen(req, timeout=90) as r:
            return r.status, r.headers.get(STATE), r.read()
    except urllib.error.HTTPError as x:
        return x.code, x.headers.get(STATE), x.read()
    except (OSError, http.client.HTTPException) as x:
        return 0, None, json.dumps({"error": type(x).__name__, "message": str(x)}).encode()


def body(raw: bytes) -> Any:
    try:
        return json.loads(raw)
    except ValueError:
        return {}


def said(status: int, raw: bytes) -> str:
    doc = body(raw)
    doc = doc if isinstance(doc, dict) else {}
    return av.said(status, {"error": doc.get("error", ""), "message": doc.get("message", "")})


# ---- the plant: a retired product in a scratch copy ----------------------------------------------

def plant(release: Path, into: Path) -> Path:
    """`release` copied to <into>/<its id> (k2-api serves a directory named as its manifest says),
    its catalog holding one product more: the first product's document as FIXTURE, retired."""
    out = into / release.name
    shutil.copytree(release, out, symlinks=True)
    index_file, products = out / INDEX, out / "compiled/catalog/products"
    index = json.loads(index_file.read_text())
    first = index["products"][0]
    pid = f"{first['domain']}.{FIXTURE}"
    if any(FIXTURE in (e["id"], e["name"]) or e["id"] == pid for e in index["products"]):
        raise SystemExit(f"api-verify: {pid} is a product of the release; the fixture must never be a real one")
    doc = json.loads((products / f"{first['id']}.json").read_text())
    doc |= {"id": pid, "name": FIXTURE, "status": "retired",
            "lifecycleChange": {"since": "2026-01-01", "reason": "api-verify's planted fixture, never a real product",
                                "decision": "ADR-056"}}
    for o in doc["outputs"]:  # no relation: no row's route (av.route) can be the fixture's
        o["contractId"], o["relation"] = pid + o["contractId"].removeprefix(first["id"]), None
    index["products"] = sorted([*index["products"], {**first, "id": pid, "name": FIXTURE, "status": "retired"}],
                               key=lambda e: e["id"])
    for f in (products, index_file):  # a sealed release is read-only
        f.chmod(f.stat().st_mode | 0o200)
    (products / f"{pid}.json").write_text(json.dumps(doc, indent=2) + "\n")
    index_file.write_text(json.dumps(index, indent=2) + "\n")
    return out


# ---- routes (W3-6a) -------------------------------------------------------------------------------

def products(release: Path) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    """(index entry, catalog document) of each product, in index order."""
    return [(e, json.loads((release / f"compiled/catalog/products/{e['id']}.json").read_text()))
            for e in json.loads((release / INDEX).read_text())["products"]]


def answers(status: int, state: str | None, raw: bytes, entry: dict[str, Any], ok: Callable[[Any], bool]) -> str | None:
    """Why an answer of a product's route is wrong (None: right): 200 and `ok(body)`, or for a
    retired product 410 `retired`; K2-Product-State its status either way."""
    retired = entry["status"] == "retired"
    if (status, retired) not in ((200, False), (410, True)):
        return f"expected {410 if retired else 200}, {said(status, raw)}"
    if retired and body(raw).get("error") != "retired":
        return f"410 without error `retired`: {said(status, raw)}"
    if not retired and not ok(raw):
        return f"200, but not the answer: {raw[:160]!r}"
    if state != entry["status"]:
        return f"{STATE} {state!r}, the release says {entry['status']!r}"
    return None


def routes(release: Path, key: str | None, asked: set[str]) -> tuple[list[tuple[str, str, str]], list[str]]:
    """(what, verdict, why) of each route, every product's answers to one route in one line; and the
    paths the served document lists. `asked` gains each path asked."""
    out: list[tuple[str, str, str]] = []

    def one(template: str, wrong: list[str], n: int) -> None:
        asked.add(template)
        out.append((f"GET {template}", "FAIL" if wrong else "PASS",
                    "; ".join(wrong[:5]) + (f" (and {len(wrong) - 5} more)" if len(wrong) > 5 else "") if wrong
                    else f"{n} answer(s) as the release says"))

    st, _, raw = get("/healthz")
    one("/healthz", [] if (st, body(raw)) == (200, {"status": "ok"}) else [said(st, raw)], 1)
    st, _, raw = get("/v1/openapi.json")
    served = sorted(body(raw).get("paths", {})) if st == 200 else []
    one("/v1/openapi.json", [] if served else [f"no paths: {said(st, raw)}"], 1)
    st, _, raw = get("/v1/release")
    one("/v1/release", [] if st == 200 and body(raw).get("release") == release.name else
        [f"expected {release.name}, {said(st, raw)}"], 1)
    every = products(release)
    st, _, raw = get("/v1/products")
    listed = sorted(e.get("id") for e in body(raw)) if st == 200 and isinstance(body(raw), list) else None
    one("/v1/products", [] if listed == sorted(e["id"] for e, _ in every) else [f"ids {listed}: {said(st, raw)}"], 1)

    wrong: list[str] = []
    for e, _ in every:
        d, p = e["id"].split(".", 1)
        if why := answers(*get(f"/v1/products/{d}/{p}"), e, lambda raw, e=e: body(raw).get("id") == e["id"]):
            wrong.append(f"{e['id']}: {why}")
    one("/v1/products/{domain}/{product}", wrong, len(every))
    wrong, n = [], 0
    for e, doc in every:
        d, p = e["id"].split(".", 1)
        for o in doc["outputs"]:
            n += 1
            table = o["contractId"].removeprefix(e["id"] + ".")
            if why := answers(*get(f"/v1/products/{d}/{p}/contracts/{table}.odcs.yaml"), e, lambda raw: bool(raw.strip())):
                wrong.append(f"{o['contractId']}: {why}")
    one("/v1/products/{domain}/{product}/contracts/{table}.odcs.yaml", wrong, n)
    wrong = []
    for e, _ in every:
        for way in ("up", "down"):
            if why := answers(*get(f"/v1/lineage/{e['name']}", query={"direction": way}), e,
                              lambda raw, e=e, way=way: (body(raw).get("product"), body(raw).get("direction")) == (e["id"], way)):
                wrong.append(f"{e['id']} {way}: {why}")
    one("/v1/lineage/{product}", wrong, 2 * len(every))
    retired = [(e, doc) for e, doc in every if e["status"] == "retired"]
    if retired:
        wrong, n = [], 0
        for e, doc in retired:
            d, p = e["id"].split(".", 1)
            for o in doc["outputs"]:
                n += 1
                if why := answers(*get(f"/v1/data/{d}/{p}/{o['contractId'].removeprefix(e['id'] + '.')}", key, {"limit": "1"}), e,
                                  lambda raw: False):
                    wrong.append(f"{o['contractId']}: {why}")
        one(DATA, wrong, n)
    return out, served


# ---- a cursor walk (W3-6b) ------------------------------------------------------------------------

def rows_of(sql: Any) -> tuple[dict[str, str], list[tuple[Any, ...]]]:
    """SQL's column types and its rows in one form (av.norm), in SQL's order."""
    types = dict(sql.columns)
    return types, [tuple(av.norm(types[c], v) for c, v in zip(types, r, strict=True)) for r in sql.rows]


def rest_rows(types: dict[str, str], rows: list[dict[str, Any]]) -> list[tuple[Any, ...]]:
    """k2-api's rows in SQL's column order and form; a column it left out reads None."""
    return [tuple(av.norm(t, r.get(c)) for c, t in types.items()) for r in rows]


def walk(trino: Any, principal: str, relation: str, path: str, pk: list[str], key: str) -> tuple[bool, str]:
    """Every page by `next` until null, against SQL's rows ordered by the key."""
    from k2gen import model
    sql = trino.run(principal, f"SELECT * FROM {model.quote_relation(relation)} ORDER BY "
                    + ", ".join(model.quote_ident(k) for k in pk), zone="UTC")
    if sql.error:
        return False, f"the SQL read to compare with: {sql.says()}"
    types, want = rows_of(sql)
    if len(want) < 2:
        return False, f"SQL reads {len(want)} row(s): too few to walk"
    limit = -(-len(want) // 3)  # about three pages
    got: list[tuple[Any, ...]] = []
    cursor, pages = None, 0
    while True:
        st, _, raw = get(path, key, {"limit": str(limit)} | ({"cursor": cursor} if cursor else {}))
        if st != 200:
            return False, f"page {pages + 1}: expected 200, {said(st, raw)}"
        doc, pages = body(raw), pages + 1
        got += rest_rows(types, doc.get("rows", []))
        cursor = doc.get("next")
        if cursor is None:
            break
        if len(doc.get("rows", [])) != limit or pages > len(want):
            return False, f"page {pages}: {len(doc.get('rows', []))} row(s) of limit {limit} with a next"
    if got != want:
        return False, f"{pages} page(s) of limit {limit}: {len(got)} row(s), not SQL's {len(want)} in key order"
    return True, f"{pages} page(s) of limit {limit}, next null on the last: {len(got)} row(s), SQL's in key order"


# ---- as_of (W3-6c) --------------------------------------------------------------------------------

def plant_day(trino: Any, env: dict[str, Any], m: Any, release: Path, t: Any, day: date, pk: list[str]) -> set[tuple[Any, ...]]:
    """On a throwaway lake: `t`'s slot of `day` as a publish that day leaves it (slot tag and marker on
    the `audited` snapshot in one catalog commit, the slot view as its publisher), then a failing build
    (rows written past every tag, as its builder, no tag moved). The keys that build left past `audited`."""
    from k2gen import model
    from k2gen.emit import lake
    p = next(p for p in m.products if t in p.tables)
    cat = av.catalog_drift.Catalog(f"{env['lakekeeper']}/catalog", model.warehouse(p.domain))
    ns, i = model.base_namespace(p.name), model.slot_of(day)
    audited = cat.table(ns, t.name)["refs"][model.AUDITED_TAG]["snapshot-id"]
    change = {"identifier": {"namespace": [ns], "name": t.name},
              "requirements": [{"type": "assert-ref-snapshot-id", "ref": model.slot_tag(i), "snapshot-id": None}],
              "updates": [{"action": "set-snapshot-ref", "ref-name": n, "type": "tag", "snapshot-id": audited}
                          for n in (model.slot_tag(i), model.slot_marker(i, day))]}
    st, doc = av.catalog_drift.call("POST", f"{cat.base}/transactions/commit", {"table-changes": [change]})
    if st not in (200, 204):
        raise RuntimeError(f"the slot commit of {ns}.{t.name}: HTTP {st} {doc}")
    s = next(s for s in json.loads((release / model.VIEWS).read_text())["slots"]
             if s["base"] == model.input_relation(t) and s["slot"] == i)
    trino.ok(s["owner"], lake.create_view(model.View(s["relation"], s["base"], tuple(s["columns"]), s["owner"], s["slot"], s["slotOf"])))
    build = model.quote_relation(model.build_relation(p.domain, p.name, t.name))
    trino.ok(model.builder(p.name), f"INSERT INTO {build} {av.untested(t, f'{build} FOR VERSION AS OF {model.sql_literal(model.AUDITED_TAG)}', 2000)}")
    keys = ", ".join(model.quote_ident(k) for k in pk)
    left = trino.run(model.builder(p.name), f"SELECT {keys} FROM {build} EXCEPT SELECT {keys} FROM {build} FOR VERSION AS OF "
                     f"{model.sql_literal(model.AUDITED_TAG)}", zone="UTC")
    if left.error or not left.rows:
        raise RuntimeError(f"the failing build of {build}: {left.says()}")
    return set(rows_of(left)[1])


def as_of(trino: Any, principal: str, relation: str, path: str, pk: list[str], key: str, day: date,
          failed: set[tuple[Any, ...]] | None) -> tuple[bool, str]:
    """`as_of=day`: 200, `asOf` the day asked and a published day at or before it, the rows SQL reads
    on that day's slot view as the same principal; with `failed`, none of those keys among them."""
    from k2gen import model
    st, _, raw = get(path, key, {"as_of": day.isoformat(), "limit": str(av.REST_PAGE)})
    if st != 200:
        return False, f"as_of={day}: expected 200, {said(st, raw)}"
    doc = body(raw)
    asked = doc.get("asOf") or {}
    try:
        published = date.fromisoformat(asked["published"])
    except (KeyError, TypeError, ValueError):
        return False, f"as_of={day}: 200 without asOf.published: {asked}"
    if asked.get("requested") != day.isoformat() or published > day:
        return False, f"as_of={day}: asOf {asked}"
    view = model.slot_view_relation(relation, model.slot_of(published))
    sql = trino.run(principal, f"SELECT * FROM {model.quote_relation(view)}", zone="UTC")
    if sql.error:
        return False, f"the SQL read of {view}: {sql.says()}"
    types, want = rows_of(sql)
    got = rest_rows(types, doc.get("rows", []))
    if Counter(got) != Counter(want):
        return False, f"as_of={day}: {len(got)} row(s), not the {len(want)} SQL reads on {view}"
    why = f"as_of={day}, published {published}: {len(got)} row(s), SQL's on {view}"
    if failed is not None:
        at = [list(types).index(k) for k in pk]
        if leaked := [r for r in got if tuple(r[i] for i in at) in failed]:
            return False, f"{why}, but {len(leaked)} of them a failing build's, written past every tag"
        why += f"; none of the {len(failed)} key(s) a planted failing build wrote past the tags"
    return True, why


# ---- the run --------------------------------------------------------------------------------------

def run(release: Path, scope: str, env_file: Path | None) -> int:
    from k2gen import model
    m = av.load(release)
    trino, env = av.connect(env_file)
    st, _, raw = get("/healthz")
    if st == 0:
        print(f"api-verify: k2-api is unreachable at {api()}: {said(st, raw)}", file=sys.stderr)
        return 2
    try:
        urllib.request.urlopen(f"{trino.url}/v1/info", context=trino.ctx, timeout=10).read()
    except OSError as x:
        print(f"api-verify: Trino is unreachable at {trino.url}: {x}", file=sys.stderr)
        return 2
    print(f"api-verify: release {release.name}, scope {scope}, k2-api {api()}, Trino {trino.url}")
    verdicts: list[str] = []

    def say(what: str, verdict: str, why: str) -> None:
        verdicts.append(verdict)
        print(f"{verdict} {len(verdicts):02d} {what}: {why}", flush=True)

    rest_expectations = [(n, e) for n, e in enumerate(m.expectations, 1) if "rest" in (getattr(e, "via", None) or ())]
    keys = {e.principal: k for _, e in rest_expectations if (k := av.api_key(env, e.principal))}
    asked: set[str] = set()
    lines, served = routes(release, next(iter(keys.values()), None), asked)
    for line in lines:
        say(*line)
    retired = [e["id"] for e, _ in products(release) if e["status"] == "retired"]
    if retired:
        say("a retired product answers 410", "PASS", f"{', '.join(retired)}: the route lines above hold it")
    elif scope == "release":
        say("a retired product answers 410", "FAIL", "no retired product in the release: make api-verify plants one in its scratch copy")
    else:
        say("a retired product answers 410", "SKIP", "the live release retires none; the release run plants one")

    walks: list[tuple[int, Any, str, list[str], str]] = []
    outputs = {o["relation"]: o for _, doc in products(release) for o in doc["outputs"]}
    for n, e in rest_expectations:
        plan = dict(av.legs(e, m, scope, env))
        if skip := plan.get("rest", plan.get("row")):
            say(f"row {n:02d} {e.principal} {e.table} through REST", "SKIP", skip)
            continue
        say(f"row {n:02d} {e.principal} {e.table} through REST", *av.rest(trino, env, release, e))
        asked.add(DATA)
        found, out = av.route(release, e.table), outputs.get(e.table)
        keyed = found and found[1] and all(c["required"] for c in out["columns"] if c["primaryKey"])
        if isinstance(e, model.TableExpectation) and av.asserts_rows(e) and keyed and e.principal in keys:
            walks.append((n, e, *found, keys[e.principal]))

    if not walks:
        say("a cursor walk", "FAIL" if scope == "release" else "SKIP",
            "no `via: rest` read row asserting rows over an output with a declared key ran")
    tables = av.relations(m)
    for n, e, path, pk, key in walks:
        ok, why = walk(trino, e.principal, e.table, path, pk, key)
        say(f"row {n:02d} {e.principal} walks {e.table} by cursor", "PASS" if ok else "FAIL", why)

    day = datetime.now(UTC).date() - timedelta(days=1)  # the newest day as_of takes (I-5)
    dated = [(n, e, path, pk, key) for n, e, path, pk, key in walks if model.tested_ref(tables[e.table]) == model.AUDITED_TAG]
    failed: dict[str, set[tuple[Any, ...]]] = {}
    if scope == "live":
        say("a failing build is never read by as_of", "SKIP", "it plants a build, which would write the live lake; "
            "the release run plants one on its throwaway lake")
    for n, e, path, pk, key in dated:
        t = tables[e.table]
        base = model.input_relation(t)
        try:
            if scope == "release" and base not in failed:
                failed[base] = plant_day(trino, env, m, release, t, day, pk)
        except (RuntimeError, KeyError, StopIteration, av.catalog_drift.Unreachable) as x:
            say(f"row {n:02d} {e.principal} reads {e.table} as_of={day}", "FAIL", f"planting the day: {x}")
            continue
        ok, why = as_of(trino, e.principal, e.table, path, pk, key, day, failed.get(base))
        say(f"row {n:02d} {e.principal} reads {e.table} as_of={day}", "PASS" if ok else "FAIL", why)
    if not dated:
        say("as_of", "FAIL" if scope == "release" else "SKIP", "no walked row is of a dbt or code output")
    missing = [s for s in served if s not in asked]
    say("every path of the served document asked", "FAIL" if missing or not served else "PASS",
        f"never asked: {', '.join(missing)}" if missing else f"{len(served)} path(s)")

    counts = Counter(verdicts)
    code = 1 if counts["FAIL"] or not counts["PASS"] else 0
    print(f"api-verify: {counts['PASS']} PASS, {counts['FAIL']} FAIL, {counts['SKIP']} SKIP")
    return code


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="every check against a running k2-api and Trino")
    r.add_argument("--release", required=True, type=Path)
    r.add_argument("--scope", required=True, choices=("release", "live"))
    r.add_argument("--env", type=Path, help="a throwaway lake's env.json (scope release)")
    p = sub.add_parser("plant", help="a scratch copy of a release with a retired fixture product")
    p.add_argument("release", type=Path)
    p.add_argument("into", type=Path)
    a = ap.parse_args(argv)
    if a.cmd == "plant":
        print(f"api-verify: {plant(a.release.resolve(), a.into)}: a scratch copy holding the retired {FIXTURE}")
        return 0
    if a.scope == "release" and not a.env:
        ap.error("scope release runs on a throwaway lake: --env <its env.json>")
    return run(a.release.resolve(), a.scope, a.env)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
