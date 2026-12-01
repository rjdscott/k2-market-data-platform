#!/usr/bin/env python3
"""The demo (plan 007, docs/development/phase-001-interfaces.md I-8): the four moments on whatever
release is live, the baseline record, and the reset. No demo-only code: every moment is a command or
a read the platform already has, and the reset is drops and a deploy, each an existing command with
its own checks.

    demo.py demo                                       make demo
    demo.py baseline <release id> [--onboarded <id>]   make demo-baseline RELEASE= [ONBOARDED=]
    demo.py reset [--project <compose project>]        make demo-reset [PROJECT=]

`demo` changes nothing live. It reads Trino on the host's loopback over TLS (scripts/deploy.py's
client, CA ${K2_SECRETS}/tls/ca.pem) and k2-api at 127.0.0.1:${K2_API_PORT:-8095}, as svc.catalog
(the run records) and as p.canary-full (moment b), each from its platform-held file under
${K2_SECRETS}; moment (c) is `make access-verify LIVE=1`; moment (d) runs the two chaos scripts on
throwaway lakes of the live release, so `make demo` holds the container slot. One line per moment,
PASS or FAIL with what it saw, and no row of any product but the canary (D9). Exits: 0 all four
held; 1 a moment failed; 2 it cannot run (no live release, or a file it needs absent, named).

`baseline` records the release `reset` returns to, ${K2_RELEASES}/demo-baseline, one JSON line
replaced by a rename, written in a tools one-shot (the releases root is written only there, ADR-058);
refused unless the release is the one every pointer names.

`reset` removes what the live release holds beyond the baseline and redeploys the baseline, in I-8's
order, one `demo-reset: <step>: ok | skipped <why> | FAILED <why>` line each: refuse; `make backup`;
each product's DAG paused and its running tasks waited for (deploy's Airflow command path); `make
drop` of its namespaces in its domain's warehouse and in k2, and of its landing prefix; `make
principal-remove` of its builder and publisher, before the deploy, whose preflight counts a password
line no document of the checkout declares as STALE; only then `make deploy RELEASE=<baseline>` (deploy
refuses a release whose backup set drops storage still held); the DAG deleted; its fetch spool
removed; then `make release-verify` with no DRIFT or LEFT line of it, and SHOW CATALOGS as
svc.catalog. Its backup and every drop's own backup copy the baseline's backup set
(K2_BACKUP_RELEASE): the live one names the product's restore tables, so once a drop took them, a
backup of it would fail and refuse every drop after. Rerunnable from any failed step: a target
already dropped is `skipped absent`, and once the baseline is live the products removed are those
the release before it in the deploy log held, the deploy skipped, a DAG already deleted `skipped
absent`. With PROJECT, every container it touches must carry that project's label and name, and
drop.sh and backup-lake.sh are given that project's MinIO and Postgres, so a rehearsal never reaches
the live stack. Exits: 0 reset and verified (or nothing to reset); 1 a step failed, where it
stopped; 2 refused before any change.
"""

from __future__ import annotations

import argparse
import dataclasses
import importlib.util
import json
import os
import re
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
FETCH_KINDS = ("https-file", "public-api")  # a connector that lands through the fetch one-shot's spool
TOUCHED = ("minio", "prefect-db", "airflow-scheduler")  # the containers the reset reaches by name
WAIT_MINUTES = 30  # a running task waited for at most this, or the schedule's timeoutMinutes
ABSENT = ("the catalog has no namespace", "MinIO holds no object under")  # drop.sh's lines for a target already gone
NO_DAG = "Dag id {} not found"  # Airflow 3.3.2's DagNotFound from `dags delete` (airflow/api/common/delete_dag.py)
WRITE_BASELINE = ("import os, sys\n"
                  f"p = '{model.RELEASES_MOUNT}/{BASELINE}'\n"
                  "with open(p + '.tmp', 'w') as f:\n    f.write(sys.argv[1] + '\\n')\n    f.flush()\n    os.fsync(f.fileno())\n"
                  "os.replace(p + '.tmp', p)\n")


