"""The dbt wrapper's decisions against an in-memory lake: no Trino, no catalog, no dbt.

Fake keeps tables (snapshots with their columns and whether their tests passed, main, the tag),
reader views, run records and the statements each role ran, and checks after every change the
security property of step 6: every view reads a tag on a snapshot whose tests passed (no "leak")
and selects only columns that snapshot holds with the view's types (no "broken" read).
"""
from __future__ import annotations

import dataclasses
import hashlib
import importlib.util
import json
import os
import re
import subprocess
import sys
import time
import types
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(Path(__file__).parent), str(ROOT / "platform" / "k2gen"), str(ROOT / "scripts" / "verify"),
                str(ROOT / "platform" / "runs")]
import k2_dbt as w  # noqa: E402

w.VIEW_SETTLE_S = 0  # no test waits out the settle; one asserts its place
import k2runs  # noqa: E402
from k2gen import model as k2  # noqa: E402
from k2gen.emit import lake  # noqa: E402

RELEASE = "v1.0.0-0123456789ab"
OUT = "governance_build.access_canary__base.events"
OUT2 = "governance_build.access_canary__base.totals"
C = ("id", "region", "note", "amount")
VIEW = k2.View("governance.access_canary.events", "governance.access_canary__base.events", C, "pub_access_canary")
VIEW2 = k2.View("governance.access_canary.totals", "governance.access_canary__base.totals", C, "pub_access_canary")
V1 = {"id": "bigint", "region": "varchar", "note": "varchar"}
V2 = {"id": "bigint", "region": "varchar", "amount": "decimal(18,8)"}  # note dropped, amount added
INPUT = w.Input("fx.ecb-fx.rates", "fx.ecb_fx__base.rates", True, "audited", "ecb_fx/rates", "active")
UUID = "0123abcd-0000-4000-8000-000000000000"


def ctx(run="access_canary/r1", inputs=(INPUT,), outputs=((OUT, VIEW),), incremental=False, full_refresh=False, slots=False):
    return w.Ctx(RELEASE, Path(f"/k2/releases/{RELEASE}"), "governance.access-canary", run, "governance", "access_canary",
                 "dbt_access_canary", "pub_access_canary",
                 tuple(w.Output(r, v, ("region",), (), incremental, slot_views(v) if slots else ()) for r, v in outputs),
                 tuple(inputs), datetime.now(timezone.utc), full_refresh)


def slot_views(view):
    """A view's ASOF_SLOTS day-slot views, as lake.emit lists them under VIEWS' `slots` (I-9)."""
    return tuple(dataclasses.replace(view, relation=k2.slot_view_relation(view.relation, i), slot=i, slot_of=view.relation)
                 for i in range(k2.ASOF_SLOTS))


class Crash(BaseException):
    """The process dies here: nothing after it runs, no handler sees it."""


def build_rel(reader: str, suffix: str = "") -> str:
    catalog, ns, table = reader.split(".")
    return f"{catalog}_build.{ns}{suffix}.{table}"


class Fake:
    def __init__(self, views=(VIEW,)):
        self.tables: dict[str, dict] = {}
        self.views: dict[str, dict[str, str]] = {}
        self.view_of = {build_rel(v.relation, "__base"): v for v in views}
        self.inputs: dict[str, list[dict]] = {INPUT.relation: [{"audited": ("TAG", 7), "main": ("BRANCH", 7)}]}
        self.records: list[dict] = []
        self.statements: list[tuple[str, str]] = []
        self.violations: list[tuple] = []
        self.commits: list[list[dict]] = []
        self.ids = iter(range(1000, 10**6))
        self.build: dict[str, dict[str, str]] = {}
        self.dbt_code, self.dbt_status, self.dbt_calls = 0, "pass", []
        self.commit_status = None
        self.crash = None
        self.after_dbt = None
        self.extra_drift: list[str] = []
        self.fail_on: str | None = None
        self.meta: dict[int, dict] = {}  # each snapshot's commit time and committing query
        self.queries = iter(range(1, 10**5))
        self.report_queries = True  # dbt's run_results carry each node's (last statement's) query id
        self.list_queries = True  # Trino lists the builder's queries with their client tags
        self.listed: dict[str, list[str]] = {}  # query id: its client tags, as GET /v1/query lists them
        self.rows = True  # the build's tables have rows; an INSERT of none commits no snapshot
        self.tags: list[str] = []  # the client tag of each dbt invocation
        self.orphans: list[str] = []  # the builder's queries an earlier run left running
        self.kills: list[str] = []
        self.unkillable = False
        self.input_at = datetime.now(timezone.utc) - timedelta(minutes=30)  # every input's audited commit
        self.commit_reads: list[tuple[str, int]] = []
        self.extra_results: list[dict] = []  # more of dbt's run_results, a warn among them
        self.file_counts: dict[str, dict] = {}  # each table's `$files` counts at main, as Live.files gives them
        self.optimized: list[tuple[str, str]] = []  # (table, client tag) of each optimize
        self.optimize_error: str | None = None  # Trino refuses the optimize
        self.optimize_commits = True  # an optimize with nothing to rewrite commits nothing
        self.compaction: dict = {}  # overrides of the optimize's snapshot: a forged one
        self.after_optimize = None
        self.ignored: set[str] = set()  # ref names the catalog's commit answers for and drops
        self.tmp_views: set[str] = set()  # dbt's temporary views (<table>__dbt_tmp) in the catalog, by build relation

    # -- set-up
    def seed(self, rel=OUT, cols=V1, tagged=True, record=True):
        sid = self._snap(rel, cols, True)
        if tagged:
            self.tables[rel]["tag"] = sid
            if record:
                self.records.append(dict(run_id="access_canary/r0", product_id="governance.access-canary", task="build",
                                         event="audited", table_name=rel, snapshot_before=None, snapshot_after=sid))
            v = self.view_of[rel]
            self.views[v.relation] = {c: cols[c] for c in v.columns if c in cols}
        return sid

    def _snap(self, rel, cols, passed, query_id=None, **summary):
        sid = next(self.ids)
        t = self.tables.setdefault(rel, {"snaps": {}, "schema": None, "main": None, "tag": None, "asof": {}})
        self.meta[sid] = {"committed_at": datetime.now(timezone.utc), "query_id": query_id, "parent": t["main"],
                          "operation": "append", "records": "12", "position_deletes": "2", "equality_deletes": "0",
                          "data_files": "3", "delete_files": "2", **summary}
        t["snaps"][sid] = (dict(cols), passed)
        t["schema"], t["main"] = dict(cols), sid
        return sid

    def check(self):
        for vrel, vcols in self.views.items():
            reader, _, slot = vrel.partition("__asof_")  # a day slot's view reads asof_<i> (I-9)
            t = self.tables.get(build_rel(reader, "__base"))
            sid = None if t is None else t["asof"].get(f"asof_{slot}") if slot else t["tag"]
            if sid is None:
                if not slot:
                    self.violations.append(("broken", vrel, "no tag"))
                continue  # a slot's view with no tag fails closed at its guard: no row, never a wrong one
            cols, passed = t["snaps"][sid]
            if not passed:
                self.violations.append(("leak", vrel, t["tag"]))
            self.violations += [("broken", vrel, c) for c, ty in vcols.items() if cols.get(c) != ty]

    def leaks(self):
        return [v for v in self.violations if v[0] == "leak"]

    # -- the io the wrapper calls
    def refs(self, role, rel):
        if role == "runs":
            answers = self.inputs[rel]
            return dict(answers.pop(0) if len(answers) > 1 else answers[0])
        assert role == "builder", role
        t = self.tables.get(rel)
        if t is None:
            return None
        out = {}
        if t["main"] is not None:
            out["main"] = ("BRANCH", t["main"])
        if t["tag"] is not None:
            out["audited"] = ("TAG", t["tag"])
        return out | {name: ("TAG", sid) for name, sid in t["asof"].items()}  # the day slots' tags and markers (I-9)

    def columns(self, rel, snapshot):
        t = self.tables[rel]
        return dict(t["schema"] if snapshot is None else t["snaps"][snapshot][0])

    def snapshots(self, rel):
        return set(self.tables[rel]["snaps"])

    def snapshot(self, rel, sid):
        assert sid in self.tables[rel]["snaps"]
        return dict(self.meta[sid])

    def running(self):
        return sorted(self.orphans)

    def files(self, rel, partitioned):
        assert partitioned  # every output of ctx() is partitioned by region
        return dict(self.file_counts.get(rel, {"data": 1, "small": 1, "partitions": 1, "deletes": 0}))

    def optimize(self, rel, tag):
        """Trino's optimize: one `replace` of main under the statement's client tag, the rows a
        position delete hid dropped, every delete file gone; `compaction` forges its snapshot."""
        self.optimized.append((rel, tag))
        if self.optimize_error:
            raise RuntimeError(self.optimize_error)
        qid = self.query(tag)
        if self.optimize_commits:
            t = self.tables[rel]
            cols, passed = t["snaps"][t["main"]]
            m = self.meta[t["main"]]
            rows = str(int(m["records"]) - int(m["position_deletes"]))
            self._snap(rel, cols, passed, **{"query_id": qid, "operation": "replace", "records": rows, "position_deletes": "0",
                                             "data_files": "1", "delete_files": "0", **self.compaction})
            self.file_counts[rel] = {"data": 1, "small": 1, "partitions": 1, "deletes": 0}
            self.check()
        if self.after_optimize:
            self.after_optimize(self)
        return qid

    def committed(self, rel, sid):
        self.commit_reads.append((rel, sid))
        return self.input_at

    def kill(self, query_id):
        self.kills.append(query_id)
        if not self.unkillable:
            self.orphans.remove(query_id)

    def sql(self, role, stmt):
        self.statements.append((role, stmt))
        if self.fail_on and self.fail_on in stmt:
            raise RuntimeError("Trino refused the statement")
        q = r'"(\w+)"\."(\w+)"\."(\w+)"'
        if m := re.fullmatch(rf"CREATE OR REPLACE VIEW {q} SECURITY DEFINER AS SELECT (.+?) FROM {q} FOR VERSION AS OF '(audited|asof_\d)' WHERE EXISTS .+", stmt):
            if role != "publisher":
                raise RuntimeError("Access Denied: Cannot create view")
            t = self.tables.get(f"{m[5]}_build.{m[6]}.{m[7]}")
            sid = None if t is None else t["tag"] if m[8] == "audited" else t["asof"].get(m[8])
            if sid is None:  # Trino resolves the version as it creates the view
                raise RuntimeError(f"Cannot find snapshot with reference name: {m[8]}")
            tagged = t["snaps"][sid][0]
            cols = re.findall(r'"(\w+)"', m[4])
            if missing := [c for c in cols if c not in tagged]:
                raise RuntimeError(f"Column '{missing[0]}' cannot be resolved")
            self.views[f"{m[1].removesuffix('_build')}.{m[2]}.{m[3]}"] = {c: tagged[c] for c in cols}
        elif m := re.fullmatch(rf"ALTER TABLE {q} EXECUTE rollback_to_snapshot\((\d+)\)", stmt):
            assert role == "builder", "rollback as " + role
            self.tables[".".join(m.groups()[:3])]["main"] = int(m[4])  # rows only: the schema stays (spike f)
        elif m := re.fullmatch(rf"CREATE OR REPLACE TABLE {q}(?: WITH \(partitioning = ARRAY\['region'\]\))? AS SELECT \* FROM {q} FOR VERSION AS OF BIGINT '(\d+)'", stmt):
            assert role == "builder", "replace as " + role
            rel = ".".join(m.groups()[:3])
            cols, passed = self.tables[rel]["snaps"][int(m[7])]
            self._snap(rel, cols, passed)
        elif m := re.fullmatch(rf"DROP TABLE {q}", stmt):
            assert role == "builder", "drop as " + role
            del self.tables[".".join(m.groups())]
        elif (m := re.fullmatch(rf"DROP VIEW {q}", stmt)) and ".".join(m.groups()) in self.tmp_views:
            assert role == "builder", "drop of dbt's view as " + role
            self.tmp_views.remove(".".join(m.groups()))
        elif m := re.fullmatch(rf"DROP VIEW {q}", stmt):
            assert role == "publisher", "drop view as " + role
            del self.views[f"{m[1].removesuffix('_build')}.{m[2]}.{m[3]}"]
        else:
            raise AssertionError(f"unexpected statement {stmt}")
        self.check()

    def record(self, **row):
        if self.crash == "widen" and row["event"] == "audited":
            raise Crash
        self.records.append(row)

    def history(self, product):
        return [{k: r.get(k) for k in ("run_id", "event", "table_name", "snapshot_before", "snapshot_after")}
                for r in self.records if r["product_id"] == product and r["task"] == "build"]

    def query(self, tag):  # one statement of a dbt invocation: its id, listed with the invocation's client tag
        qid = f"20261127_000000_{next(self.queries):05d}_dbtqy"
        self.listed[qid] = [tag] if tag else []
        return qid

    def tagged(self, tag):
        return {q for q, tags in self.listed.items() if tag in tags} if self.list_queries else set()

    def dbt(self, argv, tag=None):
        self.dbt_calls.append(argv)
        self.tags.append(tag)
        results = []
        for rel in self.view_of:  # every output is rebuilt; its tests pass only on a passing build
            # dbt-trino's table of an enforced contract, as measured on Trino 484: CREATE OR REPLACE
            # TABLE commits an empty snapshot, then INSERT commits the rows only when there are some;
            # run_results names the INSERT alone (scripts/verify/run-path.sh, claim `every`).
            cols = self.build.get(rel) or (self.tables[rel]["schema"] if rel in self.tables else V1)
            create, insert = self.query(tag), self.query(tag)
            self._snap(rel, cols, self.dbt_code == 0, create)
            if self.rows:
                self._snap(rel, cols, self.dbt_code == 0, insert)
            results.append({"status": self.dbt_status, "adapter_response": {"query_id": insert} if self.report_queries else {}})
        results += self.extra_results
        self._snap("governance_build.access_canary__base.dq_test_results", {"run_id": "varchar"}, True)  # the results hook
        self.check()
        if self.after_dbt:
            self.after_dbt(self)
        return self.dbt_code, {"metadata": {"invocation_id": UUID}, "results": results}

    def commit(self, warehouse, changes):
        if self.crash == "narrow":
            raise Crash
        self.commits.append(changes)
        if self.commit_status:
            return self.commit_status
        for ch in changes:  # every requirement of every change, then every update: one commit or none (spike g)
            t = self.tables[f"{warehouse}_build.{ch['identifier']['namespace'][0]}.{ch['identifier']['name']}"]
            for r in ch["requirements"]:
                if {"main": t["main"], "audited": t["tag"]}.get(r["ref"], t["asof"].get(r["ref"])) != r["snapshot-id"]:
                    return 409
        for ch in changes:
            t = self.tables[f"{warehouse}_build.{ch['identifier']['namespace'][0]}.{ch['identifier']['name']}"]
            for u in ch["updates"]:
                if u["ref-name"] in self.ignored:  # a catalog that answers and drops an update
                    continue
                if u["action"] == "remove-snapshot-ref":
                    del t["asof"][u["ref-name"]]
                elif u["ref-name"] == "audited":
                    t["tag"] = u["snapshot-id"]
                else:
                    assert u["action"] == "set-snapshot-ref" and u["type"] == "tag", u
                    t["asof"][u["ref-name"]] = u["snapshot-id"]
        self.check()
        if self.crash == "tag":
            raise Crash
        return 204

    def view_sql(self, view):
        cols = self.views.get(view.relation)
        return None if cols is None else lake.view_sql(view, list(cols))

    def present(self, ns):  # Live.present: one namespace's tables and views in the catalog
        return {r.split(".")[2]: "table" for r in self.tables if r.split(".")[1] == ns} | {
            r.split(".")[2]: "view" for r in self.tmp_views if r.split(".")[1] == ns}

    def drift(self):
        diffs = list(self.extra_drift)
        for rel, v in self.view_of.items():
            t = self.tables.get(rel)
            if not t or t["tag"] is None:
                continue
            audited = [r["snapshot_after"] for r in self.records if r["table_name"] == rel and r["event"] == "audited"]
            if not audited or audited[-1] != t["tag"]:
                diffs.append(f"DRIFT tag {rel}: {t['tag']} against record {audited[-1:]}")
            tagged = t["snaps"][t["tag"]][0]
            if list(self.views.get(v.relation, {})) != [c for c in v.columns if c in tagged]:
                diffs.append(f"DRIFT view {v.relation}")
        return {"differences": diffs, "pending": [], "skipped": []}


def events(fake, run=None):
    return [(r["event"], r.get("table_name")) for r in fake.records if run is None or r["run_id"] == run]


# ---- W1-14: resolve, started, one dbt build ---------------------------------------------------

def test_a_pass_pins_each_input_runs_one_build_and_records_started():
    fake = Fake()
    s0 = fake.seed()
    c = ctx()
    fake.input_at = c.started_at - timedelta(minutes=30)
    code, expire = w.run(c, fake)
    assert (code, expire) == (0, [])
    (argv,) = fake.dbt_calls
    assert argv[:4] == ["dbt", "build", "--selector", "access_canary"]
    assert json.loads(argv[argv.index("--vars") + 1]) == {
        "k2_inputs": {"ecb_fx/rates": {"snapshot": 7}}, "k2_run_id": "access_canary/r1", "k2_release": RELEASE}
    started = [r for r in fake.records if r["event"] == "started"]
    assert [(r["table_name"], r["snapshot_before"]) for r in started] == [(OUT, s0)]
    assert started[0]["inputs"] == [{"contractId": INPUT.contract, "relation": INPUT.relation, "snapshot": 7,
                                     "state": "active", "lagMinutes": 30.0}]
    assert fake.commit_reads == [(INPUT.relation, 7)]  # once per input, not per output


