#!/usr/bin/env python3
"""The demo (plan 007, docs/development/phase-001-interfaces.md I-8): the four moments on whatever
release is live. No demo-only code: every moment is a command or a read the platform already has.

    demo.py demo        make demo

`demo` changes nothing live. It reads Trino on the host's loopback over TLS (scripts/deploy.py's
client, CA ${K2_SECRETS}/tls/ca.pem) and k2-api at 127.0.0.1:${K2_API_PORT:-8095}, as svc.catalog
(the run records) and as p.canary-full (moment b), each from its platform-held file under
${K2_SECRETS}; moment (c) is `make access-verify LIVE=1`; moment (d) runs the two chaos scripts on
throwaway lakes of the live release, so `make demo` holds the container slot. One line per moment,
PASS or FAIL with what it saw, and no row of any product but the canary (D9). Exits: 0 all four
held; 1 a moment failed; 2 it cannot run (no live release, or a file it needs absent, named).
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent


def _load(name: str, path: Path) -> Any:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module  # dataclasses look their module up there
    spec.loader.exec_module(module)
    return module


deploy = _load("deploy", HERE / "deploy.py")  # its context, Trino client, containers, Airflow command path, tools one-shot
av = _load("access_verify", HERE / "access_verify.py")  # its REST leg's route() and norm()
k2tools = deploy.k2tools
model = deploy.model

BASELINE = "demo-baseline"  # at the releases root, written only in a tools one-shot (ADR-058)
RUNS = '"governance"."run_records"."run_record"'  # svc.catalog's exact table rule
CATALOG_USER = "svc.catalog"
CANARY, CANARY_VIEW, CANARY_USER = "governance.access-canary", "governance.access_canary.events", "p.canary-full"
CHAOS = ("fx-bad-file", "dbt-failing-test")  # scripts/chaos/README.md, the run-path scripts (D8)
LINEAGE = ("candles-eur", ("fx-reference", "market-analytics", "reference-data"))  # plan 007, moment (d)
REST_PAGE = 10_000  # k2-api's largest limit (openapi.yaml)


class CannotRun(Exception):
    """Exit 2: nothing was asked of the stack."""


def sh(*argv: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(list(argv), capture_output=True, text=True, env=env)


def make(ctx: Any, target: str, **variables: str) -> subprocess.CompletedProcess[str]:
    """`make <target>` in the checkout, its variables as the environment the recipes read ($$RELEASE)."""
    return sh("make", "-s", "-C", str(ctx.home), target, env={**os.environ, **variables})


def fetch(path: str, key: str | None = None) -> tuple[int, Any]:
    """(HTTP status, the JSON body or None) of one GET to k2-api on the loopback; status 0 when nothing answered."""
    url = f"http://127.0.0.1:{os.environ.get('K2_API_PORT', '8095')}{path}"
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {key}"} if key else {})
    try:
        with urllib.request.urlopen(req, timeout=90) as r:
            status, body = r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, None
    except (OSError, ValueError):
        return 0, None
    try:
        return status, json.loads(body)
    except ValueError:  # a catalog page is HTML
        return status, None


def tail(done: subprocess.CompletedProcess[str]) -> str:
    lines = (done.stdout + done.stderr).strip().splitlines()
    return lines[-1][:300] if lines else f"exit {done.returncode}, no output"


# --- releases ------------------------------------------------------------------------------


def live_release(root: Path) -> str | None:
    """The release pointers/trino names, as backup-lake.sh and the access suite read it."""
    rid = k2tools.read_pointers(root).get("trino", "").removeprefix("../")
    return rid if rid and (root / rid / model.MANIFEST).is_file() else None


def products(root: Path, rid: str) -> set[str]:
    return {p["id"] for p in json.loads((root / rid / model.MANIFEST).read_text())["products"]}


def baseline_record(root: Path) -> dict[str, Any] | None:
    path = root / BASELINE
    if not path.exists():
        return None
    try:
        rec: dict[str, Any] = json.loads(path.read_text())
        if not isinstance(rec.get("release"), str):
            raise ValueError("no release")
    except ValueError as e:
        raise CannotRun(f"{path} is not one baseline record ({e})") from None
    return rec


def page(pid: str) -> str:
    domain, name = pid.split(".", 1)
    return f"/catalog/{domain}/{name}/"


# --- the four moments ----------------------------------------------------------------------


def audited(ctx: Any, pid: str, release: str | None) -> list[Any] | None:
    """The product's newest `audited` run record (run_id, snapshot_after, release_id), under `release` when given."""
    under = f' AND "release_id" = {model.sql_literal(release)}' if release else ""
    rows = deploy.sql(ctx, CATALOG_USER, f'SELECT "run_id", "snapshot_after", "release_id" FROM {RUNS} '
                                         f'WHERE "product_id" = {model.sql_literal(pid)} AND "event" = \'audited\'{under} '
                                         'ORDER BY "recorded_at" DESC LIMIT 1')["rows"]
    return rows[0] if rows else None


