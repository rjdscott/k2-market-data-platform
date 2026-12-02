#!/usr/bin/env python3
"""Compile, deploy, verify and roll back K2 releases (ADR-058; A1 of docs/development/phase-001-interfaces.md).

    make release TAG=<annotated tag> [IMAGES=<images.json>]   compile the tag into a sealed release
    make deploy RELEASE=<release id or tag> [PLAN=1] [ALLOW_STATEFUL=<service>,...] [ALLOW_RUNNING=1]
    make release-verify                                        ask every part which release it runs
    make rollback                                              back to the previous good release
    make release-status                                        pointers, the good release, the log
    make site                                                  the catalog site and dbt docs of the live release
    make start                                                 the good release's default set back on its pinned images
    make release-diff RELEASE=<id> [FROM=<id>]                 k2gen diff, from the good release

Procedures: docs/runbooks/deploy-a-release.md and docs/runbooks/roll-back-a-release.md.

A deploy runs these steps in order, each one idempotent and recorded as one line of
<releases root>/deploy-log.jsonl (contracts/schema/deploy-record.schema.json), and stops at the
first failure:

 1 preflight     the release is sealed and every file matches its manifest; the release it moves from
                 is known (the newest good one in the log); the secret files it needs exist (only
                 their sha256 goes into the log), a password file for each principal the live suite
                 logs in as among them (a partner's or a person's rows it skips, so never asked);
                 disk and memory floors; no dropped backup entry
                 over data storage still holds; no product it retires queried by a counted principal in
                 30 days (I-7: the usage svc.platform reads, only when it retires one: retirement);
                 no stateful service changes unless ALLOW_STATEFUL
                 names it; no other deploy holds the lock (taken before anything); then, on a
                 throwaway lake from the release, S20's access rows and the tested-data marker (a
                 sealed release's pass is kept by its id)
 2 images        every image of the manifest present by its digest (registry images pulled)
 3 plan          k2gen's needs from the live release (and any attempt since it) to this one, printed;
                 PLAN=1 stops here
   backup        before a one-shot that migrates a database (a service named <database>-migrate), that
                 database dumped by scripts/backup-lake.sh --dump under ${K2_BACKUP_DIR}/deploy/<release>/,
                 its path and sha256 in the record: a rollback never runs a migration backwards
                 (docs/runbooks/roll-back-a-release.md section 5); a dump that fails refuses the deploy
   drain         when Trino restarts or a DAG's shape changes (drain_need), the affected DAGs that run
                 are paused (their names written to <releases root>/deploy-paused.json first) and their
                 running tasks waited for, up to DRAIN_WAIT_S; still running then refuses the deploy and
                 unpauses them, unless ALLOW_RUNNING=1 (recorded as step allow-running). No scheduler
                 running, or no DAG in it: recorded, and the deploy goes on. Deploy unpauses what it
                 paused once one release runs again: done, rolled back, or a failed ddl; on exit 3 they
                 stay paused, and a rerun or `make rollback` that reaches done unpauses them. Never a
                 DAG whose product is held (k2runs.held as svc.platform, under the release that runs
                 then; unread holds, or no scheduler, keep them all paused: exit 4). A DAG new in the release is never paused or
                 unpaused by deploy: Airflow creates it at its first parse after the swap
 4 ddl           the one-shots the plan names (lake-init reads the target's storage plan; also, its per-domain
                 part alone, when the release names a warehouse the live one does not: new_warehouses), the storage plan's missing namespaces, and each table of
                 needs.ddl compared with the catalog: missing is queued, equal is satisfied, different
                 is refused (never an alter or a drop); Spark's tables created now if Spark runs
 5 views-narrow  before any rule can change, each reader view whose contract columns or SQL change loses
                 every column the new contract drops (k2gen.emit.lake.view_update, against the tag), in
                 the target's shape if the old rules admit it, else the old release's shape; each
                 release's statements come from its own k2gen, in its tools image. A view the release it
                 moves from does not declare is never touched here: the rules loaded now do not know its
                 publisher and name no reader of it, so views-widen (after its rules load) and its first
                 tested publish create it. A rollback that finds
                 Trino not answering swaps and recreates first, then syncs the views (converge)
 6 canary        a fresh password for this release's canary k2_release_<setSha256[:12]>, its line
                 written into trino/password.db in place under the file's lock
 7 swap          every pointer moved to the release from inside the tools container (spike c);
                 Prometheus, when it mounts the root, told to reread its rules (SIGHUP)
 8 recreate      only the services the plan names, one at a time with --no-deps and --force-recreate (compose
                 hashes no depends_on change), each checked to be a new container, then waited healthy
 9 rules-loaded  the release's canary runs SELECT 1 and the previous one is refused: its rules are
                 Trino's; then one more refresh period, for the groups' own timer
   ddl-late      the queued tables whose engine had to start or load the rules first (Trino's always)
   views-widen   each view up to the new contract's columns the tag holds; each day slot's view (I-9) the
                 same over its own tag, made where that tag holds an audited snapshot, and at both views
                 steps every slot view the target does not declare dropped through the catalog (sync_slots)
   verify        every pointer (in the VM and in each container that mounts the root), the files under
                 it, each image digest and health check, every default-profile service running, the
                 drift check in tools (what a release attempted since the live one created, its ddl being
                 additive and never undone, is LEFT, not drift: left_by), the live access suite (S20) and
                 the catalog fence's probes; the release's DAGs Airflow has paused, not held and not paused
                 by deploy, named on one line with the unpause command, never a failure (idle_dags)
                 (scripts/verify/catalog-fence.sh); `make release-verify` adds S13's identity.sh
10 done          the other canaries' lines removed; the release is the good one
   site          the release's catalog site and dbt docs into the k2-site volume k2-api serves; a failure is
                 recorded (step site, failed) and said, and never fails or rolls back the deploy; after a
                 rollback too, so the site describes what is live

A failure at step 5 or later rolls back on its own: the same steps toward the previous release from
this one (recorded as rollback-<step>), then exit 1; exit 3 if that fails too. Exit 2 is a refusal
before anything changed. Exit 4: the release is live and verified, never rolled back, but DAGs the
drain paused are left paused (the holds could not be read, or no scheduler ran), named with the reason
on the line before the exit line, in <releases root>/deploy-paused.json and by `make release-status`:
unpause each after checking its holds (UNPAUSE), or let the next deploy or rollback reaching done do it;
`make rollback` exits 4 the same way. K2_DEPLOY_FAULT, comma-separated, is how the rehearsal breaks a deploy on
purpose: `verify-mismatch` fails step 9, `kill:<step>` SIGKILLs this process right after that step's
work and before its record.

Run through uv in platform/k2gen (mk/release.mk): it imports k2gen (the compiler's own needs and view
rule) and bcrypt, both pinned there, and reuses scripts/principal-secret.py's in-place, locked writes.
"""

from __future__ import annotations

import argparse
import dataclasses
import fcntl
import getpass
import hashlib
import importlib.util
import json
import os
import re
import secrets
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import urllib.request
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

import bcrypt
import yaml
from k2gen import diff as k2diff
from k2gen import docset as k2docset
from k2gen import model
from k2gen import release as k2release
from k2gen.checks import versions as k2versions
from k2gen.emit.trino_etc import CATALOG_URI, S3_ENDPOINT
from k2gen.model import Release, View

HERE = Path(__file__).resolve().parent


def _load(name: str, path: Path) -> Any:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


k2tools = _load("k2tools", HERE.parent / "docker" / "tools" / "k2tools.py")  # the Trino client, and its catalog types
ps = _load("principal_secret", HERE / "principal-secret.py")  # locked(), read(), write(): in place, never renamed
drift_lib = _load("catalog_drift", HERE / "verify" / "catalog_drift.py")  # its tokens(): one SQL comparison
k2runs = _load("k2runs", HERE.parent / "platform" / "runs" / "k2runs.py")  # held(): the holds' one reader (I-7)

POINTERS = ("trino", "airflow", "spark", "prometheus", "k2-api")  # A1
REFRESH_S = 5  # Trino rereads rules, groups and the password file this often (compiled etc, S11 and S13)
RULES_WAIT_S = 4 * REFRESH_S  # how long a swap may take to reach Trino: 0.1 to 4.7 s measured (spike c)
HEALTH_WAIT_S = 300  # a recreated service's start, Trino's included
API_TRIES, API_WAIT_S = 5, 2.0  # k2-api reads its pointer at every request; the tries cover a slow first answer
DISK_FLOOR_GIB = 2.0  # free at the releases root; a release is a few MiB, a pulled image is not
MEM_FLOOR_GIB = 2.0  # MemAvailable on the host: a recreate starts a container before the old one's memory returns
DONE = ("done", "rollback-done")
UNCHANGING = ("preflight", "images", "plan", "backup", "drain", "allow-running",  # steps that move no release
              "site", "rollback-site")  # the sites, after done: never an unfinished attempt
SITE_VOLUME = "k2-site"  # compose's volume the sites go into and k2-api serves (<project>_k2-site)
CATALOG_SITE = f"{model.PLATFORM_DIR}/platform/catalog-site/k2site.py"  # the release's own generator (W3-9)
DBT_PROJECT = "compiled/dbt/dbt_project.yml"  # what `k2-dbt docs` renders
# The drain (ADR-058). The ADR names no bound; its revisit trigger is a deploy over 10 minutes, so the
# drain may take half of that.
DRAIN_WAIT_S = 300
DRAIN_POLL_S = 10  # a poll starts one Airflow CLI (a few seconds of CPU) per drained DAG, two with a run
DRAIN_STATE = "deploy-paused.json"  # at the releases root: the DAGs deploy paused, written before the first pause
SCHEDULER = "airflow-scheduler"  # the compose service deploy asks Airflow through
HOLDS_DDL = model.ddl_path("trino", "governance", "run_records", "holds")  # a release with it has the holds table
HOLDS_READER = "svc.platform"  # SELECT on the holds by the emitted rules, and no write: deploy never ends a hold
RUNS_OWNER = "svc.platform"  # SELECT and OWNERSHIP on the run record in its _build catalog (emit/trino_rules.py): compacts it
BUSY = ("queued", "running", "restarting")  # a task instance's states a pause does not stop
PASSWORD_DB = "trino/password.db"
CA = "tls/ca.pem"
LAKE_INIT = f"{model.PLATFORM_DIR}/docker/lake/init-lake.sh"  # lake-init runs the deployed release's own (review R6)
CANARY_SQL = "SELECT 1"  # the canary's one statement (S12's rules)
# Spark's `lake` catalog, as k2gen's Trino catalogs and docker/lake/spark_conf.py name it; the keys come
# from the container's AWS_* environment, S3FileIO's default chain (A4), never from this file.
SPARK_LAKE = {
    "spark.sql.extensions": "org.apache.iceberg.spark.extensions.IcebergSparkSessionExtensions",
    "spark.sql.catalog.lake": "org.apache.iceberg.spark.SparkCatalog",
    "spark.sql.catalog.lake.type": "rest",
    "spark.sql.catalog.lake.uri": CATALOG_URI,
    "spark.sql.catalog.lake.warehouse": model.LAKE_WAREHOUSE,
    "spark.sql.catalog.lake.io-impl": "org.apache.iceberg.aws.s3.S3FileIO",
    "spark.sql.catalog.lake.s3.endpoint": S3_ENDPOINT,
    "spark.sql.catalog.lake.s3.path-style-access": "true",
}
EXIT_OK, EXIT_FAILED, EXIT_REFUSED, EXIT_ROLLBACK_FAILED, EXIT_PAUSED = 0, 1, 2, 3, 4
UNPAUSE = "docker exec k2-airflow-scheduler airflow dags unpause <dag> -y"  # the scheduler's container_name


class Refused(Exception):
    """Nothing has changed: exit 2."""


class Failed(Exception):
    """Something may have changed: roll back when the step is views-narrow or later."""


@dataclass
class Ctx:
    root: Path  # the releases root on the host
    secrets: Path
    home: Path  # the compose project directory: the checkout, with its .env
    project: str
    trino: str  # https://<name>:<port>, by name: Trino picks its certificate by the name asked for
    operator: str
    faults: set[str]
    tmp: Path
    allow_stateful: set[str] = field(default_factory=set)
    allow_running: bool = False  # ALLOW_RUNNING=1: past the drain's bound with tasks still running
    say: Any = print


def ctx_from_env(tmp: Path) -> Ctx:
    env = os.environ
    root = Path(env.get("K2_RELEASES") or Path.home() / "k2-releases").absolute()
    home = Path(env.get("K2_HOME") or HERE.parent).absolute()
    # Unset: the project compose gives the checkout, its directory's name as compose spells it
    # (ponytail: lowercased, [a-z0-9_-] kept). Set but empty: refused in _main (review R1 M1).
    project = env.get("K2_COMPOSE_PROJECT", re.sub(r"[^a-z0-9_-]", "", home.name.lower()))
    return Ctx(root=root, secrets=Path(env.get(model.SECRETS_ENV) or Path.home() / "k2-secrets").absolute(),
               home=home, project=project,
               trino=f"https://{env.get('K2_TRINO_HOST', 'localhost')}:{env.get('K2_TRINO_PORT', '8443')}",
               operator=getpass.getuser(), faults={f for f in env.get("K2_DEPLOY_FAULT", "").split(",") if f}, tmp=tmp,
               allow_running=env.get("ALLOW_RUNNING") == "1")


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def today() -> date:
    """The UTC day a day slot's age is counted to (model.slot_stale)."""
    return datetime.now(timezone.utc).date()


def run(*argv: str, check: bool = True, env: dict[str, str] | None = None, input: str | None = None) -> subprocess.CompletedProcess[str]:
    done = subprocess.run(list(argv), capture_output=True, text=True, env=env, input=input)
    if check and done.returncode != 0:
        tail = "\n".join((done.stderr or done.stdout).strip().splitlines()[-8:])
        raise Failed(f"{' '.join(argv[:6])}{' ...' if len(argv) > 6 else ''}: exit {done.returncode}: {tail}")
    return done


# --- the lock and the log ----------------------------------------------------------------


@contextmanager
def lock(root: Path) -> Iterator[None]:
    """One deploy or compile per releases root: an exclusive flock, refused at once when held.
    The kernel drops it with the process, so a killed deploy never leaves it behind."""
    root.mkdir(parents=True, exist_ok=True)
    fd = os.open(root / ".deploy.lock", os.O_RDWR | os.O_CREAT, 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            holder = os.pread(fd, 64, 0).decode(errors="replace").strip()
            raise Refused(f"another deploy holds {root / '.deploy.lock'} (pid {holder or 'unknown'}); nothing done") from None
        os.ftruncate(fd, 0)
        os.pwrite(fd, f"{os.getpid()}\n".encode(), 0)
        yield
    finally:
        os.close(fd)


def secret_sums(ctx: Ctx, services: set[str]) -> dict[str, dict[str, Any]]:
    """Each secret file the release's services mount, and the canary passwords, by presence, mode and
    size: no byte of a secret, nor a digest of one, goes into the log."""
    found: dict[str, dict[str, Any]] = {}
    for f in model.SECRET_FILES:
        if not (set(f.services) & services or f.path.startswith("canary/")):
            continue
        pattern = re.sub(r"<[a-z]+>", "*", f.path)
        for p in sorted(ctx.secrets.glob(pattern)):
            if p.is_file():
                st = p.stat()
                found[p.relative_to(ctx.secrets).as_posix()] = {"mode": f"{st.st_mode & 0o777:04o}", "size": st.st_size}
    return found


def record(ctx: Ctx, target: Release, frm: str | None, step: str, outcome: str, services: set[str],
           reason: str | None = None, **extra: Any) -> None:
    line = {"at": now(), "release": target.id, "from": frm, "step": step, "outcome": outcome,
            "operator": ctx.operator, "secrets": secret_sums(ctx, services), **extra}
    if reason:
        line["reason"] = reason[:2000]
    if errors := model.schema_errors("deploy-record", line):
        raise Failed(f"a deploy record fails its schema: {errors}")
    with open(ctx.root / model.DEPLOY_LOG, "a") as f:
        f.write(json.dumps(line, sort_keys=True) + "\n")
        f.flush()
        os.fsync(f.fileno())


def history(root: Path) -> list[dict[str, Any]]:
    path = root / model.DEPLOY_LOG
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()] if path.exists() else []


