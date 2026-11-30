"""
The DAG factory (docker/airflow/dags/factory.py) from k2gen's golden dags.json, with docker faked:
the DAG ids, tasks, edges, pools, trigger rules and run limits; resolve pinning the release while the
pointer moves; the fetch exit 10 and exit 30 paths; expire after a failed build; record after a
failure and a skip; each Spark task's exact argv and its kill sequence; no product import; a
malformed entry as an import error; and, on the golden release plus a Kafka and a public-API
product, the Kafka DAG's shape, the accept-data-loss conf and its `offset_gap` row; resolve
refusing a held product through the real k2runs (I-7); the refresh task a degraded build triggers,
and the one-hop rule at parse (W1-6). OpenLineage (I-4, B1-L3 to L7), with the real provider and
its own run-id functions, a spool in a temporary directory and Redpanda's proxy faked at the
factory's opener: each data task the same with the provider on and off but build's parent option;
the datasets each names; record's run ids, its claims, posts and failure after its rows.

    make test-airflow     # inside the Airflow image, no Docker daemon and no network
"""

from __future__ import annotations

import ast
import hashlib
import io
import json
import os
import shutil
import sys
import tempfile
import time
import unittest
import urllib.error
from collections import namedtuple
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from airflow.dag_processing.dagbag import BundleDagBag
from airflow.models.dagrun import DagRun
from airflow.sdk import TriggerRule
from airflow.sdk.api.datamodels._generated import DagRunType  # what a task's dag_run carries
from airflow.sdk.exceptions import (
    AirflowException,
    AirflowFailException,
    AirflowSkipException,
    DagRunTriggerException,  # what TriggerDagRunOperator raises to start a run
)
from airflow.ti_deps.deps.trigger_rule_dep import TriggerRuleDep
from airflow.utils.state import State, TaskInstanceState

REPO = Path(__file__).resolve().parents[3]
DAGS = REPO / "docker/airflow/dags"
SOURCE = DAGS / "factory.py"
GOLDEN = REPO / "platform/k2gen/tests/golden/pipeline"
CANARY = GOLDEN / "repository"
sys.path.insert(0, str(DAGS))
import factory  # noqa: E402
import oneshot  # noqa: E402

RID = "v3.0.0-demo-0123456789ab"
RP = f"/k2/releases/{RID}"
LAKE = f"{RP}/platform/docker/lake"
RUN = "scheduled__2026-11-27T02:15:00+00:00"
COMMON = ["--release", RID, "--product", "sensor-net.station-readings", "--run-id", f"station_readings/{RUN}"]
HOST = {"K2_RELEASES": "/home/owner/k2-releases", "K2_SECRETS": "/home/owner/k2-secrets",
        "K2_COMPOSE_PROJECT": "k2proj", "K2_TRINO_HOST": "trino", "K2_TRINO_INTERNAL_PORT": "8443",
        "K2_RUNS_USER": "svc.runs", "K2_CATALOG_URI": "http://lakekeeper:8181/catalog",
        "K2_RUN_UID": "1000", "K2_RUN_GID": "1001"}
FULL = ["resolve", "fetch", "load", "audit", "publish", "build", "expire", "record", "maintain"]
DBT_ONLY = ["resolve", "build", "expire", "record", "maintain"]
TIState = namedtuple("TIState", "task_id state")


def golden_json(path, root=GOLDEN):
    """factory.read_json with /k2/releases/<RID> served from the golden release (or `root`)."""
    return json.loads(Path(str(path).replace(RP, str(root))).read_text())


class TI:
    """The task instance a task sees: XCom by (task, key), breadcrumbs, and pushes recorded."""

    def __init__(self, xcom=None, crumbs=(), dag_id="station_readings", tid="0193-try"):
        self.dag_id, self.run_id, self.id, self.try_number = dag_id, RUN, tid, 1
        self.xcom = {("resolve", "return_value"): {"release": RID, "releasePath": RP}, **(xcom or {})}
        self.crumbs, self.pushed = list(crumbs), {}

    def xcom_pull(self, task_ids, key="return_value"):
        return self.xcom.get((task_ids, key))

    def xcom_push(self, key, value):
        self.pushed[key] = value

    def get_task_breadcrumbs(self, dag_id, run_id):
        assert (dag_id, run_id) == (self.dag_id, RUN)
        return self.crumbs


def ctx(ti, when=datetime(2026, 11, 27, 2, 15, tzinfo=timezone.utc), conf=None, run_type="scheduled"):
    return {"ti": ti, "dag_run": SimpleNamespace(run_after=when, conf=conf, run_type=run_type)}


class Docker:
    """subprocess faked for both modules: every command line in order, one exit and stdout."""

    def __init__(self, lines=(), code=0, root=GOLDEN):
        self.lines, self.code, self.calls, self.root = lines, code, [], root

    def run(self, argv, **_):
        self.calls.append(argv)
        return SimpleNamespace(returncode=0, stderr="", stdout="")

    def popen(self, argv, **_):
        self.calls.append(argv)
        return SimpleNamespace(stdout=iter(f"{x}\n" for x in self.lines), wait=lambda: self.code, poll=lambda: None,
                               kill=lambda: self.calls.append(["<client killed>"]))

    def __enter__(self):
        self.patches = [mock.patch.object(m.subprocess, name, side_effect=getattr(self, attr))
                        for m in (factory, oneshot) for name, attr in (("run", "run"), ("Popen", "popen"))]
        self.patches += [mock.patch.object(factory, "read_json", side_effect=lambda p: golden_json(p, self.root)),
                         mock.patch.object(oneshot, "load_oneshots", return_value=oneshot.load_oneshots(str(GOLDEN))),
                         mock.patch.dict(os.environ, HOST)]
        for p in self.patches:
            p.start()
        return self

    def __exit__(self, *exc):
        for p in reversed(self.patches):
            p.stop()


def task(dag_id, task_id, release=GOLDEN):
    return factory.build(release)[dag_id].get_task(task_id)


def spark(*argv):
    return ["docker", "exec", "k2-spark-iceberg", "sh", "-c", factory.WRAPPER, "/tmp/k2-airflow-0193-try.pid", *argv]