def moment_a(ctx: Any, live: str, rec: dict[str, Any] | None) -> tuple[bool, str]:
    """(a) Each product the live release holds beyond the baseline: its newest audited run under the live
    release and its page's status. With none, the record's onboarded product's newest audited run under any."""
    new: list[str] = []
    if rec:
        if not (ctx.root / rec["release"] / model.MANIFEST).is_file():
            return False, f"the baseline release {rec['release']} is not under {ctx.root}"
        new = sorted(products(ctx.root, live) - products(ctx.root, rec["release"]))
    onboarded = (rec or {}).get("onboarded")
    if not new and not onboarded:
        return True, "no onboarded product yet"
    said, ok = [], True
    for pid in new or [onboarded]:
        row = audited(ctx, pid, live if new else None)
        status = fetch(page(pid))[0]
        if row is None:
            ok = False
            said.append(f"{pid}: no audited run record" + (f" under {live}" if new else ""))
            continue
        ok &= status == 200
        said.append(f"{pid}: run {row[0]} audited snapshot {row[1]} under {row[2]}; {page(pid)} {status}")
    return ok, "; ".join(said)


def moment_b(ctx: Any, live: str, rec: dict[str, Any] | None) -> tuple[bool, str]:
    """(b) The canary's page, then its reader view's rows by SQL and by REST as p.canary-full, ordered by
    the key: equal. Only the count is printed."""
    status = fetch(page(CANARY))[0]
    found = av.route(ctx.root / live, CANARY_VIEW)
    if found is None:
        return False, f"page {status}; the live release has no output {CANARY_VIEW}"
    path, key = found
    sql = deploy.sql(ctx, CANARY_USER, f"SELECT * FROM {model.quote_relation(CANARY_VIEW)}")
    cols = [c for c, _ in sql["columns"]]
    types = dict(sql["columns"])
    api_key = (ctx.secrets / f"api-keys/{CANARY_USER}.key").read_text().strip()
    rest_status, body = fetch(f"{path}?limit={REST_PAGE}", api_key)
    if rest_status != 200 or not isinstance(body, dict):
        return False, f"page {status}; GET {path} as {CANARY_USER} answered {rest_status}"
    rest = body.get("rows", [])
    if any(sorted(r) != sorted(cols) for r in rest):
        return False, f"page {status}; REST's columns differ from SQL's {cols}"
    at = [cols.index(k) for k in key]

    def ordered(rows: list[list[Any]]) -> list[tuple[Any, ...]]:
        normal = [tuple(av.norm(types[c], v) for c, v in zip(cols, r, strict=True)) for r in rows]
        return sorted(normal, key=lambda r: [repr(r[i]) for i in at])

    # ponytail: a canary build between the two reads moves its rows and fails this; read both at one snapshot if it ever flakes
    by_sql, by_rest = ordered(sql["rows"]), ordered([[r[c] for c in cols] for r in rest])
    same = by_sql == by_rest and len(by_sql) > 0
    return status == 200 and same, (f"{CANARY}: page {status}; {len(by_sql)} rows by SQL and {len(by_rest)} by REST "
                                    f"as {CANARY_USER}, difference {'empty' if by_sql == by_rest else 'NOT empty'}")