def test_a_required_input_never_tested_exits_4_before_anything_is_written():
    fake = Fake()
    fake.seed()
    fake.inputs[INPUT.relation] = [{"main": ("BRANCH", 3)}]  # a table, never tagged
    assert w.run(ctx(), fake) == (4, [])
    assert fake.dbt_calls == [] and events(fake, "access_canary/r1") == []


def test_an_optional_input_never_tested_is_left_out_of_k2_inputs():
    fake = Fake()
    fake.seed()
    fake.inputs[INPUT.relation] = [{}]
    optional = dataclasses.replace(INPUT, required=False)
    assert w.run(ctx(inputs=(optional,)), fake)[0] == 0
    assert json.loads(fake.dbt_calls[0][fake.dbt_calls[0].index("--vars") + 1])["k2_inputs"] == {}


def k2_inputs(fake):
    return json.loads(fake.dbt_calls[0][fake.dbt_calls[0].index("--vars") + 1])["k2_inputs"]


# ---- W0-7: an optional input read empty when absent ---------------------------------------------

@pytest.mark.parametrize("when_absent", ["empty", "emptyIntoTable"])
@pytest.mark.parametrize("state,refs", [("paused", {"audited": ("TAG", 7)}), ("active", {})])  # paused, or never tested
def test_an_input_read_empty_when_absent_is_passed_absent_and_recorded_with_no_snapshot(state, refs, when_absent):
    fake = Fake()
    fake.seed()
    fake.inputs[INPUT.relation] = [refs]
    port = dataclasses.replace(INPUT, required=False, state=state, when_absent=when_absent)
    assert w.run(ctx(inputs=(port,)), fake)[0] == 0
    assert k2_inputs(fake) == {"ecb_fx/rates": {"absent": True}}
    (started,) = [r for r in fake.records if r["event"] == "started"]
    assert started["inputs"] == [{"contractId": INPUT.contract, "relation": INPUT.relation, "snapshot": None,
                                  "state": state, "lagMinutes": None}]


@pytest.mark.parametrize("when_absent", ["fail", "empty"])
def test_a_present_input_is_pinned_as_before_whatever_its_port_says(when_absent):
    fake = Fake()
    fake.seed()
    port = dataclasses.replace(INPUT, required=False, when_absent=when_absent)
    assert w.run(ctx(inputs=(port,)), fake)[0] == 0
    assert k2_inputs(fake) == {"ecb_fx/rates": {"snapshot": 7}}
    assert [r["inputs"][0]["snapshot"] for r in fake.records if r["event"] == "started"] == [7]


def test_a_paused_input_whose_port_says_fail_is_read_at_its_tested_snapshot():
    fake = Fake()
    fake.seed()
    port = dataclasses.replace(INPUT, required=False, state="paused")
    assert w.run(ctx(inputs=(port,)), fake)[0] == 0
    assert k2_inputs(fake) == {"ecb_fx/rates": {"snapshot": 7}}


def test_a_required_input_never_tested_exits_4_whatever_its_port_says():
    fake = Fake()
    fake.seed()
    fake.inputs[INPUT.relation] = [{}]
    assert w.run(ctx(inputs=(dataclasses.replace(INPUT, when_absent="empty"),)), fake) == (4, [])
    assert fake.dbt_calls == []


def test_when_absent_is_read_from_the_pipeline_fail_when_left_out_and_refused_when_unknown():
    tables = {INPUT.contract: (INPUT.relation, "audited", "paused")}
    port = {"contractId": INPUT.contract, "relation": INPUT.relation, "required": False, "maxLagMinutes": None}

    def read(**extra):
        pipeline = {**PIPELINE, "inputs": [{**port, **extra}]}
        return w.ctx_from(RELEASE, Path("/r"), "governance.access-canary", "access_canary/r1", pipeline, VIEWS, tables, SCHEMAS).inputs

    assert read() == (dataclasses.replace(INPUT, required=False, state="paused"),)  # a release compiled before W0-7
    assert read(whenAbsent="empty")[0].when_absent == "empty"
    with pytest.raises(w.Refused):
        read(whenAbsent="skip")


def test_the_second_read_catches_a_tag_that_moved_and_resolution_restarts():
    fake = Fake()
    fake.seed()
    fake.inputs[INPUT.relation] = [{"audited": ("TAG", 7)}, {"audited": ("TAG", 8)}, {"audited": ("TAG", 8)}]
    assert w.run(ctx(), fake)[0] == 0
    assert json.loads(fake.dbt_calls[0][fake.dbt_calls[0].index("--vars") + 1])["k2_inputs"]["ecb_fx/rates"] == {"snapshot": 8}


def test_inputs_that_never_settle_fail_the_build_before_dbt():
    fake = Fake()
    fake.seed()
    fake.inputs[INPUT.relation] = [{"audited": ("TAG", n)} for n in range(20)]
    assert w.run(ctx(), fake) == (2, [])
    assert fake.dbt_calls == []


def test_a_branch_named_audited_is_no_tested_snapshot():
    fake = Fake()
    fake.seed()
    fake.inputs[INPUT.relation] = [{"audited": ("BRANCH", 7)}]
    assert w.run(ctx(), fake)[0] == 2 and fake.dbt_calls == []


def test_the_dbt_environment_is_an_allow_list_and_the_argv_holds_no_secret():
    environ = {"PATH": "/venv/bin", "K2_TRINO_HOST": "trino", "K2_TRINO_INTERNAL_PORT": "8443",
               "K2_TRINO_USER": "dbt_access_canary", "K2_PUB_USER": "pub_access_canary", "K2_RUNS_USER": "svc.runs",
               "K2_CATALOG_URI": "http://lakekeeper:8181/catalog", "K2_RELEASE": RELEASE, "AWS_SECRET_ACCESS_KEY": "x"}
    env = w.dbt_env(environ, "s3cr3t-builder", "k2-dbt-" + "0" * 32)
    assert set(env) == {"PATH", "HOME", "LANG", "K2_TRINO_HOST", "K2_TRINO_INTERNAL_PORT", "K2_TRINO_USER",
                        "DBT_ENV_SECRET_K2_TRINO_PASSWORD", "K2_DBT_CLIENT_TAG", "DBT_SEND_ANONYMOUS_USAGE_STATS", "DBT_USE_COLORS"}
    assert env["K2_DBT_CLIENT_TAG"] == "k2-dbt-" + "0" * 32
    profile = (ROOT / "dbt" / "profiles.yml").read_text()  # the image's profile puts the tag on every statement
    assert "client_tags: [\"{{ env_var('K2_DBT_CLIENT_TAG', 'k2-dbt-manual') }}\"]" in profile
    assert [k for k, v in env.items() if "s3cr3t" in v] == ["DBT_ENV_SECRET_K2_TRINO_PASSWORD"]
    assert env["K2_TRINO_USER"] == "dbt_access_canary" and env["DBT_USE_COLORS"] == "false"
    argv = w.dbt_argv(ctx(), {INPUT.contract: 7})
    assert not any("password" in a or "s3cr3t" in a for a in argv)


# ---- W1-15a: k2-dbt build --full-refresh ---------------------------------------------------------

def test_a_full_refresh_appends_dbts_flag_and_without_it_the_argv_is_as_before():
    plain = w.dbt_argv(ctx(), {INPUT.contract: 7})
    assert "--full-refresh" not in plain
    assert plain[-4:] == ["--target-path", str(w.WORK / "target"), "--log-path", str(w.WORK / "logs")]
    assert w.dbt_argv(ctx(full_refresh=True), {INPUT.contract: 7}) == [*plain, "--full-refresh"]


ORPHAN_AFTER = "20261127_010203_00043_orph2"
# Each case once as a normal build and once as a full refresh; its exit as either.
FULL_REFRESH_CASES = {
    "pass": (lambda f: None, 0),
    "schema change": (lambda f: f.build.__setitem__(OUT, V2), 0),
    "failed test": (lambda f: (setattr(f, "dbt_code", 1), setattr(f, "dbt_status", "fail")), 1),
    "write after its tests": (lambda f: setattr(f, "after_dbt", lambda g: g._snap(OUT, V1, False, query_id=ORPHAN_AFTER)), 3),
    "tag commit refused": (lambda f: setattr(f, "commit_status", 409), 3),
}


@pytest.mark.parametrize("case", sorted(FULL_REFRESH_CASES))
def test_a_full_refresh_keeps_the_guard_the_order_and_the_run_records_of_any_build(case):
    setup, exit_code = FULL_REFRESH_CASES[case]
    seen = {}
    for full in (False, True):
        fake = Fake()
        fake.seed()
        setup(fake)
        code, expire = w.run(ctx(full_refresh=full), fake)
        (argv,) = fake.dbt_calls
        assert (argv[-1] == "--full-refresh") is full
        seen[full] = (code, expire, [{k: v for k, v in r.items() if k != "started_at"} for r in fake.records],
                      fake.statements, fake.commits, fake.views, {r: (t["main"], t["tag"]) for r, t in fake.tables.items()},
                      argv[:-1] if full else argv)
        assert fake.leaks() == []
    assert seen[True][0] == exit_code and seen[True] == seen[False]


def test_main_hands_the_flag_to_the_run_only_when_it_is_given(monkeypatch, capsys):
    got = []
    monkeypatch.setattr(w, "load", lambda release, product, run_id, full: ctx(full_refresh=full))
    monkeypatch.setattr(w, "Live", lambda c, env: None)
    monkeypatch.setattr(w, "run", lambda c, io, xcom: (got.append(c.full_refresh), (0, []))[1])
    base = ["build", "--release", RELEASE, "--product", "governance.access-canary", "--run-id", "access_canary/r1"]
    assert w.main(base) == 0 and w.main([*base, "--full-refresh"]) == 0
    assert got == [False, True]
    assert [json.loads(line) for line in capsys.readouterr().out.splitlines()] == [{"exit": 0, "expire": []}] * 2


@pytest.mark.parametrize("code,statuses,expected", [
    (0, ["pass", "pass"], 0), (1, ["pass", "fail"], 1), (1, ["fail", "error"], 2), (1, ["pass"], 2),  # a failed hook
    (2, None, 2), (0, None, 2), (0, ["fail"], 2), (1, None, 2)])
def test_verdict_any_non_zero_exit_fails_and_only_a_test_failure_is_1(code, statuses, expected):
    results = None if statuses is None else {"results": [{"status": s} for s in statuses]}
    assert w.verdict(code, results) == expected


# ---- W1-15: rollback ---------------------------------------------------------------------------

def test_a_failed_test_with_the_schema_unchanged_rolls_back_and_names_the_snapshot_to_expire():
    fake = Fake()
    s0 = fake.seed()
    fake.dbt_code, fake.dbt_status = 1, "fail"
    code, expire = w.run(ctx(), fake)
    failed = sorted(set(fake.tables[OUT]["snaps"]) - {s0})  # the CREATE's empty snapshot and the INSERT's
    assert len(failed) == 2 and code == 1 and fake.tables[OUT]["main"] == s0 and fake.tables[OUT]["tag"] == s0
    assert ("builder", f'ALTER TABLE {k2.quote_relation(OUT)} EXECUTE rollback_to_snapshot({s0})') in fake.statements
    assert expire == [{"table": OUT, "ids": failed}]
    (rb,) = [r for r in fake.records if r["event"] == "rolled_back"]
    assert (rb["snapshot_before"], rb["snapshot_after"], rb["dbt_invocation_id"]) == (s0, s0, UUID)
    assert fake.violations == []


def test_a_failed_build_that_changed_the_schema_is_restored_by_create_or_replace():
    fake = Fake()
    s0 = fake.seed()
    fake.build[OUT], fake.dbt_code, fake.dbt_status = V2, 1, "fail"
    code, expire = w.run(ctx(), fake)
    t = fake.tables[OUT]
    assert code == 1 and t["schema"] == V1 and t["snaps"][t["main"]][0] == V1 and t["tag"] == s0
    assert any(s.startswith("CREATE OR REPLACE TABLE") and s.endswith(f"FOR VERSION AS OF BIGINT '{s0}'")
               for _, s in fake.statements)
    restored = t["main"]
    assert expire == [{"table": OUT, "ids": sorted(set(t["snaps"]) - {s0, restored})}] and restored not in expire[0]["ids"]


def test_a_failed_first_build_drops_the_table_it_made_and_leaves_the_results_table():
    fake = Fake()
    fake.dbt_code, fake.dbt_status = 1, "fail"
    fake.build[OUT] = V1
    code, expire = w.run(ctx(), fake)
    assert (code, expire) == (1, []) and OUT not in fake.tables
    assert ("builder", f"DROP TABLE {k2.quote_relation(OUT)}") in fake.statements
    assert "governance_build.access_canary__base.dq_test_results" in fake.tables  # not an output: never restored
    assert not any("dq_test_results" in s for _, s in fake.statements)


def test_a_build_error_exits_2_and_restores():
    fake = Fake()
    s0 = fake.seed()
    fake.dbt_code, fake.dbt_status = 2, "error"
    assert w.run(ctx(), fake)[0] == 2 and fake.tables[OUT]["main"] == s0
    assert events(fake, "access_canary/r1") == [("started", OUT), ("rolled_back", OUT)]


def test_a_failed_restore_exits_3():
    fake = Fake()
    fake.seed()
    fake.dbt_code, fake.dbt_status, fake.fail_on = 1, "fail", "rollback_to_snapshot"
    assert w.run(ctx(), fake)[0] == 3


def test_a_restore_by_create_or_replace_keeps_the_contracts_partitioning_and_sort():
    sql = w.restore_statement(OUT, 5, True, V1, V2, ("region", "day(event_ts)"), ("id",))
    assert sql == (f"CREATE OR REPLACE TABLE {k2.quote_relation(OUT)} WITH (partitioning = ARRAY['region', 'day(event_ts)'], "
                   f"sorted_by = ARRAY['id']) AS SELECT * FROM {k2.quote_relation(OUT)} FOR VERSION AS OF BIGINT '5'")
    forged = w.restore_statement(OUT, 5, True, V1, V2, ("x']) AS SELECT 1 --",))
    assert "ARRAY['x'']) AS SELECT 1 --']" in forged  # one literal, never SQL
    fake = Fake()
    fake.seed()
    fake.build[OUT], fake.dbt_code, fake.dbt_status = V2, 1, "fail"
    assert w.run(ctx(), fake)[0] == 1
    assert any("WITH (partitioning = ARRAY['region'])" in s for _, s in fake.statements if s.startswith("CREATE OR REPLACE TABLE"))


def test_a_tagged_table_is_never_dropped():
    with pytest.raises(w.Refused):
        w.restore_statement(OUT, None, True, None, V1)
    assert w.restore_statement(OUT, 5, True, V1, dict(reversed(V1.items()))).startswith("CREATE OR REPLACE TABLE")  # order counts


# ---- W1-16: publish ----------------------------------------------------------------------------

def test_a_pass_moves_every_outputs_tag_in_one_compare_and_set_commit():
    fake = Fake(views=(VIEW, VIEW2))
    s0, t0 = fake.seed(OUT), fake.seed(OUT2)
    assert w.run(ctx(outputs=((OUT, VIEW), (OUT2, VIEW2))), fake) == (0, [])
    (changes,) = fake.commits
    tested = {OUT: fake.tables[OUT]["main"], OUT2: fake.tables[OUT2]["main"]}
    assert [c["requirements"] for c in changes] == [
        [{"type": "assert-ref-snapshot-id", "ref": "main", "snapshot-id": tested[OUT]},
         {"type": "assert-ref-snapshot-id", "ref": "audited", "snapshot-id": s0}],
        [{"type": "assert-ref-snapshot-id", "ref": "main", "snapshot-id": tested[OUT2]},
         {"type": "assert-ref-snapshot-id", "ref": "audited", "snapshot-id": t0}]]
    assert all(fake.tables[r]["tag"] == tested[r] for r in tested)
    assert [(r["event"], r.get("snapshot_after")) for r in fake.records if r["run_id"] == "access_canary/r1"][-2:] == [
        ("audited", tested[OUT]), ("audited", tested[OUT2])]
    assert not [s for _, s in fake.statements if "VIEW" in s]  # no column changed: the tag move is the publish
    assert fake.violations == []


def test_a_schema_change_narrows_then_settles_before_the_tag_and_widens_after_it(monkeypatch):
    fake = Fake()
    fake.seed()
    fake.build[OUT] = V2
    order = []
    fake.after_dbt = lambda f: order.append("dbt")
    real_sql, real_commit = fake.sql, fake.commit
    fake.sql = lambda role, s: (order.append(re.findall(r'SELECT (.+?) FROM', s)[0]), real_sql(role, s))[1]
    fake.commit = lambda wh, ch: (order.append("commit"), real_commit(wh, ch))[1]
    monkeypatch.setattr(w, "VIEW_SETTLE_S", 0.25)
    monkeypatch.setattr(w.time, "sleep", lambda s: order.append(f"settle {s}"))
    assert w.run(ctx(), fake)[0] == 0
    assert order == ["dbt", '"id", "region"', "settle 0.25", "commit", '"id", "region", "amount"']
    assert fake.views[VIEW.relation] == V2 and fake.violations == []