class Shape(unittest.TestCase):
    def test_one_dag_per_entry_with_the_entry_tasks_schedule_and_limits(self):
        dags = factory.build(GOLDEN)
        self.assertEqual(sorted(dags), ["daily_load", "station_readings"])
        self.assertEqual(set(dags["station_readings"].task_dict), set(FULL))
        self.assertEqual(set(dags["daily_load"].task_dict), set(DBT_ONLY))
        self.assertEqual(sorted(factory.build(CANARY)), ["access_canary", "calendars", "candles", "candles_eur", "canonical_trades", "currency_master", "ecb_fx_rates",
                          "fx_crosses", "kraken_instruments", "kraken_trades", "lineage_events", "quality_results", "query_usage", "security_master", "world_gdp",
                          "world_population"])
        for d in dags.values():
            self.assertEqual((d.max_active_runs, d.catchup, d.is_paused_upon_creation), (1, False, True))  # a new DAG never starts under its own deploy
        self.assertEqual((dags["station_readings"].schedule, dags["daily_load"].schedule), ("15 * * * *", "30 1 * * *"))
        self.assertEqual(dags["station_readings"].dagrun_timeout.total_seconds(), 600)  # its timeoutMinutes
        self.assertIsNone(dags["daily_load"].dagrun_timeout)

    def test_edges_pools_and_trigger_rules(self):
        d = factory.build(GOLDEN)["station_readings"]
        edges = {(t.task_id, down) for t in d.tasks for down in t.downstream_task_ids}
        self.assertEqual(edges, {("resolve", "fetch"), ("fetch", "load"), ("load", "audit"), ("audit", "publish"),
                                 ("publish", "build"), ("build", "expire"), ("expire", "record"),
                                 ("expire", "maintain"), ("maintain", "record")})
        self.assertEqual({t.task_id: t.pool for t in d.tasks},
                         {"resolve": "default_pool", "fetch": "fetch", "load": "lake_spark", "audit": "lake_spark",
                          "publish": "lake_spark", "build": "dbt", "expire": "lake_spark", "record": "default_pool",
                          "maintain": "lake_spark"})
        rules = {t.task_id: t.trigger_rule for t in d.tasks}
        self.assertEqual({t for t, r in rules.items() if r != TriggerRule.ALL_SUCCESS}, {"build", "expire", "record", "maintain"})
        self.assertEqual(rules["build"], TriggerRule.NONE_FAILED)
        self.assertEqual(rules["maintain"], TriggerRule.ALL_DONE)
        self.assertEqual({rules["expire"], rules["record"]}, {TriggerRule.ALL_DONE_SETUP_SUCCESS})
        self.assertEqual({t.task_id for t in d.tasks if t.is_teardown}, {"expire", "record"})
        self.assertFalse(any(t.is_setup for t in d.tasks))  # no setup: the teardowns behave as all_done
        self.assertEqual(d.get_task("build").retries, 0)
        dbt_only = factory.build(GOLDEN)["daily_load"]
        self.assertEqual({(t.task_id, down) for t in dbt_only.tasks for down in t.downstream_task_ids},
                         {("resolve", "build"), ("build", "expire"), ("expire", "record"),
                          ("expire", "maintain"), ("maintain", "record")})

    def test_a_failed_build_or_audit_fails_the_run_and_record_does_not_decide_it(self):
        """Airflow's own rule for a run's state: the leaves, teardowns left out."""
        for dag in factory.build(GOLDEN).values():
            tis = [TIState(t, "success") for t in dag.task_dict]
            leaves = {ti.task_id for ti in DagRun._tis_for_dagrun_state(None, dag=dag, tis=tis)}
            self.assertEqual(leaves, {"build", "maintain"}, dag.dag_id)  # audit failed: build upstream_failed

    def test_a_malformed_entry_raises(self):
        good = json.loads((GOLDEN / "compiled/airflow/dags.json").read_text())["dags"][1]
        for change in ({"tasks": ["fetch", "resolve", "record"]}, {"tasks": ["resolve", "fetch", "teleport", "record"]},
                       {"tasks": ["resolve", "fetch"]}, {"tasks": ["resolve", "expire", "record"]},
                       {"dagId": "Bad-Id"}, {"schedule": "hourly"}, {"pipeline": "compiled/products/x.y/pipeline.json"},
                       {"status": "on"}, {"extra": 1}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                factory.check_entry(0, {**good, **change})
        bad = {k: v for k, v in good.items() if k != "schedule"}
        with self.assertRaises(ValueError):
            factory.check_entry(0, bad)


S, SK, F, UF = (TaskInstanceState.SUCCESS, TaskInstanceState.SKIPPED, TaskInstanceState.FAILED,
                TaskInstanceState.UPSTREAM_FAILED)


def schedule(dag, outcomes: dict) -> tuple[dict, str]:
    """One run as the scheduler decides it, with Airflow's own TriggerRuleDep and run-state rule: a
    task whose upstreams are done gets the state its rule sets (skipped, upstream_failed) or, when
    the rule passes, its outcome (success unless `outcomes` says otherwise)."""
    states: dict = {}
    while len(states) < len(dag.tasks):
        for t in dag.tasks:
            if t.task_id in states or not t.upstream_task_ids <= set(states):
                continue
            finished = [SimpleNamespace(task_id=u, state=states[u], map_index=-1, task=dag.get_task(u))
                        for u in t.upstream_task_ids]
            dep = SimpleNamespace(ensure_finished_tis=lambda dr, session, f=finished: f, flag_upstream_failed=True,
                                  wait_for_past_depends_before_skipping=False, have_changed_ti_states=False,
                                  upstream_task_id_counts={})
            ti = SimpleNamespace(task=t, task_id=t.task_id, dag_id=dag.dag_id, run_id=RUN, map_index=-1,
                                 get_dagrun=lambda session: None,
                                 set_state=lambda state, session, tid=t.task_id: states.__setitem__(tid, state) or True)
            failing = [d for d in TriggerRuleDep()._get_dep_statuses(ti, dep, session=None) if not d.passed]
            if t.task_id not in states:
                if failing:
                    raise AssertionError(f"{t.task_id} would wait forever: {failing[0].reason}")
                states[t.task_id] = outcomes.get(t.task_id, S)
    tis = [TIState(t, s) for t, s in states.items()]
    leaves = DagRun._tis_for_dagrun_state(None, dag=dag, tis=tis)
    return states, "failed" if any(ti.state in State.failed_states for ti in leaves) else "success"


class Scheduling(unittest.TestCase):
    """Whole runs through Airflow's trigger rules: what runs, and the run's final state."""

    def test_an_unchanged_file_still_builds_and_the_run_succeeds(self):
        dag = factory.build(GOLDEN)["station_readings"]
        for maintain in (S, SK):  # maintenance due or not
            states, run = schedule(dag, {"fetch": SK, "maintain": maintain})
            self.assertEqual({t: states[t] for t in ("load", "audit", "publish")}, dict.fromkeys(("load", "audit", "publish"), SK))
            self.assertEqual((states["build"], states["expire"], states["record"], run), (S, S, S, "success"))

    def test_a_failed_audit_or_a_refused_load_does_not_build_and_fails_the_run(self):
        dag = factory.build(GOLDEN)["station_readings"]
        for failed in ("audit", "load", "fetch"):
            with self.subTest(failed=failed):
                states, run = schedule(dag, {failed: F})
                self.assertEqual((states["build"], states["expire"], states["record"], run), (UF, S, S, "failed"))

    def test_a_failed_build_still_expires_and_records_and_fails_the_run(self):
        for dag in factory.build(GOLDEN).values():
            states, run = schedule(dag, {"build": F})
            self.assertEqual((states["expire"], states["record"], run), (S, S, "failed"), dag.dag_id)

    def test_maintain_runs_after_the_data_path_whatever_build_did_and_a_failed_one_fails_the_run(self):
        # review F9: maintain beside build could expire the snapshot_before a rollback needs
        for dag in factory.build(GOLDEN).values():
            self.assertIn("build", dag.get_task("maintain").get_flat_relative_ids(upstream=True), dag.dag_id)
            cases = [({}, "success"), ({"build": F}, "failed")] + ([({"audit": F}, "failed")] if "audit" in dag.task_dict else [])
            for outcomes, want in cases:  # audit failed: build upstream_failed, and maintain still runs
                states, run = schedule(dag, outcomes)
                self.assertEqual((states["maintain"], run), (S, want), (dag.dag_id, outcomes))
            states, run = schedule(dag, {"maintain": F})
            self.assertEqual((states["build"], states["record"], run), (S, S, "failed"), dag.dag_id)

    def test_a_clean_run_and_a_dbt_only_run_succeed(self):
        for dag in factory.build(GOLDEN).values():
            states, run = schedule(dag, {})
            self.assertEqual((set(states.values()), run), ({S}, "success"), dag.dag_id)


class Parse(unittest.TestCase):
    """The module as Airflow parses it: from a release tree, the bundle folder on sys.path."""

    def release(self, dags_json: str, compiled: Path = GOLDEN / "compiled") -> Path:
        root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, root)
        rel = root / RID
        shutil.copytree(compiled, rel / "compiled")
        (rel / "compiled/airflow/dags.json").write_text(dags_json)
        (rel / "manifest.json").write_text("{}")
        dags = rel / "platform/docker/airflow/dags"
        dags.mkdir(parents=True)
        for f in ("factory.py", "oneshot.py"):
            shutil.copy(DAGS / f, dags / f)
        (root / "pointers").mkdir()
        (root / "pointers/airflow").symlink_to(f"../{RID}")
        return root / "pointers/airflow/platform/docker/airflow/dags"  # Airflow's DAG folder

    def test_through_the_pointer_it_builds_its_own_release_dags(self):
        folder = self.release((GOLDEN / "compiled/airflow/dags.json").read_text())
        bag = BundleDagBag(dag_folder=str(folder), bundle_path=folder)
        self.assertEqual(bag.import_errors, {})
        self.assertEqual(sorted(bag.dag_ids), ["daily_load", "station_readings"])

    def test_a_malformed_entry_is_an_import_error_not_a_missing_dag(self):
        doc = json.loads((GOLDEN / "compiled/airflow/dags.json").read_text())
        doc["dags"][1]["tasks"] = ["resolve", "teleport", "record"]
        folder = self.release(json.dumps(doc))
        bag = BundleDagBag(dag_folder=str(folder), bundle_path=folder)
        self.assertEqual(bag.dag_ids, [])
        self.assertIn("dags.json entry 1 ('station_readings'): bad tasks", " ".join(map(str, bag.import_errors.values())))

    def test_a_refresh_task_parses_and_a_refused_target_is_an_import_error(self):
        for targets, dag_ids in (({KAFKA: API}, sorted(factory.build(KINDS))), ({KAFKA: KAFKA}, [])):
            compiled = with_refresh(self, targets) / "compiled"
            bag = BundleDagBag(dag_folder=str(folder := self.release((compiled / "airflow/dags.json").read_text(), compiled)),
                               bundle_path=folder)
            self.assertEqual(sorted(bag.dag_ids), dag_ids, targets)
            if dag_ids:
                self.assertEqual(bag.import_errors, {})
                self.assertIn("refresh", bag.dags[KDAG].task_dict)
            else:
                self.assertIn("is not another product", " ".join(map(str, bag.import_errors.values())))

    def test_a_checkout_builds_nothing(self):
        self.assertFalse((Path(factory.__file__).resolve().parents[4] / "manifest.json").exists())
        self.assertFalse([v for v in vars(factory).values() if type(v).__name__ == "DAG"])


class Resolve(unittest.TestCase):
    def test_resolve_reads_the_pointer_at_run_time_and_a_moved_pointer_does_not_move_the_run(self):
        root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, root)
        r1, r2 = "v3.0.0-a-111111111111", "v3.0.0-b-222222222222"
        for r in (r1, r2):
            (root / r).mkdir()
        (root / "pointers").mkdir()
        (root / "pointers/airflow").symlink_to(f"../{r1}")
        with mock.patch.multiple(factory, RELEASES_MOUNT=str(root), POINTER=str(root / "pointers/airflow")):
            pin = factory.Resolve(task_id="resolve", product="sensor-net.station-readings").execute({})
            self.assertEqual(pin, {"release": r1, "releasePath": f"{root}/{r1}"})
            (root / "pointers/next").symlink_to(f"../{r2}")
            os.replace(root / "pointers/next", root / "pointers/airflow")  # a deploy, mid-run
            self.assertEqual(factory.Resolve(task_id="resolve", product="sensor-net.station-readings").execute({})["release"], r2)  # the next run's
            ti = TI({("resolve", "return_value"): pin})
            with Docker() as docker:
                task("station_readings", "load").execute(ctx(ti))
            self.assertEqual(docker.calls[0][7], f"{root}/{r1}/platform/docker/lake/connector.py")
            self.assertEqual(docker.calls[0][9:11], ["--release", r1])

    def test_a_pointer_outside_the_releases_root_is_refused(self):
        root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, root)
        (root / "pointers").mkdir()
        (root / "pointers/airflow").symlink_to("/etc")
        with mock.patch.multiple(factory, RELEASES_MOUNT=str(root), POINTER=str(root / "pointers/airflow")), \
                self.assertRaises(AirflowFailException):
            factory.Resolve(task_id="resolve", product="sensor-net.station-readings").execute({})

    def test_a_task_without_a_pinned_release_runs_nothing(self):
        ti = TI({("resolve", "return_value"): None})
        with Docker() as docker, self.assertRaises(AirflowFailException):
            task("station_readings", "load").execute(ctx(ti))
        self.assertEqual(docker.calls, [])


class Spark(unittest.TestCase):
    def test_the_exact_argv_of_each_spark_task(self):
        result = {("build", "result"): {"exit": 1, "expire": [{"table": "t", "ids": [7, 8]}]}}
        cases = {"load": [f"{LAKE}/connector.py", "load", *COMMON], "audit": [f"{LAKE}/connector.py", "audit", *COMMON],
                 "publish": [f"{LAKE}/connector.py", "publish", *COMMON],
                 "expire": [f"{LAKE}/expire.py", *COMMON, "--expire", '[{"table":"t","ids":[7,8]}]'],
                 "maintain": [f"{LAKE}/maintain.py", *COMMON]}
        for t, argv in cases.items():
            with self.subTest(task=t), Docker(lines=['{"exit": 0}']) as docker:
                ti = TI(result)
                task("station_readings", t).execute(ctx(ti))
                self.assertEqual(docker.calls, [spark(*argv)])
                self.assertEqual(ti.pushed, {"result": {"exit": 0}})

    def test_kill_stops_the_driver_in_the_container_then_the_client(self):
        op = task("station_readings", "load")
        with Docker(lines=["{}"]) as docker:
            op.execute(ctx(TI()))
            op.on_kill()
        self.assertEqual(docker.calls, [spark(f"{LAKE}/connector.py", "load", *COMMON),
                                        ["docker", "exec", "k2-spark-iceberg", "sh", "-c", factory.KILL,
                                         "/tmp/k2-airflow-0193-try.pid"],
                                        ["<client killed>"]])

    def test_refused_and_audit_failed_do_not_retry_an_error_may(self):
        for code, exc in ((2, AirflowFailException), (3, AirflowFailException), (1, AirflowException)):
            with self.subTest(code=code), Docker(lines=[f'{{"exit": {code}}}'], code=code), self.assertRaises(exc) as e:
                task("station_readings", "audit").execute(ctx(TI()))
            self.assertEqual(type(e.exception), exc)

    def test_maintain_runs_only_in_the_run_its_daily_cron_falls_in(self):
        # station_readings: schedule 15 * * * *, maintain 7 2 * * *: the 02:15 run, not 03:15's
        with Docker(lines=["{}"]) as docker, self.assertRaises(AirflowSkipException):
            task("station_readings", "maintain").execute(ctx(TI(), datetime(2026, 11, 27, 3, 15, tzinfo=timezone.utc)))
        self.assertEqual(docker.calls, [])
        with Docker(lines=["{}"]) as docker:
            task("station_readings", "maintain").execute(ctx(TI()))
        self.assertEqual(len(docker.calls), 1)