def after_good(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The records after the newest good release's done."""
    last = max((i for i, r in enumerate(records) if r["step"] in DONE and r["outcome"] == "ok"), default=-1)
    return records[last + 1:]


def standing(records: list[dict[str, Any]]) -> tuple[list[str], list[str]]:
    """(the good releases, oldest first: each deploy or rollback that reached done; every release an
    attempt since the newest good one named, which may have changed the live state)."""
    goods = [r["release"] for r in records if r["step"] in DONE and r["outcome"] == "ok"]
    since: list[str] = []
    for r in after_good(records):
        if r["step"] in UNCHANGING:  # a refusal or PLAN=1 moved nothing
            continue
        for rid in (r["release"], r["from"]):
            if rid and rid not in since:
                since.append(rid)
    return goods, since


def left_by(records: list[dict[str, Any]], live: str) -> list[str]:
    """The releases whose ddl may be in the catalog although `live` declares none of it: each one the log
    first names after `live` first appears in it, and that got past its drain (the ddl step comes next,
    and is additive: nothing undoes it, ADR-058). After a rollback, or a deploy back to an older release,
    the drift check reports what they declare as LEFT, not drift (catalog_drift.py --left-by). A release
    older than `live` never counts: a forward deploy that does not declare what an older one left (a
    product it drops) is drift, to drop (make drop) or to declare, as before. The deploy's verify and
    `make release-verify` both ask here."""
    first: dict[str, int] = {}
    for i, r in enumerate(records):
        first.setdefault(r["release"], i)
    start, out = first.get(live, len(records)), []
    for r in records[start:]:
        moved = r["step"] not in UNCHANGING or (r["step"] in ("drain", "allow-running") and r["outcome"] == "ok")
        if moved and first[r["release"]] > start and r["release"] not in out:
            out.append(r["release"])
    return out


def open_release(ctx: Ctx, rid: str) -> Release:
    """A sealed release under the root, every file checked against its manifest (k2gen.release.read)."""
    path = ctx.root / rid
    if not re.fullmatch(r"v[0-9][A-Za-z0-9.-]*-[0-9a-f]{12}", rid) or not path.is_dir():
        raise Refused(f"{rid}: no release of that id under {ctx.root}")
    try:
        rel = k2release.read(path)
    except ValueError as e:
        raise Refused(f"{rid}: {e}") from None
    if writable := [p for p in (path, *path.rglob("*")) if p.stat().st_mode & 0o222]:
        raise Refused(f"{rid}: not sealed: {writable[0]} is writable")
    return rel


# --- compose and docker ------------------------------------------------------------------


def services(rel: Release) -> dict[str, dict[str, Any]]:
    """The release's compose services as compose reads them (anchors and merge keys resolved)."""
    doc = yaml.safe_load((rel.root / model.RELEASE_COMPOSE).read_bytes()) or {}
    return dict(doc.get("services") or {})


def compose(ctx: Ctx, rel: Release, *args: str) -> list[str]:
    """`docker compose` on the release's own compose file, with every image pinned to the manifest's
    digest by an override written here: a rollback restores images as well as configuration."""
    override = ctx.tmp / f"{rel.id}.images.json"
    if not override.exists():
        pinned = {s: {"image": ref} for s, ref in rel.manifest.images.items() if s in services(rel)}
        override.write_text(json.dumps({"services": pinned}, indent=2))
    return ["docker", "compose", "-p", ctx.project, "--project-directory", str(ctx.home),
            "-f", str(rel.root / model.RELEASE_COMPOSE), "-f", str(override), *args]


def rendered(ctx: Ctx, rel: Release) -> dict[str, Any]:
    """The release's compose as compose renders it, interpolated from this environment and the checkout's
    .env, every declared network and volume included (--all-resources), the default set's services."""
    doc: dict[str, Any] = json.loads(run(*compose(ctx, rel, "--all-resources", "config", "--format", "json"),
                                         env=compose_env(ctx)).stdout or "{}")
    return doc


def compose_env(ctx: Ctx) -> dict[str, str]:
    return {**os.environ, "K2_RELEASES": str(ctx.root), model.SECRETS_ENV: str(ctx.secrets), "K2_COMPOSE_PROJECT": ctx.project}


def containers(ctx: Ctx) -> list[dict[str, Any]]:
    """Every container of the project but `compose run` ones, newest first, as docker inspect gives them.
    The config-hash label is one compose sets on a container it creates and never on an image: a
    `docker run` of an image compose built carries the image's project and service labels, and a
    throwaway lake's Spark was taken for the live one (release-verify, 2026-11-28)."""
    ids = run("docker", "ps", "-aq", "--no-trunc", "--filter", f"label=com.docker.compose.project={ctx.project}",
              "--filter", "label=com.docker.compose.config-hash").stdout.split()
    found = json.loads(run("docker", "inspect", *ids).stdout) if ids else []
    found = [c for c in found if (c["Config"].get("Labels") or {}).get("com.docker.compose.oneoff") != "True"]
    return sorted(found, key=lambda c: c["Created"], reverse=True)


def container(ctx: Ctx, service: str) -> dict[str, Any] | None:
    return next((c for c in containers(ctx) if c["Config"]["Labels"].get("com.docker.compose.service") == service), None)


def image_id(ref: str) -> str | None:
    done = run("docker", "image", "inspect", "--format", "{{.Id}}", ref, check=False)
    return done.stdout.strip() if done.returncode == 0 else None


def local_build(ref: str) -> bool:
    return "@sha256:" not in ref


def wait_service(ctx: Ctx, service: str, oneshot: bool) -> float:
    """Seconds until the service's container is healthy (or running, without a health check), or,
    for a one-shot, has exited 0."""
    t0 = time.monotonic()
    while time.monotonic() - t0 < HEALTH_WAIT_S:
        c = container(ctx, service)
        if c:
            st = c["State"]
            if oneshot and st["Status"] == "exited":
                if st["ExitCode"] != 0:
                    raise Failed(f"{service}: the one-shot exited {st['ExitCode']}")
                return time.monotonic() - t0
            health = (st.get("Health") or {}).get("Status")
            if not oneshot and st["Running"] and not st["Restarting"] and health in (None, "healthy"):
                return time.monotonic() - t0
            if not oneshot and st["Status"] == "exited":
                raise Failed(f"{service}: exited {st['ExitCode']} instead of starting")
        time.sleep(1)
    raise Failed(f"{service}: not {'done' if oneshot else 'healthy'} after {HEALTH_WAIT_S} s")


def tools(ctx: Ctx, rel: Release, *argv: str, mounts: tuple[str, ...] = (), entry: str = "k2tools") -> str:
    """One command (k2tools by default) in a fresh tools one-shot of the release, as the host user, on the
    catalog's network."""
    cmd = compose(ctx, rel, "run", "--rm", "--no-deps", "--pull", "never", "--user", f"{os.getuid()}:{os.getgid()}",
                  *(a for m in mounts for a in ("-v", m)), "tools", entry, *argv)
    return run(*cmd, env=compose_env(ctx)).stdout


# --- Trino -------------------------------------------------------------------------------


def password_of(ctx: Ctx, user: str) -> str:
    path = ctx.secrets / (model.canary_password_file(user.removeprefix("k2_release_")) if user.startswith("k2_release_")
                          else model.password_file(user))
    return path.read_text().strip()


def sql(ctx: Ctx, user: str, statement: str) -> dict[str, Any]:
    result: dict[str, Any] = k2tools.sql(ctx.trino, user, password_of(ctx, user), str(ctx.secrets / CA), statement)
    return result


LAST_REFUSAL: dict[str, str] = {}  # user -> why admitted() last said no, for the failure message


def admitted(ctx: Ctx, user: str) -> bool | None:
    """True when the canary runs its statement, False when the rules refuse it, None when it cannot
    log in (its password line not yet read, or gone) or Trino does not answer."""
    try:
        sql(ctx, user, CANARY_SQL)
        return True
    except k2tools.TrinoError as e:
        LAST_REFUSAL[user] = str(e)[:200]
        return None if e.name == "AUTHENTICATION_FAILED" else False
    except (k2tools.Unreachable, FileNotFoundError) as e:
        LAST_REFUSAL[user] = f"{type(e).__name__}: {str(e)[:200]}"
        return None


# --- the plan ----------------------------------------------------------------------------


@dataclass
class Plan:
    target: Release
    sources: list[Release | None]  # the live release first, then any attempt since it
    recreate: list[str]
    oneshots: list[str]
    trino_restart: bool
    ddl: list[str]
    views: list[View]
    skipped: list[str]
    create: list[tuple[str, str, str]] = field(default_factory=list)  # (table, engine, DDL) still to create
    remove: list[str] = field(default_factory=list)  # running, and moved out of the default set by the target
    lake_init_scope: str = "all"  # lake-init's K2_LAKE_INIT_SCOPE at ddl: "domains" when only new_warehouses runs it


def files_of(rel: Release) -> dict[str, bytes]:
    return {p: (rel.root / p).read_bytes() for p in rel.manifest.files}


def views_of(rel: Release | None) -> dict[str, View]:
    if rel is None or model.VIEWS not in rel.manifest.files:
        return {}
    return {v["relation"]: View(v["relation"], v["base"], tuple(v["columns"]), v["owner"])
            for v in json.loads((rel.root / model.VIEWS).read_bytes())["views"]}


def declared(p: Plan, v: View) -> list[Release]:
    """The releases the plan moves from that declare the view, by relation: the rules loaded before the
    swap are one of theirs, so a view none of them declares has no publisher or reader those rules know."""
    return [s for s in p.sources if s and v.relation in views_of(s)]


def make_plan(ctx: Ctx, target: Release, sources: list[Release | None]) -> Plan:
    """The union of k2gen's needs from each source to the target: compose is idempotent, so a
    service another source already moved is left as it is. Never a stateful service the target
    changes unless --allow-stateful names it: that is refused here, before anything moves."""
    files, svc = files_of(target), services(target)
    recreate: set[str] = set()
    ddl: set[str] = set()
    trino_restart = False
    views: dict[str, View] = {}
    target_views = views_of(target)
    for s in sources:
        n = k2release.needs(s, files, target.manifest.images)
        recreate |= set(n.recreate)
        trino_restart |= n.trino_restart
        ddl |= set(n.ddl)
        held = [h for h in k2release.changed_services((s.root / model.RELEASE_COMPOSE).read_bytes() if s else None,
                                                       files[model.RELEASE_COMPOSE], s.manifest.images if s else {},
                                                       target.manifest.images) if not k2release.recreatable(h)]
        for h in held:
            if h in ctx.allow_stateful:
                recreate.add(h)
            elif s is None:  # a first deploy: the service runs already, from the checkout's compose
                c, want = container(ctx, h), image_id(target.manifest.images.get(h, ""))
                if c and want and c["Image"] != want:
                    raise Refused(f"{h} runs image {c['Image'][:19]}, the release names {target.manifest.images[h]}; "
                                  f"deploy never recreates it unless ALLOW_STATEFUL={h}")
            else:
                raise Refused(f"the release changes {h}, which deploy never recreates (A1); recreate it by hand "
                              f"after review, or deploy with ALLOW_STATEFUL={h}")
        before = views_of(s)
        views |= {r: v for r, v in target_views.items() if r not in before or before[r].columns != v.columns
                  or s.manifest.files.get(model.view_sql_path(r)) != target.manifest.files.get(model.view_sql_path(r))}
    running = {c["Config"]["Labels"].get("com.docker.compose.service") for c in containers(ctx) if c["State"]["Running"]}
    # In a source's default set, behind a profile in the target (k2-api, rolling back to a release where it
    # was a profiled stub): the running container is the source's, which the target never starts, so it
    # is removed at recreate. A service profiled in both that runs was started on purpose (hot-gold):
    # recreated in place, as before.
    defaults = {s for src in sources if src for s, spec in services(src).items() if not spec.get("profiles")}
    order, oneshots, skipped, remove = [], [], [], []
    retired = {model.fence(x.id.split(".")[1]) for x in target.manifest.products if x.status == "retired"}
    for r in sorted(r for r in views if r.split(".")[1] in retired):
        skipped.append(f"view {r}: its product is retired, so its rules are gone and no reader reaches it; "
                       "deploy does not sync it as a publisher the rules no longer name (drop it: make drop)")
        del views[r]
    for name in sorted(recreate):
        spec = svc.get(name)
        if spec is None:
            skipped.append(f"{name}: not in the release's compose")
        elif name == "tools":
            skipped.append("tools: a one-shot this deploy runs itself, from the release")
        elif spec.get("profiles") and name in running and name in defaults:
            remove.append(name)
        elif spec.get("profiles") and name not in running:
            skipped.append(f"{name}: profile {','.join(spec['profiles'])}, not running; its next start uses the release")
        elif name == "lake-init" and LAKE_INIT not in target.manifest.files:
            # Its compose runs the checkout's script, which a newer checkout's lake-init demands ten more names
            # for than that compose passes. Its warehouses exist (each deploy since alpha.3 made them) and it
            # never had scoped users, whose grants a newer release made and an older one never reads.
            skipped.append(f"lake-init: {target.id} carries no {LAKE_INIT} (a release before review R6), and its "
                           "compose would run this checkout's script; not run, its warehouses already exist")
        elif str(spec.get("restart", "no")) == "no":
            oneshots.append(name)
        else:
            order.append(name)
    if trino_restart and "trino" in svc and "trino" not in order:
        order.append("trino")
    # A stateful service the operator allowed first (Trino's catalogs reach Lakekeeper on its new network
    # at a cutover), then the rules' reader, which verify waits on, then the rest; each after what it
    # depends on in compose.
    order.sort(key=lambda s: (s not in ctx.allow_stateful, s != "trino"))
    return Plan(target, sources, by_dependency(order, svc), oneshots, trino_restart, sorted(ddl),
                [views[r] for r in sorted(views)], skipped, remove=remove)


def by_dependency(order: list[str], svc: dict[str, dict[str, Any]]) -> list[str]:
    """`order` with each service placed after every service of `order` its compose `depends_on` names, and
    otherwise as given. A service resolves a dependency's name when it starts: Airflow's scheduler takes its
    StatsD sink once, and recreated before airflow-statsd on a first deploy it kept none, so no run reached
    Prometheus and every ProductStale fired (fresh install, 2026-12-02). Recreate runs with --no-deps, so
    this is the only place the graph orders it."""
    deps = {s: set(svc.get(s, {}).get("depends_on") or ()) & set(order) for s in order}
    out: list[str] = []
    while len(out) < len(order):
        ready = next((s for s in order if s not in out and deps[s] <= set(out)), None)
        if ready is None:
            raise Refused(f"compose depends_on has a cycle among {', '.join(sorted(set(order) - set(out)))}")
        out.append(ready)
    return out


def show(ctx: Ctx, p: Plan, frm: str | None) -> None:
    say = ctx.say
    say(f"deploy: plan {frm or '(first deploy)'} -> {p.target.id}"
        + (f" (also undoing attempts {', '.join(s.id for s in p.sources[1:] if s)})" if len(p.sources) > 1 else ""))
    say(f"  recreate, one at a time: {', '.join(p.recreate) or 'nothing'}")
    say(f"  one-shots run: {', '.join(p.oneshots) or 'none'}")
    if p.remove:
        say(f"  stopped and removed, out of the release's default set: {', '.join(p.remove)}")
    say(f"  Trino restart: {'yes' if p.trino_restart else 'no'}; DDL: {', '.join(p.ddl) or 'none'}")
    new = [v.relation for v in p.views if not declared(p, v)]
    say(f"  views to re-sync: {', '.join(v.relation for v in p.views if v.relation not in new) or 'none'}")
    if new:
        say(f"  views new in this release: {', '.join(new)} (created after its rules load, at its first tested publish)")
    for line in p.skipped:
        say(f"  not recreated: {line}")


# --- the drain (ADR-058) -----------------------------------------------------------------


def dags_json(rel: Release) -> bytes | None:
    return (rel.root / model.DAGS).read_bytes() if model.DAGS in rel.manifest.files else None


def new_dags(p: Plan) -> list[str]:
    """The DAGs of the target no release the plan moves from has: Airflow creates each at its first parse
    after the swap, paused or not as the factory says, and deploy never pauses or unpauses one."""
    if None in p.sources:
        return []  # a first deploy: every DAG is new, and its drain is every DAG Airflow has
    known = {d for s in p.sources if s for d in k2release._dag_tasks(dags_json(s))}
    return sorted(set(k2release._dag_tasks(dags_json(p.target))) - known)


def drain_need(p: Plan) -> tuple[set[str] | None, str]:
    """(the DAGs to drain, None for every DAG Airflow has; why). Every one when Trino restarts (each
    product DAG's build runs on it), when the DAG code moves (the factory decides every DAG's tasks) or
    from no release (its DAGs are unknown); else each DAG of a source whose task list the target changes
    or drops, as k2gen.release.needs compares them. A DAG new in the target has no run to drain, and the
    reason says so, whichever case drains."""
    added = new_dags(p)
    more = f"; new in this release, with no run to drain, never paused or unpaused by deploy: {', '.join(added)}" if added else ""
    if "trino" in p.recreate:  # trinoRestart, or a changed Trino service: either restarts it
        return None, "Trino restarts" + more
    new, some = k2release._dag_tasks(dags_json(p.target)), set()
    for s in p.sources:
        if s is None:
            return None, "no release before this one, so its DAGs are unknown"
        a, b = s.manifest.files, p.target.manifest.files
        if any(f != model.DAGS and model.need_of(f) == "dagShapeChange" and a.get(f) != b.get(f) for f in a.keys() | b.keys()):
            return None, f"the DAG code moved since {s.id}" + more
        some |= {d for d, t in k2release._dag_tasks(dags_json(s)).items() if new.get(d) != t}
    return some, (f"the task list of {', '.join(sorted(some))} changes or goes" if some
                  else "no Trino restart and no DAG's task list changes") + more


def airflow(ctx: Ctx, cid: str, *argv: str) -> Any:
    """One Airflow CLI command in the scheduler's container; with `-o json` last, its rows. Every argv
    deploy runs is in drain, running_tasks and resume, read from apache-airflow-core 3.3.2's
    cli_config.py and checked against the 3.3.2 scheduler's own --help: `dags list -o json`, `dags
    list-runs <dag> --state running -o json`, `tasks states-for-dag-run <dag> <run> -o json`, `dags
    pause <dag> -y`, `dags unpause <dag> -y` (-y: never a prompt on a pipe). Piped, -o json
    prints one line, each value a string ("True", not true: AirflowConsole._normalize_data)."""
    out = run("docker", "exec", cid, "airflow", *argv).stdout
    if argv[-2:] != ("-o", "json"):
        return None
    rows = [x for x in out.splitlines() if x.startswith("[")]
    if not rows:
        raise Failed(f"airflow {' '.join(argv)}: no JSON in its output: {out.strip()[-200:]}")
    return json.loads(rows[-1])


def scheduler(ctx: Ctx) -> str | None:
    c = container(ctx, SCHEDULER)
    return c["Id"] if c and c["State"]["Running"] else None


def paused_by_deploy(ctx: Ctx) -> set[str]:
    path = ctx.root / DRAIN_STATE
    return set(json.loads(path.read_text())["paused"]) if path.exists() else set()


def write_paused(ctx: Ctx, dags: set[str], why: str | None = None) -> None:
    """Written whole and fsynced before it replaces the old one: a kill mid-write leaves either. `why`:
    resume's reason for leaving them paused, for `make release-status`."""
    tmp = ctx.root / f".{DRAIN_STATE}.tmp"
    with open(tmp, "w") as f:
        f.write(json.dumps({"paused": sorted(dags), "at": now(), **({"why": why} if why else {})}) + "\n")
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, ctx.root / DRAIN_STATE)


def running_tasks(ctx: Ctx, cid: str, dags: list[str]) -> list[str]:
    """Each task instance of the DAGs' running runs in a state a pause does not stop. A paused DAG's run
    stays `running` with its later tasks unscheduled, so the tasks are asked, not the runs."""
    out = []
    for d in dags:
        for r in airflow(ctx, cid, "dags", "list-runs", d, "--state", "running", "-o", "json"):
            out += [f"{d}.{t['task_id']} (run {r['run_id']}, {t['state']})"
                    for t in airflow(ctx, cid, "tasks", "states-for-dag-run", d, r["run_id"], "-o", "json") if t["state"] in BUSY]
    return out


class _HoldsConn:
    """The DB-API calls k2runs.held makes, over deploy's own Trino client as HOLDS_READER: each `?` of
    k2runs' frozen statement bound as a literal (model.sql_literal), so the statement is k2runs' own."""

    def __init__(self, ctx: Ctx):
        self.ctx, self.rows = ctx, []

    def cursor(self) -> _HoldsConn:
        return self

    def execute(self, statement: str, params: list[Any]) -> None:
        parts = statement.split("?")
        if len(parts) != len(params) + 1:
            raise Failed(f"k2runs statement takes {len(parts) - 1} parameters, given {len(params)}")
        bound = "".join(a + model.sql_literal(v) for a, v in zip(parts, params)) + parts[-1]
        self.rows = sql(self.ctx, HOLDS_READER, bound)["rows"]

    def fetchall(self) -> list[Any]:
        return list(self.rows)


def holds(ctx: Ctx, rel: Release | None, dags: list[str]) -> dict[str, dict[str, Any]]:
    """{DAG: its product's open hold} for each of `dags` whose product k2runs.held finds held, read
    under `rel`, the release that runs now. A release without the holds table: {}, nothing can hold."""
    if rel is None or HOLDS_DDL not in rel.manifest.files:
        return {}
    product = {e["dagId"]: e["product"] for e in json.loads(dags_json(rel) or b'{"dags": []}')["dags"]}
    conn = _HoldsConn(ctx)
    return {d: h for d in dags if d in product and (h := k2runs.held(conn, product[d]))}


