#!/usr/bin/env python3
"""api-verify (plan 007, step W3-6a): a RUNNING k2-api answers every route of its own
OpenAPI document, and its data route agrees with SQL, as I-5 (docs/development/phase-001-interfaces.md,
"REST complete") freezes it.

    api_verify.py run   --release <dir> --scope release|live [--env <env.json>]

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
"""

from __future__ import annotations

import argparse
import http.client
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import access_verify as av  # noqa: E402  (imports k2gen only inside its functions)

INDEX = "compiled/catalog/index.json"  # k2gen.model.CATALOG_INDEX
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


# ---- the run --------------------------------------------------------------------------------------

def run(release: Path, scope: str, env_file: Path | None) -> int:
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
    for n, e in rest_expectations:
        plan = dict(av.legs(e, m, scope, env))
        if skip := plan.get("rest", plan.get("row")):
            say(f"row {n:02d} {e.principal} {e.table} through REST", "SKIP", skip)
            continue
        say(f"row {n:02d} {e.principal} {e.table} through REST", *av.rest(trino, env, release, e))
        asked.add(DATA)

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
    a = ap.parse_args(argv)
    if a.scope == "release" and not a.env:
        ap.error("scope release runs on a throwaway lake: --env <its env.json>")
    return run(a.release.resolve(), a.scope, a.env)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