class Paths(unittest.TestCase):
    """The run's paths through fetch, the Spark tasks, build, expire and record."""

    def test_fetch_and_build_commands_from_the_pinned_release(self):
        with Docker() as docker:
            task("station_readings", "fetch").execute(ctx(TI()))
        self.assertEqual(docker.calls[-1][-9:], ["k2-fetch", *COMMON, "--ds", "2026-11-27"])
        result = '{"exit": 0, "expire": []}'
        with Docker(lines=[result]) as docker:
            ti = TI()
            task("station_readings", "build").execute(ctx(ti))
        argv = docker.calls[-1]
        self.assertEqual(argv[-8:], ["k2-dbt", "build", *COMMON])
        self.assertEqual([argv[i + 1] for i, a in enumerate(argv) if a == "-e"],
                         oneshot.load_oneshots(str(GOLDEN))["dbt-runner"]["env"])
        self.assertIn("type=bind,source=/home/owner/k2-secrets/principals/dbt_station_readings.password,"
                      "target=/run/k2-secrets/builder.password,readonly", argv)
        self.assertIn("type=bind,source=/home/owner/k2-secrets/principals/pub_station_readings.password,"
                      "target=/run/k2-secrets/publisher.password,readonly", argv)
        self.assertEqual(ti.pushed, {"result": {"exit": 0, "expire": []}})

    def test_fetch_10_skips_and_the_data_path_after_it_follows_the_skip(self):
        with Docker(code=10), self.assertRaises(AirflowSkipException):
            task("station_readings", "fetch").execute(ctx(TI()))
        d = factory.build(GOLDEN)["station_readings"]
        for t in ("load", "audit", "publish"):  # all_success: a skipped upstream skips them; build runs (Scheduling)
            self.assertEqual(d.get_task(t).trigger_rule, TriggerRule.ALL_SUCCESS)
        with Docker() as docker, self.assertRaises(AirflowSkipException):  # expire: build left no ids
            task("station_readings", "expire").execute(ctx(TI()))
        self.assertEqual(docker.calls, [])
        crumbs = [{"task_id": "fetch", "state": "skipped"}, *({"task_id": t, "state": "skipped"}
                                                              for t in ("load", "audit", "publish", "build", "expire", "maintain"))]
        self.assertEqual([(r["task"], r["event"], r["detail"]) for r in factory.rows(TI(crumbs=crumbs), "p.q", RID)],
                         [("fetch", "passed", '{"exit":10,"unchanged":true}')])

    def test_fetch_30_succeeds_load_lands_audit_fails_and_stops(self):
        with Docker(code=30):
            task("station_readings", "fetch").execute(ctx(TI()))  # the bytes are kept and land
        with Docker(lines=['{"exit": 0, "task": "load", "rows": 0}']):
            task("station_readings", "load").execute(ctx(TI()))
        ti = TI()
        failed = '{"exit": 3, "task": "audit", "failed": ["parses"]}'
        with Docker(lines=[failed], code=3), self.assertRaises(AirflowFailException):
            task("station_readings", "audit").execute(ctx(ti))
        self.assertEqual(ti.pushed["result"]["failed"], ["parses"])  # pushed on the failure too, for record
        self.assertEqual(task("station_readings", "publish").trigger_rule, TriggerRule.ALL_SUCCESS)

    def test_expire_after_a_failed_build_gets_its_ids(self):
        ids = [{"table": "sensor_net_build.station_readings__base.silver_readings", "ids": [41, 42]}]
        with Docker(lines=[json.dumps({"exit": 1, "expire": ids})], code=1), self.assertRaises(AirflowException):
            build_ti = TI()
            task("station_readings", "build").execute(ctx(build_ti))
        self.assertEqual(build_ti.pushed["result"]["expire"], ids)  # oneshot pushes it on failure
        with Docker(lines=['{"exit": 0, "task": "expire", "expired": []}']) as docker:
            task("station_readings", "expire").execute(ctx(TI({("build", "result"): build_ti.pushed["result"]})))
        self.assertEqual(docker.calls[0][-2:], ["--expire", json.dumps(ids, separators=(",", ":"))])


class Record(unittest.TestCase):
    CRUMBS = [{"task_id": "resolve", "state": "success"}, {"task_id": "fetch", "state": "success", "duration": 2.5},
              {"task_id": "load", "state": "success"}, {"task_id": "audit", "state": "failed"},
              {"task_id": "publish", "state": "upstream_failed"}, {"task_id": "build", "state": "upstream_failed"},
              {"task_id": "expire", "state": "skipped"}, {"task_id": "maintain", "state": "skipped"}]
    XCOM = {("load", "result"): {"exit": 0, "rows": 12, "snapshotAfter": 99},
            ("audit", "result"): {"exit": 3, "failed": ["parses"]}}

    def record(self, k2runs):
        with mock.patch.object(factory, "load_k2runs", return_value=k2runs) as load:
            factory.build(GOLDEN)["station_readings"].get_task("record").execute(ctx(TI(self.XCOM, self.CRUMBS)))
        load.assert_called_once_with(RP)

    def test_after_a_failure_one_row_per_task_that_ran(self):
        written = []
        k2runs = SimpleNamespace(connect=lambda: "conn", record=lambda conn, **row: written.append(row))
        self.record(k2runs)
        self.assertEqual([(r["task"], r["event"]) for r in written], [("fetch", "passed"), ("load", "passed"), ("audit", "failed")])
        load = written[1]
        self.assertEqual((load["run_id"], load["product_id"], load["release_id"], load["rows_written"], load["snapshot_after"]),
                         (f"station_readings/{RUN}", "sensor-net.station-readings", RID, 12, 99))
        self.assertEqual(written[0]["duration_s"], 2.5)
        self.assertEqual(json.loads(written[2]["detail"]), {"exit": 3, "failed": ["parses"]})

    def test_it_fails_loudly_only_when_it_cannot_write(self):
        def refuse():
            raise ConnectionError("trino unreachable")
        with self.assertRaises(AirflowException) as e:
            self.record(SimpleNamespace(connect=refuse, record=None))
        self.assertIn("run record not written", str(e.exception))

    def test_the_real_k2runs_validates_every_row_the_factory_makes(self):
        root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, root)
        (root / "platform").symlink_to(REPO)  # <release>/platform/<repository path>
        k2runs = factory.load_k2runs(str(root))
        self.assertEqual(Path(k2runs.__file__).resolve(), REPO / "platform/runs/k2runs.py")
        cur = mock.MagicMock()
        for row in factory.rows(TI(self.XCOM, self.CRUMBS), "sensor-net.station-readings", RID):
            k2runs.record(SimpleNamespace(cursor=lambda: cur), **row)
        self.assertEqual(cur.execute.call_count, 3)

    def test_no_pinned_release_skips(self):
        with self.assertRaises(AirflowSkipException):
            task("station_readings", "record").execute(ctx(TI({("resolve", "return_value"): None})))


TRANSPORT = {"type": "file", "log_file_path": "/var/lib/k2/openlineage/events/airflow", "append": False}  # compose's
DRUN = {"run_after": datetime(2026, 11, 27, 2, 15, tzinfo=timezone.utc), "logical_date": None, "clear_number": 0}


def uid(n: int) -> str:
    return f"01937a4e-0000-7000-8000-{n:012d}"


def ol_event(task_id: str, n: int, parent: str, event_type: str = "START", at: str = "2026-11-27T02:15:05.000001+00:00",
             dag_id: str = "station_readings") -> dict:
    """A task event as the provider writes it: job <dag_id>.<task_id>, its parent the DAG run."""
    return {"eventTime": at, "eventType": event_type, "producer": "https://github.com/apache/airflow",
            "schemaURL": "https://openlineage.io/spec/2-0-2/OpenLineage.json#/$defs/RunEvent",
            "run": {"runId": uid(n), "facets": {"parent": {"run": {"runId": parent}, "job": {"namespace": "k2", "name": dag_id}}}},
            "job": {"namespace": "k2", "name": f"{dag_id}.{task_id}"}, "inputs": [], "outputs": []}


class Proxy:
    """Redpanda's HTTP proxy, faked at the factory's opener: each request kept (and its body in
    `log`), each answer as given in turn, else an offset."""

    def __init__(self):
        self.requests, self.answers, self.log = [], [], []

    def open(self, request, timeout):
        body = json.loads(request.data)
        self.requests.append((request.full_url, request.get_method(), request.get_header("Content-type"), body, timeout))
        answer = self.answers.pop(0) if self.answers else {"offsets": [{"partition": 0, "offset": len(self.requests) - 1}]}
        if isinstance(answer, Exception):
            raise answer
        self.log.extend(body["records"])
        return io.BytesIO(json.dumps(answer).encode())


class ProviderOn(unittest.TestCase):
    def test_the_provider_is_on_only_when_it_imports_with_a_transport(self):
        from airflow.providers.openlineage import conf

        def clear():
            for f in (conf.is_disabled, conf.transport, conf.config_path, conf.config_conn_id):
                f.cache_clear()
        self.addCleanup(clear)
        clear()
        self.assertFalse(factory.provider_on())  # make test-airflow's environment: no transport
        with mock.patch.dict(os.environ, {"AIRFLOW__OPENLINEAGE__TRANSPORT": json.dumps(TRANSPORT)}):
            clear()
            self.assertTrue(factory.provider_on())
            with mock.patch.dict(sys.modules, {"airflow.providers.openlineage": None}):  # not installed
                self.assertFalse(factory.provider_on())
            with mock.patch.object(conf, "is_disabled", side_effect=RuntimeError("broken conf")):
                self.assertFalse(factory.provider_on())

    def test_the_dag_runs_id_is_the_listeners(self):
        """The parent run id of a task event, as listener.py's on_running derives it."""
        from airflow.providers.openlineage.plugins.adapter import OpenLineageAdapter

        manual = {**DRUN, "logical_date": None, "clear_number": 2}
        scheduled = {**DRUN, "logical_date": datetime(2026, 11, 27, 2, 10, tzinfo=timezone.utc)}
        for dr, date in ((manual, manual["run_after"]), (scheduled, scheduled["logical_date"])):
            self.assertEqual(factory.dag_run_ol_id("station_readings", SimpleNamespace(**dr)),
                             OpenLineageAdapter.build_dag_run_id("station_readings", date, dr["clear_number"]))
        self.assertNotEqual(factory.dag_run_ol_id("station_readings", SimpleNamespace(**manual)),
                            factory.dag_run_ol_id("station_readings", SimpleNamespace(**{**manual, "clear_number": 3})))