def resume(ctx: Ctx, rel: Release | None) -> list[str]:
    """Exactly the DAGs a deploy paused unpaused, then forgotten; never one an operator paused, and never
    one whose product is held (W1-12) under `rel`, the release that runs now: a hold is the operator's,
    so such a DAG is dropped from the set and stays paused until its hold ends. A plain Airflow pause
    of a DAG deploy had paused cannot be told from deploy's own (audit LOW 40): `make hold` is how an
    operator keeps one paused across a deploy. Holds that cannot be read, or no scheduler, keep every one
    paused, the reason written into DRAIN_STATE: left_paused() then makes a done deploy exit 4."""
    paused = sorted(paused_by_deploy(ctx))
    if not paused:
        return []
    cid, why = scheduler(ctx), None
    if cid is None:
        why = f"{SCHEDULER} is not running, so none can be unpaused"
    else:
        try:
            held = holds(ctx, rel, paused)
        except Exception as e:  # never unpause past a hold that could not be read
            why = (f"the holds could not be read as {HOLDS_READER} ({type(e).__name__}: {str(e)[:160]}), "
                   "so none is unpaused past one")
    if why:
        write_paused(ctx, set(paused), why)
        return [f"kept paused {', '.join(paused)}: {why}; the next deploy or rollback that reaches done unpauses "
                f"them ({ctx.root / DRAIN_STATE})"]
    for d in (d for d in paused if d not in held):
        airflow(ctx, cid, "dags", "unpause", d, "-y")
    (ctx.root / DRAIN_STATE).unlink()
    lines = [f"unpaused {', '.join(d for d in paused if d not in held)}: the DAGs deploy paused"] if len(held) < len(paused) else []
    if held:
        lines.append("kept paused, held: " + "; ".join(f"{d} ({h['kind']} hold by {h['held_by']} at {h['held_at']}: {h['reason']})"
                                                       for d, h in sorted(held.items())) + "; each stays paused until its hold is released")
    return lines


def idle_dags(ctx: Ctx, rel: Release) -> list[str]:
    """Review D6: every DAG is created paused, so a fresh install or a release adding a product can sit idle.
    One line naming the release's DAGs Airflow has paused that no hold explains and deploy did not pause
    (resume unpauses those), with the command; nothing when there are none. Read-only (`dags list`, as the
    drain asks it), and it never fails verify: a listing that fails is said instead."""
    ours = {e["dagId"] for e in json.loads(dags_json(rel) or b'{"dags": []}')["dags"]}
    cid = scheduler(ctx)
    if not ours or cid is None:
        return []
    try:
        listed = {d["dag_id"] for d in airflow(ctx, cid, "dags", "list", "-o", "json") if str(d["is_paused"]) == "True"}
        idle = sorted((ours & listed) - paused_by_deploy(ctx))
        held = holds(ctx, rel, idle) if idle else {}
    except Exception as e:
        return [f"could not tell which of the release's DAGs sit paused ({type(e).__name__}: {str(e)[:160]})"]
    if idle := [d for d in idle if d not in held]:
        return [f"paused in Airflow and not held, so idle: {', '.join(idle)}; unpause each once ready: {UNPAUSE}"]
    return []


def left_paused(ctx: Ctx, rid: str) -> int:
    """After a release reached done and resume ran: EXIT_PAUSED, saying which DAGs deploy left paused and
    why, while DRAIN_STATE still names any; else EXIT_OK. Never a rollback: the release is verified."""
    if not (ctx.root / DRAIN_STATE).exists() or not (state := json.loads((ctx.root / DRAIN_STATE).read_text()))["paused"]:
        return EXIT_OK
    ctx.say(f"deploy: {rid} is live and verified, but {len(state['paused'])} DAG(s) deploy paused are left paused: "
            f"{', '.join(state['paused'])} ({state.get('why', 'reason not recorded')}); unpause each after checking "
            f"its holds: {UNPAUSE}")
    return EXIT_PAUSED


def drain(ctx: Ctx, p: Plan, frm: str | None) -> list[str]:
    """Before the DDL and the swap: the DAGs drain_need names, as Airflow has them, paused where they run
    (the set written first, so a rerun after a kill unpauses them), then their running tasks waited for.
    Still running at DRAIN_WAIT_S: refused, and what deploy paused unpaused; ALLOW_RUNNING=1 goes on."""
    wanted, why = drain_need(p)
    if wanted == set():
        return [f"no drain: {why}"]
    cid = scheduler(ctx)
    if cid is None:
        return [f"no scheduler: {SCHEDULER} is not running, so no task to drain ({why})"]
    listed = {d["dag_id"]: str(d["is_paused"]) == "True" for d in airflow(ctx, cid, "dags", "list", "-o", "json")}
    dags = sorted(d for d in listed if wanted is None or d in wanted)
    if not dags:
        return [f"no DAGs: Airflow has {'none' if not listed else 'none of them'} to drain ({why})"]
    pause = [d for d in dags if not listed[d]]  # an operator's pause is left as it is, and never lifted
    write_paused(ctx, paused_by_deploy(ctx) | set(pause))  # a dead deploy's set kept: its rerun unpauses both
    t0 = time.monotonic()
    try:
        for d in pause:
            airflow(ctx, cid, "dags", "pause", d, "-y")
        while (busy := running_tasks(ctx, cid, dags)) and time.monotonic() - t0 < DRAIN_WAIT_S:
            time.sleep(DRAIN_POLL_S)
    except Exception:
        resume(ctx, p.sources[0])
        raise
    lines = [f"drained {', '.join(dags)} ({why}) in {time.monotonic() - t0:.0f} s; paused {', '.join(pause) or 'none'}"]
    if busy and not ctx.allow_running:
        lines += resume(ctx, p.sources[0])
        raise Refused(f"drain: still running after {DRAIN_WAIT_S} s: {'; '.join(busy)}; {'; '.join(lines)}. Nothing "
                      "changed: deploy again once they finish, or with ALLOW_RUNNING=1 to go on under them")
    if busy:
        record(ctx, p.target, frm, "allow-running", "ok", set(services(p.target)))
        lines.append(f"ALLOW_RUNNING=1: going on with {'; '.join(busy)} still running (recorded as step allow-running)")
    return lines


# --- step 1, preflight -------------------------------------------------------------------


# A bind source under the secrets directory, as compose files spell it: ${K2_SECRETS} or with a default.
SECRET_SOURCE = re.compile(r"\$\{K2_SECRETS(?::?-(?:\$\{[^}]*\}|[^}])*)?\}/([^:]+)")


def secret_binds(rel: Release) -> set[str]:
    """Each path under ${K2_SECRETS} a bind of the release's compose mounts, for its default set and
    tools (deploy runs it), as compose reads the file; a source naming another variable is per run."""
    out = set()
    for name, spec in services(rel).items():
        if spec.get("profiles") and name != "tools":
            continue
        for v in spec.get("volumes") or []:
            m = SECRET_SOURCE.match(str(v.get("source", "") if isinstance(v, dict) else v))
            if m and "$" not in m[1]:
                out.add(m[1])
    return out


def run_principals(rel: Release) -> set[str]:
    """The principals whose password files the one-shot operator mounts at a build: each live
    product's builder and publisher, as its pipeline.json names them (factory.PinnedOneShot), and svc.runs."""
    retired = {x.id for x in rel.manifest.products if x.status == "retired"}
    out = set()
    for path in rel.manifest.files:
        product = path.removeprefix("compiled/products/").removesuffix("/pipeline.json")
        if path == model.pipeline_path(product) and product not in retired:
            if build := json.loads((rel.root / path).read_bytes()).get("build"):
                out |= {build["writer"], build["publisher"], "svc.runs"}
    return out


def make_for(path: str) -> str:
    """The command that writes a secret file, from model.SECRET_FILES' writer."""
    if path.startswith("principals/"):
        return f"make password PRINCIPAL={path.removeprefix('principals/').removesuffix('.password')} TO_FILE=1"
    f = next((f for f in model.SECRET_FILES if re.fullmatch(re.sub(r"<[a-z]+>", "[^/]+", f.path), path)), None)
    m = re.search(r"`(make [^`]+)`", f.writer) if f else None
    return m[1] if m else "docs/runbooks/create-or-rotate-a-principal.md"


def live_principals(rel: Release) -> set[str]:
    """The principals the live suite (access_live, at verify) logs in to Trino as, by the suite's own rule
    over the release's rows (access_verify.live_principals, the checkout's script access_live runs): a
    person's or a partner's rows are skipped there, their password being their owner's, so none is asked."""
    if not (rel.root / model.DOCUMENTS_DIR / model.EXPECTATIONS).is_file():
        return set()
    if str(HERE) not in sys.path:
        sys.path.insert(0, str(HERE))
    import access_verify  # by name, not _load: its dataclasses look their module up in sys.modules
    found: set[str] = access_verify.live_principals(access_verify.load(rel.root))
    return found


def required_secrets(ctx: Ctx, p: Plan) -> list[str]:
    """Every secret file the target's services mount, each directory bind by the files
    model.SECRET_FILES puts in it, the build principals' password files, those this deploy's
    own SQL logs in with, and those the live suite logs in with (else its rows fail after the
    swap, and the deploy rolls back): the missing ones, before anything changes."""
    need, dirs = {CA}, set()
    for b in secret_binds(p.target):
        inside = {f.path for f in model.SECRET_FILES if f.path.startswith(f"{b}/") and "<" not in f.path}
        if inside:  # a directory bind (trino/, api/, alertmanager/): the files read through it
            need |= inside
        elif b.startswith("principals/") or b in {f.path for f in model.SECRET_FILES}:
            need.add(b)
        else:  # a bind model.SECRET_FILES does not describe: it must at least exist
            dirs.add(b)
    need |= {model.password_file(x) for x in run_principals(p.target)}
    if any(model.ddl_path("trino", *t.split(".")) in p.target.manifest.files for t in p.ddl) or HOLDS_DDL in p.target.manifest.files:
        need.add(model.password_file("svc.platform"))  # the ddl's creator, and the holds' reader at resume
    need |= {model.password_file(v.owner) for v in p.views}
    need |= {model.password_file(x) for x in live_principals(p.target)}  # svc.operator's among them: the holds' rows
    return sorted([n for n in need if not (ctx.secrets / n).is_file()] + [d for d in dirs if not (ctx.secrets / d).exists()])


def live_key_names(rel: Release) -> list[str]:
    """The K2_<ENGINE>_S3_* names the release's storage-key rows sign with on the live stack
    (access_verify.key_pair): access_live passes them to the suite by name from this environment."""
    path = rel.root / model.DOCUMENTS_DIR / model.EXPECTATIONS
    rows = ((yaml.safe_load(path.read_bytes()) or {}).get("expectations") or []) if path.is_file() else []
    engines = sorted({r["storageKey"]["engine"] for r in rows if isinstance(r, dict) and "storageKey" in r})
    return [f"K2_{e.upper()}_S3_{k}" for e in engines for k in ("ACCESS_KEY", "SECRET_KEY")]


def floors(ctx: Ctx) -> None:
    free = shutil.disk_usage(ctx.root).free / 2**30
    if free < DISK_FLOOR_GIB:
        raise Refused(f"{free:.1f} GiB free at {ctx.root}, under the {DISK_FLOOR_GIB} GiB floor")
    meminfo = Path("/proc/meminfo")
    if meminfo.exists():
        avail = int(re.search(r"MemAvailable:\s+(\d+)", meminfo.read_text())[1]) / 2**20  # type: ignore[index]
        if avail < MEM_FLOOR_GIB:
            raise Refused(f"{avail:.1f} GiB of memory available, under the {MEM_FLOOR_GIB} GiB floor")


def backup_entries(rel: Release | None) -> set[tuple[str, ...]]:
    if rel is None or model.BACKUP_SET not in rel.manifest.files:
        return set()
    out = set()
    for e in json.loads((rel.root / model.BACKUP_SET).read_bytes())["entries"]:
        if e["kind"] == "landing":
            out.add(("landing", e["bucket"], e["prefix"]))
        elif e["kind"] == "table" and e["mode"] == "restore":
            out.add(("table", e["table"]))
    return out


def dropped_storage(ctx: Ctx, old: Release | None, new: Release) -> list[str]:
    """Each restore or landing entry of the old backup set the new one drops while storage still
    holds it (review M4): a table still in the catalog, a landing prefix with an object."""
    held = []
    for entry in sorted(backup_entries(old) - backup_entries(new)):
        if entry[0] == "table":
            if json.loads(tools(ctx, new, "table", CATALOG_URI, *entry[1].split("."))) is not None:
                held.append(f"table {entry[1]}")
        else:
            c = container(ctx, "minio")
            if c is None:
                held.append(f"landing s3://{entry[1]}/{entry[2]} (MinIO not running, so not proven empty)")
                continue
            # Fails closed: only an empty listing, or a bucket that does not exist, proves it empty; any
            # other answer from mc (a refused key, no answer) counts as data still held.
            ls = run("docker", "exec", c["Id"], "sh", "-c",
                     'out=$(MC_HOST_l="http://$MINIO_ROOT_USER:$MINIO_ROOT_PASSWORD@localhost:9000" mc ls --recursive "l/$1" 2>&1)\n'
                     'rc=$?\ncase "$rc:$out" in 0:) exit 0 ;; 0:*) echo held ;; *"The specified bucket does not exist"*) exit 0 ;; *) exit 3 ;; esac',
                     "sh", f"{entry[1]}/{entry[2]}", check=False)
            if ls.returncode or ls.stdout.strip():
                held.append(f"landing s3://{entry[1]}/{entry[2]}" + ("" if ls.stdout.strip() else " (MinIO did not list it, so not proven empty)"))
    return held


def warehouses(rel: Release | None) -> set[str]:
    """The warehouses a release's storage plan names: `k2` and one per data domain of contracts/domains.yaml
    as compiled (ADR-044), exactly what lake-init makes from it (K2_STORAGE_PLAN)."""
    if rel is None or model.STORAGE_PLAN not in rel.manifest.files:
        return set()
    return {w["name"] for w in json.loads((rel.root / model.STORAGE_PLAN).read_bytes())["warehouses"]}


def new_warehouses(p: Plan) -> list[str]:
    """B1-N1, at preflight: a release naming a warehouse the live release does not (a data domain new in it)
    runs lake-init at its ddl step, before the namespaces go into the warehouse, in its per-domain scope
    (K2_LAKE_INIT_SCOPE=domains, docker/lake/init-lake.sh): the warehouses made or skipped and each engine's
    policy rendered with them, no engine secret set and no policy attached. Its lines for the plan.

    Nothing to do from no live release, or when the plan runs lake-init whole already (its compose
    definition or image changed). Refused, before anything moves: a release that also drops a warehouse
    (lake-init renders each policy from the target's warehouses, so it would take the dropped one's prefix
    from the engines before the swap, and a rollback, which runs no one-shot, would leave the live release
    unable to read it: deploy the drop and the addition as two releases); and one whose compose has no
    lake-init running its own script. A rerun after a kill plans the same from the same live release, and
    lake-init's every step is idempotent, so a second run adds nothing."""
    live = p.sources[0]
    added = sorted(warehouses(p.target) - warehouses(live)) if live else []
    if not added or "lake-init" in p.oneshots:
        return []
    if dropped := sorted(warehouses(live) - warehouses(p.target)):
        raise Refused(f"the release adds warehouse(s) {', '.join(added)} and drops {', '.join(dropped)}: lake-init would "
                      "narrow the engines' policies before the swap, past what a rollback restores; deploy the drop and "
                      "the addition as two releases")
    if "lake-init" not in services(p.target) or LAKE_INIT not in p.target.manifest.files:
        raise Refused(f"the release adds warehouse(s) {', '.join(added)}, which only lake-init makes, and its compose has "
                      f"no lake-init service running the release's own {LAKE_INIT}")
    p.oneshots.append("lake-init")
    p.lake_init_scope = "domains"
    return [f"lake-init at ddl, its per-domain part: the release adds warehouse(s) {', '.join(added)}"]


# --- the retirement rule at preflight (B1-R2; I-7, docs/development/phase-001-interfaces.md) -----------------

RETIREMENT_WINDOW_DAYS = 30  # no query of a retiring product by a counted principal in this many days (I-7)
USAGE_VIEW = "governance.query_usage.query_usage"  # I-2's reader relation, one row per query and input table
USAGE_READER = "svc.platform"  # I-7's reader: SELECT on USAGE_VIEW and nothing else of the product (I-2)
NOT_MADE = ("CATALOG_NOT_FOUND", "SCHEMA_NOT_FOUND", "TABLE_NOT_FOUND")  # the view not made yet: no history
PLATFORM_OWN = re.compile(r"(dbt_|pub_).*|k2_release_[0-9a-f]{12}")  # I-2: the platform's own by name


def retiring(target: Release, live: Release | None) -> list[str]:
    """The products `target` retires against the live release: deprecated there, retired here, the one
    transition into retired (k2gen.checks.versions); none from no live release."""
    was = {x.id for x in live.manifest.products if x.status == "deprecated"} if live else set()
    return sorted(x.id for x in target.manifest.products if x.status == "retired" and x.id in was)


