"""scripts/demo.py (I-8): `make demo`'s four moments, `make demo-baseline` and `make demo-reset` against fakes. The releases are the files the script
reads (manifest, catalog index and documents), under a scratch releases root with its pointers; every
command it runs (make, bash, docker) goes through one runner, replaced here by a fake that logs it and
answers as the stack would; Trino is deploy.sql and k2-api is demo.fetch, both replaced in process, and
so are the parts of scripts/deploy.py the reset reaches the stack through: its container lookup, its
Airflow command path, its sealed-release reader and its tools one-shot (which here runs the record's
write itself, its container path mapped to the scratch root). Every step is logged in one timeline, so
a test asserts order: no deploy before the last drop.

The script imports scripts/deploy.py, which needs k2gen and bcrypt, so the module reruns itself in
platform/k2gen's locked environment as tests/test_deploy.py does.
"""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parent.parent

try:
    import bcrypt  # noqa: F401
    import k2gen  # noqa: F401
except ImportError:
    if os.environ.get("K2_DEMO_TESTS_INNER"):  # the rerun itself lacks them: fail, never recurse
        raise

    def test_demo_cases_in_the_k2gen_environment() -> None:
        p = subprocess.run(["uv", "run", "--project", "platform/k2gen", "--locked", "-q", "--with", "bcrypt==5.0.0",
                            "python", "-m", "pytest", "-q", "-p", "no:cacheprovider", str(Path(__file__).relative_to(ROOT))],
                           cwd=ROOT, capture_output=True, text=True, env={**os.environ, "K2_DEMO_TESTS_INNER": "1"})
        assert p.returncode == 0, p.stdout[-8000:] + p.stderr[-2000:]