class Lineage(unittest.TestCase):
    """B1-L4a, B1-L4b: record with the provider on and off, over a spool in a temporary directory."""

    CRUMBS = [{"task_id": "resolve", "state": "success"}, {"task_id": "fetch", "state": "success"},
              {"task_id": "load", "state": "success"}, {"task_id": "audit", "state": "success"},
              {"task_id": "publish", "state": "success"}, {"task_id": "build", "state": "success"},
              {"task_id": "expire", "state": "skipped"}, {"task_id": "maintain", "state": "skipped"}]
    DBT = [{"eventType": "START", "eventTime": "2026-11-27T02:15:40Z", "job": {"namespace": "k2", "name": "dbt-run-k2"},
            "run": {"runId": uid(90)}},
           {"eventType": "COMPLETE", "eventTime": "2026-11-27T02:15:50Z", "job": {"namespace": "k2", "name": "k2.silver_readings"},
            "run": {"runId": uid(91)}}]

    def setUp(self):
        self.spool = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.spool)
        (self.spool / "events").mkdir()
        self.on, self.written, self.proxy = True, [], Proxy()
        self.proxy.log = self.written  # rows and posts in one list, in the order they happen
        for p in (mock.patch.object(factory, "SPOOL", str(self.spool)), mock.patch.object(factory, "provider_on", lambda: self.on),
                  mock.patch.object(factory, "OPENER", self.proxy)):
            p.start()
            self.addCleanup(p.stop)
        self.parent = factory.dag_run_ol_id("station_readings", SimpleNamespace(**DRUN))
        self.xcom = {("load", "result"): {"exit": 0, "rows": 12}, ("audit", "result"): {"exit": 0},
                     ("publish", "result"): {"exit": 0}, ("build", "result"): {"exit": 0, "expire": [], "openlineage": self.DBT}}

    def spooled(self, name: str, event: object, age: float = 120, where: str = "events") -> Path:
        path = self.spool / where / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(event if isinstance(event, str) else json.dumps(event))
        os.utime(path, (time.time() - age,) * 2)
        return path

    def every_task_spooled(self, dag_id: str = "station_readings") -> None:
        for n, t in enumerate(("fetch", "load", "audit", "publish", "build"), start=1):
            self.spooled(f"airflow-20261127-02150{n}.000001.json", ol_event(t, n, self.parent, dag_id=dag_id))

    def record(self, crumbs=None, k2runs=None, conf=None, run_type="scheduled", dag_id="station_readings", root=GOLDEN):
        k2runs = k2runs or SimpleNamespace(connect=lambda: "conn", record=lambda conn, **row: self.written.append(row))
        ti = TI(self.xcom, self.CRUMBS if crumbs is None else crumbs, dag_id=dag_id)
        dag_run = SimpleNamespace(**DRUN, conf=conf, run_type=run_type)
        with mock.patch.object(factory, "load_k2runs", return_value=k2runs):
            factory.build(root)[dag_id].get_task("record").execute({"ti": ti, "dag_run": dag_run})

    def rows(self) -> list[dict]:
        return [e for e in self.written if "run_id" in e]

    def names(self) -> dict[str, list[str]]:
        """Each spool directory's files, by path below the spool."""
        out: dict[str, list[str]] = {}
        for p in sorted(self.spool.rglob("*")):
            if p.is_file():
                out.setdefault(str(p.parent.relative_to(self.spool)), []).append(p.name)
        return out

    def test_off_the_rows_and_the_spool_are_as_before(self):
        self.on = False
        self.every_task_spooled()
        before = {p: p.read_bytes() for p in self.spool.rglob("*") if p.is_file()}
        self.record()
        self.assertEqual([(r["task"], r["event"]) for r in self.rows()],
                         [("fetch", "passed"), ("load", "passed"), ("audit", "passed"), ("publish", "passed"), ("build", "passed")])
        self.assertFalse([r for r in self.rows() if "openlineage_run_id" in r])  # the call is today's, key for key
        self.assertEqual(json.loads(self.rows()[-1]["detail"]), {"exit": 0, "expire": []})  # build's events never in detail
        self.assertEqual({p: p.read_bytes() for p in self.spool.rglob("*") if p.is_file()}, before)  # nothing written or moved
        self.assertEqual(sorted(p.name for p in self.spool.iterdir()), ["events"])

    def test_on_each_row_carries_its_task_instances_run_id(self):
        self.every_task_spooled()
        # load's second try: its own run id, its events newer than the first try's
        self.spooled("airflow-20261127-021502.500000.json", ol_event("load", 22, self.parent, "COMPLETE", "2026-11-27T02:15:09+00:00"))
        self.spooled("airflow-20261127-021502.600000.json", ol_event("load", 23, self.parent, "FAIL", "2026-11-27T02:15:07+00:00"))
        # an earlier run's audit (another parent), newer, and another DAG's: neither is this run's
        self.spooled("airflow-20261127-021503.400000.json", ol_event("audit", 30, uid(999), "COMPLETE", "2026-11-27T03:15:00+00:00"))
        self.spooled("airflow-20261127-021503.500000.json", ol_event("audit", 31, self.parent, dag_id="station_readings_x"))
        self.spooled("airflow-20261127-021503.600000.json", '{"eventTime": "2026-11-27T02:15:06', age=1)  # being written
        self.spooled("airflow-20261127-021505.500000.json", ol_event("build", 55, self.parent, "COMPLETE", "2026-11-27T02:16:00Z"),
                     where=f"claimed/station_readings__{RUN}")  # left by an earlier try of this record
        try:
            self.record()
        except AirflowException:
            pass  # a later step may fail on delivery; the rows are the point here
        self.assertEqual({r["task"]: r["openlineage_run_id"] for r in self.rows()},
                         {"fetch": uid(1), "load": uid(22), "audit": uid(3), "publish": uid(4), "build": uid(55)})
        self.assertEqual(json.loads(self.rows()[-1]["detail"]), {"exit": 0, "expire": []})

    def test_a_task_with_no_usable_event_has_a_null_run_id(self):
        self.every_task_spooled()
        (self.spool / "events/airflow-20261127-021503.000001.json").unlink()  # audit's
        self.spooled("airflow-20261127-021503.200000.json", {**ol_event("audit", 7, self.parent), "eventTime": "yesterday"})
        self.spooled("airflow-20261127-021503.300000.json", {**ol_event("audit", 8, self.parent), "eventTime": "2026-11-27T02:15:05"})
        bad = ol_event("audit", 9, self.parent)
        bad["run"]["runId"] = "manual__2026-11-27"
        self.spooled("airflow-20261127-021503.400000.json", bad)
        try:
            self.record()
        except AirflowException:
            pass
        self.assertEqual({r["task"]: r["openlineage_run_id"] for r in self.rows()},
                         {"fetch": uid(1), "load": uid(2), "audit": None, "publish": uid(4), "build": uid(5)})

    def test_an_unreadable_spool_writes_the_rows_with_null_run_ids(self):
        shutil.rmtree(self.spool / "events")
        (self.spool / "events").write_text("not a directory")
        try:
            self.record()
        except AirflowException:
            pass
        self.assertEqual([r["openlineage_run_id"] for r in self.rows()], [None] * 5)

    def test_the_gap_row_carries_loads_run_id(self):
        self.xcom = {("load", "result"): {"exit": 0, "landing": f"lake.{KDAG}.landing", "table": f"lake.{KDAG}.bronze_trade",
                                          "offsetGaps": [{"topic": "t", "partition": 3, "committed": 1, "logStart": 5, "lost": 4}]}}
        self.spooled("airflow-1.json", ol_event("load", 41, factory.dag_run_ol_id(KDAG, SimpleNamespace(**DRUN)), dag_id=KDAG))
        try:
            self.record([{"task_id": "load", "state": "success"}], conf=ACCEPT, run_type=DagRunType.MANUAL, dag_id=KDAG, root=KINDS)
        except AirflowException:
            pass
        self.assertEqual([(r["event"], r["openlineage_run_id"]) for r in self.rows()], [("passed", uid(41)), ("offset_gap", uid(41))])

    def test_builds_events_go_into_the_spool_by_digest_and_never_into_detail(self):
        self.every_task_spooled()
        names = [f"dbt-{hashlib.sha256(json.dumps(e, separators=(',', ':')).encode()).hexdigest()}.json" for e in self.DBT]
        self.proxy.answers = [ConnectionRefusedError("down")] * 2  # every file then stays claimed, for a look
        for _ in (1, 2):  # a retried record writes the same names: no file twice
            with self.assertRaises(AirflowFailException):
                self.record()
            claimed = {p.name: p for p in (self.spool / f"claimed/station_readings__{RUN}").iterdir()}
            self.assertEqual(sorted(n for n in claimed if n.startswith("dbt-")), sorted(names))
            self.assertEqual([json.loads(claimed[n].read_text()) for n in names], self.DBT)
            self.assertEqual(len(claimed), 7)
        self.assertEqual(list(self.spool.rglob(".*")), [])  # no temporary left
        self.assertEqual(json.loads(self.rows()[-1]["detail"]), {"exit": 0, "expire": []})

    def test_rows_that_cannot_be_written_fail_as_before_and_keep_builds_events(self):
        def refuse():
            raise ConnectionError("trino unreachable")
        self.every_task_spooled()
        with self.assertRaises(AirflowException) as e:
            self.record(k2runs=SimpleNamespace(connect=refuse, record=None))
        self.assertIs(type(e.exception), AirflowException)
        self.assertEqual(str(e.exception), f"run record not written for station_readings/{RUN}: ConnectionError: trino unreachable")
        self.assertEqual(len(list((self.spool / "events").glob("dbt-*.json"))), 2)  # kept for a retry, nothing claimed
        self.assertFalse((self.spool / "claimed").exists())

    # B1-L4b: the claim, the post, the failure after the rows

    def posted(self) -> list[dict]:
        return [entry["value"] for entry in self.written if isinstance(entry, dict) and "value" in entry]

    def test_a_run_posts_each_of_its_events_once_after_its_rows_and_leaves_the_spool_empty(self):
        self.every_task_spooled()
        self.record()
        rows = self.rows()
        self.assertEqual(len(rows), 5)
        self.assertTrue(all("value" not in e for e in self.written[:5]), "every row before any post")
        self.assertEqual(sorted(e["job"]["name"] for e in self.posted()),
                         ["dbt-run-k2", "k2.silver_readings", *sorted(f"station_readings.{t}" for t in
                                                                       ("audit", "build", "fetch", "load", "publish"))])
        for url, method, content_type, body, timeout in self.proxy.requests:
            self.assertEqual((url, method, content_type, timeout),
                             ("http://redpanda:8082/topics/k2.governance.openlineage", "POST", "application/vnd.kafka.json.v2+json", 10))
            self.assertEqual(list(body), ["records"])
            self.assertEqual(len(body["records"]), 1)  # each event alone
        self.assertEqual(self.names(), {})  # events/ empty, this run's claimed/ removed, nothing set aside

    def test_a_young_file_waits_an_old_partial_one_is_set_aside_and_each_old_one_is_anyones(self):
        self.every_task_spooled()
        young = self.spooled("airflow-20261127-021509.000000.json",
                            ol_event("publish", 60, self.parent, "COMPLETE", "2026-11-27T02:15:30+00:00"), age=5)
        writing = self.spooled("airflow-20261127-021509.100000.json", '{"eventTime": "2026-11-27T02:15', age=5)
        self.spooled("airflow-20261127-021509.200000.json", '{"eventTime": "2026-11-27T02:15', age=45)  # cut off: never whole
        other = ol_event("load", 70, uid(998), dag_id="daily_load")
        self.spooled("airflow-20261127-021509.300000.json", other, age=1800)  # another DAG's, under an hour: its own record's
        self.spooled("airflow-20261127-021509.400000.json", {**other, "run": {"runId": uid(71)}}, age=3700)  # over: anyone's
        self.spooled("airflow-1.json", {**other, "run": {"runId": uid(72)}}, age=3700, where="claimed/daily_load__dead")
        self.spooled("airflow-2.json", {**other, "run": {"runId": uid(73)}}, age=600, where="claimed/daily_load__live")
        with self.assertRaises(AirflowFailException) as e:
            self.record()
        self.assertIn("airflow-20261127-021509.200000.json does not parse, set aside", str(e.exception))
        self.assertNotIn("not posted", str(e.exception))
        self.assertEqual(len(self.rows()), 5)
        self.assertEqual(self.names(), {"events": [young.name, writing.name, "airflow-20261127-021509.300000.json"],
                                        "claimed/daily_load__live": ["airflow-2.json"],
                                        "unparsed": ["airflow-20261127-021509.200000.json"]})
        ids = [e["run"]["runId"] for e in self.posted()]
        self.assertIn(uid(71), ids)
        self.assertIn(uid(72), ids)
        self.assertEqual((len(ids), len(set(ids))), (9, 9), ids)  # five tasks, two dbt, two swept, each once
        self.assertEqual({r["task"]: r["openlineage_run_id"] for r in self.rows()}["publish"], uid(60))  # young, read all the same

    def test_lagging_events_of_the_dag_go_with_its_next_record(self):
        """A DAG run's own events and record's are written after record; the next record posts them."""
        self.every_task_spooled()
        before = uid(500)
        dag_complete = {**ol_event("x", 501, before, "COMPLETE"), "job": {"namespace": "k2", "name": "station_readings"}}
        dag_complete["run"] = {"runId": before}
        self.spooled("airflow-20261127-011600.000000.json", dag_complete, age=300)
        self.spooled("airflow-20261127-011601.000000.json", ol_event("record", 502, before, "COMPLETE"), age=300)
        bare = ol_event("record", 503, before, "COMPLETE")
        del bare["run"]["facets"]  # the DAG's by its job's name alone
        self.spooled("airflow-20261127-011602.000000.json", bare, age=300)
        child = {**ol_event("x", 504, uid(505)), "job": {"namespace": "k2", "name": "dbt-run-k2"}}
        child["run"]["facets"]["parent"]["job"]["name"] = "station_readings.build"  # the DAG's by its parent job's name
        self.spooled("dbt-0.json", child, age=300)
        self.record()
        self.assertTrue({before, uid(502), uid(503), uid(504)} <= {e["run"]["runId"] for e in self.posted()})
        self.assertEqual(self.names(), {})

    def test_a_dead_proxy_fails_record_after_its_rows_and_a_later_record_posts_what_it_kept(self):
        self.every_task_spooled()
        self.proxy.answers = [urllib.error.URLError(TimeoutError("timed out"))]
        with self.assertRaises(AirflowFailException) as e:
            self.record()
        self.assertIn("not posted, kept claimed for a later record: URLError", str(e.exception))
        self.assertEqual(len(self.rows()), 5)
        self.assertEqual(len(self.proxy.requests), 1)  # the first failure stops the rest: one timeout, not seven
        mine = self.spool / f"claimed/station_readings__{RUN}"
        kept = sorted(p.name for p in mine.iterdir())
        self.assertEqual(len(kept), 7)
        self.assertEqual(self.names().get("events"), None)
        for p in mine.iterdir():  # an hour on, another DAG's record finds them
            os.utime(p, (time.time() - 3700,) * 2)
        self.written.clear()
        self.proxy.requests.clear()
        self.xcom = {}
        self.record(crumbs=[], dag_id="daily_load")
        self.assertEqual(sorted(e["run"]["runId"] for e in self.posted()), sorted(uid(n) for n in (1, 2, 3, 4, 5, 90, 91)))
        self.assertEqual([p.name for p in mine.iterdir()], [])

    def test_a_file_just_claimed_is_never_another_records_stale_file(self):
        """Claiming sets a file's time, so an hour-old file this record holds is not taken by the next."""
        self.spooled("airflow-0.json", ol_event("load", 80, uid(997), dag_id="daily_load"), age=7200)
        self.proxy.answers = [ConnectionRefusedError("down")]
        with self.assertRaises(AirflowFailException):
            self.record(crumbs=[], dag_id="station_readings")
        self.assertEqual(self.names(), {f"claimed/station_readings__{RUN}": ["airflow-0.json", *sorted(
            f"dbt-{hashlib.sha256(json.dumps(e, separators=(',', ':')).encode()).hexdigest()}.json" for e in self.DBT)]})
        self.xcom = {}
        self.record(crumbs=[], dag_id="daily_load")  # another DAG's record, at once
        self.assertEqual(self.proxy.requests[1:], [])
        self.assertEqual(len(self.names()[f"claimed/station_readings__{RUN}"]), 3)

    def test_a_2xx_that_names_an_error_or_no_offset_is_not_taken(self):
        for answer in ({"offsets": [{"partition": 0, "offset": -1, "error_code": 50003}]}, {"offsets": [{"partition": 0}]},
                       {"offsets": [{"partition": 0, "offset": 5, "error_code": 3, "error": "unknown topic"}]},
                       {"offsets": []}, {}, ["offsets"], urllib.error.HTTPError(factory.PROXY, 500, "down", {}, None),
                       ValueError("not JSON")):
            with self.subTest(answer=answer):
                self.setUp()
                self.every_task_spooled()
                self.proxy.answers = [answer]
                with self.assertRaises(AirflowFailException) as e:
                    self.record()
                self.assertIn("not posted", str(e.exception))
                self.assertEqual(len(list((self.spool / f"claimed/station_readings__{RUN}").iterdir())), 7)

    def test_a_task_with_no_event_fails_record_after_its_rows_and_its_other_events_are_posted(self):
        self.every_task_spooled()
        (self.spool / "events/airflow-20261127-021503.000001.json").unlink()  # audit's
        with self.assertRaises(AirflowFailException) as e:
            self.record()
        self.assertIn("no event of audit (passed) in the spool", str(e.exception))
        self.assertEqual(len(self.rows()), 5)
        self.assertEqual(len(self.posted()), 6)

    def test_dropped_or_malformed_build_events_fail_record(self):
        for events, message in (({"dropped": 812, "bytes": 600001}, '{"dropped": 812, "bytes": 600001}'),
                                ("events", '"events"'), ([{"eventType": "START"}, 7], '[{"eventType": "START"}, 7]')):
            with self.subTest(events=events):
                self.setUp()
                self.every_task_spooled()
                self.xcom[("build", "result")] = {"exit": 0, "expire": [], "openlineage": events}
                with self.assertRaises(AirflowFailException) as e:
                    self.record()
                self.assertIn(f"build's events are not delivered: {message}", str(e.exception))
                self.assertEqual(len(self.posted()), 5)  # every task's event all the same

    def test_a_file_another_record_takes_first_is_not_posted_twice(self):
        self.every_task_spooled()
        real, lost = os.rename, self.spool / "events/airflow-20261127-021502.000001.json"

        def race(src, dst):
            if Path(src) == lost:
                os.remove(src)  # the other record's rename won
                raise FileNotFoundError(src)
            return real(src, dst)
        with mock.patch.object(factory.os, "rename", side_effect=race):
            self.record()
        self.assertNotIn(uid(2), [e["run"]["runId"] for e in self.posted()])
        self.assertEqual(len(self.posted()), 6)

    def test_off_nothing_is_posted(self):
        self.on = False
        self.every_task_spooled()
        self.record()
        self.assertEqual(self.proxy.requests, [])

    def test_a_failed_record_leaves_the_runs_state_as_its_data_tasks_set_it(self):
        for dag in factory.build(GOLDEN).values():
            for outcomes, want in (({"record": F}, "success"), ({"record": F, "build": F}, "failed")):
                states, run = schedule(dag, outcomes)
                self.assertEqual((states["record"], run), (F, want), (dag.dag_id, outcomes))