def utc(epoch: Any) -> str | None:
    return None if epoch is None else datetime.fromtimestamp(float(epoch), timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def usage(ctx: Ctx, live: Release, products: list[str]) -> dict[str, Any]:
    """I-7's usage file for `products`, read from USAGE_VIEW as USAGE_READER over TLS, readAt taken before the
    read: historyStart the oldest created_at of every row (null while the view is empty or not made); each
    product's newestQuery its newest created_at by a counted principal (I-2: a session user not the platform's
    own, by name or by kind service in the live release's principals). Unreadable usage refuses: no file."""
    declared = yaml.safe_load((live.root / model.DOCUMENTS_DIR / model.PRINCIPALS).read_bytes()) or {}
    service = {x["id"] for x in declared.get("principals") or [] if x.get("kind") == "service"}
    names = {pid.split(".", 1)[1]: pid for pid in products}
    read_at = now()
    try:
        ((start,),) = sql(ctx, USAGE_READER, f'SELECT to_unixtime(min("created_at")) FROM {USAGE_VIEW}')["rows"]
        rows = sql(ctx, USAGE_READER, f'SELECT "product", "session_user", to_unixtime(max("created_at")) FROM {USAGE_VIEW} '
                                      f'WHERE "product" IN ({", ".join(map(model.sql_literal, sorted(names)))}) '
                                      'GROUP BY "product", "session_user"')["rows"]
    except k2tools.TrinoError as e:
        if e.name not in NOT_MADE:
            raise Refused(f"the release retires {', '.join(products)}, but {USAGE_VIEW} could not be read as {USAGE_READER}: {e}") from None
        start, rows = None, []
    except FileNotFoundError:
        missing = model.password_file(USAGE_READER)
        raise Refused(f"the release retires {', '.join(products)}, whose usage {USAGE_READER} reads, and {missing} is missing "
                      f"under {ctx.secrets} ({make_for(missing)})") from None
    except (k2tools.Unreachable, TimeoutError) as e:
        raise Refused(f"the release retires {', '.join(products)}, but Trino gave no usage: {type(e).__name__}: {e}") from None
    newest: dict[str, float] = {}
    for name, user, at in rows:
        if at is not None and user not in service and not PLATFORM_OWN.fullmatch(user):
            newest[name] = max(newest.get(name, at), at)
    return {"windowDays": RETIREMENT_WINDOW_DAYS, "readAt": read_at, "historyStart": utc(start),
            "products": {pid: {"newestQuery": utc(newest.get(name))} for name, pid in names.items()}}


def retirement(ctx: Ctx, target: Release, live: Release | None) -> list[str]:
    """Each product the target retires held to I-7's usage rule (k2gen.checks.versions.retirement) over the
    usage file written to deploy's own temporary directory, never a release or the root; an error finding
    refuses before anything moves. A target that retires nothing reads nothing. Lines for the preflight."""
    products = retiring(target, live)
    if not products or live is None:
        return []
    path = ctx.tmp / "usage.json"
    path.write_text(json.dumps(usage(ctx, live, products), indent=2) + "\n")
    file = json.loads(path.read_text())
    found = k2versions.retirement(k2docset.read(target.root / model.DOCUMENTS_DIR), k2docset.read(live.root / model.DOCUMENTS_DIR), file)
    if errors := [f for f in found if f.severity == "error"]:
        raise Refused(f"the release retires {', '.join(products)}, and usage read as {USAGE_READER} at {file['readAt']} refuses it: "
                      + "; ".join(f"{f.code} {f.path}: {f.message}" for f in errors))
    return [f"retirement of {pid}: no counted query in the {RETIREMENT_WINDOW_DAYS} days before {file['readAt']} "
            f"(usage from {file['historyStart']})" for pid in products]


def secrets_health(ctx: Ctx) -> None:
    """Before anything touches the stack: the .env file's mode (scripts/check-env.py --mode-only) and every
    password.db line well formed and known (`make principals-status`, exit 1 on a malformed or stale one)."""
    env = compose_env(ctx)
    mode = run(sys.executable, str(ctx.home / "scripts/check-env.py"), "--mode-only", "--env-file", str(ctx.home / ".env"),
               env=env, check=False)
    if mode.returncode:
        raise Refused(f"scripts/check-env.py --mode-only: {tail(mode, 4)}")
    status = make_target(ctx, "principals-status", env)
    if status.returncode:
        raise Refused(f"make principals-status exit {status.returncode}, a malformed or stale password.db line: {tail(status, 6)}")


def preflight(ctx: Ctx, p: Plan) -> None:
    floors(ctx)
    if p.sources[0] and (gone := missing_images(p.sources[0])):  # the rollback target (review R1 H3)
        raise Refused(f"the rollback target {p.sources[0].id} names images this host no longer has: "
                      f"{', '.join(f'{s} {r}' for s, r in gone)}; {IMAGE_FIX}")
    secrets_health(ctx)
    if missing := required_secrets(ctx, p):
        raise Refused(f"secret files missing under {ctx.secrets}: "
                      + "; ".join(f"{n} ({make_for(n)})" for n in missing) + "; nothing changed")
    if unset := [n for n in live_key_names(p.target) if not os.environ.get(n)]:  # else 21 rows fail at verify, after the swap
        raise Refused(f"the live access suite's storage-key rows sign with {', '.join(unset)}, not in deploy's environment: "
                      "load the env file first (set -a; . ./.env; set +a), where make engine-keys writes them; nothing changed")
    if held := dropped_storage(ctx, p.sources[0], p.target):
        raise Refused(f"the release's backup set drops {'; '.join(held)}, which storage still holds; "
                      "copy and drop it first with `make drop TARGET=...` (docs/runbooks/drop-and-rebuild.md)")
    for line in retirement(ctx, p.target, p.sources[0]):
        ctx.say(f"  {line}")
    for line in new_warehouses(p):
        ctx.say(f"  {line}")
    run(*compose(ctx, p.target, "config", "-q"), env=compose_env(ctx))
    for line in release_suite(ctx, p.target):
        ctx.say(f"  {line}")


def missing_images(rel: Release) -> list[tuple[str, str]]:
    """(service, ref) of each image of the release this host lacks: a local build by its id, a registry
    image by its digest."""
    out = []
    for service, ref in sorted(rel.manifest.images.items()):
        have = image_id(ref)
        if not have or (local_build(ref) and not have.startswith(f"sha256:{ref.rsplit(':', 1)[1]}")):
            out.append((service, ref))
    return out


IMAGE_FIX = ("a registry image comes back with `docker pull <ref>`; a local build cannot be rebuilt to the same id, so "
             "cut its tag again (make release TAG=<its tag>) and deploy that first; never `docker image prune -a` here "
             "(docs/runbooks/roll-back-a-release.md)")


def ensure_images(ctx: Ctx, rel: Release) -> None:
    for service, ref in missing_images(rel):
        if local_build(ref):
            raise Refused(f"{service}: local build {ref} is not on this host; `make release` builds and tags it, "
                          "and an image a kept release names is never pruned")
        ctx.say(f"deploy: pulling {ref}")
        run("docker", "pull", "-q", ref)


# --- step 4, ddl -------------------------------------------------------------------------

_SPARK_TYPES = {"STRING": "string", "INT": "int", "BIGINT": "long", "FLOAT": "float", "DOUBLE": "double",
                "BOOLEAN": "boolean", "BINARY": "binary", "DATE": "date", "TIMESTAMP_NTZ": "timestamp",
                "TIMESTAMP_LTZ": "timestamptz"}
_TRINO_TYPES = {"varchar": "string", "integer": "int", "bigint": "long", "real": "float", "double": "double",
                "boolean": "boolean", "varbinary": "binary", "date": "date", "timestamp(6)": "timestamp",
                "timestamp(6) with time zone": "timestamptz"}


def iceberg_type(t: str, engine: str) -> str:
    """A DDL column type in Iceberg's spelling, as k2tools `table` prints the catalog's."""
    t = t.strip()
    if m := re.fullmatch(r"(?i)decimal\((\d+),\s*(\d+)\)", t):
        return f"decimal({m[1]},{m[2]})"
    if m := re.fullmatch(r"ARRAY<(.+)>|array\((.+)\)", t):
        return f"list<{iceberg_type(m[1] or m[2], engine)}>"
    if m := re.fullmatch(r"MAP<(.+?), (.+)>|map\((.+?), (.+)\)", t):
        return f"map<{iceberg_type(m[1] or m[3], engine)},{iceberg_type(m[2] or m[4], engine)}>"
    table = _SPARK_TYPES if engine == "spark" else _TRINO_TYPES
    if t not in table:
        raise Failed(f"a DDL type deploy cannot compare: {t}")
    return table[t]


def _partition(f: str, engine: str) -> list[str]:
    f = f.strip().strip("'").replace('"', "")
    if m := re.fullmatch(r"(years|months|days|hours|year|month|day|hour)\((\w+)\)", f):
        return [m[1].removesuffix("s"), m[2]]
    if m := re.fullmatch(r"(bucket|truncate)\((\w+), ?(\w+)\)", f):
        n, col = (m[2], m[3]) if engine == "spark" else (m[3], m[2])
        return [f"{m[1]}[{n}]", col]
    return ["identity", f]


def expected_table(text: str, engine: str) -> dict[str, Any]:
    """The columns [name, Iceberg type, required] and partition fields [transform, column] of one
    emitted CREATE TABLE: Spark's dialect (emit/lake.py) or Trino's (platform/runs/run_record.sql)."""
    body = text[text.index("(", text.index("CREATE TABLE")) + 1:]
    columns, depth, rest = [], 0, ""
    for i, ch in enumerate(body):  # the column list ends at the parenthesis that closes it
        depth += {"(": 1, ")": -1}.get(ch, 0)
        if depth < 0:
            rest, body = body[i + 1:], body[:i]
            break
    for line in body.splitlines():
        line = re.sub(r"\s+COMMENT\s+'(?:[^']|'')*'", "", line).strip().rstrip(",")
        if not line:
            continue
        m = re.fullmatch(r'"?([A-Za-z_][A-Za-z0-9_]*)"?\s+(.+?)(\s+NOT NULL)?', line)
        if not m:
            raise Failed(f"a DDL column line deploy cannot read: {line}")
        columns.append([m[1], iceberg_type(m[2], engine), bool(m[3])])
    fields: list[str] = []
    if m := re.search(r"PARTITIONED BY \((.*)\)\s*$", rest, re.M):
        fields = re.findall(r'\w+\([^)]*\)|"[^"]+"|\w+', m[1])
    elif m := re.search(r"partitioning = ARRAY\[(.*?)\]", rest):
        fields = re.findall(r"'([^']*)'", m[1])
    return {"columns": columns, "partitioning": [_partition(f, engine) for f in fields]}


def table_difference(name: str, want: dict[str, Any], have: dict[str, Any]) -> str | None:
    if want == have:
        return None
    w = {c[0]: c for c in want["columns"]}
    h = {c[0]: c for c in have["columns"]}
    parts = [f"column {c} is in the DDL, not the catalog" for c in w if c not in h]
    parts += [f"column {c} is in the catalog, not the DDL" for c in h if c not in w]
    parts += [f"column {c} is {h[c][1]}{' required' if h[c][2] else ''} in the catalog, "
              f"{w[c][1]}{' required' if w[c][2] else ''} in the DDL" for c in w if c in h and w[c] != h[c]]
    if not parts and [c[0] for c in want["columns"]] != [c[0] for c in have["columns"]]:
        parts.append("the columns are in another order")
    if want["partitioning"] != have["partitioning"]:
        parts.append(f"partitioned by {have['partitioning']} in the catalog, {want['partitioning']} in the DDL")
    return f"{name} exists and differs from the release's DDL: {'; '.join(parts)}"


def compare_ddl(ctx: Ctx, p: Plan) -> list[str]:
    """Every needs.ddl table found equal to its DDL, or missing (then queued in p.create): all are
    compared before any is created, so a refusal creates nothing."""
    out = []
    for name in p.ddl:
        path = next((q for e in ("spark", "trino") if (q := model.ddl_path(e, *name.split("."))) in p.target.manifest.files), None)  # type: ignore[arg-type]
        if path is None:
            raise Failed(f"needs.ddl names {name}, the release has no DDL file for it")
        engine, text = path.split("/")[3], (p.target.root / path).read_text()
        have = json.loads(tools(ctx, p.target, "table", CATALOG_URI, *name.split(".")))
        if have is None:
            p.create.append((name, engine, text))
        elif why := table_difference(name, expected_table(text, engine), have):
            raise Refused(why + "; an existing table is never altered or dropped by deploy (make drop, then deploy)")
        else:
            out.append(f"exists and matches {name}")
    return out


def create_tables(ctx: Ctx, p: Plan, late: bool) -> list[str]:
    """The queued tables whose engine runs the target: Spark's (warehouse k2, through the `lake`
    catalog this conf names) while Spark runs and is not being recreated, else after the recreate;
    Trino's only once the target's rules are loaded, since svc.platform's rights are in them."""
    def ready(engine: str) -> bool:
        if engine == "trino":
            return late
        c = container(ctx, "spark-iceberg")
        return late or ("spark-iceberg" not in p.recreate and bool(c and c["State"]["Running"]))

    now_ = [t for t in p.create if ready(t[1])]
    for _, engine, text in now_:
        if engine == "trino":
            sql(ctx, "svc.platform", text)
    if spark := [text for _, engine, text in now_ if engine == "spark"]:
        c = container(ctx, "spark-iceberg")
        if c is None or not c["State"]["Running"]:
            raise Failed("spark-iceberg is not running, and the release's DDL for warehouse k2 needs Spark")
        conf = [a for k, v in SPARK_LAKE.items() for a in ("--conf", f"{k}={v}")]
        run("docker", "exec", c["Id"], "/opt/spark/bin/spark-sql", "--driver-memory", "512m", *conf, "-e", "\n".join(spark))
    for name, engine, text in now_:
        have = json.loads(tools(ctx, p.target, "table", CATALOG_URI, *name.split(".")))
        if have is None or (why := table_difference(name, expected_table(text, engine), have)):
            raise Failed(f"{name}: after its DDL the catalog shows {'nothing' if have is None else why}")
        p.create.remove((name, engine, text))
    return [f"created {n} ({e})" for n, e, _ in now_] + [f"{n}: created after the recreate, by {e}" for n, e, _ in p.create]


# --- steps 5 and 9, the views ------------------------------------------------------------


def _build_name(v: View) -> str:
    catalog, namespace, table = v.relation.split(".")
    return f"{model.build_catalog(catalog)}.{namespace}.{table}"


def live_view(ctx: Ctx, v: View) -> list[str] | None:
    catalog, namespace, table = _build_name(v).split(".")
    rows = sql(ctx, v.owner, f"SELECT column_name FROM {model.quote_ident(catalog)}.information_schema.columns "
                             f"WHERE table_schema = {model.sql_literal(namespace)} AND table_name = {model.sql_literal(table)} "
                             "ORDER BY ordinal_position")["rows"]
    return [r[0] for r in rows] or None


def tagged(ctx: Ctx, v: View) -> dict[str, str] | None:
    """The columns and types of the base at the view's tag (`audited`, or a day slot's `asof_<i>`), as
    the view's owner reads them."""
    tag = model.AUDITED_TAG if v.slot is None else model.slot_tag(v.slot)
    try:
        result = sql(ctx, v.owner, f"SELECT * FROM {model.quote_relation(v.base)} FOR VERSION AS OF "
                                   f"{model.sql_literal(tag)} LIMIT 0")
    except k2tools.TrinoError as e:
        if re.search(r"(?i)(tag|ref|version|snapshot).*(not found|does not exist)|cannot find", str(e)):
            return None
        raise
    return {name: typ for name, typ in result["columns"]}


def tokens(text: str) -> list[str]:
    """SQL as the drift check compares it (scripts/verify/catalog_drift.tokens): Trino stores a view's
    SQL reformatted, so stored and generated SQL are compared token by token."""
    return list(drift_lib.tokens(text))


def view_body(statement: str) -> str:
    """The query of a CREATE VIEW statement: what Trino stores as the view's definition."""
    return re.split(r"(?i)\bSECURITY\s+DEFINER\s+AS\b", statement, maxsplit=1)[-1]


def stored_view(ctx: Ctx, v: View) -> str | None:
    catalog, namespace, table = _build_name(v).split(".")
    rows = sql(ctx, v.owner, f"SELECT view_definition FROM {model.quote_ident(catalog)}.information_schema.views "
                             f"WHERE table_schema = {model.sql_literal(namespace)} AND table_name = {model.sql_literal(table)}")["rows"]
    return rows[0][0] if rows else None


STATEMENTS = """
import json, sys
from k2gen.emit.lake import NoCommonColumns, view_update
from k2gen.model import View
a = json.loads(sys.argv[1])
try:
    print(json.dumps(view_update(View(**a["view"]), a["old"], a["new"])))
except NoCommonColumns as e:
    print(json.dumps({"none": str(e)}))
"""


def statements(ctx: Ctx, rel: Release, v: View, old: dict[str, str] | None, new: dict[str, str]) -> tuple[str | None, str]:
    """k2gen.emit.lake.view_update's two statements as `rel`'s own k2gen writes them, run in rel's tools
    image: each release's view shape is the one its own rules can read (the guarded view of the review
    of S12 needs the `$refs` grant only its release's rules give). A reader view goes as its four fields
    alone: the View of a release before the day slots (I-9) takes no `slot`, and a rollback runs its k2gen."""
    arg = json.dumps({"view": {k: x for k, x in dataclasses.asdict(v).items() if x is not None}, "old": old, "new": new})
    out = run("docker", "run", "--rm", "--network", "none", "--memory", "256m", rel.manifest.images["tools"],
              "python3", "-c", STATEMENTS, arg).stdout.strip().splitlines()[-1]
    doc = json.loads(out)
    if isinstance(doc, dict):
        raise Failed(doc["none"])
    return doc[0], doc[1]


def sync_views(ctx: Ctx, p: Plan, phase: str) -> list[str]:
    """phase `narrow`: each view down to its contract's columns that it and the tag both hold, so a
    column the target drops leaves the view before the rules that masked it go. phase `widen`, once
    the target's rules are loaded: up to the contract's columns the tag holds. Each statement is
    k2gen.emit.lake.view_update's, made at run time from the tag's schema, run as the view's owner,
    and only where the view's stored SQL differs from it by token."""
    lines = []
    if phase == "narrow" and p.sources == [None]:
        return ["a first deploy: no view has been published under a release yet"]
    source = p.sources[0]
    for v in p.views:
        by = declared(p, v)
        if phase == "narrow" and not by:  # nothing published under the loaded rules has a column to take out
            lines.append(f"{v.relation}: not in {', '.join(s.id for s in p.sources if s)}, so the rules loaded now do not "
                         f"know its publisher {v.owner} and name no reader of it: nothing to narrow; views-widen syncs it "
                         "once this release's rules load, or its first tested publish creates it")
            continue
        try:
            lines += _sync_view(ctx, p, phase, source, v, unsure=phase == "narrow" and len(by) < len(p.sources))
        except Exception as e:  # which view could not be synced: after a rollback's swap that is exit 3
            raise Failed(f"view {v.relation} not synced ({phase}): {type(e).__name__}: {e}") from e
    return lines + sync_slots(ctx, p, phase)


def _sync_view(ctx: Ctx, p: Plan, phase: str, source: Release | None, v: View, unsure: bool = False) -> list[str]:
    """unsure: the view is in some release the plan moves from, not all, so the rules loaded now (an
    interrupted attempt's, or the live release's) may be a release without it: their refusal of its owner
    is that, and nothing of it to narrow, since those rules name no reader of it either."""
    lines = []
    try:
        live = live_view(ctx, v)
    except k2tools.TrinoError as e:
        if not (unsure and e.name == "PERMISSION_DENIED"):
            raise
        return [f"{v.relation}: the rules loaded now refuse its publisher {v.owner} ({str(e)[:80]}), so they are a "
                "release without it and name no reader of it: nothing to narrow; views-widen syncs it"]
    tag = tagged(ctx, v) if live else None
    if live is None or tag is None:
        return [f"{v.relation}: not published yet; the wrapper creates it at its first tag"]
    old = {c: tag[c] for c in live if c in tag}
    narrow, widen = statements(ctx, p.target, v, old, tag)
    statement = str(narrow if phase == "narrow" else widen)
    stored = stored_view(ctx, v) or ""
    if tokens(view_body(statement)) == tokens(stored):
        pass
    elif phase == "widen":  # the target's rules are loaded: the target's shape
        sql(ctx, v.owner, statement)
        lines.append(f"{v.relation}: {live} -> {[c for c in v.columns if c in tag]} (the target's shape)")
    else:  # the source's rules still hold: the target's shape when they admit it, else the source's
        try:
            sql(ctx, v.owner, statement)
            lines.append(f"{v.relation}: {live} -> {[c for c in v.columns if c in tag and c in live]} (the target's shape)")
        except k2tools.TrinoError as e:
            if e.name != "PERMISSION_DENIED" or source is None:
                raise
            legacy = str(statements(ctx, source, v, old, tag)[0])
            if tokens(view_body(legacy)) != tokens(stored):
                sql(ctx, v.owner, legacy)
            lines.append(f"{v.relation}: {live} -> {[c for c in v.columns if c in tag and c in live]} in the source's shape "
                         f"(its rules refuse the target's: {str(e)[:90]}); the target's shape after its rules load")
    if phase == "widen" and (missing := [c for c in v.columns if c not in tag]):
        lines.append(f"{v.relation}: {', '.join(missing)} failing closed until republished: the contract has "
                     "them, the tested snapshot does not; SKIP reconcile: phase 002 builds the product pipeline")
    return lines


# --- steps 5 and 9, the day slots' views (I-9, B1-S5) -----------------------------------------
#
# A slot view, `<view>__asof_<i>` of views.json's `slots`, is synced as its reader view is, over its own
# tag `asof_<i>`, with three differences. Deploy creates it at views-widen, once the target's rules name
# it, wherever its tag stands (I-9; a roll-forward finds the tags a rollback left; the wrapper makes the
# rest at each publish), as a reader view is made over `audited`: a slot tag no recorded publish moved is
# the drift check's to name, with run records (the wrapper's reconcile), never a view deploy drops, which
# its own verify, without them, calls missing (the rehearsal of 2026-11-30). One whose snapshot holds no column of
# the contract is dropped, before the swap at views-narrow when the contract drops them. And at both
# steps every slot view the target does not declare is dropped: a release before I-9 declares none, its
# rules name none (so no principal can drop one through Trino), and its drift check, the wrapper's
# reconcile, would call each a view the release does not declare and fail every build. Those drops go
# through the catalog's own API (DROP_SLOTS, in a tools one-shot on the catalog's network), so they need
# neither Trino nor a rule. The `asof_*` tags stay: a release before I-9 reads no ref but `main` and
# `audited` (its drift check, its wrapper, maintain's vanished-ref check), and Iceberg never expires a
# tagged snapshot, so they hold at most model.ASOF_SLOTS snapshots of each output until a release with
# slots moves them again.

SLOT_VIEW = re.compile(r"[a-z][a-z0-9_]*__asof_[0-7]")  # model.slot_view_relation's name: no table name holds `__`
DROP_SLOTS = r"""
import json, re, sys
sys.path.insert(0, "/opt/k2/verify")
from catalog_drift import Catalog, Unreachable, call
a = json.loads(sys.argv[1])
slot, keep, drop, gone = re.compile(a["pattern"]), set(a["keep"]), set(a["drop"]), []
for w, spaces in sorted(a["namespaces"].items()):
    cat = Catalog(a["uri"], w)
    for ns in spaces:
        try:
            names = cat.views(ns)
        except Unreachable as e:
            if "HTTP 404" in str(e):
                continue  # a namespace no deploy has made yet holds no view
            raise
        for v in sorted(names):
            r = f"{w}.{ns}.{v}"
            if slot.fullmatch(v) and (r in drop or r not in keep):
                st, _ = call("DELETE", f"{cat.base}/namespaces/{ns}/views/{v}")
                if st not in (200, 204, 404):
                    sys.exit(f"DELETE view {r}: HTTP {st}")
                gone.append(r)
print(json.dumps(gone))
"""


def slots_of(rel: Release | None) -> dict[str, View]:
    """A release's slot views by relation; none for a release before I-9 (no `slots` key)."""
    if rel is None or model.VIEWS not in rel.manifest.files:
        return {}
    return {s["relation"]: View(s["relation"], s["base"], tuple(s["columns"]), s["owner"], s["slot"], s["slotOf"])
            for s in json.loads((rel.root / model.VIEWS).read_bytes()).get("slots", [])}


def changed_slots(p: Plan) -> list[View]:
    """The target's slot views new or changed against any release the plan moves from, as views are."""
    target, out = slots_of(p.target), {}
    for s in p.sources:
        before = slots_of(s)
        out |= {r: v for r, v in target.items() if r not in before or before[r].columns != v.columns
                or s.manifest.files.get(model.view_sql_path(r)) != p.target.manifest.files.get(model.view_sql_path(r))}
    return [out[r] for r in sorted(out)]


def drop_slots(ctx: Ctx, p: Plan, drop: set[str]) -> list[str]:
    """Every slot view in the reader namespaces of the plan's releases that the target does not declare,
    and each of `drop`, removed through the catalog's REST API: the checkout's catalog_drift.py (its
    Catalog and call, stdlib alone) in the target's tools one-shot, as the drift check runs. Idempotent."""
    spaces: dict[str, set[str]] = {}
    for rel in (p.target, *p.sources):
        for r in (*views_of(rel), *slots_of(rel)):
            w, ns, _ = r.split(".")  # a reader catalog is its domain's warehouse (model.reader_catalog, model.warehouse)
            spaces.setdefault(w, set()).add(ns)
    if not spaces:
        return []
    arg = json.dumps({"uri": CATALOG_URI, "pattern": SLOT_VIEW.pattern, "keep": sorted(slots_of(p.target)), "drop": sorted(drop),
                      "namespaces": {w: sorted(ns) for w, ns in spaces.items()}})
    script = ctx.home / "scripts" / "verify" / "catalog_drift.py"
    out = tools(ctx, p.target, "-c", DROP_SLOTS, arg, mounts=(f"{script}:/opt/k2/verify/catalog_drift.py:ro",), entry="python3")
    gone: list[str] = json.loads(out.strip().splitlines()[-1])
    why = {r: "its tag's snapshot holds no column of the contract, or its slot is past its life" for r in drop}
    return [f"slot view {r}: dropped through the catalog ({why.get(r, f'{p.target.id} does not declare it')})" for r in gone]


def sync_slots(ctx: Ctx, p: Plan, phase: str) -> list[str]:
    """sync_views' second half: the target's changed slot views, narrowed before the swap and created or
    widened once its rules load, then drop_slots. Nothing before a first deploy's rules load."""
    if phase == "narrow" and p.sources == [None]:
        return []
    drop: set[str] = set()
    counts: dict[str, int] = {}
    refs: dict[str, dict[str, tuple[str, int]]] = {}
    for v in changed_slots(p):
        by = [s for s in p.sources if s and v.relation in slots_of(s)]
        if phase == "narrow" and not by:  # the loaded rules name no such view: nothing readable to narrow
            continue
        try:
            outcome = (_narrow_slot(ctx, p, v, by[0], unsure=len(by) < len(p.sources)) if phase == "narrow"
                       else _widen_slot(ctx, p, v, refs))
        except Exception as e:
            raise Failed(f"slot view {v.relation} not synced ({phase}): {type(e).__name__}: {e}") from e
        if outcome == "drop":
            drop.add(v.relation)
        counts[outcome] = counts.get(outcome, 0) + 1
    lines = [f"slot views ({phase}): " + ", ".join(f"{n} {what}" for what, n in sorted(counts.items()))] if counts else []
    return lines + drop_slots(ctx, p, drop)


def _narrow_slot(ctx: Ctx, p: Plan, v: View, source: Release, unsure: bool) -> str:
    """Down to the target's columns that the view and its tag both hold, before any rule can change: in
    the target's shape if the loaded rules admit it, else the source's (as _sync_view)."""
    try:
        live = live_view(ctx, v)
    except k2tools.TrinoError as e:
        if not (unsure and e.name == "PERMISSION_DENIED"):
            raise
        return "left (the loaded rules refuse its publisher)"
    tag = tagged(ctx, v) if live else None
    if live is None or tag is None:
        return "left (no view or no tag)"
    old = {c: tag[c] for c in live if c in tag}
    if not [c for c in v.columns if c in old]:
        return "drop"
    narrow = str(statements(ctx, p.target, v, old, tag)[0])
    stored = stored_view(ctx, v) or ""
    if tokens(view_body(narrow)) == tokens(stored):
        return "unchanged"
    try:
        sql(ctx, v.owner, narrow)
    except k2tools.TrinoError as e:
        if e.name != "PERMISSION_DENIED":
            raise
        legacy = str(statements(ctx, source, v, old, tag)[0])
        if tokens(view_body(legacy)) != tokens(stored):
            sql(ctx, v.owner, legacy)
    return "narrowed"


def _widen_slot(ctx: Ctx, p: Plan, v: View, refs: dict[str, dict[str, tuple[str, int]]]) -> str:
    """Created or widened to the target's columns its tag holds, under the target's rules; one whose tag's
    snapshot holds no column of the contract, or past its life (its marker more than
    model.ASOF_MAX_AGE_DAYS UTC days old: maintain drops its refs, B1-S9), is dropped. No tag: the view,
    if one stands, fails closed at its guard and is left."""
    if v.base not in refs:
        try:
            rows = sql(ctx, v.owner, f"SELECT name, type, snapshot_id FROM {model.quote_relation(v.base + '$refs')}")["rows"]
        except k2tools.TrinoError as e:
            if e.name not in ("TABLE_NOT_FOUND", "SCHEMA_NOT_FOUND"):
                raise
            rows = []  # not built yet: no tag
        refs[v.base] = {r[0]: (str(r[1]), int(r[2])) for r in rows}
    ref = refs[v.base].get(model.slot_tag(v.slot)) if v.slot is not None else None
    if ref is None or ref[0] != "TAG":
        return "left (no tag)"
    days = [d for n, (_, sid) in refs[v.base].items() if (d := model.marker_day(n)) and d[0] == v.slot and sid == ref[1]]
    if days and model.slot_stale(max(days)[1], today()):
        return "drop"
    tag = tagged(ctx, v)
    if not tag or not [c for c in v.columns if c in tag]:
        return "drop"
    widen = statements(ctx, p.target, v, None, tag)[1]
    if tokens(view_body(widen)) == tokens(stored_view(ctx, v) or ""):
        return "unchanged"
    sql(ctx, v.owner, widen)
    return "created or widened"


# --- step 6, the canary ------------------------------------------------------------------


def password_db(ctx: Ctx, change: Any) -> list[str]:
    """password.db rewritten to `change(users)` by principal-secret.py's own slot writer under the file's
    lock: fixed 128-byte slots, in place, whole-file validation before and after (its write_db). Its
    refusals (a malformed or unreadable line) are this deploy's failures, never a process exit."""
    with ps.locked(ctx.secrets / PASSWORD_DB) as db:
        old = ps.read(db)
        if bad := ps.problems(old):
            raise Failed(f"{PASSWORD_DB} has lines Trino refuses: " + "; ".join(f"line {n}: {why}" for n, _, why in bad)
                         + " (make principals-status; docs/runbooks/create-or-rotate-a-principal.md)")
        users = ps.entries(old)
        want = change(dict(users))
        try:
            ps.write_db(db, "".join(f"{u}:{h}\n" for u, h in want.items()))
        except SystemExit as e:
            raise Failed(str(e)) from None
    return sorted(set(users) - set(want))


def canary_write(ctx: Ctx, user: str) -> None:
    """A fresh 32-byte secret: its password file (mode 600, never mounted) first, in place under its
    lock, then its bcrypt line in trino/password.db by the slot writer."""
    secret = secrets.token_urlsafe(32)
    with ps.locked(ctx.secrets / model.canary_password_file(user.removeprefix("k2_release_"))) as f:
        ps.write(f, secret)
    hashed = "$2y$" + bcrypt.hashpw(secret.encode(), bcrypt.gensalt(ps.BCRYPT_COST)).decode().removeprefix("$2b$")
    password_db(ctx, lambda users: {**{u: h for u, h in users.items() if u != user}, user: hashed})


def canary_prune(ctx: Ctx, keep: str) -> list[str]:
    """Every other release canary's line and password file removed; the principals' lines untouched."""
    gone = password_db(ctx, lambda users: {u: h for u, h in users.items() if not (u.startswith("k2_release_") and u != keep)})
    for f in (ctx.secrets / "canary").glob("k2_release_*.password"):
        if f.name != f"{keep}.password":
            with ps.locked(f) as fd:
                ps.write(fd, "")
            f.unlink()
    return gone


def wait_rules(ctx: Ctx, new: str, old: str | None) -> float:
    """Seconds until Trino admits the new canary and refuses the old one: this release's rules are
    the ones loaded."""
    t0 = time.monotonic()
    while time.monotonic() - t0 < RULES_WAIT_S:
        if admitted(ctx, new) and (old is None or old == new or not admitted(ctx, old)):
            return time.monotonic() - t0
        time.sleep(0.25)
    raise Failed(f"Trino did not load the rules of {new} within {RULES_WAIT_S} s (its canary: "
                 f"{LAST_REFUSAL.get(new, 'admitted')}; the previous one: {LAST_REFUSAL.get(old or '', 'admitted') if old else 'none'})")


# --- step 9, verify ----------------------------------------------------------------------


def verify(ctx: Ctx, target: Release, previous_canary: str | None) -> list[str]:
    """Every part answers with the target: the pointers as the VM and each mounting container see them,
    the tree under them, the canary, the access suite and drift check (S20), each image, each health check."""
    if "verify-mismatch" in ctx.faults:
        raise Failed("verify: K2_DEPLOY_FAULT=verify-mismatch, a mismatch forced for the rehearsal")
    lines, wrong = [], []
    seen = json.loads(tools(ctx, target, "pointers"))
    wrong += [f"pointer {p} is {seen.get(p)} in the VM" for p in POINTERS if seen.get(p) != f"../{target.id}"]
    for c in containers(ctx):
        name = c["Config"]["Labels"].get("com.docker.compose.service")
        if c["State"]["Running"] and any(m.get("Destination") == model.RELEASES_MOUNT for m in c.get("Mounts", [])):
            pointer = next((p for p in POINTERS if name == p or name.startswith(f"{p}-")), "trino")  # the one it reads
            ask = run("docker", "exec", c["Id"], "readlink", f"{model.RELEASES_MOUNT}/pointers/{pointer}", check=False)
            if "executable file not found" in ask.stderr:
                lines.append(f"{name}: has no readlink to ask (a distroless image); the VM's answer stands for it")
            elif ask.stdout.strip() != f"../{target.id}":
                wrong.append(f"{name} sees pointer {pointer} as {ask.stdout.strip() or 'nothing'}")
            else:
                lines.append(f"{name}: pointer {pointer} is ../{target.id}")
    try:
        if k2release.read(ctx.root / "pointers" / "trino").id != target.id:
            wrong.append("the host's pointer trino names another release")
    except (ValueError, OSError) as e:
        wrong.append(f"the release under the pointer does not verify: {e}")
    canary = model.canary_user(target.manifest.set_sha256)
    if admitted(ctx, canary) is not True:
        wrong.append(f"Trino does not admit {canary}: this release's rules or its password line are not loaded")
    if previous_canary and previous_canary != canary and admitted(ctx, previous_canary):
        wrong.append(f"Trino still admits {previous_canary}: the previous release's rules are loaded")
    lines.append(f"canary {canary} admitted" + (f", {previous_canary} refused" if previous_canary and previous_canary != canary else ""))
    more, bad = s20_checks(ctx, target)
    lines, wrong = lines + more + idle_dags(ctx, target), wrong + bad
    svc = services(target)
    found = containers(ctx)
    # Nothing found is never a pass (review R1 M1): a project name that matches no container would
    # check nothing below. Every default-profile, long-running service of the release runs.
    expected = {s for s, spec in svc.items() if not spec.get("profiles") and str(spec.get("restart", "no")) != "no"}
    running = {c["Config"]["Labels"].get("com.docker.compose.service") for c in found if c["State"]["Running"]}
    if not found:
        wrong.append(f"no container of compose project {ctx.project!r}: K2_COMPOSE_PROJECT names another project")
    elif missing := sorted(expected - running):
        wrong.append(f"{len(running & expected)} of the release's {len(expected)} long-running services run; not running: {', '.join(missing)}")
    api = svc.get("k2-api")
    if api and not api.get("profiles") and str(api.get("restart", "no")) != "no":  # W3-6: k2-api is a part too
        said, where = api_release(ctx, target)
        if said != target.id:
            wrong.append(f"k2-api serves {said}, not {target.id} ({where})" if said else f"k2-api did not answer: {where}")
        else:
            lines.append(f"k2-api: GET {where} names {said}")
    fence = catalog_fence(ctx)
    if fence.returncode:
        wrong.append(f"catalog fence exit {fence.returncode}: {tail(fence, 6)}")
    else:
        lines.append(tail(fence, 1))
    for c in found:
        name = c["Config"]["Labels"].get("com.docker.compose.service")
        ref = target.manifest.images.get(name)
        if not ref or name not in svc or (svc[name].get("profiles") and not c["State"]["Running"]):
            continue
        # An exited one-shot keeps the image of its last run: a rollback never reruns one (a migration
        # never runs backwards), so after a rollback across airflow-migrate's image it is the newer one.
        done_oneshot = str(svc[name].get("restart", "no")) == "no" and not c["State"]["Running"]
        if c["Image"] != image_id(ref) and not done_oneshot:
            wrong.append(f"{name} runs {c['Image'][:19]}, the release names {ref}")
        health = (c["State"].get("Health") or {}).get("Status")
        if c["State"]["Running"] and health not in (None, "healthy"):
            wrong.append(f"{name} is {health}")
        if not c["State"]["Running"] and (str(svc[name].get("restart", "no")) != "no" or c["State"]["ExitCode"] != 0):
            wrong.append(f"{name} is {c['State']['Status']} (exit {c['State']['ExitCode']})")
    lines.append(f"images and health checked for {sum(1 for c in found if c['Config']['Labels'].get('com.docker.compose.service') in target.manifest.images)} container(s)")
    if wrong:
        raise Failed("verify: " + "; ".join(wrong))
    return lines


def ensure_networks(ctx: Ctx, rel: Release) -> list[str]:
    """Every network the release's compose declares, created when missing, with the labels compose gives
    its own, so a later `up` adopts it: compose makes a network only for a service it starts, and fetch's
    k2-egress has no other member (the operator `docker run`s fetch on it). Never --all-resources on
    `up`, which would also make the paused hot-gold volumes. The version label is copied from a network
    compose made for this project: `docker compose version --short` says 5.0.0-desktop.1 on this host
    where compose labels 5.0.0. With none to copy it is left off, as on the hand-made live k2-catalog,
    which compose adopts (it compares the project and network labels)."""
    out = []
    version = next((v for v in run("docker", "network", "ls", "--filter", f"label=com.docker.compose.project={ctx.project}",
                                   "--format", '{{.Label "com.docker.compose.version"}}').stdout.split() if v), "")
    doc = rendered(ctx, rel)
    for key, spec in sorted((doc.get("networks") or {}).items()):
        name = spec.get("name") or f"{ctx.project}_{key}"
        if spec.get("external") or run("docker", "network", "inspect", "--format", "{{.Name}}", name, check=False).returncode == 0:
            continue
        if set(spec) - {"name", "driver", "ipam"} or spec.get("ipam"):
            raise Failed(f"network {key} declares {sorted(set(spec) - {'name'})}: deploy creates only a plain one; "
                         f"create {name} by hand as compose would")
        run("docker", "network", "create", "--driver", spec.get("driver") or "bridge",
            "--label", f"com.docker.compose.project={ctx.project}", "--label", f"com.docker.compose.network={key}",
            *(["--label", f"com.docker.compose.version={version}"] if version else []), name)
        # after `make down` the default set's own networks are missing too: say who uses each (make start, 2026-12-02)
        users = sorted(s for s, sv in (doc.get("services") or {}).items() if key in (sv.get("networks") or {}))
        out.append(f"network {name} created" + (f" for {', '.join(users)}" if users else ": no service compose starts uses it yet"))
    return out


def api_release(ctx: Ctx, rel: Release) -> tuple[str | None, str]:
    """(the release k2-api says it serves, or None; where it asked or why not): GET /v1/release on the
    port the release's rendered compose publishes, a few tries while a recreated k2-api starts."""
    port = (rendered(ctx, rel).get("services", {}).get("k2-api", {}).get("ports") or [{}])[0]
    if not port.get("published"):
        return None, "the release's compose publishes no port for k2-api"
    host = port.get("host_ip") or "127.0.0.1"
    url = f"http://{'127.0.0.1' if host == '0.0.0.0' else host}:{port['published']}/v1/release"
    why = ""
    for i in range(API_TRIES):
        try:
            with urllib.request.urlopen(url, timeout=3) as answer:
                return str(json.load(answer)["release"]), url
        except (OSError, ValueError, KeyError, TypeError) as e:  # no answer, an error status, not the document
            why = f"{url}: {type(e).__name__}: {str(e)[:160]}"
        if i + 1 < API_TRIES:
            time.sleep(API_WAIT_S)
    return None, why


def catalog_fence(ctx: Ctx) -> subprocess.CompletedProcess[str]:
    """The catalog fence's network probes (scripts/verify/catalog-fence.sh, ADR-059 part 7) on the
    deploy's project: exit 0 every probe row passed, 1 one failed, 2 no Docker or no rows."""
    return run("bash", str(ctx.home / "scripts/verify/catalog-fence.sh"), env=compose_env(ctx), check=False)


def verify_dir(ctx: Ctx) -> Path:
    """<releases root>/verify/: the results S20's checks write beside the releases, by release id."""
    d = ctx.root / "verify"
    d.mkdir(exist_ok=True)
    return d


def release_suite(ctx: Ctx, rel: Release) -> list[str]:
    """Release time, before anything moves, on one throwaway lake started from the release (S20, by
    the commands mk/access.mk's `access-verify RELEASE=<dir>` runs): the release's products staged,
    every row of tests/access/expectations.yaml, then the tested-data marker
    (scripts/verify/tested-data-marker.sh). A release is sealed, so a pass is kept by its id under
    verify/ and not run again."""
    d = verify_dir(ctx)
    access, marker = d / f"{rel.id}.access-release.json", d / f"{rel.id}.marker.json"
    passed = [f.name for f in (access, marker) if f.exists() and json.loads(f.read_text()).get("exit") == 0]
    if len(passed) == 2:
        return [f"access-verify and the tested-data marker passed earlier for {rel.id} ({', '.join(passed)})"]
    prefix, env = f"deploy-{rel.id[-12:]}", compose_env(ctx)
    lake = ["bash", str(ctx.home / "scripts/lib/throwaway-lake.sh")]
    work = f"/work/releases/{rel.id}"
    try:
        run(*lake, "up", prefix, str(rel.root), env=env)
        state = Path(run(*lake, "state", prefix, env=env).stdout.strip())
        run(*lake, "py", prefix, "scripts/access_verify.py", "stage", "--release", work, "--env", "/work/env.json", env=env)
        rows = run(*lake, "py", prefix, "scripts/access_verify.py", "run", "--scope", "release", "--release", work,
                   "--env", "/work/env.json", "--out", "/work/access-verify.json", env=env, check=False)
        if (state / "access-verify.json").exists():
            shutil.copy(state / "access-verify.json", access)
        counts = json.loads(access.read_text()).get("counts") if access.exists() else None
        if rows.returncode:
            raise Refused(f"the release fails its access suite at release time (exit {rows.returncode}, {counts}): {tail(rows)}")
        done = run("bash", str(ctx.home / "scripts/verify/tested-data-marker.sh"), prefix, env=env, check=False)
    finally:
        run(*lake, "down", prefix, env=env, check=False)
    marker.write_text(json.dumps({"release": rel.id, "at": now(), "exit": done.returncode,
                                  "lines": done.stdout.strip().splitlines()[-40:],
                                  "stderr": done.stderr.strip().splitlines()[-20:]}, indent=2) + "\n")
    if done.returncode:
        raise Refused(f"the release fails the tested-data marker check (exit {done.returncode}): {tail(done)}")
    return [f"access-verify at release time: {counts}",
            f"tested-data marker: {sum(1 for x in done.stdout.splitlines() if x.startswith('PASS'))} PASS"]


def make_target(ctx: Ctx, target: str, env: dict[str, str], **variables: str) -> subprocess.CompletedProcess[str]:
    """`make <target> VAR=value...` in the checkout: the variables on its command line, and none of the
    calling make's (MAKEFLAGS would carry `make deploy`'s RELEASE=<id> into it and override them)."""
    clean = {k: v for k, v in env.items() if k not in ("MAKEFLAGS", "MFLAGS", "MAKELEVEL", "MAKEOVERRIDES")}
    return run("make", "-s", "-C", str(ctx.home), target, *(f"{k}={v}" for k, v in variables.items()), env=clean, check=False)


def tail(done: subprocess.CompletedProcess[str], n: int = 6) -> str:
    return " | ".join((done.stdout + done.stderr).strip().splitlines()[-n:])


def drift(ctx: Ctx, target: Release) -> dict[str, Any]:
    """S20's catalog drift check, from inside tools on the catalog's network (the catalog has no host
    port once fenced, ADR-059 part 7): `catalog_drift.py --release <dir> --out <file>`; exit 0 clean,
    1 drift, 2 unreachable. The script comes from this checkout, mounted read-only; k2gen from the
    release's own tools image."""
    script = ctx.home / "scripts" / "verify" / "catalog_drift.py"
    result = f"{model.RELEASES_MOUNT}/verify/{target.id}.drift.json"
    verify_dir(ctx)
    cmd = compose(ctx, target, "run", "--rm", "--no-deps", "--pull", "never", "--user", f"{os.getuid()}:{os.getgid()}",
                  "-v", f"{script}:/opt/k2/verify/catalog_drift.py:ro", "tools", "python3", "/opt/k2/verify/catalog_drift.py",
                  "--release", f"{model.RELEASES_MOUNT}/{target.id}", *(a for r in left_dirs(ctx, target) for a in ("--left-by", r)),
                  "--out", result)
    done = run(*cmd, env=compose_env(ctx), check=False)
    found = ctx.root / "verify" / f"{target.id}.drift.json"
    doc: dict[str, Any] = json.loads(found.read_text()) if found.exists() and done.returncode in (0, 1) else {}
    return {"exit": done.returncode, "doc": doc, "text": tail(done, 12)}


BUILD_WAIT = 300  # seconds the drift check waits for a running build's relations to go, as the drain waits
_DBT_OWN = re.compile(r"^DRIFT (?:view|table) \S+__dbt_(?:tmp|backup): ")


def in_flight(differences: list[Any]) -> bool:
    """True when every difference is a relation dbt holds only while it builds (`<model>__dbt_tmp`,
    `<model>__dbt_backup`): a deploy that does not drain runs beside a product's build (found by
    scripts/chaos/deploy-mid-run.sh on 2026-11-27). The check is then run again, for BUILD_WAIT at
    most: one a failed build left behind is still there afterwards, and is still drift."""
    return bool(differences) and all(_DBT_OWN.match(str(x)) for x in differences)


def left_dirs(ctx: Ctx, rel: Release) -> list[str]:
    """left_by() of the log, as directories the tools one-shot sees (a release no longer kept is skipped)."""
    return [f"{model.RELEASES_MOUNT}/{r}" for r in left_by(history(ctx.root), rel.id) if (ctx.root / r).is_dir()]


def access_live(ctx: Ctx, rel: Release, out: Path) -> subprocess.CompletedProcess[str]:
    """S20's live suite (`access_verify.py run --scope live`, `make access-verify LIVE=1`) in a tools
    one-shot of the release on the stack's networks: Trino by name, and each storage-key row's request
    to minio:9000 from the lake's own network, which has no host port. Each engine's pair goes in by -e
    name from this process's environment, for this run only: never written, never on a command line.
    The passwords the platform holds and the CA, read-only. The result is copied to `out`."""
    names = [f"K2_{f.stem.upper()}_S3_{k}" for f in sorted((ctx.home / "docker/lake/minio/policies").glob("*.json"))
             for k in ("ACCESS_KEY", "SECRET_KEY")]  # one per policy, as throwaway-lake.sh and init-lake.sh read them
    verify_dir(ctx)
    cmd = compose(ctx, rel, "run", "--rm", "--no-deps", "--pull", "never", "--user", f"{os.getuid()}:{os.getgid()}",
                  "-e", "K2_TRINO_HOST=trino", "-e", "K2_TRINO_PORT=8443", "-e", f"{model.SECRETS_ENV}=/run/k2-secrets",
                  "-e", f"{drift_lib.LEFT_ENV}={','.join(left_dirs(ctx, rel))}",  # its drift row: what drift() is given
                  *(a for n in names if os.environ.get(n) for a in ("-e", n)),
                  "-v", f"{ctx.home / 'scripts'}:/opt/k2/scripts:ro",
                  "-v", f"{ctx.secrets / 'principals'}:/run/k2-secrets/principals:ro",
                  "-v", f"{ctx.secrets / CA}:/run/k2-secrets/{CA}:ro",
                  # each reader's API key file the operator holds (`make api-key TO_FILE=1`), by name, for
                  # the rows that also run through k2-api; the runner's default <K2_SECRETS>/api-keys
                  *(a for f in sorted((ctx.secrets / "api-keys").glob("*.key")) for a in ("-v", f"{f}:/run/k2-secrets/api-keys/{f.name}:ro")),
                  "tools", "python3", "/opt/k2/scripts/access_verify.py", "run", "--scope", "live",
                  "--release", f"{model.RELEASES_MOUNT}/{rel.id}", "--out", f"{model.RELEASES_MOUNT}/verify/{rel.id}.access-live.json")
    done = run(*cmd, env=compose_env(ctx), check=False)
    found = ctx.root / "verify" / f"{rel.id}.access-live.json"
    if found.exists() and found.resolve() != out.resolve():
        shutil.copy(found, out)
    return done


def live_waits(target: Release, pending: list[str]) -> list[str]:
    """The drift check's pending lines the live suite waits for. A day slot not yet published, or aged
    out (I-9), is no live row's: the live rows read only the canary's newest standing slot
    (access_verify.resolve), so slot lines wait only while no slot of a canary view stands (the first
    deploy of a release with slots, until the canary's first publish under it). Every other line waits."""
    import access_verify  # by name, not _load, as preflight imports it
    slots = slots_of(target)
    down = {r for r in slots if any(x.startswith(f"PENDING view {r}:") for x in pending)}
    out = [x for x in pending if not any(x.startswith(f"PENDING view {r}:") for r in down)
           and not re.match(r"PENDING tag \S+ asof_[0-9]: ", x)]
    domain, name = access_verify.CANARY_PRODUCT.split(".", 1)
    canary = f"{model.reader_catalog(domain)}.{model.reader_namespace(name)}"
    for view in sorted({v.slot_of for v in slots.values() if v.slot_of and v.slot_of.rsplit(".", 1)[0] == canary}):
        if all(r in down for r, v in slots.items() if v.slot_of == view):
            out.append(f"no day slot of {view} stands yet, and the canary's live rows read its newest")
    return out


def s20_checks(ctx: Ctx, target: Release) -> tuple[list[str], list[str]]:
    """(lines, what is wrong): the drift check, then the access suite on the live system
    (`make access-verify LIVE=1`), its rows for every product the drift check finds published."""
    lines, wrong = [], []
    d = drift(ctx, target)
    waited = 0
    while d["exit"] == 1 and in_flight(d["doc"].get("differences", [])) and waited < BUILD_WAIT:
        time.sleep(10)  # a product's build is running under this deploy: dbt renames its relation away
        waited += 10
        d = drift(ctx, target)
    if waited:
        lines.append(f"catalog drift check waited {waited} s for a running dbt build's own relations")
    pending = [str(x) for x in d["doc"].get("pending", [])]
    if d["exit"] == 0:
        lines.append(f"catalog drift check clean ({len(d['doc'].get('differences', []))} differences, "
                     f"pending {pending or 'none'}, {len(d['doc'].get('skipped', []))} skipped, "
                     f"{len(d['doc'].get('left', []))} left by a release since)")
        lines += [str(x) for x in d["doc"].get("left", [])]
    else:  # its DRIFT lines, not the output's tail: a SKIP line per tag can push every one out of it
        found = d["doc"].get("differences") or []
        wrong.append(f"catalog drift check exit {d['exit']}: {' | '.join(map(str, found)) if found else d['text']}")
    if waits := live_waits(target, pending):
        lines.append(f"SKIP access-verify LIVE=1: not yet published, so no live row can read it: {', '.join(waits)}; "
                     "every row ran on a throwaway lake at release time (preflight); phase 002 publishes them")
        return lines, wrong
    result = verify_dir(ctx) / f"{target.id}.access-live.json"
    done = access_live(ctx, target, result)
    counts = json.loads(result.read_text()).get("counts") if result.exists() else None
    if done.returncode:
        wrong.append(f"access-verify LIVE=1 exit {done.returncode} ({counts}): {tail(done)}")
    else:
        lines.append(f"access-verify LIVE=1 passed: {counts}")
    return lines, wrong


def identity(ctx: Ctx) -> list[str]:
    """S13's identity rows on the running Trino (scripts/verify/identity.sh, live): exit 0 all pass."""
    c = container(ctx, "trino")
    if c is None:
        raise Failed("no trino container to check identity on")
    network = next(iter(c["NetworkSettings"]["Networks"]))
    env = {**compose_env(ctx), "K2_TRINO_CONTAINER": c["Name"].lstrip("/"), "K2_IDENTITY_NETWORK": network}
    done = run("bash", str(ctx.home / "scripts/verify/identity.sh"), env=env, check=False)
    if done.returncode:
        raise Failed(f"identity.sh exit {done.returncode}: {tail(done, 10)}")
    return [f"identity.sh: {sum(1 for x in done.stdout.splitlines() if x.startswith('PASS'))} PASS, exit 0"]


# --- the sites (W3-11, W3-12) --------------------------------------------------------------


def sites(ctx: Ctx, rel: Release, strict: bool = False) -> list[str]:
    """The release's catalog site (its own k2site.py in a tools one-shot, as svc.catalog) and its dbt docs
    (`k2-dbt docs` in its dbt-runner image, no network, no secret), each into the k2-site volume k2-api
    serves read-only. A release without one, or without the volume (before phase 003), skips it. Raises
    Failed naming each that failed; the caller never lets that fail a deploy.

    First the run record is compacted, as its owner: every record() is its own INSERT, so its own data
    file, and a read pays per file. Uncompacted, the site's reads of 26,420 rows took 18 s and 44 s and
    the second hit its 30 s limit (EXCEEDED_TIME_LIMIT, 2026-12-01). Rows are not changed, only files.
    ponytail: compacted only here, after each deploy and by `make site`; a scheduled maintenance pass
    is the home if the data path's own reads of the table slow between them."""
    if SITE_VOLUME not in ((yaml.safe_load((rel.root / model.RELEASE_COMPOSE).read_bytes()) or {}).get("volumes") or {}):
        return [f"SKIP sites: {rel.id}'s compose has no {SITE_VOLUME} volume (a release before phase 003)"]
    out, failed, where = [], [], f"{model.RELEASES_MOUNT}/{rel.id}"
    t0 = time.monotonic()
    try:
        sql(ctx, RUNS_OWNER, f"ALTER TABLE {k2runs.TABLE} EXECUTE optimize")
        out.append(f"run records compacted ({time.monotonic() - t0:.0f} s)")
    except (k2tools.TrinoError, k2tools.Unreachable, TimeoutError) as e:  # the site is still written, its facts maybe unread
        failed.append(f"run records not compacted: {type(e).__name__}: {e}")
    if CATALOG_SITE in rel.manifest.files:
        try:
            said = tools(ctx, rel, f"{where}/{CATALOG_SITE}", "--release", where, "--out", "/site/catalog",
                         *(["--strict"] if strict else []), entry="python3").strip()
            out.append(f"catalog site: {said.splitlines()[-1] if said else 'written'}")
        except Failed as e:
            failed.append(f"catalog site: {e}")
    else:
        out.append(f"SKIP catalog site: {rel.id} carries no {CATALOG_SITE}")
    if DBT_PROJECT in rel.manifest.files and "dbt-runner" in rel.manifest.images:
        try:
            said = run("docker", "run", "--rm", "--network", "none", "--read-only", "--tmpfs", "/tmp:rw,noexec,nosuid,size=64m",
                       "--cap-drop", "ALL", "--security-opt", "no-new-privileges:true", "--pids-limit", "256", "--cpus", "0.5",
                       "--memory", "768m", "--user", f"{os.getuid()}:{os.getgid()}", "-v", f"{ctx.root}:{model.RELEASES_MOUNT}:ro",
                       "-v", f"{ctx.project}_{SITE_VOLUME}:/site", rel.manifest.images["dbt-runner"],
                       "k2-dbt", "docs", "--release", rel.id, "--out", "/site/dbt-docs").stdout.strip()
            out.append(f"dbt docs: {said.splitlines()[-1] if said else 'written'}")
        except Failed as e:
            failed.append(f"dbt docs: {e}")
    else:
        out.append(f"SKIP dbt docs: {rel.id} has no {DBT_PROJECT} or no dbt-runner image")
    if failed:
        raise Failed("; ".join(failed + out))
    return out


def site_step(ctx: Ctx, t: Release, frm: str | None, prefix: str) -> None:
    """After done: the sites describe what is live. A failure is recorded (step site, failed, its reason)
    and said, never raised: the release stays live and verified."""
    try:
        step(ctx, t, frm, prefix + "site", set(services(t)), lambda: sites(ctx, t))
    except Exception as e:
        ctx.say(f"deploy: site: failed {e}. {t.id} stays live and verified; the site is the one before: `make site` reruns it")


# --- the sequence ------------------------------------------------------------------------


def step(ctx: Ctx, target: Release, frm: str | None, name: str, svc: set[str], work: Any,
         extra: dict[str, Any] | None = None) -> Any:
    """Run one step: its work, then the fault hook, then its record (with `extra`, which the work may fill)."""
    t0 = time.monotonic()
    try:
        out = work()
    except Exception as e:  # any failure is recorded; the caller decides refusal, failure or rollback
        record(ctx, target, frm, name, "failed", svc, f"{type(e).__name__}: {e}")
        ctx.say(f"deploy: {name} FAILED after {time.monotonic() - t0:.1f} s: {e}")
        raise
    if f"kill:{name}" in ctx.faults:
        ctx.say(f"deploy: K2_DEPLOY_FAULT=kill:{name}: killed after the step's work, before its record")
        os.kill(os.getpid(), signal.SIGKILL)
    record(ctx, target, frm, name, "ok", svc, **(extra or {}))
    for line in out if isinstance(out, list) else []:
        ctx.say(f"  {line}")
    ctx.say(f"deploy: {name} ok ({time.monotonic() - t0:.1f} s)")
    return out


def converge(ctx: Ctx, p: Plan, frm: str | None, prefix: str = "", trino_down: bool = False) -> None:
    """Steps 5 to 10 toward p.target; any failure propagates (the caller rolls back).

    trino_down (a rollback only, review R1 H2): the views cannot be read or changed, so the pointers move
    and the services are recreated first, Trino among them, and views-narrow runs right after the
    recreate, before rules-loaded. With Trino down no reader reads anything. Once it is back on the good
    release's etc and rules, a column only the failed release masked is readable through a view that
    still carries it, from Trino healthy until views-narrow's statement for that view, typically under
    a second (ponytail: no fence for that window; narrowing through Lakekeeper's view endpoint closes
    it). A view that cannot be synced then fails the rollback (exit 3) naming the view, and nothing is
    declared done before every view is synced."""
    t, svc = p.target, set(services(p.target))
    canary = model.canary_user(t.manifest.set_sha256)
    old = model.canary_user(p.sources[0].manifest.set_sha256) if p.sources[0] else None
    if trino_down and "trino" not in p.recreate:
        p.recreate.insert(0, "trino")  # it comes back on the good release's etc and rules
    if not trino_down:  # the source's rules still hold, so a dropped column leaves before they go
        step(ctx, t, frm, prefix + "views-narrow", svc, lambda: sync_views(ctx, p, "narrow"))
    step(ctx, t, frm, prefix + "canary", svc, lambda: canary_write(ctx, canary) or [f"{canary}: line written in place"])
    swapped: list[float] = []

    def swap() -> list[str]:
        seen = tools(ctx, t, "swap", t.id, *POINTERS).strip()
        swapped.append(time.monotonic())
        out = [f"as the VM sees them: {seen}"]
        for c in containers(ctx):  # Prometheus reads its rules through the pointer only when told to
            if (c["Config"]["Labels"].get("com.docker.compose.service") == "prometheus" and c["State"]["Running"]
                    and any(m.get("Destination") == model.RELEASES_MOUNT for m in c.get("Mounts", []))):
                run("docker", "kill", "--signal", "HUP", c["Id"])
                out.append("prometheus: SIGHUP, its rules reread through the pointer")
        return out

    step(ctx, t, frm, prefix + "swap", svc, swap)
    target_svc = services(t)
    for s in p.remove:  # one record per service, its name in the step's: verify then expects none of it
        profiles = [a for x in target_svc[s]["profiles"] for a in ("--profile", x)]  # so compose resolves it
        step(ctx, t, frm, prefix + f"remove-{s}", svc, lambda s=s, profiles=profiles: run(
            *compose(ctx, t, *profiles, "rm", "--stop", "--force", s), env=compose_env(ctx)) and
            [f"{s} stopped and removed: behind profile {','.join(target_svc[s]['profiles'])} in {t.id}"])

    def recreate() -> list[str]:
        out = ensure_networks(ctx, t)  # before verify: the fence's fetch rows dial from k2-egress
        for s in p.recreate:
            # Forced: compose recreates only what its config hash sees change, and it hashes no depends_on, so on the
            # beta.4 deploy (2026-12-02) the three Airflow services were planned, printed "recreated" and left as they
            # were. The plan named them; a new container each is the check that compose did it.
            was = (container(ctx, s) or {}).get("Id")
            run(*compose(ctx, t, "up", "-d", "--no-deps", "--no-build", "--pull", "never", "--force-recreate", s),
                env=compose_env(ctx))
            now_ = (container(ctx, s) or {}).get("Id")
            if not now_ or now_ == was:
                raise Failed(f"{s}: compose left its container {str(was)[:12]} in place, and the plan recreates it")
            out.append(f"{s} recreated, healthy in {wait_service(ctx, s, False):.1f} s")
        return out or ["nothing to recreate"]

    step(ctx, t, frm, prefix + "recreate", svc, recreate)
    if trino_down:
        step(ctx, t, frm, prefix + "views-narrow", svc, lambda: sync_views(ctx, p, "narrow"))

    def rules() -> list[str]:
        wait_rules(ctx, canary, old)
        loaded = time.monotonic()
        time.sleep(REFRESH_S)  # groups reload on a timer of their own (spike c): one more period before views widen
        since = f"{loaded - swapped[0]:.2f} s after the swap" if swapped else "(the swap was an earlier run's)"
        return [f"{canary} admitted{f' and {old} refused' if old and old != canary else ''} {since}"]

    step(ctx, t, frm, prefix + "rules-loaded", svc, rules)
    step(ctx, t, frm, prefix + "ddl-late", svc, lambda: create_tables(ctx, p, late=True) or ["nothing left to create"])
    step(ctx, t, frm, prefix + "views-widen", svc, lambda: sync_views(ctx, p, "widen"))
    step(ctx, t, frm, prefix + "verify", svc, lambda: verify(ctx, t, old))
    step(ctx, t, frm, prefix + "done", svc, lambda: [f"removed canary {g}" for g in canary_prune(ctx, canary)] or ["no other canary"])
    site_step(ctx, t, frm, prefix)


def resolve(ctx: Ctx) -> tuple[Release | None, list[str]]:
    """(the live good release, the releases attempted since it)."""
    records = history(ctx.root)
    goods, since = standing(records)
    good = goods[-1] if goods else None
    if not records and (ctx.root / "pointers" / "trino").is_symlink():  # a root whose log was lost
        good = os.readlink(ctx.root / "pointers" / "trino").removeprefix("../")
    # else, with no good release, a first deploy that failed: plan again from nothing (every step converges)
    return (open_release(ctx, good) if good else None), since


def trino_answers(ctx: Ctx) -> bool:
    """Any answer from Trino, a refusal included; only no HTTP answer at all is False."""
    try:
        sql(ctx, "svc.platform", CANARY_SQL)
    except k2tools.Unreachable:
        return False
    except (k2tools.TrinoError, FileNotFoundError):
        pass
    return True


def database_exists(cid: str, db: str) -> bool:
    """Whether the Postgres in container `cid` holds database `db`, asked as its superuser on the local socket.
    `db` comes from a compose service name (<database>-migrate), so it is checked, never quoted into SQL as given."""
    if not re.fullmatch(r"[a-z][a-z0-9_]*", db):
        raise Refused(f"{db!r} is not a database name deploy can ask about")
    sql_ = f"SELECT 1 FROM pg_database WHERE datname = '{db}'"
    done = run("docker", "exec", cid, "sh", "-c", 'psql -U "$POSTGRES_USER" -d postgres -tAc "$1"', "sh", sql_)
    return done.stdout.strip() == "1"


def migration_dumps(ctx: Ctx, p: Plan, record: dict[str, Any]) -> list[str]:
    """Before step 4 runs a one-shot that migrates a database (named <database>-migrate: airflow-migrate,
    lakekeeper-migrate), that database dumped from the project's prefect-db by scripts/backup-lake.sh's
    own dump (--dump) to ${K2_BACKUP_DIR:-~/k2-backup}/deploy/<release>/, its path and sha256 into `record`
    (review R1 H1). Never under the releases root: every service mounts that, and a dump holds a whole database.
    Skipped when every release the plan moves from pins the one-shot's image: then no migration
    can have changed. Skipped too on a first deploy for a database that does not exist yet: the one-shot
    creates it (airflow-migrate's docker/airflow/init-db.sh), so there is nothing a migration could lose
    (fresh install, 2026-12-02). A failed dump refuses the deploy: nothing has changed yet."""
    out, dumps = [], {}
    for s in (s for s in p.oneshots if s.endswith("-migrate")):
        db, want = s.removesuffix("-migrate"), p.target.manifest.images.get(s)
        if p.sources[0] and all(src and src.manifest.images.get(s) == want for src in p.sources):
            out.append(f"SKIP dump of database {db}: {s} runs {want}, the image {p.sources[0].id} pinned, so no migration can have changed")
            continue
        c = container(ctx, "prefect-db")
        if c is None:
            raise Refused(f"{s} migrates database {db}, and project {ctx.project} has no prefect-db container to dump it from")
        if p.sources[0] is None and not database_exists(c["Id"], db):
            out.append(f"SKIP dump of database {db}: a first deploy, and {db} does not exist yet ({s} creates it), so no "
                       "migration can lose anything")
            continue
        backups = Path(compose_env(ctx).get("K2_BACKUP_DIR") or Path.home() / "k2-backup")
        path = backups / "deploy" / p.target.id / f"{db}-{now().replace(':', '')}.sql.gz"
        done = run("bash", str(ctx.home / "scripts/backup-lake.sh"), "--dump", c["Id"], db, str(path), env=compose_env(ctx), check=False)
        if done.returncode or not path.is_file():
            raise Refused(f"the dump of database {db} before {s} failed: {tail(done, 4)}")
        dumps[db] = {"path": str(path), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
        out.append(f"database {db} dumped before {s}: {path} sha256 {dumps[db]['sha256']}")
    if dumps:
        record["backups"] = dumps
    return out or ["no one-shot migrates a database"]


def ddl(ctx: Ctx, p: Plan) -> list[str]:
    """Step 4: the one-shots, the storage plan's namespaces, then the tables (all additive)."""
    plan = f"{model.RELEASES_MOUNT}/{p.target.id}/{model.STORAGE_PLAN}"
    out = []
    # The one-shots first: lake-init makes the warehouses the namespaces go into. It runs the TARGET's
    # script and policies (K2_LAKE_INIT_RELEASE) and reads its plan (K2_STORAGE_PLAN), not the pointer's,
    # which still names the previous release, or nothing yet.
    for s in p.oneshots:  # a fresh container each time, so an old exit is never read as this run's
        run(*compose(ctx, p.target, "up", "-d", "--no-deps", "--no-build", "--pull", "never", "--force-recreate", s),
            env={**compose_env(ctx), "K2_STORAGE_PLAN": plan, "K2_LAKE_INIT_RELEASE": p.target.id,
                 "K2_LAKE_INIT_SCOPE": p.lake_init_scope})
        out.append(f"one-shot {s} exited 0 in {wait_service(ctx, s, True):.1f} s")
    out += tools(ctx, p.target, "namespaces", CATALOG_URI, plan).splitlines() or ["every namespace exists"]
    return out + compare_ddl(ctx, p) + create_tables(ctx, p, late=False)


def deploy(ctx: Ctx, rid: str, plan_only: bool) -> int:
    target = open_release(ctx, rid)
    good, since = resolve(ctx)
    frm = good.id if good else None
    sources: list[Release | None] = [good] + [open_release(ctx, r) for r in since if r not in (rid, frm)]
    if rid in since and good is not None:  # an attempt of this very release was interrupted
        ctx.say(f"deploy: an earlier attempt at {rid} did not finish; converging from {frm}")
    # Some attempt since the good release went past the one-shots: views, the canary, maybe the swap (a
    # kill after a step's work leaves no record of it, so any later step counts, not only swap).
    past_ddl = any(r["step"] not in (*UNCHANGING, "ddl") for r in after_good(history(ctx.root)))
    svc = set(services(target))
    plans: list[Plan] = []

    def pre() -> None:
        plans.append(make_plan(ctx, target, sources))
        preflight(ctx, plans[0])

    step(ctx, target, frm, "preflight", svc, pre)
    p = plans[0]
    step(ctx, target, frm, "images", svc, lambda: ensure_images(ctx, target))
    step(ctx, target, frm, "plan", svc, lambda: show(ctx, p, frm) or [f"drain: {drain_need(p)[1]}"])
    if plan_only:
        ctx.say("deploy: PLAN=1: stopped before any change")
        return EXIT_OK
    dumped: dict[str, Any] = {}
    step(ctx, target, frm, "backup", svc, lambda: migration_dumps(ctx, p, dumped), extra=dumped)
    step(ctx, target, frm, "drain", svc, lambda: drain(ctx, p, frm))
    try:
        step(ctx, target, frm, "ddl", svc, lambda: ddl(ctx, p))
    except Exception:  # nothing past the one-shots moved: the DAGs run again (a kill or an interrupt: the rerun's job)
        if past_ddl:  # review R8: the pointers may name the target already, so its DAG code would run on the old Trino
            ctx.say("deploy: the DAGs deploy paused stay paused: an earlier attempt went past the one-shots, so the "
                    f"pointers may already name a newer release ({ctx.root / DRAIN_STATE}); a deploy or rollback "
                    "that reaches done unpauses them")
        else:
            say_all(ctx, resume(ctx, good))
        raise
    try:
        converge(ctx, p, frm)
    except Exception as e:  # any failure from step 5 on rolls back (an interrupt does not: rerun or make rollback)
        ctx.say(f"deploy: {rid} failed after the views began to move: {e}")
        if good is None:  # between two releases the DAGs deploy paused stay paused (DRAIN_STATE)
            ctx.say("deploy: FAILED on a first deploy: there is no previous release to go back to; the pointers name "
                    f"{rid}. Fix the cause and deploy again (docs/runbooks/roll-back-a-release.md)")
            return EXIT_ROLLBACK_FAILED
        return EXIT_FAILED if rollback_to(ctx, good, [target, *(s for s in sources[1:] if s)], rid) else EXIT_ROLLBACK_FAILED
    ctx.say(f"deploy: {rid} is live and verified")
    say_all(ctx, resume(ctx, target))
    return left_paused(ctx, rid)


def say_all(ctx: Ctx, lines: list[str]) -> None:
    for line in lines:
        ctx.say(f"  {line}")


def rollback_to(ctx: Ctx, good: Release, sources: list[Release], frm: str) -> bool:
    ctx.say(f"deploy: rolling back to {good.id}")
    # the forward deploy's faults are spent; a rollback step is broken only when named (kill:rollback-<step>)
    ctx.faults = {f for f in ctx.faults if f.startswith("kill:rollback-")}
    try:
        p = make_plan(ctx, good, list(sources))
        show(ctx, p, frm)
        ensure_images(ctx, good)
        down = not trino_answers(ctx)
        if down:
            ctx.say("deploy: Trino does not answer: the pointers move and the services are recreated first, then the views")
        converge(ctx, p, frm, prefix="rollback-", trino_down=down)
    except Exception as e:
        ctx.say(f"deploy: ROLLBACK FAILED: {e}. The platform is between {frm} and {good.id}: page the owner and "
                "follow docs/runbooks/roll-back-a-release.md")
        return False
    ctx.say(f"deploy: rolled back; {good.id} is live and verified")
    say_all(ctx, resume(ctx, good))  # a drained deploy's DAGs, or a dead one's (DRAIN_STATE)
    return True


def rollback(ctx: Ctx) -> int:
    goods, since = standing(history(ctx.root))
    if not goods:
        raise Refused("no good release in the deploy log to roll back to")
    if since:  # an unfinished attempt: an interrupted rollback is resumed, an interrupted deploy undone
        newest = [r for r in history(ctx.root) if r["step"] not in UNCHANGING][-1]
        target = newest["release"] if newest["step"].startswith("rollback-") else goods[-1]
        sources = since
    else:
        target = next((g for g in reversed(goods) if g != goods[-1]), "")
        sources = [goods[-1]]
        if not target:
            raise Refused(f"{goods[-1]} is the only good release in the deploy log")
    return left_paused(ctx, target) if rollback_to(ctx, open_release(ctx, target), [open_release(ctx, s) for s in sources if s != target],
                                                   goods[-1]) else EXIT_ROLLBACK_FAILED


def verify_live(ctx: Ctx) -> int:
    good, _ = resolve(ctx)
    if good is None:
        raise Refused("no release is deployed under this root")
    goods, _ = standing(history(ctx.root))
    before = next((g for g in reversed(goods) if g != good.id), None)
    previous = model.canary_user(open_release(ctx, before).manifest.set_sha256) if before else None
    for line in [*verify(ctx, good, previous), *identity(ctx)]:  # identity.sh only here: it writes a probe line
        ctx.say(f"  {line}")
    ctx.say(f"release-verify: {good.id} everywhere")
    return EXIT_OK


def start(ctx: Ctx) -> int:
    """`make start`: the good release's default set brought back on its kept volumes, every image pinned to its
    manifest, with deploy's own compose invocation: after `make down`, or whenever a service's container is
    gone. Each default service with no container, a long-running one not running, or a one-shot that did not
    exit 0, is started (`--no-recreate`: a running container is never touched, so a capture or a stateful
    service keeps running, and a one-shot that ran is not run again), the release's networks made as
    deploy makes them (k2-egress, which no service compose starts uses), then each waited healthy, or exited
    0 for a one-shot. Nothing moves: no pointer, no DDL, no deploy record. A bare `docker compose up -d` would
    start the checkout's image tags instead (fresh install, 2026-12-02). Refused, before anything starts,
    without a good release, while an attempt since it is unfinished, when a pointer names another release, or
    when a default service has no pinned image."""
    good, since = resolve(ctx)
    if good is None:
        raise Refused(f"no good release under {ctx.root}: a fresh clone follows docs/runbooks/fresh-install.md")
    if since:
        raise Refused(f"an attempt since {good.id} did not finish ({', '.join(since)}): make rollback, or deploy again")
    named = {p: os.readlink(ctx.root / "pointers" / p).removeprefix("../") if (ctx.root / "pointers" / p).is_symlink() else None
             for p in POINTERS}
    if wrong := {p: r for p, r in named.items() if r != good.id}:
        raise Refused(f"pointers {wrong} do not name the good release {good.id}: make release-verify says where they stand")
    svc = services(good)
    default = [s for s, spec in svc.items() if not spec.get("profiles")]
    if unpinned := sorted(s for s in default if s not in good.manifest.images):
        raise Refused(f"{', '.join(unpinned)}: in {good.id}'s default set with no image pinned in its manifest")
    state: dict[str, dict[str, Any]] = {}
    for c in containers(ctx):  # newest first: a service's newest container is the one that counts
        state.setdefault(c["Config"]["Labels"].get("com.docker.compose.service"), c["State"])

    def oneshot(s: str) -> bool:
        return str(svc[s].get("restart", "no")) == "no"

    def needed(s: str) -> bool:  # no container; a long-running one not running; a one-shot that failed
        st = state.get(s)
        return st is None or (not st["Running"] and (not oneshot(s) or st["ExitCode"] != 0))

    todo = sorted(s for s in default if needed(s))
    if not todo:
        ctx.say(f"start: every service of {good.id}'s default set runs or has run; nothing started")
        return EXIT_OK
    ensure_images(ctx, good)
    for line in ensure_networks(ctx, good):
        ctx.say(f"  {line}")
    run(*compose(ctx, good, "up", "-d", "--no-build", "--pull", "never", "--no-recreate", *todo), env=compose_env(ctx))
    for s in todo:
        ctx.say(f"  {s} {'exited 0' if oneshot(s) else 'healthy'} in {wait_service(ctx, s, oneshot(s)):.1f} s")
    ctx.say(f"start: {good.id}: {len(todo)} service(s) started on its pinned images; next, make health and make release-verify")
    return EXIT_OK


def site(ctx: Ctx) -> int:
    """`make site`: both sites for the live release, the catalog's facts required (--strict)."""
    good, _ = resolve(ctx)
    if good is None:
        raise Refused("no release is deployed under this root")
    for line in sites(ctx, good, strict=True):
        ctx.say(f"  {line}")
    ctx.say(f"site: {good.id}")
    return EXIT_OK


def status(ctx: Ctx) -> int:
    goods, since = standing(history(ctx.root))
    say = ctx.say
    say(f"releases root {ctx.root}; good release {goods[-1] if goods else 'none'}"
        + (f"; UNFINISHED attempt since it: {', '.join(since)}" if since else ""))
    for p in POINTERS:
        link = ctx.root / "pointers" / p
        say(f"  pointer {p} -> {os.readlink(link) if link.is_symlink() else 'none'} (as the host sees it)")
    db = ctx.secrets / PASSWORD_DB
    canaries = [x.split(":", 1)[0] for x in db.read_text().splitlines() if x.startswith("k2_release_")] if db.exists() else []
    say(f"  canary lines in {PASSWORD_DB}: {', '.join(canaries) or 'none'}")
    drained = json.loads((ctx.root / DRAIN_STATE).read_text()) if (ctx.root / DRAIN_STATE).exists() else {}
    say(f"  DAGs a deploy paused and has not yet unpaused: {', '.join(drained.get('paused', [])) or 'none'}"
        + (f" (left paused at {drained['at']}: {drained['why']}; unpause each after checking its holds: {UNPAUSE})"
           if drained.get("why") else ""))
    kept = sorted(p.name for p in ctx.root.iterdir() if p.is_dir() and p.name.startswith("v")) if ctx.root.is_dir() else []
    say(f"  releases kept: {', '.join(kept) or 'none'}")
    if goods:  # a deploy's rollback target, as its preflight checks it (review R1 H3)
        good = open_release(ctx, goods[-1])
        gone = missing_images(good)
        say(f"  rollback images of {good.id}: " + (f"MISSING {', '.join(f'{s} {r}' for s, r in gone)}; {IMAGE_FIX}" if gone
                                                   else f"all {len(good.manifest.images)} on this host"))
    for r in history(ctx.root)[-12:]:
        say(f"  {r['at']} {r['release']} {r['step']} {r['outcome']} (from {r['from']}, by {r['operator']})")
    return EXIT_OK


# --- make release ------------------------------------------------------------------------

LOCAL = re.compile(r"^(k2-airflow|k2-capture|k2-spark-iceberg|tools|fetch|dbt-runner|k2-api)$")


def registry_ref(image: str) -> str:
    """repo@sha256:<digest> for a registry image, pulled first when the host lacks it."""
    if "@sha256:" in image:
        return image
    if "$" in image:
        raise Refused(f"{image}: an image named through a variable cannot be pinned")
    if image_id(image) is None:
        run("docker", "pull", "-q", image)
    repo = image.rsplit(":", 1)[0] if ":" in image.rsplit("/", 1)[-1] else image
    digests = json.loads(run("docker", "image", "inspect", "--format", "{{json .RepoDigests}}", image).stdout) or []
    short = repo.removeprefix("docker.io/").removeprefix("library/")
    match = [d for d in digests if d.split("@")[0].removeprefix("docker.io/").removeprefix("library/") == short]
    if not match:
        raise Refused(f"{image}: no registry digest on this host (a local image under a registry's name?)")
    return match[0]


def held_ref(iid: str, image: str, local: str) -> str:
    """The ref of a running container's image: a local build as <name>:<id12>, tagged here; a registry
    image by the digest the host recorded for its repository."""
    if LOCAL.match(local):
        ref = f"{local}:{iid.removeprefix('sha256:')[:12]}"
        run("docker", "tag", iid, ref)
        return ref
    name = image.split("@")[0]  # the digest off first: a ref may carry a tag and a digest (<repo>:<tag>@sha256:...)
    repo = name.rsplit(":", 1)[0] if ":" in name.rsplit("/", 1)[-1] else name
    short = repo.removeprefix("docker.io/").removeprefix("library/")
    digests = json.loads(run("docker", "image", "inspect", "--format", "{{json .RepoDigests}}", iid).stdout) or []
    match = [d for d in digests if d.split("@")[0].removeprefix("docker.io/").removeprefix("library/") == short]
    if not match:
        raise Refused(f"{image}: the running image {iid[:19]} has no registry digest for {repo} on this host")
    return match[0]


def build_images(ctx: Ctx, tree: Path, compose_doc: dict[str, Any]) -> dict[str, str]:
    """Every service's image ref: a registry image by digest; a local build built from the tag's tree,
    without touching the tag compose gives it, and tagged <name>:<image id 12>."""
    refs: dict[str, str] = {}
    built: dict[str, str] = {}  # compose image name -> ref
    svcs = compose_doc.get("services") or {}
    running = {c["Config"]["Labels"].get("com.docker.compose.service"): c for c in containers(ctx) if c["State"]["Running"]}
    for name, spec in sorted(svcs.items(), key=lambda kv: "build" not in kv[1]):  # builders first
        image = str(spec.get("image") or "")
        local = image.split(":")[0]
        if not k2release.recreatable(name) and name in running:
            # Deploy never recreates it (A1), so the release names the image it runs, not a new build
            # or tag: a capture keeps running through a cutover, and a change to one is its own operation.
            refs[name] = held_ref(running[name]["Image"], image, local)
            ctx.say(f"release: {name} keeps the image it runs, {refs[name]}: deploy never recreates it")
            if "build" not in spec and not LOCAL.match(local) and (tagged := registry_ref(image)) != refs[name]:
                ctx.say(f"release: WARNING {name}: the tag names {tagged}, not what runs; moving it is its own "
                        f"operation: IMAGES=<file naming it>, then ALLOW_STATEFUL={name}")
            continue
        if "build" in spec:
            if not LOCAL.match(local):
                raise Refused(f"{name}: a local build must be named one of {LOCAL.pattern} (manifest.schema.json)")
            if image not in built:
                b = spec["build"] if isinstance(spec["build"], dict) else {"context": spec["build"]}
                context = tree / b.get("context", ".")
                args = b.get("args") or {}
                args = dict(a.split("=", 1) for a in args) if isinstance(args, list) else args
                # Reproducible: no provenance attestation (it records the build's time and paths), every
                # timestamp in the image at SOURCE_DATE_EPOCH, and the tree's at 0 (compile_release), so one
                # tree builds one image id and a release that changes no image recreates no service.
                # Tagged while built: the containerd image store keeps no untagged build output.
                cmd = ["docker", "build", "-q", "--provenance=false", "--build-arg", "SOURCE_DATE_EPOCH=0",
                       "-t", f"{local}:k2-release-build", "-f", str(context / b.get("dockerfile", "Dockerfile")),
                       *[x for k, v in args.items() for x in ("--build-arg", f"{k}={v}")],
                       *(["--target", b["target"]] if b.get("target") else []), str(context)]
                ctx.say(f"release: building {local} for {name} from the tag")
                run(*cmd)
                iid = (image_id(f"{local}:k2-release-build") or "").removeprefix("sha256:")
                built[image] = f"{local}:{iid[:12]}"
                run("docker", "tag", f"{local}:k2-release-build", built[image])
                run("docker", "rmi", f"{local}:k2-release-build")  # the tag only; the image keeps its id tag
            refs[name] = built[image]
        elif image in built:
            refs[name] = built[image]
        elif LOCAL.match(local):
            raise Refused(f"{name}: image {image} is a local name no service of the tag builds")
        elif image:
            refs[name] = registry_ref(image)
    return refs


# make release's three one-shots (B1-C3; I-4, docs/development/phase-001-interfaces.md, "Lineage"): the tag's
# tools image writes the set's dbt project, the tag's dbt-runner image parses it into dbt's manifest, and tools
# compiles the set with the manifest's model edges. Each has no network, runs as the host user and hands the next
# its output on stdin, so the git directory (read-only) and, last, the releases root are all that is mounted:
# Docker Desktop shares the home directory, not /tmp, and no service but tools writes the root (ADR-058 part 2).
# Only `k2gen release` without --dbt-manifest (scripts/verify/ci-validate.sh, spine-e2e's offline release
# stage) compiles a catalog that says modelEdges notCompiled; every release make release seals passed it.
DBT_TREE = 'k2gen docset --tag "$1" --repo /repo.git --out /tmp/set >&2 && k2gen dbt-tree --set /tmp/set --out /tmp/dbt >&2 && tar -C /tmp/dbt -cf - .'
DBT_PARSE = ("mkdir /tmp/dbt && tar -x -C /tmp/dbt && dbt parse --project-dir /tmp/dbt --profiles-dir /opt/k2/dbt "
             "--target-path /tmp/target --log-path /tmp/logs --no-partial-parse >&2 && cat /tmp/target/manifest.json")
COMPILE = ('printf %s "$K2_IMAGES" > /tmp/images.json && cat > /tmp/manifest.json && '
           'k2gen docset --tag "$1" --repo /repo.git --out /tmp/set && k2gen release --set /tmp/set --previous "$2" '
           '--images /tmp/images.json --out /k2/releases --dbt-manifest /tmp/manifest.json')
# dbt parse renders dbt/profiles.yml, which names a host and a password, and connects to nothing: `k2-dbt docs`'s
# placeholders (docker/dbt-runner/k2_dbt.py docs_env), a host that never resolves, and its confinement (sites).
PARSE_FLAGS = ("--read-only", "--tmpfs", "/tmp:rw,noexec,nosuid,size=64m", "--cap-drop", "ALL", "--security-opt",
               "no-new-privileges:true", "--pids-limit", "256", "--cpus", "0.5", "--memory", "768m",
               "-e", "K2_TRINO_HOST=trino.invalid", "-e", "DBT_ENV_SECRET_K2_TRINO_PASSWORD=unused",
               "-e", "DBT_SEND_ANONYMOUS_USAGE_STATS=false", "-e", "DBT_USE_COLORS=false", "-e", "LANG=C.UTF-8")


def compile_step(image: str, script: str, *args: str, flags: tuple[str, ...] = (), data: bytes = b"") -> subprocess.CompletedProcess[bytes]:
    """One of make release's one-shots: `script` run by sh in `image` with `args`, `data` on its stdin."""
    return subprocess.run(["docker", "run", "--rm", "-i", "--network", "none", "--user", f"{os.getuid()}:{os.getgid()}",
                           *flags, image, "sh", "-c", script, "sh", *args], input=data, capture_output=True)


def step_tail(done: subprocess.CompletedProcess[bytes], n: int = 6) -> str:
    return " | ".join(done.stderr.decode(errors="replace").strip().splitlines()[-n:])


def dbt_manifest(tag: str, refs: dict[str, str], repo: tuple[str, ...]) -> bytes:
    """dbt's manifest of the tag's dbt project, parsed in the tag's dbt-runner image (built from the tag's tree by
    build_images, as every local image is, or named by IMAGES=), which mounts nothing; any failure refuses."""
    tree = compile_step(refs["tools"], DBT_TREE, tag, flags=repo)
    if tree.returncode:
        raise Refused(f"{tag}: the tools image could not write its dbt project (k2gen docset, dbt-tree): {step_tail(tree)}")
    parsed = compile_step(refs["dbt-runner"], DBT_PARSE, flags=PARSE_FLAGS, data=tree.stdout)
    if parsed.returncode:
        raise Refused(f"{tag}: dbt parse in {refs['dbt-runner']} exited {parsed.returncode}: {step_tail(parsed)}; nothing compiled")
    try:
        manifest = json.loads(parsed.stdout)
    except ValueError:
        manifest = None
    if not isinstance(manifest, dict) or not isinstance(manifest.get("parent_map"), dict):
        raise Refused(f"{tag}: dbt parse in {refs['dbt-runner']} gave no manifest with a parent_map; nothing compiled")
    return parsed.stdout


def compile_release(ctx: Ctx, tag: str, images: Path | None) -> str:
    if run("git", "-C", str(ctx.home), "cat-file", "-t", f"refs/tags/{tag}", check=False).stdout.strip() != "tag":
        raise Refused(f"{tag}: not an annotated tag in {ctx.home}")
    tree = ctx.tmp / "tree"
    tree.mkdir()
    archive = subprocess.run(["git", "-C", str(ctx.home), "archive", "--format=tar", f"refs/tags/{tag}"], capture_output=True, check=True)
    subprocess.run(["tar", "-x", "-C", str(tree)], input=archive.stdout, check=True)
    for path in [tree, *tree.rglob("*")]:  # git archive stamps each tag's commit time: one content, one time
        os.utime(path, (0, 0), follow_symlinks=False)
    doc = yaml.safe_load((tree / model.COMPOSE).read_bytes()) or {}
    refs = json.loads(images.read_text()) if images else build_images(ctx, tree, doc)
    if "tools" not in refs:
        raise Refused("the tag's compose has no tools service, which compiles and deploys a release")
    if "dbt-runner" not in refs:
        raise Refused("the tag's compose has no dbt-runner service" + (f" (or {images} names none)" if images else "")
                      + ", whose image parses the release's dbt project for the catalog's model edges (I-4)")
    good, _ = resolve(ctx)
    gitdir = Path(run("git", "-C", str(ctx.home), "rev-parse", "--path-format=absolute", "--git-common-dir").stdout.strip())
    repo = ("-v", f"{gitdir}:/repo.git:ro")
    manifest = dbt_manifest(tag, refs, repo)
    ctx.root.mkdir(parents=True, exist_ok=True)  # created once, here, by the host user: never by docker as root
    done = compile_step(refs["tools"], COMPILE, tag, f"{model.RELEASES_MOUNT}/{good.id}" if good else "none",
                        flags=(*repo, "-v", f"{ctx.root}:{model.RELEASES_MOUNT}", "-e", f"K2_IMAGES={json.dumps(refs)}"),
                        data=manifest)
    stderr = done.stderr.decode(errors="replace")
    if done.returncode:  # the checks library's findings come first on stderr: name them, not the traceback
        found = [x for x in stderr.splitlines() if x.startswith(("error ", "warning "))]
        raise Refused(f"{tag} does not compile: " + ("; ".join(found) or step_tail(done)))
    for line in stderr.strip().splitlines():
        ctx.say(f"  {line}")
    rid = done.stdout.decode().strip().splitlines()[-1]
    # Docker Desktop keeps a chmod made in a container in its own metadata, so the host still sees the
    # tree writable: seal it here as well, the compiler's way, then check it as a deploy will.
    k2release._seal(ctx.root / rid)
    open_release(ctx, rid)  # sealed, and every file as its manifest says, seen from the host
    ctx.say(f"release: {rid} (needs against {good.id if good else 'nothing: a first release'})")
    print(rid)
    return rid


MEANING = {EXIT_OK: "done", EXIT_FAILED: "failed; back on the previous release, or nothing to undo",
           EXIT_REFUSED: "refused before any change", EXIT_ROLLBACK_FAILED: "the rollback failed too: page the owner",
           EXIT_PAUSED: "live and verified, but DAGs left paused (named on the line above and by make release-status): "
                        "unpause each after checking its holds"}


def main(argv: list[str] | None = None) -> int:
    """The exit code, also printed as the last line: make reports any failed recipe as its own 2."""
    code = _main(argv)
    print(f"deploy: exit {code}: {MEANING[code]}", file=sys.stderr)
    return code


def _main(argv: list[str] | None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("release")
    r.add_argument("--tag", required=True)
    r.add_argument("--images", type=Path)
    d = sub.add_parser("deploy")
    d.add_argument("release")
    d.add_argument("--plan", action="store_true")
    d.add_argument("--allow-stateful", default="")
    sub.add_parser("verify")
    sub.add_parser("site")
    sub.add_parser("start")
    rb = sub.add_parser("rollback")
    rb.add_argument("--allow-stateful", default="")
    sub.add_parser("status")
    df = sub.add_parser("diff")
    df.add_argument("release")
    df.add_argument("--from", dest="frm", default="")
    al = sub.add_parser("access-live")  # make access-verify LIVE=1
    al.add_argument("release")
    al.add_argument("--out", required=True, type=Path)
    args = ap.parse_args(argv)
    with tempfile.TemporaryDirectory(prefix="k2-deploy-") as tmp:
        ctx = ctx_from_env(Path(tmp))
        ctx.say = lambda line: print(line, file=sys.stderr, flush=True)
        try:
            if not ctx.project:
                raise Refused("K2_COMPOSE_PROJECT is set but empty: set it to the project the running containers carry "
                              "(docker inspect k2-trino --format '{{index .Config.Labels \"com.docker.compose.project\"}}'), "
                              "or unset it for this checkout directory's name")
            if args.cmd == "status":
                return status(ctx)
            if args.cmd == "diff":
                frm = args.frm or (resolve(ctx)[0] or open_release(ctx, args.release)).id
                print(k2diff.diff(ctx.root / frm, ctx.root / args.release))
                return EXIT_OK
            if args.cmd == "access-live":  # no lock: a deploy's verify runs it too
                done = access_live(ctx, open_release(ctx, args.release), args.out)
                sys.stdout.write(done.stdout)
                sys.stderr.write(done.stderr)
                return done.returncode
            with lock(ctx.root):
                if args.cmd == "release":
                    compile_release(ctx, args.tag, args.images)
                    return EXIT_OK
                if args.cmd == "verify":
                    return verify_live(ctx)
                if args.cmd == "site":
                    return site(ctx)
                if args.cmd == "start":
                    return start(ctx)
                if args.cmd in ("deploy", "rollback"):
                    ctx.allow_stateful = {s for s in args.allow_stateful.split(",") if s}
                if args.cmd == "rollback":
                    return rollback(ctx)
                rid = args.release
                if not (ctx.root / rid).is_dir():  # a tag: compile it first, as `make release` would
                    with tempfile.TemporaryDirectory(prefix="k2-release-") as rtmp:
                        rid = compile_release(dataclasses.replace(ctx, tmp=Path(rtmp)), rid, None)
                return deploy(ctx, rid, args.plan)
        except Refused as e:
            ctx.say(f"deploy: REFUSED: {e}")
            return EXIT_REFUSED
        except Failed as e:
            ctx.say(f"deploy: FAILED: {e}")
            return EXIT_FAILED
        except Exception as e:  # before step 5 nothing needs undoing; from it on, deploy() has rolled back
            ctx.say(f"deploy: FAILED: {type(e).__name__}: {e}")
            return EXIT_FAILED


if __name__ == "__main__":
    sys.exit(main())