def test_a_first_publish_creates_the_view_after_the_tag():
    fake = Fake()
    assert w.run(ctx(), fake)[0] == 0
    assert fake.views[VIEW.relation] == V1 and fake.tables[OUT]["tag"] == fake.tables[OUT]["main"]
    assert fake.commits[0][0]["requirements"][1] == {"type": "assert-ref-snapshot-id", "ref": "audited", "snapshot-id": None}
    assert fake.violations == []


def test_a_409_exits_3_with_views_narrowed_and_the_tag_unmoved():
    fake = Fake()
    s0 = fake.seed()
    fake.build[OUT], fake.commit_status = V2, 409
    assert w.run(ctx(), fake)[0] == 3
    assert fake.tables[OUT]["tag"] == s0 and fake.views[VIEW.relation] == {"id": "bigint", "region": "varchar"}
    assert "audited" not in [e for e, _ in events(fake, "access_canary/r1")] and fake.violations == []


def test_a_write_after_the_tested_read_fails_the_compare_and_set():
    fake = Fake()
    s0 = fake.seed()
    real = fake.commit
    fake.commit = lambda wh, ch: (fake._snap(OUT, V1, False), real(wh, ch))[1]  # main moves before the commit
    assert w.run(ctx(), fake)[0] == 3
    assert fake.tables[OUT]["tag"] == s0 and fake.leaks() == []


def test_a_tag_moved_while_the_views_narrow_fails_the_compare_and_set():
    fake = Fake()
    fake.seed()
    fake.build[OUT] = V2
    real, moved = fake.sql, 999

    def sql(role, stmt):  # another publisher, between this run's reads and its commit; main stays the tested one
        real(role, stmt)
        fake.tables[OUT]["snaps"][moved] = (V1, True)
        fake.tables[OUT]["tag"] = moved
    fake.sql = sql
    assert w.run(ctx(), fake)[0] == 3 and fake.tables[OUT]["tag"] == moved
    assert "audited" not in [e for e, _ in events(fake, "access_canary/r1")]


def test_a_tag_moved_during_the_build_exits_3_and_no_view_is_touched():
    fake = Fake()
    fake.seed()
    fake.build[OUT] = V2
    fake.after_dbt = lambda f: f.tables[OUT].update(tag=f.tables[OUT]["main"])
    assert w.run(ctx(), fake)[0] == 3
    assert not [s for _, s in fake.statements if "VIEW" in s] and fake.commits == []


def test_no_answer_from_the_catalog_on_the_commit_exits_3_narrowed():
    fake = Fake()
    fake.seed()
    fake.build[OUT] = V2

    def unreachable(wh, ch):
        raise w.catalog_drift.Unreachable("timed out")
    fake.commit = unreachable
    assert w.run(ctx(), fake)[0] == 3 and fake.views[VIEW.relation] == {"id": "bigint", "region": "varchar"}


def test_no_common_column_takes_the_deliberate_path_and_never_leaks():
    fake = Fake()
    fake.seed()
    fake.build[OUT] = {"id": "varchar", "region": "bigint"}  # every common name retyped
    assert w.run(ctx(), fake)[0] == 3  # published, and pages
    assert fake.tables[OUT]["tag"] == fake.tables[OUT]["main"] and fake.views[VIEW.relation] == fake.build[OUT]
    assert fake.leaks() == []  # readers' view failed closed between the commit and the widen


@pytest.mark.parametrize("crash", ["narrow", "tag", "widen"])
def test_a_crash_at_each_point_of_the_publish_never_exposes_untested_data(crash):
    fake = Fake()
    fake.seed()
    fake.build[OUT], fake.crash = V2, crash
    with pytest.raises(Crash):
        w.run(ctx(), fake)
    assert fake.violations == []


ORPHAN = "20261127_010203_00042_orph1"


def test_a_commit_after_the_tests_by_a_query_dbt_did_not_run_is_refused_and_never_tagged():
    # an orphaned CTAS of an earlier run commits between this run's tests and the publish (review Q1)
    fake = Fake()
    s0 = fake.seed()
    fake.after_dbt = lambda f: f._snap(OUT, V1, False, query_id=ORPHAN)
    assert w.run(ctx(), fake)[0] == 3
    assert fake.tables[OUT]["tag"] == s0 and fake.commits == [] and fake.leaks() == []
    assert not [s for _, s in fake.statements if "VIEW" in s]


@pytest.mark.parametrize("lacking", ["dbt", "snapshot"])
def test_with_a_query_id_missing_on_one_side_the_dbt_invocations_time_decides(lacking):
    fake = Fake()
    fake.seed()
    unnamed = lambda f: f.meta[f.tables[OUT]["main"]].update(query_id=None)  # noqa: E731
    fake.report_queries = fake.list_queries = lacking != "dbt"
    fake.after_dbt = None if lacking == "dbt" else unnamed
    assert w.run(ctx(), fake)[0] == 0  # committed inside the invocation
    tagged = fake.tables[OUT]["tag"]
    later = datetime.now(timezone.utc) + timedelta(hours=1)
    fake.after_dbt = lambda f: (unnamed(f), f.meta[f.tables[OUT]["main"]].update(committed_at=later))
    assert w.run(ctx(run="access_canary/r2"), fake)[0] == 3  # committed after dbt returned
    assert fake.tables[OUT]["tag"] == tagged and fake.leaks() == []


def test_an_empty_table_published_by_its_create_which_dbt_never_reports_is_its_own_commit():
    # live, 2026-11-27: governance.quality-results built test_results with no rows; main was the
    # CREATE OR REPLACE's snapshot, and run_results named only the INSERT, which committed nothing
    fake = Fake()
    fake.seed()
    fake.rows = False
    assert w.run(ctx(), fake)[0] == 0
    main = fake.tables[OUT]["main"]
    assert fake.tables[OUT]["tag"] == main and fake.meta[main]["query_id"] in fake.tagged(fake.tags[-1])
    assert fake.violations == []


def test_each_run_has_its_own_client_tag_so_an_earlier_runs_orphan_is_refused():
    # run r1's statement outlives it (its client gone) and commits after r2's tests: it carries r1's tag
    fake = Fake()
    fake.seed()
    assert w.run(ctx(), fake)[0] == 0
    tagged = fake.tables[OUT]["tag"]

    def orphan(f):
        f.listed[ORPHAN] = [f.tags[0]]
        f._snap(OUT, V1, False, query_id=ORPHAN)
    fake.after_dbt = orphan
    assert w.run(ctx(run="access_canary/r1"), fake)[0] == 3  # a retry of the same run id: a new tag all the same
    assert fake.tags[0] != fake.tags[1] and all(re.fullmatch(r"k2-dbt-[0-9a-f]{32}", t) for t in fake.tags)
    assert fake.tables[OUT]["tag"] == tagged and fake.leaks() == []


def test_only_well_formed_query_ids_count_as_reported():
    results = {"results": [{"adapter_response": {"query_id": "20261127_000000_00001_abcde"}}, {"adapter_response": {}},
                           {"adapter_response": {"query_id": "x' OR 1=1"}}, {"status": "pass"}, {"adapter_response": None}]}
    assert w.reported(results) == {"20261127_000000_00001_abcde"} and w.reported(None) == set()


def test_an_orphaned_builder_query_is_killed_before_reconcile_reads_anything():
    fake = Fake()
    fake.seed()
    fake.orphans = [ORPHAN, "20261127_010203_00043_orph2"]
    real = fake.history

    def history(product):  # reconcile's first read
        assert fake.orphans == [] and fake.kills == [ORPHAN, "20261127_010203_00043_orph2"]
        return real(product)
    fake.history = history
    assert w.run(ctx(), fake) == (0, [])


def test_a_builder_query_that_outlives_the_kill_exits_3_before_anything_is_read(monkeypatch):
    monkeypatch.setattr(w, "ORPHAN_WAIT", 0)
    fake = Fake()
    fake.seed()
    before = list(fake.records)
    fake.orphans, fake.unkillable = [ORPHAN], True
    fake.history = lambda product: pytest.fail("reconcile read the run records")
    assert w.run(ctx(), fake) == (3, []) and fake.kills == [ORPHAN]
    assert fake.dbt_calls == [] and fake.statements == [] and fake.records == before


def test_the_live_orphan_calls_list_the_builders_own_and_cancel_only_a_query_id(monkeypatch):
    live = object.__new__(w.Live)
    live.ctx = ctx()
    sent = []
    listing = [{"queryId": ORPHAN, "state": "RUNNING", "session": {"user": "dbt_access_canary"}},
               {"queryId": "20261127_010203_00043_done1", "state": "FINISHED", "session": {"user": "dbt_access_canary"}},
               {"queryId": "20261127_010203_00044_fail1", "state": "FAILED", "session": {"user": "dbt_access_canary"}},
               {"queryId": "20261127_010203_00045_other", "state": "RUNNING", "session": {"user": "dbt_other"}}]
    monkeypatch.setattr(live, "rest", lambda method, path: sent.append((method, path)) or (listing if method == "GET" else None),
                        raising=False)
    assert live.running() == [ORPHAN] and sent == [("GET", "/v1/query")]
    tag = "k2-dbt-" + "a" * 32
    listing[1]["session"]["clientTags"] = [tag]  # this run's statement
    listing[2]["session"]["clientTags"] = ["k2-dbt-" + "b" * 32]  # an earlier run's
    listing[3]["session"]["clientTags"] = [tag]  # another user's, the tag copied
    listing.append({"queryId": "x' OR 1=1", "state": "FINISHED", "session": {"user": "dbt_access_canary", "clientTags": [tag]}})
    assert live.tagged(tag) == {"20261127_010203_00043_done1"}
    live.kill(ORPHAN)
    assert sent[-1] == ("DELETE", f"/v1/query/{ORPHAN}")
    for bad in ("20261127_010203_00042_orph1/../../v1/node", "", "x"):
        with pytest.raises(w.Refused):
            live.kill(bad)

    def refused(method, path):
        raise w.urllib.error.HTTPError(path, 403, "Forbidden", {}, None)
    monkeypatch.setattr(live, "rest", refused, raising=False)
    with pytest.raises(w.Refused, match="HTTP 403"):
        live.kill(ORPHAN)


# ---- W1-17: reconcile --------------------------------------------------------------------------

def test_a_clean_state_reconciles_to_nothing():
    fake = Fake()
    fake.seed()
    before = list(fake.records)
    w.reconcile(ctx(), fake)
    assert fake.statements == [] and fake.records == before


def test_an_unfinished_run_is_restored_to_its_tag_and_reconciled():
    fake = Fake()
    s0 = fake.seed()
    fake.records.append(dict(run_id="access_canary/r0", product_id="governance.access-canary", task="build",
                             event="started", table_name=OUT, snapshot_before=s0, snapshot_after=None))
    fake._snap(OUT, V2, False)  # the dead run's build
    w.reconcile(ctx(), fake)
    t = fake.tables[OUT]
    assert t["schema"] == V1 and t["snaps"][t["main"]][0] == V1 and t["tag"] == s0  # rows and schema of the tag
    assert (fake.records[-1]["event"], fake.records[-1]["run_id"], fake.records[-1]["snapshot_after"]) == (
        "reconciled", "access_canary/r0", t["main"])
    n = len(fake.statements)
    w.reconcile(ctx(), fake)  # main is the recorded restore: clean, nothing more to do
    assert len(fake.statements) == n and fake.violations == []


def test_an_unfinished_run_on_a_never_tagged_table_drops_it():
    fake = Fake()
    fake.seed(tagged=False)
    fake.records.append(dict(run_id="access_canary/r0", product_id="governance.access-canary", task="build",
                             event="started", table_name=OUT, snapshot_before=None, snapshot_after=None))
    w.reconcile(ctx(), fake)
    assert OUT not in fake.tables and fake.records[-1]["event"] == "reconciled"


class Catalog:
    """catalog_drift.Catalog over a Fake's tables and views: what Lakekeeper answers of them."""

    def __init__(self, fake, warehouse):
        self.fake, self.warehouse = fake, warehouse

    def _tables(self):
        return {tuple(r.split(".")[1:]): t for r, t in self.fake.tables.items() if r.startswith(f"{self.warehouse}_build.")}

    def namespaces(self):
        return ["access_canary", "access_canary__base"]

    def tables(self, ns):
        return [name for s, name in self._tables() if s == ns]

    def views(self, ns):
        return [r.split(".")[2] for r in [*self.fake.views, *self.fake.tmp_views] if r.split(".")[1] == ns]

    def table(self, ns, name):
        t = self._tables().get((ns, name))
        if t is None:
            return None
        at = f"s3://lake/{ns}/{name}"
        return {"location": at, "current-schema-id": t["main"],
                "refs": {**{ref: {"type": kind, "snapshot-id": t[key]} for ref, kind, key in (("main", "branch", "main"), ("audited", "tag", "tag"))
                            if t[key] is not None}, **{name: {"type": "tag", "snapshot-id": sid} for name, sid in t.get("asof", {}).items()}},
                "snapshots": [{"snapshot-id": s, "schema-id": s, "manifest-list": f"{at}/metadata/snap-{s}.avro"} for s in t["snaps"]],
                "snapshot-log": [{"snapshot-id": s} for s in t["snaps"]],
                "schemas": [{"schema-id": s, "fields": [{"name": c} for c in cols]} for s, (cols, _) in t["snaps"].items()]}

    def view(self, ns, name):
        rel = f"{self.warehouse}.{ns}.{name}"
        if rel not in self.fake.views:
            return None
        v = self.fake.view_of.get(build_rel(rel, "__base")) or {sv.relation: sv for x in self.fake.view_of.values() for sv in slot_views(x)}[rel]
        return {"properties": {w.catalog_drift.OWNER_PROPERTY: v.owner}, "current-version-id": 1,
                "versions": [{"version-id": 1, "representations": [{"dialect": "trino", "sql": self.fake.view_sql(v)}]}]}


class Catalogued(Fake):
    """A Fake whose drift check is catalog_drift.drift itself over Catalog: the lines it really says."""

    def drift(self):
        views = {("governance", "access_canary"): {v.relation.split(".")[2]: {"view": v, "base": tuple(v.base.split(".")[1:]), "record": rel}
                                                  for rel, v in self.view_of.items()}}
        tables = {("governance", "access_canary__base"): {v.base.split(".")[2] for v in self.view_of.values()}}
        want = {"namespaces": {"governance": {"access_canary", "access_canary__base"}}, "tables": tables, "views": views,
                "pending_tables": tables, "results": {("governance", "access_canary__base")}, "sql": w.catalog_drift.generated_sql}
        slotted = getattr(self, "slotted", False)  # the release lists day slots: expected() reads them so (I-9)
        if slotted:
            want["slots"] = {("governance", "access_canary"): {sv.relation.split(".")[2]: {"view": sv, "base": tuple(v.base.split(".")[1:]), "record": rel,
                                                                                         "tag": k2.slot_tag(sv.slot)}
                                                             for rel, v in self.view_of.items() for sv in slot_views(v)}}
        def newest(rel):
            return next((r["snapshot_after"] for r in reversed(self.records) if r["table_name"] == rel and r["event"] == "audited"), None)
        def audited(rel):
            return {r["snapshot_after"] for r in self.records if r["table_name"] == rel and r["event"] == "audited"}
        real, w.catalog_drift.Catalog = w.catalog_drift.Catalog, lambda uri, warehouse: Catalog(self, warehouse)
        try:
            found = w.catalog_drift.drift("http://lakekeeper", want, newest, only={("governance", "access_canary"), ("governance", "access_canary__base")},
                                          left=[], **({"audited_snapshots": audited} if slotted else {}), today=w.today())
        finally:
            w.catalog_drift.Catalog = real
        return {**found, "differences": found["differences"] + self.extra_drift}


def lost(views=(VIEW,)):
    """After a restore's drill: each output published, then OUT's table recreated empty (no snapshot,
    no tag, the backup's schema) with its audited record and its view kept."""
    fake = Catalogued(views)
    for rel in fake.view_of:
        fake.seed(rel)
    fake.tables[OUT] = {"snaps": {}, "schema": dict(V1), "main": None, "tag": None, "asof": {}}  # a new table: no ref of the old one
    return fake


def test_a_full_refresh_builds_a_lost_output_again_as_a_first_build():
    fake = lost()
    assert len(fake.drift()["differences"]) == 2  # the view over a base with no tag, the tag: what a restore leaves
    def during(f):  # dbt's commit, untested until its tests end: no view may read it
        assert VIEW.relation not in f.views
    fake.after_dbt = during
    assert w.run(ctx(full_refresh=True), fake) == (0, [])
    t = fake.tables[OUT]
    assert t["tag"] == t["main"] and t["snaps"][t["tag"]][1] and fake.views[VIEW.relation] == V1 and fake.violations == []
    assert [s.split(" SECURITY")[0] for r, s in fake.statements if r == "publisher"] == [
        'DROP VIEW "governance_build"."access_canary"."events"', 'CREATE OR REPLACE VIEW "governance_build"."access_canary"."events"']
    assert events(fake, "access_canary/r1") == [("reconciled", OUT), ("started", OUT), ("audited", OUT)]
    assert fake.drift()["differences"] == []