class Facets(unittest.TestCase):
    """B1-L3: each data task's datasets by I-4's naming, as the provider's OperatorLineage, from what its
    execute saw; a facet that never raises."""

    DOC = golden_json(f"{RP}/compiled/products/sensor-net.station-readings/pipeline.json")

    def test_each_data_task_names_its_datasets(self):
        t = factory.TRINO
        self.assertEqual(factory.datasets("fetch", None, self.DOC, "2026-11-27"),
                         ([("https://data.example.org", "/readings/2026-11-27.csv")], []))
        api = {"connector": {"url": "https://API.example.org/pairs?since={{ds}}"}}
        self.assertEqual(factory.datasets("fetch", None, api, "2026-11-27"), ([("https://api.example.org", "/pairs")], []))
        self.assertEqual(factory.datasets("fetch", None, {"connector": {"url": "http://plain.example.org/x"}}, "d"), ([], []))
        self.assertEqual(factory.datasets("build", {"exit": 0, "expire": [{"table": "x.y.z"}]}, self.DOC, None),
                         ([], [(t, "sensor_net_build.station_readings__base.silver_readings")]))
        load = {"exit": 0, "landing": "lake.trade_feed.landing", "table": "lake.trade_feed.bronze_trade",
                "offsetGaps": [{"topic": "example.trades", "partition": 3}], "objectKey": "s3://k2-landing/a/b.csv"}
        self.assertEqual(factory.datasets("load", load, None, None),
                         ([], [(t, "lake.trade_feed.landing"), (t, "lake.trade_feed.bronze_trade")]))
        audit = {"exit": 3, "table": "lake.station_readings.bronze_readings", "failed": ["parses"]}
        self.assertEqual(factory.datasets("audit", audit, None, None), ([(t, "lake.station_readings.bronze_readings")], []))
        expire = {"exit": 0, "expired": [{"table": "a_build.b__base.c", "ids": [1]}, {"table": "a_build.b__base.c"},
                                         {"table": "a_build.b__base.d"}]}
        self.assertEqual(factory.datasets("expire", expire, None, None), ([], [(t, "a_build.b__base.c"), (t, "a_build.b__base.d")]))
        maintain = {"exit": 0, "checks": [{"check": "offset_continuity", "table": "lake.k.landing"}], "maintaining": {"product": "p.q"}}
        self.assertEqual(factory.datasets("maintain", maintain, None, None), ([], [(t, "lake.k.landing")]))
        for odd in (None, [], "lake.a.b", {"table": 7}, {"table": "s3://k2-landing/x"}, {"table": "two.parts"},
                    {"table": "Lake.A.B"}, {"landing": "lake.a.b;drop"}):
            with self.subTest(result=odd):
                self.assertEqual(factory.datasets("publish", odd, None, None), ([], []))

    def test_the_facet_methods_give_the_providers_lineage_from_what_execute_saw(self):
        from airflow.providers.common.compat.openlineage.facet import Dataset
        from airflow.providers.openlineage.extractors import OperatorLineage
        from airflow.providers.openlineage.extractors.base import DefaultExtractor

        publish = task("station_readings", "publish")
        with Docker(lines=['{"exit": 0, "task": "publish", "table": "lake.station_readings.bronze_readings"}']):
            publish.execute(ctx(TI()))
        want = OperatorLineage(outputs=[Dataset(namespace=factory.TRINO, name="lake.station_readings.bronze_readings")])
        self.assertEqual(publish.get_openlineage_facets_on_complete(None), want)
        self.assertEqual(publish.get_openlineage_facets_on_failure(None), want)
        self.assertEqual(DefaultExtractor(publish).extract_on_complete(None), want)  # the provider's own call
        fetch = task("station_readings", "fetch")
        with Docker():
            fetch.execute(ctx(TI()))
        self.assertEqual(fetch.get_openlineage_facets_on_complete(None),
                         OperatorLineage(inputs=[Dataset(namespace="https://data.example.org", name="/readings/2026-11-27.csv")]))
        build = task("station_readings", "build")
        with Docker(lines=['{"exit": 1, "expire": []}'], code=1), self.assertRaises(AirflowException):
            build.execute(ctx(TI()))
        self.assertEqual(build.get_openlineage_facets_on_failure(None),
                         OperatorLineage(outputs=[Dataset(namespace=factory.TRINO,
                                                          name="sensor_net_build.station_readings__base.silver_readings")]))

    def test_a_facet_never_raises(self):
        from airflow.providers.openlineage.extractors import OperatorLineage

        audit = task("station_readings", "audit")
        with Docker(lines=['{"exit": 0, "table": "lake.station_readings.bronze_readings"}']):
            audit.execute(ctx(TI()))
        with mock.patch.object(factory, "datasets", side_effect=RecursionError("deep")):
            self.assertEqual(audit.get_openlineage_facets_on_complete(None), OperatorLineage())
        with mock.patch.dict(sys.modules, {"airflow.providers.openlineage.extractors": None}):  # no provider
            self.assertIsNone(audit.get_openlineage_facets_on_failure(None))
        for t in ("fetch", "load", "build"):  # failed before execute kept anything: nothing named, no raise
            with self.subTest(task=t):
                self.assertEqual(task("station_readings", t).get_openlineage_facets_on_failure(None), OperatorLineage())