else:
    spec = importlib.util.spec_from_file_location("demo", ROOT / "scripts/demo.py")
    assert spec and spec.loader
    demo = importlib.util.module_from_spec(spec)
    sys.modules["demo"] = demo
    spec.loader.exec_module(demo)
    deploy = demo.deploy

    BASE, LIVE = "v9.0.0-t.1-aaaaaaaaaaaa", "v9.0.0-t.2-bbbbbbbbbbbb"
    PRODUCTS = ["fx-reference.ecb-fx-rates", "governance.access-canary", "market-analytics.candles-eur"]
    NEW = "macro-economy.world-population"
    BASELINE_FILE = "demo-baseline"
    VARIABLES = ("LIVE", "OUT", "TARGET", "DRY_RUN", "RELEASE", "PRINCIPAL", "FORCE", "K2_MINIO_CONTAINER", "K2_PG_CONTAINER",
                 "K2_COMPOSE_PROJECT", "K2_BACKUP_RELEASE")
    STALE = ("dbt_world_population", "pub_world_population")  # NEW's builder and publisher, which no checkout here declares
    FETCH_IMAGE = "fetch:0123456789ab"
    SECRET_NOTE = "a-masked-note-never-printed"
    CANARY_COLUMNS = [["id", "integer"], ["region", "varchar"], ["note", "varchar"], ["event_ts", "timestamp(6) with time zone"]]
    CANARY_ROWS = [[2, "north", SECRET_NOTE, "2026-11-30 01:00:00.000000 UTC"], [1, "north", None, "2026-11-29 01:00:00.000000 UTC"]]
    LINEAGE_NODES = [{"id": f"{d}.x.t", "domain": d} for d in ("fx-reference", "market-analytics", "reference-data", "market-capture")]

    def release(root: Path, rid: str, ids: list[str]) -> None:
        d = root / rid
        (d / "compiled/catalog/products").mkdir(parents=True)
        (d / "manifest.json").write_text(json.dumps({"products": [{"id": i, "status": "active"} for i in ids]}))
        (d / "compiled/catalog/index.json").write_text(json.dumps({"products": [{"id": i} for i in ids]}))
        for i in ids:
            outputs = [{"relation": "governance.access_canary.events", "contractId": f"{i}.events",
                        "columns": [{"name": c, "primaryKey": c == "id"} for c, _ in CANARY_COLUMNS]}] if i == demo.CANARY else []
            (d / f"compiled/catalog/products/{i}.json").write_text(json.dumps({"outputs": outputs}))

    def point(root: Path, rid: str) -> None:
        (root / "pointers").mkdir(exist_ok=True)
        for p in deploy.POINTERS:
            link = root / "pointers" / p
            if link.is_symlink():
                link.unlink()
            link.symlink_to(f"../{rid}")

    class Stack:
        """The fakes and what was asked of them, in order."""

        def __init__(self, tmp: Path) -> None:
            self.root, self.secrets, self.home = tmp / "releases", tmp / "secrets", tmp / "repo"
            for d in (self.root, self.home, tmp / "work"):
                d.mkdir()
            self.ctx = deploy.Ctx(root=self.root, secrets=self.secrets, home=self.home, project="k2", trino="https://localhost:8443",
                                  operator="op", faults=set(), tmp=tmp / "work")
            for f, text in (("principals/svc.catalog.password", "pw-catalog"), ("principals/p.canary-full.password", "pw-canary"),
                            ("api-keys/p.canary-full.key", "k2_canary_key"), ("tls/ca.pem", "ca")):
                (self.secrets / f).parent.mkdir(parents=True, exist_ok=True)
                (self.secrets / f).write_text(text + "\n")
            release(self.root, BASE, PRODUCTS)
            release(self.root, LIVE, PRODUCTS)
            point(self.root, LIVE)
            self.log: list[Any] = []
            self.rest_rows = [dict(zip([c for c, _ in CANARY_COLUMNS], r)) for r in CANARY_ROWS]
            for r in self.rest_rows:  # k2-api's forms: a zoned time ISO 8601 in UTC
                r["event_ts"] = r["event_ts"].replace(" ", "T", 1).replace(".000000 UTC", "+00:00")
            self.audited: dict[str, list[Any]] = {}
            self.suite = [{"row": {"principal": p, "table": "governance.access_canary.events"}, "verdict": "PASS"}
                          for p in ("p.canary-full", "p.canary-delayed", "p.canary-scoped")]
            self.suite += [{"row": {"principal": "p.canary-full", "table": "governance.access_canary__base.events", "denied": True},
                            "verdict": "PASS"},
                           {"row": {"principal": "svc.platform", "table": "k2.ecb_fx_rates.landing_files"}, "verdict": "FAIL"}]
            self.chaos = {n: (0, f"{n}: 3 PASS, 0 FAIL in 100 s") for n in demo.CHAOS}
            self.lineage: tuple[int, Any] = (200, {"nodes": LINEAGE_NODES})
            self.pages: dict[str, int] = {}

            # the reset's
            self.names = {"minio": "k2-minio", "prefect-db": "k2-prefect-db", "airflow-scheduler": "k2-airflow-scheduler"}
            self.runs: list[list[Any]] = []  # each answer to `dags list-runs --state running`, in turn
            self.made: dict[tuple[str, str], tuple[int, str]] = {}  # (target, its variable) -> (exit, stderr)
            self.verify_lines = "catalog drift check clean (0 differences)\n"
            self.verify_rc = 0
            self.volumes = {"k2_k2-spool"}
            self.slept = 0
            # what the reset has changed, so a rerun meets it: drop.sh's absent lines, backup-lake.sh's refusal of
            # a set naming a dropped restore table, deploy's STALE refusal and its pointers, Airflow's DagNotFound
            self.dropped: set[str] = set()
            self.removed: set[str] = set()
            self.deploys: list[str] = []
            self.deleted: set[str] = set()
            self.airflow_fail = ""
            self.spool_rc = 0

        def make(self, argv: tuple[str, ...], target: str, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
            """`make <target>` as the stack answers it, given what the reset has changed so far."""
            what = env.get("TARGET") or env.get("RELEASE") or env.get("PRINCIPAL") or ""
            if (target, what) in self.made:
                rc, err = self.made[(target, what)]
                return subprocess.CompletedProcess(argv, rc, f"{target}: ok\n", err)
            if target == "release-verify":
                return subprocess.CompletedProcess(argv, self.verify_rc, "", self.verify_lines)
            if target == "drop" and what in self.dropped:  # resolved before any backup: gone already
                where = (f"MinIO holds no object under s3://k2-landing/{what.removeprefix('landing:')}/" if what.startswith("landing:")
                         else f"the catalog has no namespace {what}")
                return subprocess.CompletedProcess(argv, 2, "", f"drop: FAIL: {where}\n")
            if target in ("backup", "drop") and (env.get("K2_BACKUP_RELEASE") or demo.live_release(self.root)) != BASE \
                    and "k2.world_population" in self.dropped:  # the live set names NEW's restore tables (backup_lake.locate)
                fail = "backup-lake: FAIL: k2.world_population.landing_files: the catalog did not answer GET /x (HTTPError)\n"
                return subprocess.CompletedProcess(argv, 2, "", fail + ("drop: FAIL: the backup did not complete\n" if target == "drop" else ""))
            if target == "drop":
                self.dropped.add(what)
            if target == "principal-remove":
                self.removed.add(what)
            if target == "deploy":
                declared = (self.home / "contracts/macro-economy/world-population/product.odps.yaml").is_file()
                if stale := [p for p in STALE if p not in self.removed and not declared]:
                    return subprocess.CompletedProcess(argv, 2, "", f"deploy: REFUSED: make principals-status exit 1: STALE {stale[0]}\n")
                with open(self.root / deploy.model.DEPLOY_LOG, "a") as f:
                    f.write(json.dumps({"release": what, "step": "done", "outcome": "ok", "from": demo.live_release(self.root)}) + "\n")
                point(self.root, what)
                self.deploys.append(what)
            return subprocess.CompletedProcess(argv, 0, f"{target}: ok\n", "")

        def sh(self, *argv: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
            env = env or {}
            self.log.append(("sh", list(argv), {k: v for k, v in env.items() if k in VARIABLES and v}))
            if argv[:1] == ("make",) and "access-verify" in argv:
                Path(env["OUT"]).write_text(json.dumps({"rows": self.suite}))
                return subprocess.CompletedProcess(argv, 1, "", "access-verify: 1 FAIL\n")
            if argv[:1] == ("make",):
                return self.make(argv, argv[4], env)
            if argv[:3] == ("docker", "volume", "inspect"):
                return subprocess.CompletedProcess(argv, 0 if argv[3] in self.volumes else 1, "", "")
            if argv[:2] == ("docker", "run"):
                return subprocess.CompletedProcess(argv, self.spool_rc, "", "docker: an error\n" if self.spool_rc else "")
            if argv[:1] == ("bash",) and "/scripts/chaos/" in argv[1]:
                name = Path(argv[1]).stem
                rc, line = self.chaos[name]
                return subprocess.CompletedProcess(argv, rc, f"{name}: 1 PASS ...\n{line}\n", "")
            raise AssertionError(f"unexpected command {argv}")

        def sql(self, ctx: Any, user: str, statement: str) -> dict[str, Any]:
            self.log.append(("sql", user, statement))
            if user == "svc.catalog" and statement != "SHOW CATALOGS":
                pid = statement.split('"product_id" = \'')[1].split("'")[0]
                row = self.audited.get(pid)
                return {"columns": [], "rows": [row] if row and ('"release_id" = ' not in statement or f"'{row[2]}'" in statement) else []}
            if statement == "SHOW CATALOGS":
                assert user == "svc.catalog", user
                return {"columns": [["Catalog", "varchar"]], "rows": [["fx_reference"], ["governance"], ["system"]]}
            assert user == "p.canary-full", user
            return {"columns": CANARY_COLUMNS, "rows": CANARY_ROWS}

        def container(self, ctx: Any, service: str) -> dict[str, Any] | None:
            if service not in self.names:
                return None
            return {"Id": f"id-{service}", "Name": "/" + self.names[service], "State": {"Running": True},
                    "Config": {"Labels": {"com.docker.compose.project": ctx.project, "com.docker.compose.service": service}}}

        def airflow(self, ctx: Any, cid: str, *argv: str) -> Any:
            self.log.append(("airflow", cid, list(argv)))
            if argv[:2] == ("dags", "list-runs"):
                return self.runs.pop(0) if self.runs else []
            if argv[:2] == ("tasks", "states-for-dag-run"):
                return [{"task_id": "build", "state": "running"}]
            if argv[:2] == ("dags", "delete"):
                if self.airflow_fail or argv[2] in self.deleted:  # deploy.run's Failed, the CLI's last lines in it
                    raise deploy.Failed(f"docker exec {cid} airflow dags delete {argv[2]} -y: exit 1: "
                                        + (self.airflow_fail or f"airflow.exceptions.DagNotFound: Dag id {argv[2]} not found"))
                self.deleted.add(argv[2])
            return None

        def open_release(self, ctx: Any, rid: str) -> Any:
            if not (ctx.root / rid / "manifest.json").is_file():
                raise deploy.Refused(f"{rid}: no release of that id under {ctx.root}")
            return type("Rel", (), {"id": rid, "root": ctx.root / rid})()

        def tools(self, ctx: Any, rel: Any, *argv: str, mounts: tuple[str, ...] = (), entry: str = "k2tools") -> str:
            self.log.append(("tools", rel.id, entry, list(argv)))
            assert entry == "python3" and argv[0] == "-c"
            subprocess.run([sys.executable, "-c", argv[1].replace(deploy.model.RELEASES_MOUNT, str(ctx.root)), *argv[2:]], check=True)
            return ""

        def fetch(self, path: str, key: str | None = None) -> tuple[int, Any]:
            self.log.append(("fetch", path, key))
            if path.startswith("/catalog/"):
                return self.pages.get(path, 200), None
            if path.startswith("/v1/lineage/"):
                return self.lineage
            if path.startswith("/v1/data/governance/access-canary/events"):
                return (200, {"rows": self.rest_rows}) if key == "k2_canary_key" else (401, None)
            raise AssertionError(path)

    @pytest.fixture
    def stack(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Stack:
        s = Stack(tmp_path)
        monkeypatch.setattr(demo, "sh", s.sh)
        monkeypatch.setattr(demo, "fetch", s.fetch)
        monkeypatch.setattr(deploy, "sql", s.sql)
        monkeypatch.setattr(deploy, "ctx_from_env", lambda tmp: s.ctx)
        for name in ("container", "airflow", "open_release", "tools"):
            monkeypatch.setattr(deploy, name, getattr(s, name))
        monkeypatch.setattr(demo.time, "sleep", lambda n: setattr(s, "slept", s.slept + n))
        return s

    def run(capsys: pytest.CaptureFixture[str], *argv: str) -> tuple[int, list[str], str]:
        code = demo.main(list(argv))
        out = capsys.readouterr()
        return code, out.out.splitlines(), out.err

    # ---- make demo ---------------------------------------------------------------------------

    def test_all_four_hold_with_no_baseline(stack: Stack, capsys: pytest.CaptureFixture[str]) -> None:
        code, lines, _ = run(capsys, "demo")
        assert code == 0, lines
        assert lines[0] == f"demo: release {LIVE}; no baseline recorded"
        assert lines[1] == "demo: (a) PASS no onboarded product yet"
        assert lines[2] == ("demo: (b) PASS governance.access-canary: page 200; 2 rows by SQL and 2 by REST as p.canary-full, "
                            "difference empty")
        assert lines[3] == "demo: (c) PASS 4 canary rows of the live access suite, 0 FAIL"  # svc.platform's FAIL is not the canary's
        assert lines[4] == ("demo: (d) PASS fx-bad-file: 3 PASS, 0 FAIL in 100 s; dbt-failing-test: 3 PASS, 0 FAIL in 100 s; "
                            "lineage candles-eur up: fx-reference, market-analytics, reference-data")
        assert lines[5].startswith("demo: PASS 4 of 4 moments in ") and len(lines) == 6
        chaos = [e[1] for e in stack.log if e[0] == "sh" and e[1][0] == "bash"]
        assert chaos == [["bash", f"{stack.home}/scripts/chaos/{n}.sh", f"{stack.root}/{LIVE}"] for n in demo.CHAOS]
        assert [e for e in stack.log if e[0] == "sh" and e[1][0] == "make"][0][1][-1] == "access-verify"

    def test_never_prints_a_row(stack: Stack, capsys: pytest.CaptureFixture[str]) -> None:
        code = demo.main(["demo"])
        out = capsys.readouterr()
        assert code == 0
        assert SECRET_NOTE not in out.out + out.err and "north" not in out.out + out.err

    def test_a_product_beyond_the_baseline_is_shown_by_its_run_under_the_live_release(stack: Stack, capsys: pytest.CaptureFixture[str]) -> None:
        (stack.root / BASELINE_FILE).write_text(json.dumps({"release": BASE, "onboarded": None}) + "\n")
        (stack.root / LIVE).rename(stack.root / "x")
        release(stack.root, LIVE, [*PRODUCTS, NEW])
        stack.audited[NEW] = ["world_population/manual__1", 41, LIVE]
        code, lines, _ = run(capsys, "demo")
        assert code == 0, lines
        assert lines[0] == f"demo: release {LIVE}; baseline {BASE}"
        assert lines[1] == (f"demo: (a) PASS {NEW}: run world_population/manual__1 audited snapshot 41 under {LIVE}; "
                            "/catalog/macro-economy/world-population/ 200")
        (asked,) = [e[2] for e in stack.log if e[0] == "sql" and e[1] == "svc.catalog"]
        assert f"\"release_id\" = '{LIVE}'" in asked and f"\"product_id\" = '{NEW}'" in asked

    @pytest.mark.parametrize("audited, page, says", [
        (None, 200, f"{NEW}: no audited run record under {LIVE}"),
        (["world_population/manual__1", 41, "v9.0.0-t.0-cccccccccccc"], 200, f"{NEW}: no audited run record under {LIVE}"),
        (["world_population/manual__1", 41, LIVE], 404, "/catalog/macro-economy/world-population/ 404"),
    ])
    def test_a_product_beyond_the_baseline_without_its_audited_run_or_page_fails(
            stack: Stack, capsys: pytest.CaptureFixture[str], audited: Any, page: int, says: str) -> None:
        (stack.root / BASELINE_FILE).write_text(json.dumps({"release": BASE, "onboarded": None}) + "\n")
        (stack.root / LIVE).rename(stack.root / "x")
        release(stack.root, LIVE, [*PRODUCTS, NEW])
        if audited:
            stack.audited[NEW] = audited
        stack.pages["/catalog/macro-economy/world-population/"] = page
        code, lines, _ = run(capsys, "demo")
        assert code == 1
        assert lines[1].startswith("demo: (a) FAIL ") and says in lines[1]
        assert lines[-1] == "demo: FAIL (a)"

    def test_with_nothing_beyond_the_baseline_the_onboarded_products_run_under_any_release(
            stack: Stack, capsys: pytest.CaptureFixture[str]) -> None:
        onboarded = "fx-reference.ecb-fx-rates"
        (stack.root / BASELINE_FILE).write_text(json.dumps({"release": LIVE, "onboarded": onboarded}) + "\n")
        stack.audited[onboarded] = ["ecb_fx_rates/scheduled__2", 7, BASE]
        code, lines, _ = run(capsys, "demo")
        assert code == 0, lines
        assert lines[1] == (f"demo: (a) PASS {onboarded}: run ecb_fx_rates/scheduled__2 audited snapshot 7 under {BASE}; "
                            "/catalog/fx-reference/ecb-fx-rates/ 200")
        (asked,) = [e[2] for e in stack.log if e[0] == "sql" and e[1] == "svc.catalog"]
        assert '"release_id" = ' not in asked

    def test_sql_and_rest_that_differ_fail_b(stack: Stack, capsys: pytest.CaptureFixture[str]) -> None:
        stack.rest_rows[0]["region"] = "south"
        code, lines, _ = run(capsys, "demo")
        assert code == 1
        assert lines[2].startswith("demo: (b) FAIL ") and "difference NOT empty" in lines[2]
        assert lines[-1] == "demo: FAIL (b)"

    @pytest.mark.parametrize("change", ["a canary row fails", "the delayed reader's row is skipped"])
    def test_c_needs_every_canary_row_and_both_readers(stack: Stack, capsys: pytest.CaptureFixture[str], change: str) -> None:
        stack.suite[3 if change == "a canary row fails" else 1]["verdict"] = "FAIL" if change == "a canary row fails" else "SKIP"
        code, lines, _ = run(capsys, "demo")
        assert code == 1
        assert lines[3].startswith("demo: (c) FAIL "), lines[3]
        assert lines[-1] == "demo: FAIL (c)"

    @pytest.mark.parametrize("change, says", [
        ("chaos", "fx-bad-file: 2 PASS, 1 FAIL in 90 s"),
        ("lineage", "missing reference-data"),
        ("route", "HTTP 404, missing fx-reference, market-analytics, reference-data"),
    ])
    def test_d_fails_on_a_chaos_script_or_the_lineage(stack: Stack, capsys: pytest.CaptureFixture[str], change: str, says: str) -> None:
        if change == "chaos":
            stack.chaos["fx-bad-file"] = (1, "fx-bad-file: 2 PASS, 1 FAIL in 90 s")
        elif change == "lineage":
            stack.lineage = (200, {"nodes": [n for n in LINEAGE_NODES if n["domain"] != "reference-data"]})
        else:
            stack.lineage = (404, None)
        code, lines, _ = run(capsys, "demo")
        assert code == 1
        assert lines[4].startswith("demo: (d) FAIL ") and says in lines[4]
        assert lines[-1] == "demo: FAIL (d)"

    def test_cannot_run_without_a_live_release(stack: Stack, capsys: pytest.CaptureFixture[str]) -> None:
        for p in (stack.root / "pointers").iterdir():
            p.unlink()
        code, lines, err = run(capsys, "demo")
        assert code == 2 and lines == []
        assert "no live release" in err and stack.log == []

    def test_cannot_run_without_a_file_it_needs_and_names_it_never_its_content(stack: Stack, capsys: pytest.CaptureFixture[str]) -> None:
        (stack.secrets / "api-keys/p.canary-full.key").unlink()
        code, lines, err = run(capsys, "demo")
        assert code == 2 and lines == []
        assert "api-keys/p.canary-full.key" in err and "pw-catalog" not in err and stack.log == []


    # ---- make demo-baseline -------------------------------------------------------------------

    def test_baseline_records_the_live_release_in_a_tools_one_shot(stack: Stack, capsys: pytest.CaptureFixture[str]) -> None:
        (stack.root / BASELINE_FILE).write_text('{"release": "an-earlier-one"}\n')
        code, lines, _ = run(capsys, "baseline", LIVE, "--onboarded", "fx-reference.ecb-fx-rates")
        assert code == 0 and lines == [f"demo-baseline: {LIVE}"]
        rec = json.loads((stack.root / BASELINE_FILE).read_text())
        assert set(rec) == {"release", "onboarded", "recordedAt", "operator"}
        assert (rec["release"], rec["onboarded"], rec["operator"]) == (LIVE, "fx-reference.ecb-fx-rates", "op")
        assert (stack.root / BASELINE_FILE).read_text().count("\n") == 1 and not (stack.root / f"{BASELINE_FILE}.tmp").exists()
        assert [e[:3] for e in stack.log] == [("tools", LIVE, "python3")]

    @pytest.mark.parametrize("args, says", [
        ((BASE,), f"{BASE} is not the live release"),
        ((LIVE, "--onboarded", NEW), f"{NEW} is not a product of {LIVE}"),
    ])
    def test_baseline_is_refused_unless_every_pointer_names_it(stack: Stack, capsys: pytest.CaptureFixture[str], args: Any, says: str) -> None:
        code, lines, err = run(capsys, "baseline", *args)
        assert code == 2 and lines == [] and says in err
        assert stack.log == [] and not (stack.root / BASELINE_FILE).exists()

    def test_baseline_is_refused_while_one_pointer_names_another(stack: Stack, capsys: pytest.CaptureFixture[str]) -> None:
        (stack.root / "pointers/airflow").unlink()
        (stack.root / "pointers/airflow").symlink_to(f"../{BASE}")
        code, _, err = run(capsys, "baseline", LIVE)
        assert code == 2 and f"airflow -> ../{BASE}" in err and stack.log == []

    # ---- make demo-reset ----------------------------------------------------------------------

    def onboard(stack: Stack, kind: str = "public-api", declared: bool = False) -> None:
        """The live release is the baseline and NEW; the baseline is recorded."""
        (stack.root / LIVE).rename(stack.root / "old-live")
        release(stack.root, LIVE, [*PRODUCTS, NEW])
        (stack.root / LIVE / "compiled/airflow").mkdir()
        (stack.root / LIVE / "compiled/airflow/dags.json").write_text(json.dumps({"dags": [
            {"dagId": deploy.model.fence(p.split(".", 1)[1]), "product": p} for p in [*PRODUCTS, NEW]]}))
        pipe = stack.root / LIVE / deploy.model.pipeline_path(NEW)
        pipe.parent.mkdir(parents=True)
        pipe.write_text(json.dumps({"connector": {"kind": kind}, "schedule": {"timeoutMinutes": 2}}))
        (stack.root / BASE / "compiled/oneshots.json").write_text(json.dumps({"oneshots": {"fetch": {"image": FETCH_IMAGE}}}))
        (stack.root / BASELINE_FILE).write_text(json.dumps({"release": BASE, "onboarded": None}) + "\n")
        (stack.root / deploy.model.DEPLOY_LOG).write_text("".join(  # the baseline deployed, then the showing release over it
            json.dumps({"release": r, "step": "done", "outcome": "ok", "from": f}) + "\n" for r, f in ((BASE, None), (LIVE, BASE))))
        if declared:
            (stack.home / "contracts/macro-economy/world-population").mkdir(parents=True)
            (stack.home / "contracts/macro-economy/world-population/product.odps.yaml").write_text("x: 1\n")

    def steps(stack: Stack, start: int = 0) -> list[str]:
        """The timeline from log entry `start`, one word per call: make's target and its variable, Airflow's verb, docker's."""
        out = []
        for e in stack.log[start:]:
            if e[0] == "sh" and e[1][0] == "make":
                v = e[2].get("TARGET") or e[2].get("RELEASE") or e[2].get("PRINCIPAL")
                out.append(f"make {e[1][4]}" + (f" {v}" if v else ""))
            elif e[0] == "sh":
                out.append(" ".join(e[1][:3]))
            elif e[0] == "airflow":
                out.append(f"airflow {' '.join(e[2][:3])}")
        return out

    TARGETS = ["macro_economy.world_population", "macro_economy.world_population__base", "k2.world_population",
               "landing:macro-economy/world-population"]
    WANT = ["make backup", "airflow dags pause world_population", "airflow dags list-runs world_population",
            *(f"make drop {t}" for t in TARGETS),
            "make principal-remove dbt_world_population", "make principal-remove pub_world_population", f"make deploy {BASE}",
            "airflow dags delete world_population", "docker volume inspect", "docker run --rm", "make release-verify"]

    def test_reset_removes_the_product_then_deploys_the_baseline_in_order(stack: Stack, capsys: pytest.CaptureFixture[str]) -> None:
        onboard(stack)
        code, lines, _ = run(capsys, "reset")
        assert code == 0, lines
        assert steps(stack) == WANT
        assert lines[0] == "demo-reset: refuse: ok" and lines[1] == f"demo-reset: backup: ok: the backup set of {BASE}"
        assert "demo-reset: drop TARGET=landing:macro-economy/world-population: ok" in lines
        assert "demo-reset: SHOW CATALOGS as svc.catalog: fx_reference, governance, system" in lines
        assert lines[-1] == f"demo-reset: PASS baseline {BASE} live; removed {NEW}"
        # Every drop is a real one, against the live stack's own containers.
        drops = [e[2] for e in stack.log if e[0] == "sh" and e[1][4:5] == ["drop"]]
        assert all(d["DRY_RUN"] == "0" and d["K2_MINIO_CONTAINER"] == "k2-minio" and d["K2_PG_CONTAINER"] == "k2-prefect-db"
                   and "K2_COMPOSE_PROJECT" not in d for d in drops)
        # The reset's backup and each drop's own copy the baseline's set: the live one names k2.world_population's
        # restore tables, so the landing's drop, after k2's, could never back up with it (the fake refuses it so).
        made = {e[1][4]: e[2] for e in stack.log if e[0] == "sh" and e[1][:1] == ["make"]}
        assert made["backup"]["K2_BACKUP_RELEASE"] == BASE and all(d["K2_BACKUP_RELEASE"] == BASE for d in drops)
        assert "K2_BACKUP_RELEASE" not in made["deploy"] and stack.dropped == set(TARGETS)
        rm = next(e[1] for e in stack.log if e[0] == "sh" and e[1][:2] == ["docker", "run"])
        assert rm[rm.index("--network") + 1] == "none" and "k2_k2-spool:/spool" in rm and FETCH_IMAGE in rm
        assert rm[-1] == "/spool/world_population"
        assert not any("FORCE" in e[2] for e in stack.log if e[0] == "sh")   # the checkout does not declare it

    def test_the_live_set_fails_a_backup_once_the_restore_tables_are_dropped(stack: Stack) -> None:
        """The fake's own check: the trace's D1, a drop after k2's backing up the live release's set, is refused."""
        onboard(stack)
        stack.dropped.add("k2.world_population")
        done = stack.sh("make", "-s", "-C", "x", "drop", env={"TARGET": "landing:macro-economy/world-population"})
        assert done.returncode == 2 and "the backup did not complete" in done.stderr

    def test_reset_forces_the_principals_away_only_when_the_checkout_declares_the_product(
            stack: Stack, capsys: pytest.CaptureFixture[str]) -> None:
        onboard(stack, declared=True)
        assert run(capsys, "reset")[0] == 0
        removes = [e[2] for e in stack.log if e[0] == "sh" and e[1][4:5] == ["principal-remove"]]
        assert [(r["PRINCIPAL"], r["FORCE"]) for r in removes] == [("dbt_world_population", "1"), ("pub_world_population", "1")]

    def test_reset_of_a_dbt_product_drops_no_landing_and_clears_no_spool(stack: Stack, capsys: pytest.CaptureFixture[str]) -> None:
        onboard(stack, kind="none")
        code, lines, _ = run(capsys, "reset")
        assert code == 0, lines
        assert "make drop landing:macro-economy/world-population" not in steps(stack)
        assert not any(s.startswith("docker") for s in steps(stack))
        assert "demo-reset: spool /spool/world_population: skipped not a fetch product" in lines

    def test_an_absent_target_is_skipped_and_the_reset_goes_on(stack: Stack, capsys: pytest.CaptureFixture[str]) -> None:
        onboard(stack)
        stack.made[("drop", "k2.world_population")] = (2, "drop: FAIL: the catalog has no namespace k2.world_population\n")
        stack.made[("drop", "landing:macro-economy/world-population")] = (
            2, "drop: FAIL: MinIO holds no object under s3://k2-landing/macro-economy/world-population/; nothing to copy or drop\n")
        code, lines, _ = run(capsys, "reset")
        assert code == 0, lines
        assert "demo-reset: drop TARGET=k2.world_population: skipped absent" in lines
        assert "demo-reset: drop TARGET=landing:macro-economy/world-population: skipped absent" in lines
        assert steps(stack) == WANT

    def test_a_drop_that_fails_stops_the_reset_before_the_deploy(stack: Stack, capsys: pytest.CaptureFixture[str]) -> None:
        onboard(stack)
        stack.made[("drop", "macro_economy.world_population__base")] = (2, "drop: FAIL: k2.x: 3 objects in MinIO but 2 in the copy\n")
        code, lines, _ = run(capsys, "reset")
        assert code == 1
        assert lines[-2].startswith("demo-reset: drop TARGET=macro_economy.world_population__base: FAILED ")
        assert lines[-1] == "demo-reset: FAIL at drop TARGET=macro_economy.world_population__base"
        assert steps(stack) == WANT[:5]

    def test_a_failed_deploy_stops_the_reset_and_names_the_recovery_never_a_rollback(
            stack: Stack, capsys: pytest.CaptureFixture[str]) -> None:
        onboard(stack)
        stack.made[("deploy", BASE)] = (2, "deploy: ROLLBACK FAILED: DRIFT table k2.world_population.landing_files\n"
                                          "deploy: exit 3: the rollback failed too: page the owner\n")
        code, lines, _ = run(capsys, "reset")
        assert code == 1 and lines[-1] == f"demo-reset: FAIL at deploy RELEASE={BASE}"
        assert lines[-3].startswith(f"demo-reset: deploy RELEASE={BASE}: FAILED ")
        assert lines[-2] == (f"demo-reset: recover: never make rollback, which returns to {LIVE}, whose storage this reset dropped; "
                             f"make release-status, fix the cause the deploy names, then make demo-reset again, which deploys {BASE} "
                             "and finishes the steps after it")
        assert steps(stack) == WANT[:10]

    def test_the_principals_go_before_the_deploy_whose_preflight_counts_them_stale(
            stack: Stack, capsys: pytest.CaptureFixture[str]) -> None:
        """Run from a checkout that does not declare the product (main), the builder's and publisher's password lines are
        STALE to the deploy's principals-status, which refuses it: the reset removes them first."""
        onboard(stack)
        stack.made[("principal-remove", "pub_world_population")] = (2, "principal-secret: a short write\n")
        code, lines, _ = run(capsys, "reset")
        assert code == 1 and lines[-1] == "demo-reset: FAIL at principals pub_world_population"
        assert f"make deploy {BASE}" not in steps(stack)

    @pytest.mark.parametrize("fail", ["backup", "drop k2.world_population", "drop landing:macro-economy/world-population",
                                      "principal-remove pub_world_population", "deploy", "dag", "spool", "verify", None])
    def test_a_rerun_finishes_the_reset_from_any_failed_step(stack: Stack, capsys: pytest.CaptureFixture[str], fail: str | None) -> None:
        """Each step fails once; the rerun meets what the first run changed (targets dropped, the baseline live, the DAG
        deleted) and finishes. None: a rerun after a reset that passed passes again, and changes nothing more."""
        onboard(stack)
        what, _, name = (fail or "").partition(" ")
        if what in ("backup", "drop", "principal-remove"):
            stack.made[(what, name if what != "backup" else "")] = (2, f"{what}: FAIL: an error of its own\n")
        elif fail == "deploy":
            stack.made[("deploy", BASE)] = (2, "deploy: FAILED: verify\ndeploy: exit 3: the rollback failed too\n")
        elif fail == "dag":
            stack.airflow_fail = "sqlalchemy.exc.OperationalError: database is locked"
        elif fail == "spool":
            stack.spool_rc = 125
        elif fail == "verify":
            stack.verify_rc = 1
        code, lines, _ = run(capsys, "reset")
        assert code == (1 if fail else 0), lines
        stack.made, stack.airflow_fail, stack.spool_rc, stack.verify_rc = {}, "", 0, 0
        first = len(stack.log)
        code, lines, _ = run(capsys, "reset")
        assert code == 0 and lines[-1] == f"demo-reset: PASS baseline {BASE} live; removed {NEW}", lines
        assert stack.dropped == set(TARGETS) and stack.removed == set(STALE) and stack.deleted == {"world_population"}
        assert stack.deploys == [BASE] and demo.live_release(stack.root) == BASE
        rerun = steps(stack, first)
        assert "docker run --rm" in rerun and rerun[-1] == "make release-verify"
        if fail in ("dag", "spool", "verify", None):  # the baseline was live already: nothing paused, no second deploy
            assert "demo-reset: pause world_population: skipped the baseline is live, so its DAG is not deployed" in lines
            assert f"demo-reset: deploy RELEASE={BASE}: skipped the baseline is live and its deploy reached done" in lines
            assert all(f"demo-reset: drop TARGET={t}: skipped absent" in lines for t in TARGETS)
        if fail in ("spool", "verify", None):
            assert "demo-reset: dag world_population: skipped absent" in lines

    def test_a_dag_delete_that_fails_otherwise_stops_the_reset(stack: Stack, capsys: pytest.CaptureFixture[str]) -> None:
        onboard(stack)
        stack.airflow_fail = "sqlalchemy.exc.OperationalError: database is locked"
        code, lines, _ = run(capsys, "reset")
        assert code == 1 and lines[-1] == "demo-reset: FAIL at dag world_population" and "database is locked" in lines[-2]

    def test_a_running_task_is_waited_for(stack: Stack, capsys: pytest.CaptureFixture[str]) -> None:
        onboard(stack)
        stack.runs = [[{"run_id": "manual__1"}], []]   # a paused DAG's run stays running: its tasks are asked
        assert run(capsys, "reset")[0] == 0
        assert stack.slept == deploy.DRAIN_POLL_S
        assert ["tasks", "states-for-dag-run", "world_population"] in [e[2][:3] for e in stack.log if e[0] == "airflow"]

    def test_a_task_running_past_the_schedules_timeout_fails_before_any_drop(
            stack: Stack, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
        onboard(stack)
        clock = iter(range(0, 10_000, 60))   # a minute per look: past the schedule's 2 minutes on the fourth
        monkeypatch.setattr(demo.time, "monotonic", lambda: next(clock))
        stack.runs = [[{"run_id": "manual__2"}]] * 10
        code, lines, _ = run(capsys, "reset")
        assert code == 1 and lines[-1] == "demo-reset: FAIL at pause world_population"
        assert "still running after 2 minutes: world_population.build (run manual__2, running)" in lines[-2]
        assert not [x for x in steps(stack) if x.startswith("make drop")]

    @pytest.mark.parametrize("line, fails", [
        ("  LEFT namespace macro_economy.world_population__base: declared by v9.0.0-t.3-cccccccccccc, ...", True),
        ("  LEFT table k2.world_population.landing_files: declared by v9.0.0-t.3-cccccccccccc, ...", True),
        ("  LEFT namespace governance.quality_results: declared by v9.0.0-t.3-cccccccccccc, ...", False),
        ("  LEFT namespace macro_economy.world_population_two: declared by v9.0.0-t.3-cccccccccccc, ...", False),
    ])
    def test_verify_fails_on_a_left_line_of_the_removed_product_only(
            stack: Stack, capsys: pytest.CaptureFixture[str], line: str, fails: bool) -> None:
        onboard(stack)
        stack.verify_lines = f"catalog drift check clean (0 differences)\n{line}\n"
        code, lines, _ = run(capsys, "reset")
        assert code == (1 if fails else 0), lines
        assert (lines[-1] == "demo-reset: FAIL at verify") == fails

    def test_nothing_to_reset_when_the_baseline_is_live(stack: Stack, capsys: pytest.CaptureFixture[str]) -> None:
        (stack.root / BASELINE_FILE).write_text(json.dumps({"release": LIVE, "onboarded": None}) + "\n")
        code, lines, _ = run(capsys, "reset")
        assert code == 0 and lines[-1] == f"demo-reset: nothing to reset: the baseline {LIVE} is live"
        assert stack.log == []

    @pytest.mark.parametrize("setup, says", [
        ("no baseline", "no baseline recorded"),
        ("baseline not under the root", "no release of that id"),
        ("live lacks a baseline product", "lacks governance.access-canary, market-analytics.candles-eur, which the baseline holds"),
    ])
    def test_reset_is_refused_before_any_change(stack: Stack, capsys: pytest.CaptureFixture[str], setup: str, says: str) -> None:
        onboard(stack)
        if setup == "no baseline":
            (stack.root / BASELINE_FILE).unlink()
        elif setup == "baseline not under the root":
            (stack.root / BASELINE_FILE).write_text(json.dumps({"release": "v9.0.0-t.0-dddddddddddd"}) + "\n")
        else:
            (stack.root / LIVE).rename(stack.root / "with-new")
            release(stack.root, LIVE, ["fx-reference.ecb-fx-rates", NEW])
        code, lines, _ = run(capsys, "reset")
        assert code == 2 and lines[-1] == "demo-reset: FAIL at refuse" and says in lines[-2]
        assert stack.log == []

    @pytest.mark.parametrize("project, names, ok", [
        ("k2-rehearsal", {"minio": "k2-rehearsal-minio-1", "prefect-db": "k2-rehearsal-prefect-db-1",
                          "airflow-scheduler": "k2-rehearsal-airflow-scheduler"}, True),
        ("k2-rehearsal", {"minio": "k2-minio", "prefect-db": "k2-rehearsal-prefect-db-1",
                          "airflow-scheduler": "k2-rehearsal-airflow-scheduler"}, False),   # the live MinIO's name
        ("k2-rehearsal", {"prefect-db": "k2-rehearsal-prefect-db-1", "airflow-scheduler": "k2-rehearsal-airflow-scheduler"}, False),
        (None, {"minio": "k2-minio", "prefect-db": "k2-prefect-db", "airflow-scheduler": "k2-airflow-scheduler"}, True),
        (None, {"minio": "other-minio", "prefect-db": "k2-prefect-db", "airflow-scheduler": "k2-airflow-scheduler"}, False),
    ])
    def test_a_project_whose_containers_do_not_carry_its_name_is_refused(
            stack: Stack, capsys: pytest.CaptureFixture[str], project: str | None, names: dict[str, str], ok: bool) -> None:
        onboard(stack)
        stack.names = names
        stack.volumes = {f"{project or 'k2'}_k2-spool"}
        code, lines, _ = run(capsys, "reset", *(["--project", project] if project else []))
        if not ok:
            assert code == 2 and lines[-1] == "demo-reset: FAIL at refuse" and stack.log == []
            return
        assert code == 0, lines
        made = [e[2] for e in stack.log if e[0] == "sh" and e[1][0] == "make" and e[1][4] in ("backup", "drop", "deploy", "release-verify")]
        assert all(m["K2_MINIO_CONTAINER"] == names["minio"] and m["K2_PG_CONTAINER"] == names["prefect-db"] for m in made)
        assert all(m.get("K2_COMPOSE_PROJECT") == project for m in made)
        assert any(f"{project or 'k2'}_k2-spool:/spool" in e[1] for e in stack.log if e[0] == "sh" and e[1][:2] == ["docker", "run"])

    def test_a_malformed_project_is_refused(stack: Stack, capsys: pytest.CaptureFixture[str]) -> None:
        code, _, err = run(capsys, "reset", "--project", "../k2")
        assert code == 2 and "is not a compose project name" in err and stack.log == []