def test_a_lost_output_whose_rebuild_fails_its_tests_is_built_by_the_next_rebuild():
    fake = lost()
    fake.dbt_code, fake.dbt_status = 1, "fail"
    assert w.run(ctx(full_refresh=True), fake) == (1, [])
    assert OUT not in fake.tables and VIEW.relation not in fake.views  # what a first build's failure leaves
    fake.dbt_code, fake.dbt_status = 0, "pass"
    assert w.run(ctx(run="access_canary/r2", full_refresh=True), fake) == (0, [])
    t = fake.tables[OUT]
    assert t["tag"] == t["main"] and fake.views[VIEW.relation] == V1 and fake.violations == [] and fake.drift()["differences"] == []


def test_a_lost_output_whose_rebuild_was_killed_after_dbt_committed_is_built_again():
    fake = lost()
    def killed(f):
        raise Crash
    fake.after_dbt = killed
    with pytest.raises(Crash):
        w.run(ctx(full_refresh=True), fake)
    untested = fake.tables[OUT]["main"]
    assert untested is not None and fake.tables[OUT]["tag"] is None
    fake.after_dbt = None
    assert w.run(ctx(run="access_canary/r2", full_refresh=True), fake) == (0, [])
    assert [(r["run_id"], r["snapshot_before"]) for r in fake.records if r["event"] == "reconciled"] == [
        ("access_canary/r1", None), ("access_canary/r1", untested)]  # the dead run's own row: its main dropped
    t = fake.tables[OUT]
    assert t["tag"] == t["main"] and untested not in t["snaps"] and fake.views[VIEW.relation] == V1 and fake.violations == []


def test_a_lost_output_beside_a_published_one_is_built_again_through_the_drift_lines_it_names():
    fake = lost(views=(VIEW, VIEW2))
    two = ctx(outputs=((OUT, VIEW), (OUT2, VIEW2)), full_refresh=True)
    seen, real = [], fake.drift
    def drift():
        found = real()
        seen.extend(found["differences"])
        return found
    fake.drift = drift
    fake.dbt_code, fake.dbt_status = 1, "fail"
    assert w.run(two, fake)[0] == 1
    fake.dbt_code, fake.dbt_status = 0, "pass"
    assert w.run(dataclasses.replace(two, run_id="access_canary/r2"), fake) == (0, [])
    assert set(seen) == w.lost_lines(two, two.outputs[0])  # the tag, then the table, missing; the view missing in both
    assert fake.views[VIEW.relation] == V1 and fake.violations == [] and real()["differences"] == []


@pytest.mark.parametrize("decoy", [
    "DRIFT tag governance.access_canary__base.events: 'audited' names snapshot 5, never this table's main (not in its snapshot log): "
    "a moved or grafted tag",
    "DRIFT tag governance.x.access_canary__base.events: no 'audited' tag",  # another table whose name ends the same
])
def test_a_full_refresh_still_refuses_any_other_line_on_a_lost_output(decoy):
    fake = lost()
    fake.extra_drift = [decoy]
    assert w.run(ctx(full_refresh=True), fake) == (3, []) and fake.dbt_calls == []


def test_a_run_that_is_not_a_full_refresh_refuses_a_lost_output_and_changes_nothing():
    fake = lost()
    assert w.run(ctx(), fake) == (3, []) and fake.dbt_calls == [] and fake.statements == [] and VIEW.relation in fake.views


def test_a_full_refresh_refuses_a_missing_tag_whose_audited_snapshot_is_still_held():
    fake = Catalogued()
    fake.seed()
    fake.tables[OUT]["tag"] = None  # its tested rows are still here: a tag removed, not a table lost
    assert w.run(ctx(full_refresh=True), fake) == (3, []) and fake.dbt_calls == [] and fake.statements == []


def test_a_tag_ahead_of_the_records_gets_its_audited_row_and_its_view():
    fake = Fake()
    fake.seed()
    s1 = fake._snap(OUT, V2, True)
    fake.records.append(dict(run_id="access_canary/r0", product_id="governance.access-canary", task="build",
                             event="started", table_name=OUT, snapshot_before=None, snapshot_after=None))
    fake.tables[OUT]["tag"] = s1  # it died after the commit
    fake.views[VIEW.relation] = {"id": "bigint", "region": "varchar"}  # narrowed
    w.reconcile(ctx(), fake)
    assert (fake.records[-1]["event"], fake.records[-1]["snapshot_after"], fake.records[-1]["run_id"]) == (
        "audited", s1, "access_canary/r0")
    assert fake.views[VIEW.relation] == V2 and fake.drift()["differences"] == []


def test_a_tag_no_unfinished_run_explains_exits_3_before_dbt():
    fake = Fake()
    fake.seed()
    fake.tables[OUT]["tag"] = fake._snap(OUT, V1, True)  # moved by someone, the records say otherwise
    assert w.run(ctx(), fake) == (3, []) and fake.dbt_calls == []


def test_any_drift_left_after_the_repairs_exits_3_before_dbt():
    fake = Fake()
    fake.seed()
    fake.extra_drift = ["DRIFT view governance.access_canary.planted: the release declares no such view"]
    assert w.run(ctx(), fake) == (3, []) and fake.dbt_calls == []


def test_a_rerun_with_the_same_run_id_is_idempotent():
    fake = Fake()
    fake.seed()
    fake.build[OUT], fake.crash = V2, "narrow"
    with pytest.raises(Crash):
        w.run(ctx(), fake)
    fake.crash = None
    assert w.run(ctx(), fake) == (0, []) and w.run(ctx(), fake) == (0, [])
    assert fake.violations == [] and fake.drift()["differences"] == []


@pytest.mark.parametrize("crash,first_run_left", [("narrow", "reconciled"), ("tag", "audited"), ("widen", "audited")])
def test_after_a_crash_at_each_point_of_the_publish_the_next_run_finishes_it(crash, first_run_left):
    fake = Fake()
    fake.seed()
    fake.build[OUT], fake.crash = V2, crash
    with pytest.raises(Crash):
        w.run(ctx(), fake)
    assert fake.violations == []
    fake.crash = None
    assert w.run(ctx(run="access_canary/r2"), fake) == (0, [])
    assert fake.violations == []
    assert events(fake, "access_canary/r1")[-1] == (first_run_left, OUT)
    t = fake.tables[OUT]
    assert t["tag"] == t["main"] and fake.views[VIEW.relation] == V2 and fake.drift()["differences"] == []


# ---- dbt's own relations a failed build leaves (2026-12-01) ------------------------------------

TMP = OUT + "__dbt_tmp"
TMP_LINE = "DRIFT view governance.access_canary__base.events__dbt_tmp: the release declares no such view (it claims owner None)"


def merge_fails(f):  # dbt-trino's incremental merge: its temporary view made, then the MERGE fails and dbt never drops it
    f.tmp_views.add(TMP)


def test_a_build_that_fails_after_making_its_temporary_view_leaves_none_and_exits_with_its_own_error():
    fake = Catalogued()
    s0 = fake.seed()
    fake.dbt_code, fake.dbt_status, fake.after_dbt = 1, "error", merge_fails
    xcom = {}
    assert w.run(ctx(), fake, xcom)[0] == 2 and "transientLeft" not in xcom
    assert not fake.tmp_views and ("builder", f"DROP VIEW {k2.quote_relation(TMP)}") in fake.statements
    assert fake.tables[OUT]["main"] == s0 and fake.drift()["differences"] == []
    fake.dbt_code, fake.dbt_status, fake.after_dbt = 0, "pass", None
    assert w.run(ctx(run="access_canary/r2"), fake) == (0, [])  # the next run is not refused at reconcile


@pytest.mark.parametrize("status,exit_code", [("error", 2), ("fail", 1)])
def test_a_drop_that_fails_is_reported_and_the_builds_own_exit_stands(status, exit_code, capsys):
    fake = Catalogued()
    s0 = fake.seed()
    fake.dbt_code, fake.dbt_status, fake.after_dbt, fake.fail_on = 1, status, merge_fails, "__dbt_tmp"
    xcom = {}
    assert w.run(ctx(), fake, xcom)[0] == exit_code and fake.tables[OUT]["main"] == s0  # restored all the same
    assert xcom["transientLeft"] == [f"{TMP}: RuntimeError: Trino refused the statement"]
    assert f"rollback: {TMP}: RuntimeError" in capsys.readouterr().err
    fake.after_dbt = None
    assert w.run(ctx(run="access_canary/r2"), fake) == (3, []) and len(fake.dbt_calls) == 1  # still drift: the check is not weakened
    fake.fail_on, fake.dbt_code, fake.dbt_status = None, 0, "pass"
    assert w.run(ctx(run="access_canary/r3"), fake) == (0, []) and not fake.tmp_views


def test_a_build_killed_after_making_its_temporary_view_is_cleared_by_the_next_runs_reconcile():
    fake = Catalogued()
    fake.seed()

    def killed(f):  # docker rm -f mid-MERGE: no rollback runs
        merge_fails(f)
        raise Crash
    fake.after_dbt = killed
    with pytest.raises(Crash):
        w.run(ctx(), fake)
    assert fake.drift()["differences"] == [TMP_LINE]  # what refused every kraken_trades build from 04:40 UTC
    fake.after_dbt = None
    assert w.run(ctx(run="access_canary/r2"), fake) == (0, []) and not fake.tmp_views


def test_only_dbts_relations_of_this_products_own_outputs_are_ever_dropped():
    assert w.transient(ctx()) == [TMP, OUT + "__dbt_backup"]
    assert w.transient(ctx(outputs=((f"governance_build.access_canary__base.{'x' * 52}", VIEW),))) == [
        f"governance_build.access_canary__base.{'x' * 52}__dbt_tmp"]  # the backup's name is over 63: none is made
    fake = Fake()
    fake.seed()
    others = {"governance_build.other__base.events__dbt_tmp",  # another product's
              "governance_build.access_canary__base.planted__dbt_tmp",  # beside no output of this one
              "governance_build.access_canary.events__dbt_tmp"}  # not the output's namespace
    fake.tmp_views |= others
    backup = OUT + "__dbt_backup"
    fake.tables[backup] = {**fake.tables[OUT], "snaps": dict(fake.tables[OUT]["snaps"]), "asof": {}}  # a rename left the output's table, its tag with it
    fake.dbt_code, fake.dbt_status, fake.after_dbt = 1, "error", merge_fails
    xcom = {}
    assert w.run(ctx(), fake, xcom)[0] == 2
    assert fake.tmp_views == others and backup in fake.tables
    assert [s for _, s in fake.statements if s.startswith("DROP")] == [f"DROP VIEW {k2.quote_relation(TMP)}"]
    assert xcom["transientLeft"] == [f"{backup}: Refused: it holds tag(s) audited: never dropped"]


def test_the_live_listing_names_each_relation_a_table_or_a_view():
    fake = Fake()
    fake.seed()
    fake.tmp_views.add(TMP)
    live = object.__new__(w.Live)
    live.ctx, live.catalogs = ctx(), {"governance": Catalog(fake, "governance")}
    assert live.present("access_canary__base") == {"events": "table", "events__dbt_tmp": "view"}


def test_the_reconciles_drift_check_covers_this_product_and_holds_tags_to_svc_runs(monkeypatch):
    seen = {}

    def drift(uri, want, newest_audited=None, only=None, today=None):
        seen.update(want=want, only=only, recorded=newest_audited(OUT))
        return {"differences": [], "pending": [], "skipped": []}
    monkeypatch.setattr(w.catalog_drift, "expected", lambda path: "the release")
    monkeypatch.setattr(w.catalog_drift, "drift", drift)
    live = object.__new__(w.Live)
    live.ctx, live.uri, live.conns = ctx(), "http://lakekeeper:8181/catalog", {"runs": "svc.runs"}
    live.k2runs = types.SimpleNamespace(newest_audited=lambda conn, table: 5 if (conn, table) == ("svc.runs", OUT) else None)
    assert live.drift()["differences"] == []
    assert seen == {"want": "the release", "only": {("governance", "access_canary__base"), ("governance", "access_canary")},
                    "recorded": 5}


def test_a_snapshot_id_from_a_run_record_is_parsed_never_spliced():
    fake = Fake()
    fake.seed()
    fake.records.append(dict(run_id="access_canary/r0", product_id="governance.access-canary", task="build",
                             event="audited", table_name=OUT, snapshot_before=None, snapshot_after="1 OR 1=1"))
    assert w.run(ctx(), fake) == (3, []) and fake.statements == []


# ---- W1-7: each input's lag, a degraded publish ---------------------------------------------------

def warn(name):
    return {"unique_id": name, "status": "warn", "adapter_response": {}}


def state(fake):
    """k2runs.state over the fake's records, in the order written."""
    return k2runs.state([{**r, "recorded_at": n} for n, r in enumerate(fake.records)])


def test_a_pass_with_a_warn_publishes_degraded_in_the_xcom_and_every_audited_row():
    fake = Fake(views=(VIEW, VIEW2))
    fake.seed(OUT), fake.seed(OUT2)
    fake.extra_results = [warn(f"test.k2.held_rows_zero_{n}." + "x" * 300) for n in range(7)]
    xcom = {}
    assert w.run(ctx(outputs=((OUT, VIEW), (OUT2, VIEW2))), fake, xcom) == (0, [])
    names = [f"test.k2.held_rows_zero_{n}." + "x" * 300 for n in range(5)]
    assert xcom == {"degraded": True, "warned": [n[:w.WARNED_CHARS] for n in names]}
    audited = [r for r in fake.records if r["run_id"] == "access_canary/r1" and r["event"] == "audited"]
    assert [r["table_name"] for r in audited] == [OUT, OUT2]
    for r in audited:
        assert json.loads(r["detail"]) == xcom and len(r["detail"]) <= 1000  # k2runs.record keeps 1000
    assert not [r for r in fake.records if r["event"] == "started" and "detail" in r]
    assert state(fake) == "degraded"
    assert fake.tables[OUT]["tag"] == fake.tables[OUT]["main"] and fake.violations == []  # published as before


def test_a_pass_with_no_warn_writes_what_it_wrote_before(monkeypatch, capsys):
    fake = Fake()
    fake.seed()
    fake.extra_results = [{"unique_id": "test.k2.ok", "status": "pass"}, {"unique_id": "model.k2.m", "status": "success"}]
    monkeypatch.setattr(w, "load", lambda *a: ctx())
    monkeypatch.setattr(w, "Live", lambda c, env: fake)
    assert w.main(["build", "--release", RELEASE, "--product", "governance.access-canary", "--run-id", "access_canary/r1"]) == 0
    assert capsys.readouterr().out.splitlines()[-1] == '{"exit":0,"expire":[]}'
    (audited,) = [r for r in fake.records if r["run_id"] == "access_canary/r1" and r["event"] == "audited"]
    assert set(audited) == {"run_id", "product_id", "release_id", "task", "started_at", "event", "table_name",
                            "snapshot_before", "snapshot_after", "dbt_invocation_id"}  # no detail, as before
    assert state(fake) == "complete"


@pytest.mark.parametrize("code,status,exit_code", [(1, "fail", 1), (2, "error", 2)])
def test_a_failure_beside_a_warn_rolls_back_and_is_never_degraded(code, status, exit_code):
    fake = Fake()
    s0 = fake.seed()
    fake.dbt_code, fake.dbt_status = code, status
    fake.extra_results = [warn("test.k2.held_rows_zero")]
    xcom = {}
    assert w.run(ctx(), fake, xcom)[0] == exit_code
    assert xcom == {} and fake.tables[OUT]["main"] == s0 and fake.tables[OUT]["tag"] == s0
    assert events(fake, "access_canary/r1") == [("started", OUT), ("rolled_back", OUT)]
    assert not [r for r in fake.records if "degraded" in str(r.get("detail"))]
    statuses = [warn("test.k2.w"), *({"unique_id": f"test.k2.{s}", "status": s} for s in ("fail", "error", "pass", "skipped"))]
    assert w.warned({"results": statuses}) == ["test.k2.w"] and w.warned(None) == []  # only warn is a warn


def test_a_publish_refused_after_a_warn_is_not_degraded():
    fake = Fake()
    fake.seed()
    fake.build[OUT], fake.commit_status = V2, 409
    fake.extra_results = [warn("test.k2.held_rows_zero")]
    xcom = {}
    assert w.run(ctx(), fake, xcom)[0] == 3 and xcom == {}  # nothing published, nothing degraded


def test_each_inputs_lag_is_the_run_start_minus_its_audited_commit_never_below_zero():
    c = ctx()
    fake = Fake()
    fake.seed()
    fake.input_at = c.started_at - timedelta(minutes=90, seconds=30)
    assert w.run(c, fake)[0] == 0
    assert [r["inputs"][0]["lagMinutes"] for r in fake.records if r["event"] == "started"] == [90.5]
    fake.input_at = c.started_at + timedelta(minutes=5)  # published after this run started
    assert w.run(dataclasses.replace(c, run_id="access_canary/r2"), fake)[0] == 0
    assert [r["inputs"][0]["lagMinutes"] for r in fake.records if r["event"] == "started"][-1] == 0.0
    assert w.lag(c.started_at, None) is None


def test_an_optional_input_with_no_snapshot_keeps_lag_null_and_reads_no_commit_time():
    fake = Fake()
    fake.seed()
    fake.inputs[INPUT.relation] = [{}]
    assert w.run(ctx(inputs=(dataclasses.replace(INPUT, required=False),)), fake)[0] == 0
    (started,) = [r for r in fake.records if r["event"] == "started"]
    assert started["inputs"][0]["snapshot"] is None and started["inputs"][0]["lagMinutes"] is None
    assert fake.commit_reads == []