class OnOff(unittest.TestCase):
    """Every data task runs the same with the provider on and off; build's one difference is B1-L7's
    `--openlineage-parent`, the provider's run id of the build task instance."""

    def ti(self, task_id: str = "build") -> TI:
        ti = TI({("build", "result"): {"exit": 0, "expire": [{"table": "t", "ids": [7]}]}})
        ti.task_id, ti.map_index, ti.dag_run = task_id, -1, SimpleNamespace(**DRUN)
        ti.get_template_context = lambda: {"dag_run": ti.dag_run}
        return ti

    def run_task(self, t: str, on: bool, lines=('{"exit": 0, "expire": []}',)):
        ti = self.ti(t)
        with mock.patch.object(factory, "provider_on", return_value=on), Docker(lines=list(lines)) as docker:
            try:
                task("station_readings", t).execute(ctx(ti))
                outcome = None
            except Exception as e:  # noqa: BLE001 - the outcome is compared, on against off
                outcome = (type(e), str(e))
        return docker.calls, ti.pushed, outcome

    def test_every_data_task_is_the_same_on_and_off_but_builds_parent(self):
        from airflow.providers.openlineage.plugins.adapter import OpenLineageAdapter

        for t in ("fetch", "load", "audit", "publish", "build", "expire", "maintain"):
            for lines in (['{"exit": 0, "expire": [], "table": "lake.station_readings.bronze_readings"}'], ['{"exit": 3}']):
                with self.subTest(task=t, lines=lines):
                    off, on = self.run_task(t, False, lines), self.run_task(t, True, lines)
                    if t != "build":
                        self.assertEqual(on, off)
                        continue
                    uuid = OpenLineageAdapter.build_task_instance_run_id("station_readings", "build", 1, DRUN["run_after"], -1)
                    self.assertEqual(on[0][-1][-2:], ["--openlineage-parent", f"k2/station_readings.build/{uuid}"])
                    self.assertEqual(on[0][-1][:-2], off[0][-1])  # otherwise the same argv
                    self.assertEqual((on[0][:-1], on[1:]), (off[0][:-1], off[1:]))
                    self.assertEqual(off[0][-1][-8:], ["k2-dbt", "build", *COMMON])  # off: today's command

    def test_the_parent_is_the_build_tasks_own_event_run_id(self):
        """The id lineage_run_id gives is the one the listener puts on the build task's events."""
        from airflow.providers.openlineage.plugins.adapter import OpenLineageAdapter

        ti = self.ti()
        ti.try_number = 2
        with mock.patch.object(factory, "provider_on", return_value=True):
            [flag, value] = factory.openlineage_parent(ti)
        self.assertEqual((flag, value.rsplit("/", 1)[1]),
                         ("--openlineage-parent",
                          OpenLineageAdapter.build_task_instance_run_id("station_readings", "build", 2, DRUN["run_after"], -1)))

    def test_no_parent_when_off_not_importable_raising_or_not_the_wrappers_shape(self):
        macros = "airflow.providers.openlineage.plugins.macros"
        cases = {"off": (False, {}, None), "no provider": (True, {macros: None}, None),
                 "raising": (True, {}, RuntimeError("no dag_run")), "not a uuid": (True, {}, "manual__2026-11-27")}
        for case, (on, modules, effect) in cases.items():
            with self.subTest(case=case), mock.patch.object(factory, "provider_on", return_value=on), \
                    mock.patch.dict(sys.modules, modules):
                if effect is None:
                    self.assertEqual(factory.openlineage_parent(self.ti()), [])
                    continue
                patch = {"side_effect": effect} if isinstance(effect, Exception) else {"return_value": effect}
                with mock.patch(f"{macros}.lineage_run_id", **patch):
                    self.assertEqual(factory.openlineage_parent(self.ti()), [])
        bad = self.ti()
        bad.dag_id = "Station-Readings"  # the wrapper's pattern refuses it: so does the factory, before the wrapper would
        with mock.patch.object(factory, "provider_on", return_value=True):
            self.assertEqual(factory.openlineage_parent(bad), [])

    def test_the_dags_are_parsed_without_asking_whether_the_provider_is_on(self):
        """So the task graph, pools, trigger rules and teardowns cannot depend on it."""
        def shape(root):
            return {d: (edges(dag), {(t.task_id, t.pool, t.trigger_rule, t.is_teardown, t.retries) for t in dag.tasks})
                    for d, dag in factory.build(root).items()}
        for root in (GOLDEN, CANARY, KINDS):
            want = shape(root)
            with mock.patch.object(factory, "provider_on", side_effect=AssertionError("asked at parse")):
                self.assertEqual(shape(root), want)


class FetchTimeout(unittest.TestCase):
    def test_a_hung_fetch_is_killed_at_the_runs_timeout_or_the_modules(self):
        """F7: the fetch pool holds one slot, so a fetch held open stalls every product's fetch."""
        with mock.patch.object(factory, "FETCH_TIMEOUT", factory.timedelta(minutes=7)):
            own = factory.build(GOLDEN)["station_readings"].get_task("fetch")  # timeoutMinutes 10
            default = factory.build(CANARY)["currency_master"].get_task("fetch")  # no timeoutMinutes
        self.assertEqual((own.execution_timeout.total_seconds(), default.execution_timeout.total_seconds()), (600, 420))
        self.assertGreater(factory.FETCH_TIMEOUT.total_seconds(), 300)  # fetch.py's own deadline goes first