class CannotRun(Exception):
    """Exit 2: nothing was asked of the stack, or nothing changed."""


class StepFailed(Exception):
    def __init__(self, step: str, why: str) -> None:
        super().__init__(why)
        self.step = step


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


# --- the baseline record --------------------------------------------------------------------


def baseline(ctx: Any, rid: str, onboarded: str | None) -> int:
    pointers = k2tools.read_pointers(ctx.root)
    if off := [f"{p} -> {pointers.get(p, 'nothing')}" for p in deploy.POINTERS if pointers.get(p) != f"../{rid}"]:
        raise CannotRun(f"{rid} is not the live release: {'; '.join(off)}")
    if onboarded and onboarded not in products(ctx.root, rid):
        raise CannotRun(f"{onboarded} is not a product of {rid}")
    rel = deploy.open_release(ctx, rid)
    line = json.dumps({"release": rid, "onboarded": onboarded, "recordedAt": deploy.now(), "operator": ctx.operator})
    deploy.tools(ctx, rel, "-c", WRITE_BASELINE, line, entry="python3")
    print(f"demo-baseline: {rid}")
    return 0


# --- the reset --------------------------------------------------------------------------------


def say(step: str, outcome: str) -> None:
    print(f"demo-reset: {step}: {outcome}", flush=True)


def removed(ctx: Any, live: str, base: str) -> list[dict[str, Any]]:
    """Each product the live release holds and the baseline lacks, as the live release compiled it."""
    out: list[dict[str, Any]] = []
    if not (ids := sorted(products(ctx.root, live) - products(ctx.root, base))):
        return out
    dags = {e["product"]: e for e in json.loads((ctx.root / live / model.DAGS).read_text())["dags"]}
    for pid in ids:
        domain, name = pid.split(".", 1)
        pipeline = ctx.root / live / model.pipeline_path(pid)
        pipe = json.loads(pipeline.read_text()) if pipeline.is_file() else {}
        out.append({"id": pid, "domain": domain, "name": name, "fence": model.fence(name), "warehouse": model.warehouse(domain),
                    "dag": dags[pid]["dagId"] if pid in dags else None,
                    "fetch": (pipe.get("connector") or {}).get("kind") in FETCH_KINDS,
                    "minutes": (pipe.get("schedule") or {}).get("timeoutMinutes") or WAIT_MINUTES})
    return out


def stack(ctx: Any, project: str | None) -> dict[str, str]:
    """The containers of the project the reset touches by name, each labelled with it (deploy.container
    looks them up by its label) and named <PROJECT>-*, or k2-* for the live one: a rehearsal's reset can
    never name a live container. The environment drop.sh and backup-lake.sh take them from (W4-7f)."""
    prefix = f"{project}-" if project else "k2-"
    found = {}
    for service in TOUCHED:
        c = deploy.container(ctx, service)
        if c is None:
            raise CannotRun(f"compose project {ctx.project} has no {service} container")
        name = c["Name"].lstrip("/")
        if c["Config"]["Labels"].get("com.docker.compose.project") != ctx.project or not name.startswith(prefix):
            raise CannotRun(f"{service}'s container {name} is not one of compose project {ctx.project} named {prefix}*")
        found[service] = name
    return {"K2_MINIO_CONTAINER": found["minio"], "K2_PG_CONTAINER": found["prefect-db"],
            **({"K2_COMPOSE_PROJECT": project} if project else {})}


def names(line: str, fence: str) -> bool:
    """A drift check line (DRIFT or LEFT <kind> <warehouse>.<namespace>[.<name>]: ...) naming a namespace
    <fence> or <fence>__base of any warehouse, k2's included."""
    m = re.match(r"\s*(?:DRIFT|LEFT) \S+ ([^\s:]+)", line)
    parts = m[1].split(".") if m else []
    return len(parts) >= 2 and parts[1] in (fence, fence + model.BASE_SUFFIX)