def test_the_commit_time_is_the_snapshots_own_or_before_a_compaction_its_parents():
    def s(sid, ms, op="append", parent=None):
        return {"snapshot-id": sid, "timestamp-ms": ms, "summary": {"operation": op}, "parent-snapshot-id": parent}
    meta = {"snapshots": [s(1, 60_000), s(2, 120_000, "replace", 1), s(3, 180_000, "replace", 2), s(4, 240_000, "overwrite", 3),
                          s(5, 300_000, "replace", 99), s(6, 360_000, "replace", 7), s(7, 420_000, "replace", 6)]}
    at = lambda sid: w.commit_time(meta, sid, OUT).timestamp()  # noqa: E731
    assert w.commit_time(meta, 1, OUT) == datetime(1970, 1, 1, 0, 1, tzinfo=timezone.utc)
    assert (at(3), at(2), at(4)) == (60, 60, 240)  # compactions walk back to the data; a new write is its own
    assert at(5) == 300  # its parent expired: its own time
    assert at(6) in (360, 420)  # a parent cycle ends
    for bad in (None, {}, meta):
        with pytest.raises(w.Refused):
            w.commit_time(bad, 8, OUT)


def test_the_live_commit_time_reads_the_inputs_own_warehouse(monkeypatch):
    opened, read = [], []

    class Catalog:
        def __init__(self, uri, warehouse):
            opened.append(warehouse)

        def table(self, ns, t):
            read.append((ns, t))
            return {"snapshots": [{"snapshot-id": 7, "timestamp-ms": 1_000}]}
    monkeypatch.setattr(w.catalog_drift, "Catalog", Catalog)
    live = object.__new__(w.Live)
    live.ctx, live.uri, live.catalogs = ctx(), "http://lakekeeper:8181/catalog", {}
    for rel in ("lake.kraken_trades.bronze", "fx.ecb_fx__base.rates", "fx.ecb_fx__base.rates"):
        assert live.committed(rel, 7) == datetime(1970, 1, 1, 0, 0, 1, tzinfo=timezone.utc)
    assert opened == ["k2", "fx"] and read == [("kraken_trades", "bronze"), ("ecb_fx__base", "rates"), ("ecb_fx__base", "rates")]
    with pytest.raises(w.Refused):
        live.committed('fx.a"b.c', 7)


# ---- W0-9: compaction after the tests, the one write accepted on top of the tested snapshot -------

DUE = {"data": 13, "small": 13, "partitions": 1, "deletes": w.COMPACT_DELETE_FILES}


def compacting():
    """A tagged output whose files make the next build compact it; `tested` collects main after dbt."""
    fake = Fake()
    fake.seed()
    fake.file_counts[OUT] = dict(DUE)
    fake.tested = []
    fake.after_dbt = lambda f: f.tested.append(f.tables[OUT]["main"])
    return fake


def audited_row(fake, run="access_canary/r1"):
    (row,) = [r for r in fake.records if r["run_id"] == run and r["event"] == "audited"]
    return row


def test_this_runs_compaction_of_the_tested_snapshot_is_what_the_tag_moves_to_and_reconcile_keeps_it():
    fake = compacting()
    s0, xcom = fake.tables[OUT]["tag"], {}
    assert w.run(ctx(incremental=True), fake, xcom) == (0, [])
    t, (tested,) = fake.tables[OUT], fake.tested
    main = t["main"]
    assert t["tag"] == main != tested and fake.meta[main]["operation"] == "replace" and fake.meta[main]["parent"] == tested
    assert fake.optimized == [(OUT, fake.tags[-1])] and fake.meta[main]["query_id"] in fake.tagged(fake.tags[-1])
    (changes,) = fake.commits  # the existing compare-and-set, on the compaction
    assert changes[0]["requirements"] == [{"type": "assert-ref-snapshot-id", "ref": "main", "snapshot-id": main},
                                          {"type": "assert-ref-snapshot-id", "ref": "audited", "snapshot-id": s0}]
    report = {"files": [3, 1], "deleteFiles": [2, 0]}
    assert xcom == {"compacted": [{"table": OUT, **report}]}
    row = audited_row(fake)
    assert row["snapshot_after"] == main and json.loads(row["detail"]) == {"compacted": report}
    assert state(fake) == "complete" and fake.violations == []
    n, m = len(fake.statements), len(fake.records)
    w.reconcile(ctx(run="access_canary/r2", incremental=True), fake)  # the next build's reconcile changes nothing
    assert (len(fake.statements), len(fake.records), fake.tables[OUT]["main"]) == (n, m, main)


@pytest.mark.parametrize("forged", [
    {"parent": 999}, {"parent": None},  # on another snapshot than the tested one
    {"operation": "append"}, {"operation": "overwrite"}, {"operation": "delete"},  # rows written, not files rewritten
    {"records": "9"}, {"position_deletes": "1"},  # a row lost or gained
    {"equality_deletes": "1"}, {"records": None},  # rows no summary counts
    {"query_id": ORPHAN}, {"query_id": None}])  # another statement's commit
def test_any_other_snapshot_on_top_of_the_tested_one_is_refused_rolled_back_and_never_tagged(forged):
    fake = compacting()
    s0, xcom = fake.tables[OUT]["tag"], {}
    fake.compaction = forged
    assert w.run(ctx(incremental=True), fake, xcom)[0] == 3 and xcom == {}
    (tested,) = fake.tested
    assert ("builder", f"ALTER TABLE {k2.quote_relation(OUT)} EXECUTE rollback_to_snapshot({tested})") in fake.statements
    assert fake.tables[OUT]["main"] == tested and fake.tables[OUT]["tag"] == s0 and fake.commits == []
    assert "audited" not in [e for e, _ in events(fake, "access_canary/r1")] and fake.leaks() == []
    fake.compaction, fake.after_dbt = {}, None
    assert w.run(ctx(run="access_canary/r2", incremental=True), fake) == (0, [])  # reconciled, then published
    assert fake.drift()["differences"] == [] and fake.violations == []


def test_a_write_under_the_runs_own_client_tag_after_the_compaction_is_refused_and_rolled_back():
    # finding 5: built_here passes any commit by a statement carrying the run's client tag; after the
    # tests only the run's own compaction is, and an append on top of it under the same tag is not
    fake = compacting()
    s0 = fake.tables[OUT]["tag"]
    fake.after_optimize = lambda f: f._snap(OUT, V1, False, f.query(f.tags[-1]))
    assert w.run(ctx(incremental=True), fake)[0] == 3
    assert fake.tables[OUT]["main"] == fake.tested[0] and fake.tables[OUT]["tag"] == s0 and fake.commits == [] and fake.leaks() == []


def refuse_files(rel, partitioned):
    raise RuntimeError("Column 'partition' cannot be resolved")


@pytest.mark.parametrize("how,why", [("refused", "RuntimeError: Access Denied: Cannot execute table procedure OPTIMIZE"),
                                     ("nothing", "optimize rewrote nothing"),
                                     ("files", "RuntimeError: Column 'partition' cannot be resolved")])
def test_an_optimize_that_fails_or_commits_nothing_publishes_the_tested_snapshot_and_says_why(how, why):
    fake = compacting()
    if how == "refused":
        fake.optimize_error = why.removeprefix("RuntimeError: ")
    elif how == "nothing":
        fake.optimize_commits = False
    else:
        fake.files = refuse_files
    xcom = {}
    assert w.run(ctx(incremental=True), fake, xcom) == (0, [])
    assert fake.tables[OUT]["tag"] == fake.tables[OUT]["main"] == fake.tested[0]
    assert xcom == {"compactionSkipped": [{"table": OUT, "why": why[:w.COMPACTION_WHY_CHARS]}]}
    assert json.loads(audited_row(fake)["detail"]) == {"compactionSkipped": why[:w.COMPACTION_WHY_CHARS]}
    assert fake.violations == []


def test_a_table_model_is_never_compacted_whatever_its_files():
    fake = compacting()
    fake.file_counts[OUT] = {"data": 500, "small": 500, "partitions": 1, "deletes": 500}
    xcom = {}
    assert w.run(ctx(), fake, xcom) == (0, []) and xcom == {} and fake.optimized == []
    assert "detail" not in audited_row(fake)


S, D = w.COMPACT_SMALL_FILES, w.COMPACT_DELETE_FILES


@pytest.mark.parametrize("files,due", [
    ({"data": 1, "small": 1, "partitions": 1, "deletes": 0}, False),
    ({"data": S, "small": S, "partitions": 1, "deletes": D - 1}, False),  # one under each
    ({"data": S + 1, "small": S + 1, "partitions": 1, "deletes": 0}, True),
    ({"data": 2, "small": 2, "partitions": 1, "deletes": D}, True),
    ({"data": 400, "small": 20 + S - 1, "partitions": 20, "deletes": 0}, False),  # a file a day, a day's builds short
    ({"data": 400, "small": 20 + S, "partitions": 20, "deletes": 0}, True)])
def test_compaction_is_due_only_at_its_thresholds_and_a_skip_records_nothing(files, due):
    assert (w.needs_compaction(files) is not None) == due
    fake = Fake()
    fake.seed()
    fake.file_counts[OUT] = files
    xcom = {}
    assert w.run(ctx(incremental=True), fake, xcom) == (0, [])
    assert bool(fake.optimized) == due and set(xcom) == ({"compacted"} if due else set())
    assert ("detail" in audited_row(fake)) == due


def test_a_degraded_publish_beside_a_skipped_compaction_keeps_its_detail_whole():
    fake = compacting()
    fake.optimize_error = "Access Denied: " + "x" * 500
    fake.extra_results = [warn(f"test.k2.held_rows_zero_{n}." + "x" * 300) for n in range(7)]
    assert w.run(ctx(incremental=True), fake)[0] == 0
    detail = audited_row(fake)["detail"]
    assert len(detail) <= 1000 and json.loads(detail)["degraded"] is True  # k2runs.record keeps 1000
    assert len(json.loads(detail)["compactionSkipped"]) == w.COMPACTION_WHY_CHARS and state(fake) == "degraded"


def test_a_crash_between_the_compaction_and_the_tag_commit_leaves_the_tag_and_the_next_run_publishes():
    fake = compacting()
    s0 = fake.tables[OUT]["tag"]
    fake.crash = "narrow"
    with pytest.raises(Crash):
        w.run(ctx(incremental=True), fake)
    assert fake.tables[OUT]["tag"] == s0 and fake.violations == []
    fake.crash = None
    assert w.run(ctx(run="access_canary/r2", incremental=True), fake) == (0, [])
    t = fake.tables[OUT]
    assert t["tag"] == t["main"] and fake.drift()["differences"] == [] and fake.violations == []


def test_only_an_output_whose_model_is_incremental_is_compacted():
    marked = w.ctx_from(RELEASE, Path("/r"), "governance.access-canary", "access_canary/r1", PIPELINE, VIEWS, {}, SCHEMAS,
                        frozenset({"events"}))
    assert marked.outputs[0].incremental and not ctx_from().outputs[0].incremental


def test_the_live_compaction_reads_files_and_snapshots_and_optimizes_under_the_runs_tag():
    live = object.__new__(w.Live)
    live.ctx, asked = ctx(), []
    rows = {"$files": [(5, 4, 2, 3)], "$snapshots": [("t", "q", 7, "replace", "10", "0", "0", "1", "0")]}
    live.query = lambda role, sql, params=None: (asked.append((role, sql)), ([r for k, r in rows.items() if k in sql][0], []))[1]
    assert live.files(OUT, True) == {"data": 5, "small": 4, "partitions": 2, "deletes": 3}
    assert live.files(OUT, False)["partitions"] == 2
    assert '"partition"' in asked[0][1] and "THEN 1 END" in asked[1][1] and k2.quote_relation(OUT + "$files") in asked[0][1]
    assert live.snapshot(OUT, 8) == {"committed_at": "t", "query_id": "q", "parent": 7, "operation": "replace", "records": "10",
                                     "position_deletes": "0", "equality_deletes": "0", "data_files": "1", "delete_files": "0"}
    assert {r for r, _ in asked} == {"builder"}
    sent = []

    class Cursor:
        query_id = "20261128_000000_00001_optim"

        def execute(self, sql):
            sent.append(sql)

        def fetchall(self):
            return [[1]]
    live.connect = lambda role, client_tags=None: (sent.append((role, client_tags)), types.SimpleNamespace(cursor=Cursor))[1]
    tag = "k2-dbt-" + "c" * 32
    assert live.optimize(OUT, tag) == Cursor.query_id
    assert sent == [("builder", [tag]), f"ALTER TABLE {k2.quote_relation(OUT)} EXECUTE optimize(file_size_threshold => '64MB')"]
    Cursor.query_id = "x' OR 1=1"
    assert live.optimize(OUT, tag) is None  # an id no commit can be held to


# ---- trust boundaries --------------------------------------------------------------------------

@pytest.mark.parametrize("bad", ["a.b", 'a.b.c"; DROP TABLE x --', "A.b.c", "a.b.c$refs", "a.b." + "x" * 64, "a..c", None])
def test_a_relation_that_is_not_three_identifiers_is_refused(bad):
    with pytest.raises(w.Refused):
        w.relation(bad)


@pytest.mark.parametrize("bad", ["1; DROP TABLE x", "1.0", 1.5, True, -1, 2**63, "١٢", "", " 1", None])
def test_a_snapshot_id_that_is_not_an_integer_is_refused(bad):
    with pytest.raises(w.Refused):
        w.snap(bad)


PIPELINE = {"product": "governance.access-canary", "dagId": "access_canary", "inputs": [],
            "build": {"engine": "dbt", "selector": "access_canary", "writer": "dbt_access_canary",
                      "publisher": "pub_access_canary", "outputs": [OUT]}}
VIEWS = [{"relation": VIEW.relation, "base": VIEW.base, "columns": list(C), "owner": "pub_access_canary"}]


SCHEMAS = {"governance.access_canary__base.events": {"columns": [], "partitioning": ["region"], "sort": []}}


def ctx_from(run="access_canary/r1", pipeline=PIPELINE, views=VIEWS, schemas=SCHEMAS):
    return w.ctx_from(RELEASE, Path("/r"), "governance.access-canary", run, pipeline, views, {}, schemas)


def test_the_release_is_read_strictly():
    assert ctx_from().outputs == (w.Output(OUT, VIEW, ("region",), ()),)
    with pytest.raises(w.Refused):
        ctx_from(schemas={})
    for run in ("other/r1", "access_canary/a/b", "access_canary/r 1", "access_canary/"):
        with pytest.raises(w.Refused):
            ctx_from(run=run)
    elsewhere = {**PIPELINE, "build": {**PIPELINE["build"], "outputs": ["governance_build.other__base.events"]}}
    with pytest.raises(w.Refused):
        ctx_from(pipeline=elsewhere)
    with pytest.raises(w.Refused):
        ctx_from(views=[{**VIEWS[0], "owner": "pub_other"}])


def test_the_environment_must_name_this_runs_principals():
    good = {"K2_TRINO_HOST": "trino", "K2_TRINO_INTERNAL_PORT": "8443", "K2_TRINO_USER": "dbt_access_canary",
            "K2_PUB_USER": "pub_access_canary", "K2_RUNS_USER": "svc.runs", "K2_CATALOG_URI": "http://lakekeeper:8181/catalog",
            "K2_RELEASE": RELEASE}
    w.check_env(ctx(), good)
    for name, value in [("K2_TRINO_USER", "dbt_other"), ("K2_PUB_USER", "dbt_access_canary"), ("K2_RUNS_USER", "svc.platform"),
                        ("K2_RELEASE", "v9.9.9-0123456789ab"), ("K2_TRINO_HOST", "trino;rm"), ("K2_CATALOG_URI", "")]:
        with pytest.raises(w.Refused):
            w.check_env(ctx(), {**good, name: value})


def test_no_password_reaches_a_log_line_or_an_exception_message(tmp_path, monkeypatch, capsys):
    secret = "s3cr3t-Pa55word"
    for role in w.PASSWORDS:
        (tmp_path / role).write_text(secret + "\n")
    monkeypatch.setattr(w, "PASSWORDS", {role: str(tmp_path / role) for role in w.PASSWORDS})
    assert w.password("builder") == secret
    fake = Fake()

    def leaky(role, rel):
        if role == "runs":
            raise RuntimeError(f"login failed: user svc.runs password {secret}")
        return Fake.refs(fake, role, rel)
    fake.refs = leaky
    assert w.run(ctx(), fake)[0] == 2
    err = capsys.readouterr().err
    assert secret not in err and "***" in err


def test_the_xcom_is_the_last_stdout_line_on_every_exit_path(monkeypatch, capsys):
    def last():
        out = capsys.readouterr().out.strip().splitlines()
        return json.loads(out[-1])
    assert w.main(["--help"]) == 0 and capsys.readouterr().out.startswith("usage: k2-dbt")  # no run, no XCom
    assert w.main(["nonsense"]) == 3 and last() == {"exit": 3, "expire": []}
    assert w.main(["build", "--help"]) == 3 and last() == {"exit": 3, "expire": []}
    monkeypatch.setattr(w, "load", lambda *a: (_ for _ in ()).throw(FileNotFoundError("no release")))
    assert w.main(["build", "--release", RELEASE, "--product", "governance.access-canary", "--run-id", "access_canary/r1"]) == 3
    assert last() == {"exit": 3, "expire": []}
    monkeypatch.setattr(w, "load", lambda *a: ctx())
    monkeypatch.setattr(w, "Live", lambda c, env: None)
    for code in (0, 1, 2, 3, 4):
        expire = [{"table": OUT, "ids": [5]}] if code in (1, 2) else []
        monkeypatch.setattr(w, "run", lambda c, io, xcom, code=code, expire=expire: (code, expire))
        assert w.main(["build", "--release", RELEASE, "--product", "governance.access-canary", "--run-id", "x/y"]) == code
        assert last() == {"exit": code, "expire": expire}