def moment_c(ctx: Any, live: str, rec: dict[str, Any] | None) -> tuple[bool, str]:
    """(c) The live access suite's canary rows (D7): every one PASS, its delayed and full readers among them."""
    out = ctx.tmp / "access-live.json"
    done = make(ctx, "access-verify", LIVE="1", OUT=str(out))
    if not out.is_file():
        return False, f"make access-verify LIVE=1 wrote no result: {tail(done)}"
    rows = [r for r in json.loads(out.read_text())["rows"] if "access_canary" in json.dumps(r.get("row"))]
    verdicts = [r["verdict"] for r in rows]
    readers = {r["row"]["principal"] for r in rows if r["verdict"] == "PASS" and r["row"].get("table") == CANARY_VIEW}
    ok = "FAIL" not in verdicts and {"p.canary-delayed", "p.canary-full"} <= readers
    return ok, (f"{verdicts.count('PASS')} canary rows of the live access suite, {verdicts.count('FAIL')} FAIL"
                + (f", {verdicts.count('SKIP')} SKIP" if "SKIP" in verdicts else "")
                + ("" if ok or "FAIL" in verdicts else f"; the delayed and full readers' rows did not both pass ({sorted(readers)})"))


def moment_d(ctx: Any, live: str, rec: dict[str, Any] | None) -> tuple[bool, str]:
    """(d) The corrupt file refused and the failing test rolled back, each on a throwaway lake of the live
    release (D8); candles-eur's upstream lineage across three domains (metadata only)."""
    product, want = LINEAGE
    status, body = fetch(f"/v1/lineage/{product}?direction=up")
    domains = {n.get("domain") for n in body.get("nodes", [])} if status == 200 and isinstance(body, dict) else set()
    missing = [d for d in want if d not in domains]
    said = []
    ok = True
    for name in CHAOS:
        print(f"demo: (d) {name} on a throwaway lake of {live} ...", file=sys.stderr, flush=True)
        done = sh("bash", str(ctx.home / "scripts/chaos" / f"{name}.sh"), str(ctx.root / live))
        line = next((x for x in reversed(done.stdout.splitlines()) if x.startswith(f"{name}: ")), f"{name}: {tail(done)}")
        ok &= done.returncode == 0
        said.append(line)
    said.append(f"lineage {product} up: " + (", ".join(want) if not missing else
                                              f"HTTP {status}, missing {', '.join(missing)}"))
    return ok and not missing, "; ".join(said)


MOMENTS = (("a", moment_a), ("b", moment_b), ("c", moment_c), ("d", moment_d))


def demo(ctx: Any) -> int:
    t0 = time.monotonic()
    live = live_release(ctx.root)
    if live is None:
        raise CannotRun(f"no live release: {ctx.root}/pointers/trino names none")
    need = [model.password_file(CATALOG_USER), model.password_file(CANARY_USER), f"api-keys/{CANARY_USER}.key", deploy.CA]
    if missing := [n for n in need if not (ctx.secrets / n).is_file()]:
        raise CannotRun(f"missing under {ctx.secrets}: {', '.join(missing)}")
    rec = baseline_record(ctx.root)
    print(f"demo: release {live}; " + (f"baseline {rec['release']}" if rec else "no baseline recorded"), flush=True)
    failed = []
    for name, moment in MOMENTS:
        try:
            ok, said = moment(ctx, live, rec)
        except (k2tools.TrinoError, k2tools.Unreachable, TimeoutError, OSError, ValueError, KeyError) as e:
            ok, said = False, f"{type(e).__name__}: {str(e)[:300]}"
        print(f"demo: ({name}) {'PASS' if ok else 'FAIL'} {said}", flush=True)
        failed += [] if ok else [f"({name})"]
    print(f"demo: FAIL {', '.join(failed)}" if failed else f"demo: PASS 4 of 4 moments in {time.monotonic() - t0:.0f} s")
    return 1 if failed else 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("demo")
    args = ap.parse_args(argv)
    with tempfile.TemporaryDirectory(prefix="k2-demo-") as tmp:
        ctx = deploy.ctx_from_env(Path(tmp))
        try:
            return demo(ctx)
        except CannotRun as e:
            print(f"{args.cmd}: cannot run: {e}", file=sys.stderr)
            return 2


if __name__ == "__main__":
    sys.exit(main())