def ran(step: str, done: subprocess.CompletedProcess[str]) -> None:
    """A sub-command's tail to stderr for the operator; a failure stops the reset at `step`."""
    sys.stderr.write("".join(f"  {x}\n" for x in (done.stdout + done.stderr).strip().splitlines()[-4:]))
    if done.returncode:
        raise StepFailed(step, tail(done))


def reset(ctx: Any, project: str | None) -> int:
    try:
        rec = baseline_record(ctx.root)
        if rec is None:
            raise CannotRun("no baseline recorded: make demo-baseline RELEASE=<id> first")
        base = rec["release"]
        deploy.open_release(ctx, base)
        live = live_release(ctx.root)
        if live is None:
            raise CannotRun(f"no live release: {ctx.root}/pointers/trino names none")
        if lacks := sorted(products(ctx.root, base) - products(ctx.root, live)):
            raise CannotRun(f"the live release {live} lacks {', '.join(lacks)}, which the baseline holds: the reset only removes")
        goods, since = deploy.standing(deploy.history(ctx.root))
        deployed = live == base and goods[-1:] == [base] and not since  # the baseline's deploy reached done, nothing since
        # Once the baseline is live (a rerun after its deploy), what the reset removes is what the release before it
        # held: the one `make rollback` would return to, which the reset's own deploy replaced.
        frm = live if live != base else next((g for g in reversed(goods) if g != base), None)
        items = removed(ctx, frm, base) if frm and (ctx.root / frm / model.MANIFEST).is_file() else []
        if not items and live == base:
            say("refuse", "ok")
            print(f"demo-reset: nothing to reset: the baseline {base} is live")
            return 0
        env = stack(ctx, project)
        held = {**env, "K2_BACKUP_RELEASE": base}  # backup-lake.sh copies the baseline's set, which never names what is dropped
    except (CannotRun, deploy.Refused) as e:
        say("refuse", f"FAILED {e}")
        print("demo-reset: FAIL at refuse")
        return 2
    say("refuse", "ok")
    step = "backup"
    try:
        ran(step, make(ctx, "backup", **held))
        say(step, f"ok: the backup set of {base}")
        for i in [i for i in items if i["dag"]]:
            step = f"pause {i['dag']}"
            if live == base:
                say(step, "skipped the baseline is live, so its DAG is not deployed")
                continue
            cid = deploy.scheduler(ctx)
            if cid is None:
                raise StepFailed(step, f"{deploy.SCHEDULER} is not running")
            deploy.airflow(ctx, cid, "dags", "pause", i["dag"], "-y")
            t0 = time.monotonic()
            while busy := deploy.running_tasks(ctx, cid, [i["dag"]]):
                if time.monotonic() - t0 > i["minutes"] * 60:
                    raise StepFailed(step, f"still running after {i['minutes']} minutes: {'; '.join(busy)}")
                time.sleep(deploy.DRAIN_POLL_S)
            say(step, "ok")
        for i in items:
            targets = [f"{i['warehouse']}.{i['fence']}", f"{i['warehouse']}.{i['fence']}{model.BASE_SUFFIX}",
                       f"{model.LAKE_WAREHOUSE}.{i['fence']}"] + ([f"landing:{i['domain']}/{i['name']}"] if i["fetch"] else [])
            for target in targets:
                step = f"drop TARGET={target}"
                done = make(ctx, "drop", TARGET=target, DRY_RUN="0", **held)
                if done.returncode and any(m in done.stderr for m in ABSENT):
                    say(step, "skipped absent")
                    continue
                ran(step, done)
                say(step, "ok")
        for i in items:  # before the deploy: its preflight refuses a password line the checkout does not declare (STALE)
            declared = (ctx.home / "contracts" / i["domain"] / i["name"] / "product.odps.yaml").is_file()
            for pid in (model.builder(i["name"]), model.publisher(i["name"])):
                step = f"principals {pid}"
                ran(step, make(ctx, "principal-remove", PRINCIPAL=pid, FORCE="1" if declared else ""))
                say(step, "ok")
        step = f"deploy RELEASE={base}"
        if deployed:
            say(step, "skipped the baseline is live and its deploy reached done")
        else:
            ran(step, make(ctx, "deploy", RELEASE=base, PLAN="", ALLOW_STATEFUL="", **env))
            say(step, "ok")
        for i in [i for i in items if i["dag"]]:
            step = f"dag {i['dag']}"
            cid = deploy.scheduler(ctx)
            if cid is None:
                raise StepFailed(step, f"{deploy.SCHEDULER} is not running")
            try:
                deploy.airflow(ctx, cid, "dags", "delete", i["dag"], "-y")
            except deploy.Failed as e:
                if NO_DAG.format(i["dag"]) not in str(e):
                    raise
                say(step, "skipped absent")
                continue
            say(step, "ok")
        for i in items:
            step, volume = f"spool /spool/{i['dag']}", f"{ctx.project}_k2-spool"
            if not (i["fetch"] and i["dag"]):
                say(step, "skipped not a fetch product")
            elif sh("docker", "volume", "inspect", volume).returncode:
                say(step, f"skipped no volume {volume}")
            else:
                image = json.loads((ctx.root / base / model.ONESHOTS).read_text())["oneshots"]["fetch"]["image"]
                ran(step, sh("docker", "run", "--rm", "--network", "none", "--cap-drop", "ALL", "-v", f"{volume}:/spool",
                             "--entrypoint", "rm", image, "-rf", "--", f"/spool/{i['dag']}"))
                say(step, "ok")
        step = "verify"
        done = make(ctx, "release-verify", **env)
        ran(step, done)
        if named := [x.strip() for x in (done.stdout + done.stderr).splitlines() for i in items if names(x, i["fence"])]:
            raise StepFailed(step, "; ".join(named)[:600])
        catalogs = deploy.sql(ctx, CATALOG_USER, "SHOW CATALOGS")["rows"]
        print(f"demo-reset: SHOW CATALOGS as {CATALOG_USER}: {', '.join(str(r[0]) for r in catalogs)}")
        say(step, f"ok: make release-verify exit 0, no DRIFT or LEFT line of {', '.join(i['fence'] for i in items) or 'any product'}")
    except (StepFailed, deploy.Failed, deploy.Refused, k2tools.TrinoError, k2tools.Unreachable, OSError, ValueError, KeyError) as e:
        at = getattr(e, "step", step)
        say(at, f"FAILED {str(e)[:600]}")
        if at == f"deploy RELEASE={base}":  # deploy's own rollback goes to frm, whose storage the drops took (exit 3)
            print(f"demo-reset: recover: never make rollback, which returns to {frm}, whose storage this reset dropped; "
                  f"make release-status, fix the cause the deploy names, then make demo-reset again, which deploys {base} "
                  "and finishes the steps after it")
        print(f"demo-reset: FAIL at {at}")
        return 1
    print(f"demo-reset: PASS baseline {base} live; removed {', '.join(i['id'] for i in items) or 'nothing'}")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("demo")
    b = sub.add_parser("baseline")
    b.add_argument("release")
    b.add_argument("--onboarded")
    r = sub.add_parser("reset")
    r.add_argument("--project")
    args = ap.parse_args(argv)
    with tempfile.TemporaryDirectory(prefix="k2-demo-") as tmp:
        ctx = deploy.ctx_from_env(Path(tmp))
        try:
            if args.cmd == "baseline":
                return baseline(ctx, args.release, args.onboarded)
            if args.cmd == "reset":
                if args.project is not None and not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", args.project):
                    raise CannotRun(f"PROJECT={args.project} is not a compose project name")
                if args.project:
                    ctx = dataclasses.replace(ctx, project=args.project)
                return reset(ctx, args.project)
            return demo(ctx)
        except (CannotRun, deploy.Refused) as e:
            print(f"{'demo-' + args.cmd if args.cmd != 'demo' else 'demo'}: cannot run: {e}", file=sys.stderr)
            return 2


if __name__ == "__main__":
    sys.exit(main())