# ---- k2-dbt docs (W3-11): the dbt docs site, published as <out>/current, with no warehouse ---------

FAKE_PASSWORD = "fake-Pa55word-in-the-environment"
FAKE_DBT = """#!{python}
import json, os, sys
argv = sys.argv[1:]
with open({calls!r}, "a") as f:
    f.write(json.dumps(argv) + "\\n")
target = argv[argv.index("--target-path") + 1]
os.makedirs(target, exist_ok=True)
seen = json.dumps({{"argv": argv, "env": dict(os.environ)}})  # a manifest that leaked its whole environment
step = "parse" if argv[0] == "parse" else "docs"
if os.path.exists({fail!r} + step):
    sys.exit(2)
if step == "parse":
    open(os.path.join(target, "manifest.json"), "w").write(seen)
    open(os.path.join(target, "partial_parse.msgpack"), "w").write("not published")
else:
    open(os.path.join(target, "index.html"), "w").write("<html>" + seen + "</html>")
    open(os.path.join(target, "catalog.json"), "w").write(seen)
"""


@pytest.fixture
def docs_env(tmp_path, monkeypatch):
    """A release with a compiled dbt project, a fake dbt on PATH, and an environment holding a password."""
    (tmp_path / "releases" / RELEASE / "compiled" / "dbt").mkdir(parents=True)
    (tmp_path / "releases" / RELEASE / "compiled" / "dbt" / "dbt_project.yml").write_text("name: k2\n")
    monkeypatch.setattr(w, "RELEASES", tmp_path / "releases")
    monkeypatch.setattr(w, "WORK", tmp_path / "work")
    monkeypatch.setattr(w, "password", lambda role: pytest.fail(f"k2-dbt docs read the {role} password"))
    (tmp_path / "bin").mkdir()
    dbt = tmp_path / "bin" / "dbt"
    dbt.write_text(FAKE_DBT.format(python=sys.executable, calls=str(tmp_path / "calls"), fail=str(tmp_path / "fail-")))
    dbt.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path / 'bin'}:/usr/bin:/bin")
    monkeypatch.setenv("DBT_ENV_SECRET_K2_TRINO_PASSWORD", FAKE_PASSWORD)
    monkeypatch.setenv("K2_TRINO_PASSWORD", FAKE_PASSWORD)
    return tmp_path


def calls(root):
    return [json.loads(line) for line in (root / "calls").read_text().splitlines()]


def test_docs_publishes_the_three_files_behind_current_and_no_secret(docs_env):
    out = docs_env / "site" / "dbt-docs"
    assert w.main(["docs", "--release", RELEASE, "--out", str(out)]) == 0
    tree = out / os.readlink(out / "current")
    assert os.readlink(out / "current").startswith("tree-") and tree.parent == out  # relative: any mount point
    assert sorted(p.name for p in tree.iterdir()) == ["catalog.json", "index.html", "manifest.json"]
    assert oct(tree.stat().st_mode & 0o777) == "0o755" and all(p.stat().st_mode & 0o777 == 0o644 for p in tree.iterdir())
    for p in tree.iterdir():
        assert FAKE_PASSWORD not in p.read_text(), p.name
    project = str(docs_env / "releases" / RELEASE / "compiled" / "dbt")
    (parse, generate) = calls(docs_env)
    assert parse[0] == "parse" and generate[:4] == ["docs", "generate", "--no-compile", "--empty-catalog"]
    for argv in (parse, generate):
        assert argv[argv.index("--project-dir") + 1] == project
        assert argv[argv.index("--profiles-dir") + 1] == "/opt/k2/dbt"
        assert argv[argv.index("--target-path") + 1].startswith(str(docs_env / "work"))
    seen = json.loads((tree / "manifest.json").read_text())["env"]
    assert seen["DBT_ENV_SECRET_K2_TRINO_PASSWORD"] == "unused" and "K2_TRINO_PASSWORD" not in seen
    assert seen["K2_TRINO_HOST"].endswith(".invalid")  # RFC 6761: never resolves, so no Trino is reached
    assert seen["DBT_SEND_ANONYMOUS_USAGE_STATS"] == "false"


def test_docs_keeps_the_tree_before_and_removes_older_ones(docs_env):
    out = docs_env / "site"
    trees = []
    for _ in range(3):
        assert w.main(["docs", "--release", RELEASE, "--out", str(out)]) == 0
        trees.append(os.readlink(out / "current"))
    assert len(set(trees)) == 3
    assert sorted(p.name for p in out.iterdir()) == sorted(["current", trees[1], trees[2]])


@pytest.mark.parametrize("step", ["parse", "docs"])
def test_a_failed_dbt_step_publishes_nothing_and_the_site_stays(docs_env, step):
    out = docs_env / "site"
    assert w.main(["docs", "--release", RELEASE, "--out", str(out)]) == 0
    before = sorted(p.name for p in out.iterdir()), os.readlink(out / "current")
    (docs_env / f"fail-{step}").touch()
    assert w.main(["docs", "--release", RELEASE, "--out", str(out)]) == 1
    assert (sorted(p.name for p in out.iterdir()), os.readlink(out / "current")) == before


def test_docs_refuses_a_bad_release_a_missing_project_or_a_current_that_is_no_link(docs_env, capsys):
    out = docs_env / "site"
    assert w.main(["docs", "--release", "../etc", "--out", str(out)]) == 1
    assert w.main(["docs", "--release", "v2.0.0-0123456789ab", "--out", str(out)]) == 1
    assert not (docs_env / "calls").exists()  # dbt never ran
    (out / "current").mkdir(parents=True)
    assert w.main(["docs", "--release", RELEASE, "--out", str(out)]) == 1
    assert w.main(["docs", "--release", RELEASE]) == 2
    assert "is not a symlink" in capsys.readouterr().err


# ---- B1-L6a: --openlineage-parent; openlineage-dbt's artifact processor, forked, after dbt (C2) ------

LINEAGE_RUN = "01937a4e-0000-7000-8000-0000000000b1"  # the build task's own run, as the Airflow provider names it
PARENT = f"k2/access_canary.build/{LINEAGE_RUN}"
WINDOW = (datetime(2026, 11, 30, 1, 2, 3, 456789, timezone.utc), datetime(2026, 11, 30, 1, 2, 9, 123456, timezone.utc))
# Every secret the dbt-runner could hold: the builder's password (DBT_ENV_SECRET_*, which only dbt's own
# environment holds, put in the processor's here to prove the profile's password is never rendered), a
# Trino password, an engine's storage key, the run's client tag, and a password read from its file.
SECRETS = {"DBT_ENV_SECRET_K2_TRINO_PASSWORD": "s3cr3t-builder-Pa55", "K2_TRINO_PASSWORD": "s3cr3t-trino-Pa55",
           "AWS_SECRET_ACCESS_KEY": "s3cr3t-storage-K3y", "K2_DBT_CLIENT_TAG": "k2-dbt-" + "5" * 32}
READ_PASSWORD = "s3cr3t-read-from-its-file"
MODEL, SOURCE = "model.k2.access_canary__events", "source.k2.ecb_fx.rates"
TEST = "test.k2.not_null_access_canary__events_id.92320f999e"
PROJECT = ROOT / "platform/k2gen/tests/golden/dbt/repository/compiled/dbt/dbt_project.yml"  # a release's, as k2gen compiles it


def artifacts(test_status: str) -> dict[str, dict]:
    """manifest.json (v12) and run_results.json (v6) of a build of one model over one source with one
    test, hand-written in the shapes dbt 1.12.7 writes them, with every field the processor reads; the
    profile is dbt/profiles.yml, the one the image holds, named by run_results' args as dbt names it."""
    node = {"database": "governance_build", "schema": "access_canary__base", "tags": [], "meta": {}, "columns": {}}
    manifest = {
        "metadata": {"dbt_schema_version": "https://schemas.getdbt.com/dbt/manifest/v12.json", "dbt_version": "1.12.7",
                     "invocation_id": UUID, "adapter_type": "trino", "project_name": "k2"},
        "nodes": {
            MODEL: {**node, "unique_id": MODEL, "resource_type": "model", "name": "access_canary__events", "alias": "events",
                    "original_file_path": "models/governance/access_canary/access_canary__events.sql",
                    "compiled_code": "select \"id\", \"region\", \"note\" from \"fx\".\"ecb_fx__base\".\"rates\" FOR VERSION AS OF BIGINT '7'",
                    "description": "One row per event.", "config": {"materialized": "table"},
                    "columns": {"id": {"name": "id", "data_type": "bigint", "description": "The event."}}},
            TEST: {**node, "unique_id": TEST, "resource_type": "test", "name": "not_null_access_canary__events_id",
                   "alias": "not_null_access_canary__events_id", "schema": "dbt_test__audit", "column_name": "id",
                   "original_file_path": "models/governance/access_canary/_models.yml", "attached_node": MODEL,
                   "test_metadata": {"name": "not_null", "kwargs": {"column_name": "id"}}, "config": {"severity": "ERROR"}}},
        "sources": {SOURCE: {**node, "unique_id": SOURCE, "resource_type": "source", "name": "rates", "source_name": "ecb_fx",
                             "database": "fx", "schema": "ecb_fx__base", "identifier": "rates", "description": ""}},
        "parent_map": {MODEL: [SOURCE], TEST: [MODEL], SOURCE: []},
        "child_map": {SOURCE: [MODEL], MODEL: [TEST], TEST: []},
        "exposures": {}}
    timing = [{"name": "execute", "started_at": "2026-11-30T01:02:04.000000Z", "completed_at": "2026-11-30T01:02:08.000000Z"}]

    def result(uid: str, status: str, n: int) -> dict:
        return {"unique_id": uid, "status": status, "timing": timing, "thread_id": "Thread-1", "execution_time": 4.0,
                "adapter_response": {"_message": "SUCCESS", "query_id": f"20261130_010204_0000{n}_dbtqy"}, "message": None,
                "failures": None if uid == MODEL else int(status == "fail")}
    run_results = {"metadata": {"dbt_schema_version": "https://schemas.getdbt.com/dbt/run-results/v6.json", "dbt_version": "1.12.7",
                                "generated_at": "2026-11-30T01:02:09.000000Z", "invocation_id": UUID, "env": {}},
                   "results": [result(MODEL, "success", 1), result(TEST, test_status, 2)], "elapsed_time": 5.7,
                   "args": {"which": "build", "selector": "access_canary", "profiles_dir": str(ROOT / "dbt")}}
    return {"manifest.json": manifest, "run_results.json": run_results}


# Each case's step 4 through lineage() and Live.lineage(), so processed() and the fork, as the image
# runs them: in dbt's own environment (dbt/uv.lock), since this suite's has no openlineage-dbt.
REAL = r"""
import json, sys
from datetime import datetime
from pathlib import Path
root, tmp, parent = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3]
sys.path[:0] = [str(root / p) for p in ("docker/dbt-runner", "platform/k2gen", "scripts/verify")]
import k2_dbt as w
w.PASSWORDS = {"builder": str(tmp / "builder.password")}
w.password("builder")  # a run reads it before step 4
window = tuple(datetime.fromisoformat(t) for t in sys.argv[4:6])
out = {}
for case, code in json.loads(sys.argv[6]):
    w.WORK = tmp / case / "work"
    live = object.__new__(w.Live)  # Live.lineage reads its ctx alone
    live.ctx = w.Ctx("v1.0.0-0123456789ab", tmp / case / "release", "governance.access-canary", "access_canary/r1", "governance",
                     "access_canary", "dbt_access_canary", "pub_access_canary", (), (), window[0], openlineage_parent=parent)
    out[case] = w.lineage(live, window, code)
print(json.dumps(out))
"""
CASES = [("pass", 0), ("fail", 1), ("missing", 2)]  # missing: dbt wrote no artifact


