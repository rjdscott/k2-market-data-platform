"""scripts/demo.py (I-8): `make demo`'s four moments against fakes. The releases are the files the script
reads (manifest, catalog index and documents), under a scratch releases root with its pointers; every
command it runs (make, bash, docker) goes through one runner, replaced here by a fake that logs it and
answers as the stack would; Trino is deploy.sql and k2-api is demo.fetch, both replaced in process.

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

        def sh(self, *argv: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
            env = env or {}
            self.log.append(("sh", list(argv), {k: v for k, v in env.items() if k in ("LIVE", "OUT")}))
            if argv[:1] == ("make",) and "access-verify" in argv:
                Path(env["OUT"]).write_text(json.dumps({"rows": self.suite}))
                return subprocess.CompletedProcess(argv, 1, "", "access-verify: 1 FAIL\n")
            if argv[:1] == ("bash",) and "/scripts/chaos/" in argv[1]:
                name = Path(argv[1]).stem
                rc, line = self.chaos[name]
                return subprocess.CompletedProcess(argv, rc, f"{name}: 1 PASS ...\n{line}\n", "")
            raise AssertionError(f"unexpected command {argv}")

        def sql(self, ctx: Any, user: str, statement: str) -> dict[str, Any]:
            self.log.append(("sql", user, statement))
            if user == "svc.catalog":
                pid = statement.split('"product_id" = \'')[1].split("'")[0]
                row = self.audited.get(pid)
                return {"columns": [], "rows": [row] if row and ('"release_id" = ' not in statement or f"'{row[2]}'" in statement) else []}
            assert user == "p.canary-full", user
            return {"columns": CANARY_COLUMNS, "rows": CANARY_ROWS}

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