class NoProductCode(unittest.TestCase):
    ALLOWED = {"__future__", "hashlib", "importlib", "json", "os", "re", "subprocess", "time", "urllib", "datetime",
               "pathlib", "airflow", "croniter", "oneshot"}

    def test_it_imports_only_stdlib_airflow_and_oneshot_and_loads_only_k2runs(self):
        tree = ast.parse(SOURCE.read_text())
        imported = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported += [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                self.assertEqual(node.level, 0, "no relative import")
                imported.append(node.module)
            elif isinstance(node, ast.Name):
                self.assertNotIn(node.id, {"exec", "eval", "compile", "__import__", "runpy"})
            elif isinstance(node, ast.Attribute):
                self.assertNotIn(node.attr, {"import_module", "load_module", "__import__"})
        self.assertEqual({m.split(".")[0] for m in imported} - self.ALLOWED, set())
        loads = [n for n in ast.walk(tree) if isinstance(n, ast.Attribute) and n.attr == "spec_from_file_location"]
        self.assertEqual(len(loads), 1, "one dynamic load, in load_k2runs")
        self.assertEqual(factory.K2RUNS, "platform/platform/runs/k2runs.py")
        self.assertNotIn("domains", SOURCE.read_text().replace("never anything under `domains/`", ""))


KAFKA, KDAG, API, ADAG = "sensor-net.trade-feed", "trade_feed", "sensor-net.pair-list", "pair_list"
KCOMMON = ["--release", RID, "--product", KAFKA, "--run-id", f"{KDAG}/{RUN}"]
ACCEPT = {"acceptDataLoss": True, "reason": "capture outage 2026-11-28, records gone from the log"}
KINDS = Path(tempfile.mkdtemp())  # the golden release plus a Kafka and a public-API product


def setUpModule():
    """Each pipeline.json as k2gen compiles the kind (emit/pipeline.py; I-1's pipeline section) and
    each dags.json entry with emit/pipeline.tasks()'s list (test_emit_pipeline.py holds the Kafka one)."""
    shutil.copytree(GOLDEN / "compiled", KINDS / "compiled")
    station = json.loads((GOLDEN / "compiled/products/sensor-net.station-readings/pipeline.json").read_text())
    build = {**station["build"], "selector": KDAG, "writer": f"dbt_{KDAG}", "publisher": f"pub_{KDAG}",
             "outputs": [f"sensor_net_build.{KDAG}__base.silver_trade"]}
    kafka = {**station, "product": KAFKA, "dagId": KDAG, "fence": KDAG, "schedule": {"cron": "*/5 * * * *"}, "build": build,
             "connector": {"kind": "kafka", "brokers": "redpanda:9092", "registry": "http://redpanda:8081",
                           "topic": "example.trades", "envelope": {"format": "avro-confluent", "contract": f"{KAFKA}.raw_message"},
                           "filter": {"field": "stream", "in": ["trade"]}, "payload": "json",
                           "startFrom": "earliest-retained", "maxOffsetsPerPartition": 1000},
             "landing": {"table": f"lake.{KDAG}.landing"},
             "bronze": [{**station["bronze"][0], "table": f"lake.{KDAG}.bronze_trade", "key": ["kafka_partition", "kafka_offset"],
                         "values": ["kafka_timestamp", "schema_id", "exchange", "stream", "symbol", "recv_ts_ns", "conn_id", "conn_msg_seq", "payload"], "patterns": {}, "audits": [],
                         "checks": f"lake.{KDAG}.audit_checks"}]}
    api = {**station, "product": API, "dagId": ADAG, "fence": ADAG, "build": {**build, "selector": ADAG},
           "connector": {"kind": "public-api", "url": "https://api.example.org/pairs", "allowHosts": ["api.example.org"],
                         "format": "json", "parser": "pairs_json", "pagination": "none"}}
    dags = json.loads((KINDS / "compiled/airflow/dags.json").read_text())
    for doc, tasks in ((kafka, ["resolve", "load", "audit", "publish", "build", "expire", "record", "maintain"]), (api, FULL)):
        path = f"compiled/products/{doc['product']}/pipeline.json"
        (KINDS / path).parent.mkdir(parents=True)
        (KINDS / path).write_text(json.dumps(doc))
        dags["dags"].append({"dagId": doc["dagId"], "product": doc["product"], "status": "active",
                             "schedule": doc["schedule"]["cron"], "pipeline": path, "tasks": tasks})
    (KINDS / "compiled/airflow/dags.json").write_text(json.dumps(dags))


def tearDownModule():
    shutil.rmtree(KINDS)


def edges(dag):
    return {(t.task_id, down) for t in dag.tasks for down in t.downstream_task_ids}


class KafkaShape(unittest.TestCase):
    def test_the_kafka_dag_has_no_fetch_and_compacts_after_maintain(self):
        d = factory.build(KINDS)[KDAG]
        self.assertNotIn("fetch", d.task_dict)
        self.assertEqual(edges(d), {("resolve", "load"), ("load", "audit"), ("audit", "publish"), ("publish", "build"),
                                    ("build", "expire"), ("expire", "record"), ("expire", "maintain"),
                                    ("maintain", "compact"), ("compact", "record")})
        self.assertEqual({t.task_id: t.pool for t in d.tasks},
                         {"resolve": "default_pool", "load": "lake_spark", "audit": "lake_spark", "publish": "lake_spark",
                          "build": "dbt", "expire": "lake_spark", "maintain": "lake_spark", "compact": "lake_spark",
                          "record": "default_pool"})
        self.assertEqual(d.get_task("compact").trigger_rule, TriggerRule.ALL_SUCCESS)
        self.assertEqual({t.task_id for t in d.tasks if t.is_teardown}, {"expire", "record"})
        tis = [TIState(t, "success") for t in d.task_dict]
        self.assertEqual({ti.task_id for ti in DagRun._tis_for_dagrun_state(None, dag=d, tis=tis)}, {"build", "compact"})

    def test_a_public_api_dag_is_the_file_kinds(self):
        dags = factory.build(KINDS)
        self.assertEqual(edges(dags[ADAG]), edges(dags["station_readings"]))
        self.assertEqual(dags[ADAG].get_task("fetch").kind, "fetch")
        with Docker(root=KINDS) as docker:
            dags[ADAG].get_task("fetch").execute(ctx(TI(dag_id=ADAG)))
        self.assertEqual(docker.calls[-1][-9:], ["k2-fetch", "--release", RID, "--product", API, "--run-id",
                                                 f"{ADAG}/{RUN}", "--ds", "2026-11-27"])

    def test_the_file_kind_dags_gain_no_compact(self):
        for dag_id in ("station_readings", "daily_load"):
            self.assertEqual(edges(factory.build(KINDS)[dag_id]), edges(factory.build(GOLDEN)[dag_id]))

    def test_runs_through_the_trigger_rules(self):
        d = factory.build(KINDS)[KDAG]
        for outcomes, compact, run in (({}, S, "success"), ({"maintain": SK}, SK, "success"),  # maintenance not due
                                       ({"maintain": F}, UF, "failed"), ({"audit": F}, S, "failed"),
                                       ({"compact": F}, F, "failed")):
            with self.subTest(outcomes=outcomes):
                states, state = schedule(d, outcomes)
                self.assertEqual((states["compact"], states["record"], state), (compact, S, run))

    def test_compact_runs_maintains_compaction_pass(self):
        with Docker(lines=['{"exit": 0}']) as docker:
            factory.build(KINDS)[KDAG].get_task("compact").execute(ctx(TI(dag_id=KDAG)))
        self.assertEqual(docker.calls, [spark(f"{LAKE}/maintain.py", *KCOMMON, "--compact")])


class AcceptDataLoss(unittest.TestCase):
    BAD = {"no reason": ({"acceptDataLoss": True}, "acceptDataLoss without reason"),
           "no flag": ({"reason": "x"}, "reason without acceptDataLoss"),
           "empty reason": ({"acceptDataLoss": True, "reason": ""}, "reason must be a non-empty string"),
           "blank reason": ({"acceptDataLoss": True, "reason": "  "}, "reason must be a non-empty string"),
           "reason not text": ({"acceptDataLoss": True, "reason": 7}, "reason must be a non-empty string"),
           "long reason": ({"acceptDataLoss": True, "reason": "x" * 201}, "at most 200"),
           "flag a string": ({"acceptDataLoss": "true", "reason": "x"}, "the JSON boolean true"),
           "flag false": ({"acceptDataLoss": False, "reason": "x"}, "the JSON boolean true"),
           "misspelt": ({"acceptdataloss": True, "reason": "x"}, "unknown keys ['acceptdataloss']"),
           "another key": ({**ACCEPT, "force": True}, "unknown keys ['force']")}

    def refused(self, dag_id, conf, run_type, message):
        op = factory.build(KINDS)[dag_id].get_task("resolve")
        with mock.patch.object(factory.os.path, "realpath") as realpath, self.assertRaises(AirflowFailException) as e:
            op.execute(ctx(TI(dag_id=dag_id), conf=conf, run_type=run_type))
        self.assertIn(message, str(e.exception))
        realpath.assert_not_called()  # refused before the pointer, so before any task reads anything

    def test_each_bad_conf_fails_resolve_naming_the_problem(self):
        for case, (conf, message) in self.BAD.items():
            with self.subTest(case=case):
                self.refused(KDAG, conf, DagRunType.MANUAL, message)

    def test_the_conf_on_a_product_that_is_not_kafka_fails_resolve(self):
        for dag_id in ("station_readings", ADAG, "daily_load"):
            with self.subTest(dag_id=dag_id):
                self.refused(dag_id, ACCEPT, DagRunType.MANUAL, "for a Kafka product's DAG only")
                self.refused(dag_id, {"force": True}, DagRunType.MANUAL, "unknown keys ['force']")

    def test_only_a_manual_run_accepts_data_loss(self):
        for run_type in DagRunType:
            if run_type != DagRunType.MANUAL:
                with self.subTest(run_type=run_type):
                    self.refused(KDAG, ACCEPT, run_type, f"this run is '{run_type.value}'")

    def test_the_frozen_shape_or_no_conf_passes(self):
        for conf, run_type in ((ACCEPT, DagRunType.MANUAL), (None, DagRunType.SCHEDULED), ({}, DagRunType.SCHEDULED),
                               ({}, DagRunType.MANUAL)):
            with self.subTest(conf=conf, run_type=run_type), mock.patch.object(factory.os.path, "realpath", return_value=RP):
                pin = factory.build(KINDS)[KDAG].get_task("resolve").execute(ctx(TI(dag_id=KDAG), conf=conf, run_type=run_type))
            self.assertEqual(pin, {"release": RID, "releasePath": RP})

    def test_the_flag_reaches_load_and_no_other_task(self):
        build_result = {("build", "result"): {"exit": 0, "expire": [{"table": "t", "ids": [7]}]}}
        d = factory.build(KINDS)[KDAG]
        due = datetime(2026, 11, 27, 2, 10, tzinfo=timezone.utc)  # */5 with maintain at 02:07: the 02:10 run
        for conf, run_type, flagged in ((ACCEPT, DagRunType.MANUAL, True), (None, DagRunType.SCHEDULED, False)):
            calls = {}
            for t in ("load", "audit", "publish", "build", "expire", "maintain", "compact"):
                lines = ['{"exit": 0, "expire": []}'] if t == "build" else ['{"exit": 0}']
                with Docker(lines=lines, root=KINDS) as docker:
                    d.get_task(t).execute(ctx(TI(build_result, dag_id=KDAG), due, conf, run_type))
                calls[t] = docker.calls[-1]
            with self.subTest(run_type=run_type):
                self.assertEqual(calls["load"], spark(f"{LAKE}/connector.py", "load", *KCOMMON,
                                                      *(["--accept-data-loss"] if flagged else [])))
                self.assertEqual([t for t, argv in calls.items() if "--accept-data-loss" in argv], ["load"] if flagged else [])
                self.assertFalse(any(ACCEPT["reason"] in " ".join(argv) for argv in calls.values()))  # never to a task


class OffsetGap(unittest.TestCase):
    GAPS = [{"topic": "example.trades", "partition": 3, "committed": 120, "logStart": 180, "lost": 60},
            {"topic": "example.trades", "partition": 7, "committed": 0, "logStart": 1, "lost": 1}]
    CRUMBS = [{"task_id": "resolve", "state": "success"}, {"task_id": "load", "state": "success"},
              {"task_id": "audit", "state": "success"}, {"task_id": "publish", "state": "success"},
              {"task_id": "build", "state": "success"}, {"task_id": "expire", "state": "skipped"},
              {"task_id": "maintain", "state": "success"}, {"task_id": "compact", "state": "success"}]

    def written(self, load, conf=ACCEPT, run_type=DagRunType.MANUAL, crumbs=CRUMBS):
        written = []
        k2runs = SimpleNamespace(connect=lambda: "conn", record=lambda conn, **row: written.append(row))
        ti = TI({("load", "result"): load, ("compact", "result"): {"exit": 0, "task": "maintain"}}, crumbs, dag_id=KDAG)
        with mock.patch.object(factory, "load_k2runs", return_value=k2runs):
            factory.build(KINDS)[KDAG].get_task("record").execute(ctx(ti, conf=conf, run_type=run_type))
        return written

    def test_the_gap_is_recorded_once_with_its_partitions_and_the_reason(self):
        load = {"exit": 0, "task": "load", "landing": f"lake.{KDAG}.landing", "landed": 40, "offsetGaps": self.GAPS,
                "table": f"lake.{KDAG}.bronze_trade", "rows": 30}
        gaps = [r for r in self.written(load) if r["event"] == "offset_gap"]
        self.assertEqual(len(gaps), 1)
        self.assertEqual((gaps[0]["task"], gaps[0]["table_name"], gaps[0]["run_id"], gaps[0]["product_id"]),
                         ("load", f"lake.{KDAG}.landing", f"{KDAG}/{RUN}", KAFKA))
        self.assertEqual(json.loads(gaps[0]["detail"]),
                         {"partitions": [{"partition": 3, "fromOffset": 120, "toOffset": 179},
                                         {"partition": 7, "fromOffset": 0, "toOffset": 0}],
                          "reason": ACCEPT["reason"]})

    def test_a_stage_refused_after_the_landing_commit_still_records_the_gap(self):
        load = {"exit": 2, "task": "load", "landing": f"lake.{KDAG}.landing", "offsetGaps": self.GAPS,
                "table": f"lake.{KDAG}.bronze_trade", "rows": 0}
        crumbs = [{**c, "state": "failed"} if c["task_id"] == "load" else c for c in self.CRUMBS[:2]]
        self.assertEqual([(r["task"], r["event"]) for r in self.written(load, crumbs=crumbs)],
                         [("load", "failed"), ("load", "offset_gap")])

    def test_no_commit_or_no_gap_or_no_accepted_conf_records_none(self):
        landing = f"lake.{KDAG}.landing"
        manual, scheduled = DagRunType.MANUAL, DagRunType.SCHEDULED
        for case, load, conf, run_type in (
                ("refused before the commit", {"exit": 2, "landing": landing, "offsetGaps": self.GAPS}, ACCEPT, manual),
                ("nothing below the log start", {"exit": 0, "landing": landing, "offsetGaps": []}, ACCEPT, manual),
                ("a paused product", {"exit": 0, "landing": landing, "landed": 0}, ACCEPT, manual),
                ("a died load", None, ACCEPT, manual),
                ("a scheduled run", {"exit": 0, "landing": landing, "offsetGaps": self.GAPS}, None, scheduled)):
            with self.subTest(case=case):
                self.assertNotIn("offset_gap", [r["event"] for r in self.written(load, conf, run_type)])

    def test_the_row_is_the_schemas_and_k2runs_takes_every_row(self):
        import jsonschema  # Airflow's own dependency

        schema = json.loads((REPO / "contracts/schema/run-record.schema.json").read_text())
        gaps = [{"topic": "example.trades", "partition": p, "committed": 10**9 + p, "logStart": 10**9 + 500, "lost": 500 - p}
                for p in range(12)]  # every partition of a 12-partition topic, ten-digit offsets
        load = {"exit": 0, "landing": f"lake.{KDAG}.landing", "offsetGaps": gaps, "table": f"lake.{KDAG}.bronze_trade"}
        rows = self.written(load, {**ACCEPT, "reason": "x" * factory.REASON_MAX})
        [gap] = [r for r in rows if r["event"] == "offset_gap"]
        jsonschema.validate(json.loads(gap["detail"]), {"$ref": "#/$defs/offsetGapDetail", "$defs": schema["$defs"]})
        self.assertLessEqual(len(gap["detail"]), 1000)  # k2runs cuts detail there: the reason cap keeps it whole
        self.assertEqual([r["task"] for r in rows if r["event"] == "passed"][-2:], ["maintain", "maintain"])  # compact's row
        root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, root)
        (root / "platform").symlink_to(REPO)
        k2runs, cur = factory.load_k2runs(str(root)), mock.MagicMock()
        for row in rows:
            k2runs.record(SimpleNamespace(cursor=lambda: cur), **row)
        self.assertEqual(cur.execute.call_count, len(rows))