@pytest.fixture(scope="module")
def real(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("openlineage")
    (tmp / "builder.password").write_text(READ_PASSWORD + "\n")
    for case, _ in CASES:
        (tmp / case / "release" / "compiled" / "dbt").mkdir(parents=True)
        (tmp / case / "release" / "compiled" / "dbt" / "dbt_project.yml").write_bytes(PROJECT.read_bytes())
        (tmp / case / "work" / "target").mkdir(parents=True)
        for name, doc in (artifacts(case) if case != "missing" else {}).items():
            (tmp / case / "work" / "target" / name).write_text(json.dumps(doc))
    env = {k: v for k, v in os.environ.items() if k != "VIRTUAL_ENV"} | {"K2_TRINO_HOST": "trino", "K2_TRINO_INTERNAL_PORT": "8443"} | SECRETS
    started = time.monotonic()
    out = subprocess.run(["uv", "run", "--project", str(ROOT / "dbt"), "--locked", "-q", "python", "-I", "-c", REAL, str(ROOT), str(tmp),
                          PARENT, *(t.isoformat() for t in WINDOW), json.dumps(CASES)], env=env, capture_output=True, text=True)
    assert out.returncode == 0, out.stdout + out.stderr
    return types.SimpleNamespace(events=json.loads(out.stdout), stderr=out.stderr, seconds=time.monotonic() - started)


def validated(events: list[dict]) -> list[dict]:
    """Each event against the vendored OpenLineage 2-0-2 schema, by tests/test_openlineage_schema.py's
    own checker, under this suite's jsonschema and referencing (k2gen's pins, as that test names)."""
    spec = importlib.util.spec_from_file_location("openlineage_schema", ROOT / "tests" / "test_openlineage_schema.py")
    checker = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(checker)
    out = subprocess.run([sys.executable, "-I", "-c", checker.VALIDATE, str(checker.SCHEMA)], input=json.dumps(events),
                         capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def test_the_processors_events_are_valid_openlineage_2_0_2(real):
    for case in ("pass", "fail"):
        assert real.events[case] and validated(real.events[case]) == [{"whole": True, "errors": []}] * len(real.events[case])
    bad = json.loads(json.dumps(real.events["pass"][:1]))
    bad[0]["run"]["runId"] = "not-a-uuid"  # the checker bites
    assert validated(bad)[0]["whole"] is False


def test_the_dbt_command_hangs_from_the_build_task_and_its_nodes_from_the_command(real):
    for case, terminal in (("pass", "COMPLETE"), ("fail", "FAIL")):
        start, *nodes, end = real.events[case]
        command = start["run"]["runId"]
        for e in (start, end):
            assert (e["job"]["namespace"], e["job"]["name"]) == ("k2", "access_canary.build.dbt")
            assert e["run"]["runId"] == command and w.INVOCATION.fullmatch(command)  # the run-record schema's pattern
            assert e["run"]["facets"]["parent"]["run"]["runId"] == LINEAGE_RUN
            assert e["run"]["facets"]["parent"]["job"] == {"namespace": "k2", "name": "access_canary.build"}
        assert (start["eventType"], end["eventType"]) == ("START", terminal)
        assert (start["eventTime"], end["eventTime"]) == tuple(t.isoformat() for t in WINDOW)  # when dbt started and returned
        assert start["run"]["facets"]["dbt_run"]["invocation_id"] == UUID  # the command's facets, as dbt-ol copies them
        assert nodes and all(n["run"]["facets"]["parent"]["run"]["runId"] == command for n in nodes)
        assert all(n["run"]["facets"]["parent"]["root"]["run"]["runId"] == LINEAGE_RUN for n in nodes)
        (model,) = [n for n in nodes if n["eventType"] == "COMPLETE" and n["job"]["name"].endswith(".build.run")]
        assert model["outputs"][0]["namespace"] == model["inputs"][0]["namespace"] == "trino://trino:8443"  # I-4's naming
        assert (model["inputs"][0]["name"], model["outputs"][0]["name"]) == ("fx.ecb_fx__base.rates", "governance_build.access_canary__base.events")
    assert [n["eventType"] for n in real.events["fail"] if n["job"]["name"].endswith(".build.test")] == ["START", "FAIL"]


def test_no_password_token_or_key_reaches_an_event(real):
    text = json.dumps(real.events)
    assert "s3cr3t" not in text and SECRETS["K2_DBT_CLIENT_TAG"] not in text  # every value of SECRETS and READ_PASSWORD holds one of them
    assert all("s3cr3t" in v or k == "K2_DBT_CLIENT_TAG" for k, v in SECRETS.items()) and "s3cr3t" in READ_PASSWORD
    assert "s3cr3t" not in real.stderr


def test_no_artifact_from_dbt_gives_no_events_and_says_why(real):
    assert real.events["missing"] == []
    assert "openlineage: FileNotFoundError" in real.stderr  # the child's line
    assert "openlineage: RuntimeError: the processor gave no events; the build goes on without its events" in real.stderr


def outcome(fake, code, expire):
    """Everything a run decides and writes: what lineage() must leave exactly as it was."""
    return (code, expire, [{k: v for k, v in r.items() if k not in ("started_at", "openlineage_run_id")} for r in fake.records],
            fake.statements, fake.commits, fake.views, {r: (t["main"], t["tag"]) for r, t in fake.tables.items()}, fake.dbt_calls)


def failing(f):
    f.dbt_code, f.dbt_status = 1, "fail"


def built(setup=lambda f: None, parent=None, lineage=None):
    fake = Fake()
    fake.seed()
    setup(fake)
    if lineage is not None:
        fake.lineage = lineage
    code, expire = w.run(dataclasses.replace(ctx(), openlineage_parent=parent), fake, xcom := {})
    return fake, outcome(fake, code, expire), xcom


def hang(window, code):
    time.sleep(60)  # the child is killed at the bound


def loud(window, code):
    print('{"exit":0,"expire":[]}')  # a line that would pass for the result line
    raise RuntimeError("the processor broke")


def exits(window, code):
    raise SystemExit(0)


# name: (io.lineage, what the log says of it)
PROCESSORS = {"raises": (lambda window, code: (_ for _ in ()).throw(RuntimeError("the processor broke")), "RuntimeError: the processor broke"),
              "hangs past its bound": (hang, "TimeoutError: no events 0.5 s after dbt returned; the processor is stopped"),
              "prints, then raises": (loud, "RuntimeError: the processor broke"), "exits": (exits, "SystemExit: 0"),
              "gives no list": (lambda window, code: {"not": "events"}, "ValueError: the processor gave no list of events")}


@pytest.mark.parametrize("setup", [lambda f: None, failing], ids=["pass", "failed test"])
@pytest.mark.parametrize("processor", sorted(PROCESSORS))
def test_a_processor_that_fails_in_any_way_changes_nothing_of_the_build(monkeypatch, capfd, setup, processor):
    monkeypatch.setattr(w, "OPENLINEAGE_S", 0.5)
    _, before, _ = built(setup)
    started = time.monotonic()
    fake, after, xcom = built(setup, PARENT, PROCESSORS[processor][0])
    assert after == before and fake.leaks() == []
    assert xcom == {"openlineage": []} and not [r for r in fake.records if "openlineage_run_id" in r]
    assert time.monotonic() - started < 0.5 + 2  # the bound, and not the minute the hang asks for
    out, err = capfd.readouterr()
    assert out == "" and f"openlineage: {PROCESSORS[processor][1]}" in err and "openlineage: 0 event(s)" in err


def test_a_missing_package_changes_nothing_of_the_build(monkeypatch, capfd):
    monkeypatch.setitem(sys.modules, "openlineage", None)  # import openlineage... raises ImportError, in the child too
    _, before, _ = built()
    fake, after, xcom = built(parent=PARENT, lineage=lambda window, code: w.processed(dataclasses.replace(ctx(), openlineage_parent=PARENT), window, code))
    assert after == before and xcom == {"openlineage": []}
    assert "openlineage: ModuleNotFoundError" in capfd.readouterr().err


def test_without_the_option_nothing_of_it_runs(monkeypatch, capfd):
    monkeypatch.setattr(w, "lineage", lambda *a: pytest.fail("lineage() ran without --openlineage-parent"))
    for setup in (lambda f: None, failing):
        fake, _, xcom = built(setup)
        assert "openlineage" not in xcom and not [r for r in fake.records if "openlineage_run_id" in r]
    assert "openlineage" not in capfd.readouterr().err


def test_the_option_names_this_runs_own_build_task(monkeypatch, capsys):
    assert w.parent_of(ctx(), PARENT) == PARENT
    for bad in (f"k2/other_dag.build/{LINEAGE_RUN}", f"k2/access_canary.publish/{LINEAGE_RUN}", f"dbt/access_canary.build/{LINEAGE_RUN}",
                f"k2/access_canary.build/{LINEAGE_RUN.upper()}", f"k2/access_canary.build/{LINEAGE_RUN}/x", f"{PARENT} ", "k2/access_canary.build/", ""):
        with pytest.raises(w.Refused):
            w.parent_of(ctx(), bad)
    got = []
    monkeypatch.setattr(w, "load", lambda release, product, run_id, full: ctx(full_refresh=full))
    monkeypatch.setattr(w, "Live", lambda c, env: None)
    monkeypatch.setattr(w, "run", lambda c, io, xcom: (got.append(c.openlineage_parent), (0, []))[1])
    base = ["build", "--release", RELEASE, "--product", "governance.access-canary", "--run-id", "access_canary/r1"]
    assert w.main(base) == 0 and w.main([*base, "--openlineage-parent", PARENT]) == 0
    for bad in (f"k2/other_dag.build/{LINEAGE_RUN}", ""):
        assert w.main([*base, "--openlineage-parent", bad]) == 3  # the usage refusal, before anything runs
    assert w.main([*base, "--openlineage-parent"]) == 3
    assert got == [None, PARENT]
    assert [json.loads(line) for line in capsys.readouterr().out.splitlines()] == [{"exit": 0, "expire": []}] * 2 + [{"exit": 3, "expire": []}] * 3


# ---- B1-L6b: the events in the result line, 512 KiB at most; the rows after step 4 name the command -

def build_error(f):
    f.dbt_code, f.dbt_status = 2, "error"


@pytest.mark.parametrize("case,setup,exit_code,after_dbt", [("pass", lambda f: None, 0, "audited"), ("fail", failing, 1, "rolled_back"),
                                                            ("fail", build_error, 2, "rolled_back")], ids=["pass", "failed test", "build error"])
def test_the_events_reach_the_result_line_and_each_row_after_dbt_names_the_command(real, case, setup, exit_code, after_dbt):
    events = real.events[case]
    _, before, _ = built(setup)
    fake, after, xcom = built(setup, PARENT, lambda window, code: events)
    assert after == before and after[0] == exit_code  # every exit, row and statement as without the option
    assert xcom == {"openlineage": events}
    command = events[0]["run"]["runId"]
    assert [(r["event"], r.get("openlineage_run_id")) for r in fake.records if r["run_id"] == "access_canary/r1"] == [
        ("started", None), (after_dbt, command)]  # started precedes dbt: null, as I-4 says
    assert all("openlineage_run_id" not in r for r in fake.records if r["event"] == "started")


def test_the_result_line_carries_them_through_main(real, monkeypatch, capsys):
    fake = Fake()
    fake.seed()
    fake.lineage = lambda window, code: real.events["pass"]
    monkeypatch.setattr(w, "load", lambda *a: ctx())
    monkeypatch.setattr(w, "Live", lambda c, env: fake)
    base = ["build", "--release", RELEASE, "--product", "governance.access-canary", "--run-id", "access_canary/r1"]
    assert w.main([*base, "--openlineage-parent", PARENT]) == 0
    assert json.loads(capsys.readouterr().out.splitlines()[-1]) == {"exit": 0, "expire": [], "openlineage": real.events["pass"]}


def test_events_over_the_cap_are_a_count_and_no_row_names_their_run(real):
    pad = "x" * (w.OPENLINEAGE_BYTES + 1 - len(json.dumps(real.events["pass"], separators=(",", ":"))))
    big = json.loads(json.dumps(real.events["pass"]))
    big[1]["job"]["facets"]["sql"]["query"] += pad  # a model's compiled SQL, the facet that grows with a product
    size = len(json.dumps(big, separators=(",", ":")))
    assert size == w.OPENLINEAGE_BYTES + 1  # one byte over
    _, before, _ = built()
    fake, after, xcom = built(parent=PARENT, lineage=lambda window, code: big)
    assert after == before and xcom == {"openlineage": {"dropped": len(big), "bytes": size}}
    assert not [r for r in fake.records if "openlineage_run_id" in r]  # no lineage of the run was handed on
    big[1]["job"]["facets"]["sql"]["query"] = big[1]["job"]["facets"]["sql"]["query"][:-1]  # at the cap: all of it, through the pipe
    fake, after, xcom = built(parent=PARENT, lineage=lambda window, code: big)
    assert after == before and xcom == {"openlineage": big} and audited_row(fake)["openlineage_run_id"] == big[0]["run"]["runId"]


def test_the_cap_is_on_the_arrays_compact_json():
    at_cap = [{"x": "a" * (w.OPENLINEAGE_BYTES - len('[{"x":""}]'))}]
    assert len(json.dumps(at_cap, separators=(",", ":"))) == w.OPENLINEAGE_BYTES
    assert w.capped(at_cap) == at_cap and w.capped([]) == []
    over = [{"x": at_cap[0]["x"] + "a"}]
    assert w.capped(over) == {"dropped": 1, "bytes": w.OPENLINEAGE_BYTES + 1}


def test_the_rows_name_the_command_only_when_the_events_name_exactly_one(real):
    events = real.events["pass"]
    command = events[0]["run"]["runId"]
    assert w.dbt_run(events, PARENT) == command
    assert w.dbt_run(events, f"k2/access_canary.build/{UUID}") is None  # another task's run
    assert w.dbt_run(events[1:-1], PARENT) is None  # the nodes alone hang from the command, not the task
    other = json.loads(json.dumps(events[-1]))
    other["run"]["runId"] = "01937a4e-0000-7000-8000-0000000000c2"
    assert w.dbt_run([*events, other], PARENT) is None  # two commands under one task: neither
    upper = json.loads(json.dumps(events))
    upper[0]["run"]["runId"] = upper[-1]["run"]["runId"] = command.upper()
    assert w.dbt_run(upper, PARENT) is None  # not the run-record schema's pattern
    assert w.dbt_run([], PARENT) is None and w.dbt_run({"dropped": 9, "bytes": 1}, PARENT) is None
    assert w.dbt_run([{"run": "x"}, {"run": {"facets": None}}], PARENT) is None


# ---- B1-S4a and S4b: the day slots. Without slots, every call to the lake is what it was before them --

class Recording:
    """The io a run is given, every call to it recorded in order, name and arguments: the statements
    sent to Trino, the refs, columns and snapshots read, the catalog commits, the run records."""

    def __init__(self, fake):
        self.fake, self.calls = fake, []

    def __getattr__(self, name):
        attr = getattr(self.fake, name)
        if not callable(attr):
            return attr

        def call(*args, **kwargs):
            self.calls.append([name, args, kwargs])
            return attr(*args, **kwargs)
        return call


AT = datetime(2026, 11, 30, 10, 0, tzinfo=timezone.utc)  # every recorded run's start, so its rows are fixed


def out2(f):
    f.view_of = {OUT: VIEW, OUT2: VIEW2}
    f.seed(OUT2)


# name: (set-up of a seeded fake, the run's context): every path of steps 1 to 6 without slots
TRANSCRIPTS = {
    "pass": (lambda f: None, {}),
    "schema change": (lambda f: f.build.__setitem__(OUT, V2), {}),
    "first publish": (lambda f: (f.tables.clear(), f.records.clear(), f.views.clear()), {}),
    "failed test": (failing, {}),
    "build error after a schema change": (lambda f: (f.build.__setitem__(OUT, V2), build_error(f)), {}),
    "write after its tests": (lambda f: setattr(f, "after_dbt", lambda g: g._snap(OUT, V1, False, query_id=ORPHAN_AFTER)), {}),
    "tag commit refused": (lambda f: setattr(f, "commit_status", 409), {}),
    "no common column": (lambda f: f.build.__setitem__(OUT, {"other": "varchar"}), {}),
    "compaction": (lambda f: f.file_counts.__setitem__(OUT, dict(DUE)), {"incremental": True}),
    "warn": (lambda f: setattr(f, "extra_results", [warn("test.k2.held_rows_zero")]), {}),
    "unfinished run": (lambda f: (f.records.append(dict(run_id="access_canary/r0", product_id="governance.access-canary", task="build",
                                                        event="started", table_name=OUT, snapshot_before=f.tables[OUT]["main"],
                                                        snapshot_after=None)), f._snap(OUT, V2, False)), {}),
    "two outputs": (out2, {"outputs": ((OUT, VIEW), (OUT2, VIEW2))}),
}


def transcript(monkeypatch, case, c=None):
    """One run of a case on a fresh fake through Recording: its calls, exit and result line."""
    monkeypatch.setattr(w, "client_tag", lambda: "k2-dbt-" + "0" * 32)
    setup, kw = TRANSCRIPTS[case]
    fake = Fake()
    fake.seed()
    fake.input_at = AT - timedelta(minutes=30)
    setup(fake)
    io = Recording(fake)
    code, expire = w.run(c or dataclasses.replace(ctx(**kw), started_at=AT), io, xcom := {})
    # clear_transient()'s catalog listing (2026-12-01) is left out: a read, and with no dbt relation left
    # it sends no statement, so every other call is still the one the hash below recorded.
    return {"calls": [call for call in io.calls if call[0] != "present"], "exit": code, "expire": expire, "xcom": xcom}


# The sha256 of every case's transcript, recorded on the wrapper before the day slots (B1-S4a's parent,
# phase/006-007-b1 at 7c87608): a run of a release with no slots sends exactly what it sent then.
NO_SLOTS_SHA256 = "b633247090193cc84149ca7a9919f305dac884f1f3331fe26f89ccf4f6856eb6"


def test_without_slots_every_call_to_the_lake_is_what_it_was_before_them(monkeypatch):
    runs = {case: transcript(monkeypatch, case) for case in sorted(TRANSCRIPTS)}
    assert {case: r["exit"] for case, r in runs.items()} == {
        "build error after a schema change": 2, "compaction": 0, "failed test": 1, "first publish": 0, "no common column": 3,
        "pass": 0, "schema change": 0, "tag commit refused": 3, "two outputs": 0, "unfinished run": 0, "warn": 0,
        "write after its tests": 3}
    names = {name for r in runs.values() for name, _, _ in r["calls"]}
    assert {"refs", "sql", "commit", "record", "dbt", "optimize", "columns", "snapshot", "history", "drift"} <= names  # every kind recorded
    text = json.dumps(runs, sort_keys=True, default=str)
    assert hashlib.sha256(text.encode()).hexdigest() == NO_SLOTS_SHA256, text[:2000]


DAY = date(2026, 11, 30)
SLOT = k2.slot_of(DAY)
TAG_I, MARK_I = k2.slot_tag(SLOT), k2.slot_marker(SLOT, DAY)


def at_day(monkeypatch, *instants):
    """w.clock answers each instant in turn (the last one again); returns the list of its reads."""
    reads = []

    def clock():
        reads.append(instants[min(len(reads), len(instants) - 1)])
        return reads[-1]
    monkeypatch.setattr(w, "clock", clock)
    return reads


def noon(day=DAY):
    return datetime(day.year, day.month, day.day, 12, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def on_day(monkeypatch):
    """Every test counts a day slot's age (B1-S9) to DAY, whose slots and markers these tests write,
    never to the day the suite runs."""
    monkeypatch.setattr(w, "today", lambda: DAY)


def test_a_publish_moves_audited_the_days_slot_and_its_marker_in_one_commit(monkeypatch):
    reads = at_day(monkeypatch, noon())
    fake = Fake()
    s0 = fake.seed()
    old = DAY - timedelta(days=k2.ASOF_SLOTS)  # the publish eight days before held the slot
    other = k2.slot_tag((SLOT + 1) % k2.ASOF_SLOTS)
    fake.tables[OUT]["asof"] = {TAG_I: s0, k2.slot_marker(SLOT, old): s0, other: s0, f"{other}_19700101": s0}
    assert w.run(ctx(slots=True), fake) == (0, [])
    t = fake.tables[OUT]
    tested = t["tag"]
    assert tested == t["main"] != s0 and len(reads) == 1
    assert t["asof"] == {TAG_I: tested, MARK_I: tested, other: s0, f"{other}_19700101": s0}  # the other seven untouched
    ((change,),) = fake.commits
    assert change["requirements"] == [
        {"type": "assert-ref-snapshot-id", "ref": "main", "snapshot-id": tested},
        {"type": "assert-ref-snapshot-id", "ref": "audited", "snapshot-id": s0},
        {"type": "assert-ref-snapshot-id", "ref": TAG_I, "snapshot-id": s0},
        {"type": "assert-ref-snapshot-id", "ref": k2.slot_marker(SLOT, old), "snapshot-id": s0}]
    assert change["updates"] == [
        {"action": "set-snapshot-ref", "ref-name": "audited", "type": "tag", "snapshot-id": tested},
        {"action": "set-snapshot-ref", "ref-name": TAG_I, "type": "tag", "snapshot-id": tested},
        {"action": "set-snapshot-ref", "ref-name": MARK_I, "type": "tag", "snapshot-id": tested},
        {"action": "remove-snapshot-ref", "ref-name": k2.slot_marker(SLOT, old)}]
    assert audited_row(fake)["snapshot_after"] == tested


def test_a_first_slot_asserts_it_absent_and_a_second_publish_that_day_moves_it_again(monkeypatch):
    at_day(monkeypatch, noon())
    fake = Fake()
    fake.seed()
    assert w.run(ctx(slots=True), fake)[0] == 0
    first = fake.tables[OUT]["tag"]
    assert fake.commits[0][0]["requirements"][2:] == [{"type": "assert-ref-snapshot-id", "ref": TAG_I, "snapshot-id": None}]
    assert w.run(ctx("access_canary/r2", slots=True), fake)[0] == 0
    second = fake.tables[OUT]["tag"]
    assert second != first and fake.tables[OUT]["asof"] == {TAG_I: second, MARK_I: second}
    (change,) = fake.commits[1]
    assert change["requirements"][2:] == [{"type": "assert-ref-snapshot-id", "ref": TAG_I, "snapshot-id": first},
                                          {"type": "assert-ref-snapshot-id", "ref": MARK_I, "snapshot-id": first}]
    assert [u["action"] for u in change["updates"]] == ["set-snapshot-ref"] * 3  # its own marker set again, never removed


def test_a_slot_moved_during_the_build_moves_nothing_and_exits_3(monkeypatch):
    at_day(monkeypatch, noon())
    fake = Fake()
    s0 = fake.seed()
    fake.after_dbt = lambda f: f.tables[OUT]["asof"].update({TAG_I: s0})  # another publisher's slot, after the refs were read
    assert w.run(ctx(slots=True), fake)[0] == 3
    t = fake.tables[OUT]
    assert t["tag"] == s0 and t["asof"] == {TAG_I: s0} and not [r for r in fake.records if r["run_id"] == "access_canary/r1" and r["event"] == "audited"]
    assert fake.leaks() == []


@pytest.mark.parametrize("dropped", ["audited", TAG_I, MARK_I])
def test_a_commit_the_catalog_answers_but_does_not_apply_exits_3_unrecorded(monkeypatch, dropped):
    at_day(monkeypatch, noon())
    fake = Fake()
    fake.seed()
    fake.ignored = {dropped}
    assert w.run(ctx(slots=True), fake)[0] == 3
    assert not [r for r in fake.records if r["run_id"] == "access_canary/r1" and r["event"] == "audited"]  # the next reconcile decides


def test_an_old_marker_the_commit_left_is_read_back_and_exits_3(monkeypatch):
    at_day(monkeypatch, noon())
    fake = Fake()
    s0 = fake.seed()
    old = k2.slot_marker(SLOT, DAY - timedelta(days=k2.ASOF_SLOTS))
    fake.tables[OUT]["asof"] = {TAG_I: s0, old: s0}
    fake.ignored = {old}  # the remove is dropped
    assert w.run(ctx(slots=True), fake)[0] == 3 and old in fake.tables[OUT]["asof"]


def test_a_build_across_midnight_moves_one_days_slot_for_every_output(monkeypatch):
    late, early = datetime(2026, 11, 30, 23, 59, 59, 999999, timezone.utc), datetime(2026, 12, 1, 0, 0, 0, 1, timezone.utc)
    assert k2.slot_of(late.date()) != k2.slot_of(early.date())
    reads = at_day(monkeypatch, late, early)
    fake = Fake(views=(VIEW, VIEW2))
    fake.seed(OUT), fake.seed(OUT2)
    assert w.run(ctx(outputs=((OUT, VIEW), (OUT2, VIEW2)), slots=True), fake)[0] == 0
    assert len(reads) == 1  # one read of the clock for the build
    for rel in (OUT, OUT2):
        t = fake.tables[rel]
        assert t["asof"] == {k2.slot_tag(SLOT): t["tag"], k2.slot_marker(SLOT, late.date()): t["tag"]}


def test_rollback_and_reconcile_move_no_slot(monkeypatch):
    at_day(monkeypatch, noon())
    fake = Fake()
    s0 = fake.seed()
    fake.tables[OUT]["asof"] = {TAG_I: s0, MARK_I: s0}
    failing(fake)
    assert w.run(ctx(slots=True), fake)[0] == 1 and fake.tables[OUT]["asof"] == {TAG_I: s0, MARK_I: s0}
    fake.records.append(dict(run_id="access_canary/r9", product_id="governance.access-canary", task="build", event="started",
                             table_name=OUT, snapshot_before=s0, snapshot_after=None))
    fake._snap(OUT, V2, False)  # a dead run's build: reconcile restores main
    w.reconcile(ctx(slots=True), fake)
    assert fake.tables[OUT]["asof"] == {TAG_I: s0, MARK_I: s0} and fake.commits == []


def test_a_day_slot_ref_that_is_no_tag_refuses_before_dbt(monkeypatch):
    at_day(monkeypatch, noon())
    fake = Fake()
    fake.seed()
    real = fake.refs
    fake.refs = lambda role, rel: {**real(role, rel), TAG_I: ("BRANCH", 5)} if role == "builder" else real(role, rel)
    assert w.run(ctx(slots=True), fake)[0] == 3 and fake.dbt_calls == []


def test_the_slots_are_read_from_views_json_strictly():
    entries = [{"relation": v.relation, "base": v.base, "columns": list(v.columns), "owner": v.owner, "slotOf": v.slot_of, "slot": v.slot}
               for v in slot_views(VIEW)]
    run = w.ctx_from(RELEASE, Path("/r"), "governance.access-canary", "access_canary/r1", PIPELINE, VIEWS, {}, SCHEMAS, frozenset(), False,
                     list(reversed(entries)))
    assert run.outputs[0].slots == slot_views(VIEW)
    assert ctx_from().outputs[0].slots == ()  # a release compiled before SLOT-9: no slots, every call as before them
    for broken in (entries[:-1], [*entries, entries[0]], [{**e, "owner": "pub_other"} if e["slot"] == 3 else e for e in entries],
                   [{**e, "relation": e["relation"] + "x"} if e["slot"] == 0 else e for e in entries],
                   [{**e, "columns": ["id"]} if e["slot"] == 7 else e for e in entries]):
        with pytest.raises(w.Refused):
            w.ctx_from(RELEASE, Path("/r"), "governance.access-canary", "access_canary/r1", PIPELINE, VIEWS, {}, SCHEMAS, frozenset(), False, broken)


def slot_view(i=SLOT, view=VIEW):
    return slot_views(view)[i]


def slotted(cols=V1, held=True):
    """A published output whose day slot SLOT holds its tagged snapshot under a marker eight days old,
    with that slot's view standing; the other slots empty."""
    fake = Fake()
    s0 = fake.seed(cols=cols)
    if held:
        fake.tables[OUT]["asof"] = {TAG_I: s0, k2.slot_marker(SLOT, DAY - timedelta(days=k2.ASOF_SLOTS)): s0}
        fake.sql("publisher", lake.create_view(slot_view(), list(cols)))
    return fake, s0


def statements_of(fake, view):
    return [stmt for _, stmt in fake.statements if k2.quote_relation(f"{k2.build_catalog(view.relation.split('.')[0])}."
                                                                      f"{'.'.join(view.relation.split('.')[1:])}") in stmt]


def test_the_days_slot_view_is_narrowed_before_the_commit_and_widened_after_it(monkeypatch):
    at_day(monkeypatch, noon())
    fake, _ = slotted()
    fake.build[OUT] = V2  # note dropped, amount added
    narrowed_at = []
    real = fake.commit
    fake.commit = lambda wh, ch: (narrowed_at.append(dict(fake.views)), real(wh, ch))[1]
    n = len(fake.statements)
    assert w.run(ctx(slots=True), fake)[0] == 0
    sv = slot_view()
    assert narrowed_at[0][sv.relation] == {"id": "bigint", "region": "varchar"}  # C and old and new, before the commit
    assert fake.views[sv.relation] == {"id": "bigint", "region": "varchar", "amount": "decimal(18,8)"}  # C and new, after it
    assert statements_of(fake, sv)[-2:] == [lake.view_update(sv, V1, V2)[0], lake.view_update(sv, V1, V2)[1]]
    assert len([s for _, s in fake.statements[n:] if "__asof_" in s]) == 2  # the day's slot view alone of the eight
    assert fake.violations == [] and fake.tables[OUT]["asof"][TAG_I] == fake.tables[OUT]["tag"]


def test_a_slot_held_by_no_snapshot_gets_its_view_after_the_commit(monkeypatch):
    at_day(monkeypatch, noon())
    fake, _ = slotted(held=False)
    created = []
    real = fake.commit
    fake.commit = lambda wh, ch: (created.append(slot_view().relation in fake.views), real(wh, ch))[1]
    assert w.run(ctx(slots=True), fake)[0] == 0
    assert created == [False] and fake.views[slot_view().relation] == {"id": "bigint", "region": "varchar", "note": "varchar"}
    assert statements_of(fake, slot_view()) == [lake.create_view(slot_view(), list(V1))] and fake.violations == []


def test_a_slot_view_whose_columns_hold_is_moved_by_its_tag_alone(monkeypatch):
    at_day(monkeypatch, noon())
    fake, _ = slotted()
    n = len(fake.statements)
    assert w.run(ctx(slots=True), fake)[0] == 0
    assert [s for _, s in fake.statements[n:] if "VIEW" in s] == [] and fake.violations == []


def test_a_slot_view_with_no_column_in_common_takes_the_deliberate_path_and_pages(monkeypatch):
    at_day(monkeypatch, noon())
    fake = Fake()
    s0 = fake.seed()
    held = fake._snap(OUT, {"note": "varchar"}, True)  # the slot's day held a snapshot of note alone
    fake.tables[OUT].update(main=s0, schema=dict(V1))
    fake.tables[OUT]["asof"] = {TAG_I: held}
    fake.sql("publisher", lake.create_view(slot_view(), ["note"]))
    fake.build[OUT] = {"id": "bigint", "amount": "decimal(18,8)"}  # id in common with audited's, nothing with the slot's
    assert w.run(ctx(slots=True), fake)[0] == 3  # published, and paged
    t = fake.tables[OUT]
    assert t["tag"] == t["asof"][TAG_I] == t["main"] != s0
    assert fake.views[slot_view().relation] == {"id": "bigint", "amount": "decimal(18,8)"} and fake.leaks() == []
    assert len(statements_of(fake, slot_view())) == 2  # its own create above, and the one after the commit: no narrow of it


@pytest.mark.parametrize("crash", ["narrow", "tag", "widen"])
def test_a_crash_at_each_point_of_a_slotted_publish_never_exposes_untested_data(monkeypatch, crash):
    at_day(monkeypatch, noon())
    fake, _ = slotted()
    fake.build[OUT] = V2
    fake.crash = crash
    with pytest.raises(Crash):
        w.run(ctx(slots=True), fake)
    assert fake.leaks() == [] and [v for v in fake.violations if v[1] == slot_view().relation] == []


def test_across_midnight_the_slot_view_moved_is_the_days_of_the_tag(monkeypatch):
    late, early = datetime(2026, 11, 30, 23, 59, 59, 999999, timezone.utc), datetime(2026, 12, 1, 0, 0, 0, 1, timezone.utc)
    at_day(monkeypatch, late, early)
    fake, _ = slotted()
    fake.build[OUT] = V2
    n = len(fake.statements)
    assert w.run(ctx(slots=True), fake)[0] == 0
    touched = {re.search(r"__asof_(\d)", s)[1] for _, s in fake.statements[n:] if "__asof_" in s}
    assert touched == {str(k2.slot_of(late.date()))} and fake.violations == []



# ---- the reconcile's slot views and drift, and what a rebuild and a restore leave of the slots -------

def test_the_reconcile_makes_a_missing_slot_view_and_puts_a_narrowed_one_back_over_its_tag():
    fake = Catalogued()
    s0 = fake.seed()
    fake.slotted = True
    prev = (SLOT - 1) % k2.ASOF_SLOTS
    fake.tables[OUT]["asof"] = {TAG_I: s0, MARK_I: s0, k2.slot_tag(prev): s0, k2.slot_marker(prev, DAY - timedelta(days=1)): s0}
    fake.views[slot_view(prev).relation] = {"id": "bigint"}  # narrowed by a publish that died after its commit
    found = fake.drift()["differences"]
    assert len(found) == 2 and any("missing; its base holds its slot's tag" in d for d in found)  # what the reconcile meets
    w.reconcile(ctx(slots=True), fake)
    assert fake.views[slot_view().relation] == fake.views[slot_view(prev).relation] == V1  # C and its slot's columns
    assert {v for v in fake.views if "__asof_" in v} == {slot_view().relation, slot_view(prev).relation}  # no tag, no view
    assert fake.drift()["differences"] == [] and fake.violations == []
    n = len(fake.statements)
    w.reconcile(ctx(slots=True), fake)
    assert len(fake.statements) == n  # nothing left to do


@pytest.mark.parametrize(("today", "made"), [(DAY, False), (DAY - timedelta(days=1), True)], ids=["nine days", "eight days"])
def test_the_reconcile_makes_no_view_for_a_slot_past_its_life(monkeypatch, today, made):
    """B1-S9: a slot whose marker is more than eight UTC days old is maintain's to drop; the reconcile
    makes no view for it, and the drift check calls it pending, never a missing view."""
    monkeypatch.setattr(w, "today", lambda: today)
    fake = Catalogued()
    s0 = fake.seed()
    fake.slotted = True
    old = DAY - timedelta(days=9)
    i = k2.slot_of(old)
    fake.tables[OUT]["asof"] = {k2.slot_tag(i): s0, k2.slot_marker(i, old): s0}
    w.reconcile(ctx(slots=True), fake)
    assert (slot_view(i).relation in fake.views) is made
    found = fake.drift()
    assert found["differences"] == [] and any(f"{slot_view(i).relation}: its day {old}" in p for p in found["pending"]) is not made


def test_the_reconciles_drift_holds_each_slot_tag_to_the_audited_records_when_the_release_can(monkeypatch):
    seen = {}

    def drift(uri, want, newest_audited=None, only=None, audited_snapshots=None, today=None):
        seen.update(snapshots=None if audited_snapshots is None else audited_snapshots(OUT))
        return {"differences": [], "pending": [], "skipped": []}
    monkeypatch.setattr(w.catalog_drift, "expected", lambda path: "the release")
    monkeypatch.setattr(w.catalog_drift, "drift", drift)
    live = object.__new__(w.Live)
    live.ctx, live.uri, live.conns = ctx(), "http://lakekeeper:8181/catalog", {"runs": "svc.runs"}
    live.k2runs = types.SimpleNamespace(newest_audited=lambda conn, table: 5,
                                        audited_snapshots=lambda conn, table: {4, 5} if (conn, table) == ("svc.runs", OUT) else set())
    live.drift()
    assert seen == {"snapshots": {4, 5}}
    live.k2runs = types.SimpleNamespace(newest_audited=lambda conn, table: 5)  # a release's client from before I-9
    live.drift()
    assert seen == {"snapshots": None}


def lost_slotted():
    """lost(), its output published with day slots before the restore: two slot views stand over the
    recreated table, which, a new Iceberg table, holds no ref of the old one."""
    fake = lost()
    fake.slotted = True
    for i in (SLOT, (SLOT + 1) % k2.ASOF_SLOTS):
        fake.views[slot_view(i).relation] = dict(V1)
    return fake


@pytest.mark.parametrize("killed_first", [False, True], ids=["rebuild", "a rebuild killed after dbt, then another"])
def test_a_rebuild_of_a_recreated_table_holds_the_new_days_slot_alone_on_its_own_snapshot(monkeypatch, killed_first):
    at_day(monkeypatch, noon())
    fake = lost_slotted()
    other = slot_view((SLOT + 1) % k2.ASOF_SLOTS)
    assert [p for p in fake.drift()["pending"] if "__asof_" in p] == [
        f"PENDING view {v.relation}: its base governance.access_canary__base.events holds no {k2.slot_tag(v.slot)} tag, so the view fails closed at its guard"
        for v in sorted(slot_views(VIEW), key=lambda v: v.relation)]
    if killed_first:
        fake.after_dbt = lambda f: (_ for _ in ()).throw(Crash())
        with pytest.raises(Crash):
            w.run(ctx(full_refresh=True, slots=True), fake)
        fake.after_dbt = None
    assert w.run(ctx("access_canary/r2", full_refresh=True, slots=True), fake) == (0, [])
    t = fake.tables[OUT]
    assert t["asof"] == {TAG_I: t["tag"], MARK_I: t["tag"]} and t["snaps"][t["tag"]][1]  # the day's slot, on the new table's tested snapshot
    assert fake.views[slot_view().relation] == V1 and fake.violations == []
    found = fake.drift()
    assert found["differences"] == [] and any(p.startswith(f"PENDING view {other.relation}:") for p in found["pending"])  # closed, not wrong


def test_a_full_refresh_of_a_standing_table_keeps_the_older_slots_on_its_own_tested_snapshots(monkeypatch):
    at_day(monkeypatch, noon())
    fake = Catalogued()
    s0 = fake.seed()
    fake.slotted = True
    prev = (SLOT - 1) % k2.ASOF_SLOTS
    fake.tables[OUT]["asof"] = {k2.slot_tag(prev): s0, k2.slot_marker(prev, DAY - timedelta(days=1)): s0}
    assert w.run(ctx(full_refresh=True, slots=True), fake) == (0, [])
    t = fake.tables[OUT]
    assert t["asof"] == {k2.slot_tag(prev): s0, k2.slot_marker(prev, DAY - timedelta(days=1)): s0, TAG_I: t["tag"], MARK_I: t["tag"]}
    assert s0 in t["snaps"] and t["snaps"][s0][1]  # dbt's create-or-replace keeps the table and its history: yesterday is yesterday's
    assert fake.views[slot_view(prev).relation] == V1 and fake.drift()["differences"] == [] and fake.violations == []


def test_the_access_suites_stage_commits_a_first_publish_as_the_wrapper_does():
    """B1-S8: scripts/access_verify.py's stage tags a throwaway's output with the wrapper's own change for a
    table that holds no tag and no slot yet, so its rows read a slot view as a real publish leaves one."""
    sys.path.insert(0, str(ROOT / "scripts"))
    import access_verify as av
    (o,) = ctx(slots=True).outputs
    _, ns, table = o.relation.split(".")
    assert av.first_publish(ns, table, 41, [(SLOT, DAY)]) == w.tag_change(o, 41, None, w.day_slot({}, DAY))
    assert av.first_publish(ns, table, 41, []) == w.tag_change(o, 41, None)  # a release before I-9
    slot = o.slots[SLOT]  # and its view as the wrapper makes a slot's that held none, every contract column in the snapshot
    assert lake.create_view(slot) == w.view_steps(slot, None, {c: "varchar" for c in slot.columns}, [])[1]