class SetAside(unittest.TestCase):
    """B1-J4: a load that set records aside fails record after its rows, the count in load's
    detail; any other load result leaves record as it was."""

    def record(self, load):
        written = []
        k2runs = SimpleNamespace(connect=lambda: "conn", record=lambda conn, **row: written.append(row))
        ti = TI({("load", "result"): load}, OffsetGap.CRUMBS, dag_id=KDAG)
        with mock.patch.object(factory, "load_k2runs", return_value=k2runs), mock.patch.object(factory, "provider_on", return_value=False):
            factory.build(KINDS)[KDAG].get_task("record").execute(ctx(ti))
        return written

    def test_records_set_aside_fail_record_after_its_rows(self):
        load = {"exit": 0, "task": "load", "landing": f"lake.{KDAG}.landing", "landed": 3, "rows": 2, "skipped": 1, "setAside": 1}
        with self.assertRaises(AirflowFailException) as e:
            self.record(load)
        self.assertIn(f"1 records of {KDAG}/{RUN} set aside at load", str(e.exception))
        self.assertIn("its rows are written", str(e.exception))

    def test_the_count_is_in_loads_row_and_the_rows_are_all_written_first(self):
        load = {"exit": 0, "task": "load", "landing": f"lake.{KDAG}.landing", "rows": 2, "skipped": 1, "setAside": 1}
        written = []
        k2runs = SimpleNamespace(connect=lambda: "conn", record=lambda conn, **row: written.append(row))
        ti = TI({("load", "result"): load}, OffsetGap.CRUMBS, dag_id=KDAG)
        with mock.patch.object(factory, "load_k2runs", return_value=k2runs), mock.patch.object(factory, "provider_on", return_value=False), \
                self.assertRaises(AirflowFailException):
            factory.build(KINDS)[KDAG].get_task("record").execute(ctx(ti))
        [row] = [r for r in written if r["task"] == "load"]
        self.assertEqual((row["event"], json.loads(row["detail"])["setAside"]), ("passed", 1))
        self.assertEqual(len(written), len([c for c in OffsetGap.CRUMBS if c["state"] == "success" and c["task_id"] != "resolve"]))

    def test_no_record_set_aside_leaves_record_as_it_was(self):
        landing = f"lake.{KDAG}.landing"
        for case, load in (("none set aside", {"exit": 0, "landing": landing, "rows": 3, "setAside": 0}),
                           ("a product that sets none aside", {"exit": 0, "landing": landing, "rows": 3, "skipped": 2}),
                           ("a died load", None), ("an odd count", {"exit": 0, "setAside": "2"})):
            with self.subTest(case=case):
                self.assertTrue(self.record(load))  # rows written, nothing raised


class Holds(unittest.TestCase):
    """resolve under a release, with the release's real k2runs and only its Trino connection faked."""

    HOLD = ("sensor-net.station-readings", "operator", "listing rebuilt by hand", "owner",
            datetime(2026, 11, 28, 1, 2, 3, tzinfo=timezone.utc), None, None)

    def resolve(self, rows=(), table=True, fail=None):
        root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, root)
        rel = root / RID
        rel.mkdir()
        (rel / "platform").symlink_to(REPO)  # <release>/platform/<repository path>: the real k2runs
        if table:
            (rel / factory.HOLDS_DDL).parent.mkdir(parents=True)
            (rel / factory.HOLDS_DDL).write_text("-- the holds table")
        (root / "pointers").mkdir()
        (root / "pointers/airflow").symlink_to(f"../{RID}")
        cur = mock.MagicMock()
        cur.fetchall.return_value = list(rows)
        cur.execute.side_effect = fail
        self.cur, real = cur, factory.load_k2runs

        def load(path):
            k2runs = real(path)
            k2runs.connect = lambda: SimpleNamespace(cursor=lambda: cur)
            return k2runs
        with mock.patch.multiple(factory, RELEASES_MOUNT=str(root), POINTER=str(root / "pointers/airflow")), \
                mock.patch.object(factory, "load_k2runs", side_effect=load) as loaded:
            try:
                return task("station_readings", "resolve").execute(ctx(TI())), f"{root}/{RID}"
            finally:
                self.loaded = loaded.call_count

    def test_a_held_product_is_refused_naming_the_hold(self):
        with self.assertRaises(AirflowFailException) as e:
            self.resolve([self.HOLD])
        self.assertIn("sensor-net.station-readings is held (operator hold by owner at 2026-11-28 01:02:03+00:00): "
                      "listing rebuilt by hand", str(e.exception))
        statement, params = self.cur.execute.call_args.args
        self.assertIn("FROM governance.run_records.holds", statement)  # the reader catalog (review A4)
        self.assertEqual(params, ["sensor-net.station-readings"])

    def test_no_open_hold_pins_the_release(self):
        pin, rel = self.resolve([])
        self.assertEqual(pin, {"release": RID, "releasePath": rel})
        self.assertEqual(self.cur.execute.call_count, 1)

    def test_a_release_without_the_holds_table_holds_nothing(self):
        pin, rel = self.resolve([self.HOLD], table=False)
        self.assertEqual(pin["releasePath"], rel)
        self.assertEqual(self.loaded, 0)  # no k2runs loaded, no connection made

    def test_holds_that_cannot_be_read_refuse_the_run(self):
        with self.assertRaises(AirflowException) as e:
            self.resolve(fail=ConnectionError("trino unreachable"))
        self.assertIs(type(e.exception), AirflowException)  # not AirflowFailException: no hold was seen
        self.assertIn("the holds of sensor-net.station-readings could not be read: ConnectionError", str(e.exception))

    def test_every_resolve_checks_its_own_product(self):
        for root in (GOLDEN, CANARY, KINDS):
            for d in factory.build(root).values():
                self.assertEqual({d.get_task("resolve").product}, set(d.tags), d.dag_id)


RULE = "unresolved_rows_zero"  # the rule KINDS' refresh names (with_refresh)
DEGRADED = {"exit": 0, "expire": [], "degraded": True, "warned": [f"test.k2.{RULE}.3f2a9c1b0d"]}


def with_refresh(test: unittest.TestCase, targets: dict) -> Path:
    """KINDS with pipeline.json's `refresh` set to each {product: target}, started by RULE (a target
    that is a dict is written as given), removed after `test`."""
    root = Path(tempfile.mkdtemp())
    test.addCleanup(shutil.rmtree, root)
    shutil.copytree(KINDS / "compiled", root / "compiled")
    for product, target in targets.items():
        path = root / f"compiled/products/{product}/pipeline.json"
        value = target if isinstance(target, dict) else {"product": target, "rules": [RULE]}
        path.write_text(json.dumps({**json.loads(path.read_text()), "refresh": value}))
    return root


class Refresh(unittest.TestCase):
    """W1-6 on KINDS: trade_feed's degraded build starts pair_list."""

    def release(self, targets: dict) -> Path:
        return with_refresh(self, targets)

    def op(self):
        return factory.build(self.release({KAFKA: API}))[KDAG].get_task("refresh")

    def test_no_refresh_target_no_refresh_task(self):
        for root in (GOLDEN, CANARY, KINDS):
            for d in factory.build(root).values():
                if (root, d.dag_id) != (CANARY, "kraken_trades"):  # the repository's one refresh target
                    self.assertNotIn("refresh", d.task_dict, d.dag_id)

    def test_the_repository_kraken_trades_refreshes_kraken_instruments(self):
        op = factory.build(CANARY)["kraken_trades"].get_task("refresh")
        # only on the unresolved symbol: a listing cannot make a malformed frame typeable
        self.assertEqual((op.trigger_dag_id, op.upstream_task_ids, op.rules), ("kraken_instruments", {"build"}, ["unresolved_rows_zero"]))

    def test_a_target_adds_refresh_after_build_and_changes_nothing_else(self):
        dags = factory.build(self.release({KAFKA: API}))
        self.assertEqual(edges(dags[KDAG]) ^ edges(factory.build(KINDS)[KDAG]), {("build", "refresh")})
        for d in (d for d in dags if d != KDAG):
            self.assertEqual(edges(dags[d]), edges(factory.build(KINDS)[d]), d)
        r = dags[KDAG].get_task("refresh")
        self.assertEqual((r.trigger_dag_id, r.retries, r.trigger_rule, r.skip_when_already_exists, r.wait_for_completion,
                          r.is_teardown, r.conf, r.pool), (ADAG, 0, TriggerRule.ALL_SUCCESS, True, False, False, None, "default_pool"))

    def test_skipped_unless_build_says_degraded(self):
        op = self.op()
        for result in (None, {"exit": 0, "expire": []}, {**DEGRADED, "degraded": False}, {**DEGRADED, "degraded": "true"},
                       {**DEGRADED, "degraded": 1}, ["degraded"]):
            with self.subTest(result=result), self.assertRaises(AirflowSkipException):
                op.execute(ctx(TI({("build", "result"): result}, dag_id=KDAG)))

    def test_skipped_unless_a_declared_rule_warned(self):
        op = self.op()
        for warned in ([], None, ["test.k2.rejected_frames_zero.0a1b2c3d4e"], [RULE], [f"test.k2.{RULE}_x.0a1b2c3d4e"], [7]):
            with self.subTest(warned=warned), self.assertRaises(AirflowSkipException):
                op.execute(ctx(TI({("build", "result"): {**DEGRADED, "warned": warned}}, dag_id=KDAG)))
        with self.assertRaises(DagRunTriggerException):  # one declared rule among others is enough
            op.execute(ctx(TI({("build", "result"): {**DEGRADED, "warned": ["test.k2.rejected_frames_zero.0a1b2c3d4e", *DEGRADED["warned"]]}},
                              dag_id=KDAG)))

    def test_a_degraded_build_starts_one_target_run_an_hour(self):
        op = self.op()
        # every five-minute build of one hour asks for the same run id, which then exists: skipped, one run
        for minute in range(0, 60, 5):
            with self.subTest(minute=minute), self.assertRaises(DagRunTriggerException) as e:
                op.execute(ctx(TI({("build", "result"): DEGRADED}, dag_id=KDAG), when=datetime(2026, 11, 27, 2, minute, tzinfo=timezone.utc)))
            t = e.exception
            self.assertEqual((t.trigger_dag_id, t.dag_run_id, t.skip_when_already_exists, t.wait_for_completion, t.conf),
                             (ADAG, "refresh__20261127T02", True, False, None))  # no conf: the target's resolve refuses one
        with self.assertRaises(DagRunTriggerException) as e:  # the next hour, the next run
            op.execute(ctx(TI({("build", "result"): DEGRADED}, dag_id=KDAG), when=datetime(2026, 11, 27, 3, 0, tzinfo=timezone.utc)))
        self.assertEqual(e.exception.dag_run_id, "refresh__20261127T03")

    def test_a_target_that_refreshes_itself_or_another_is_refused_at_parse(self):
        for targets, message in (({KAFKA: API, API: "sensor-net.station-readings"}, "names its own refresh target"),
                                 ({KAFKA: API, API: KAFKA}, "a refresh is one hop"),
                                 ({KAFKA: KAFKA}, "is not another product"),
                                 ({KAFKA: "sensor-net.nowhere"}, "is not another product"),
                                 ({KAFKA: {"product": API, "rules": []}}, "at least one rule name"),
                                 ({KAFKA: {"product": API}}, "at least one rule name")):
            with self.subTest(targets=targets), self.assertRaises(ValueError) as e:
                factory.build(self.release(targets))
            self.assertIn(message, str(e.exception))

    def test_runs_through_the_trigger_rules(self):
        d = factory.build(self.release({KAFKA: API}))[KDAG]
        for outcomes, refresh, run in (({}, S, "success"), ({"refresh": SK}, SK, "success"), ({"build": F}, UF, "failed"),
                                       ({"audit": F}, UF, "failed"), ({"refresh": F}, F, "failed")):
            with self.subTest(outcomes=outcomes):
                states, state = schedule(d, outcomes)
                self.assertEqual((states["refresh"], states["record"], state), (refresh, S, run))


if __name__ == "__main__":
    unittest.main()
