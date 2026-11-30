"""scripts/lib/governance_probe.py: the pure parts of run-path.sh's claims 23 (usage) and 24 (lineage) and
usage-tick.sh. The release's own factory.post is extracted from this tree's factory.py and run against a
fake proxy. Every check is held to a passing case and to one failure each, so no claim passes vacuously."""

import importlib.util
import io
import json
import shutil
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("governance_probe", ROOT / "scripts/lib/governance_probe.py")
gp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gp)


class Answer(io.BytesIO):
    status = 200

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class Opener:
    """A proxy: each request recorded, each answer the next of `answers` (bytes, or an exception)."""

    def __init__(self, *answers):
        self.answers, self.requests = list(answers), []

    def open(self, req, timeout=None):
        self.requests.append(req)
        a = self.answers.pop(0)
        if isinstance(a, Exception):
            raise a
        return Answer(a)


@pytest.fixture
def post(tmp_path):
    rel = tmp_path / "release"
    (rel / gp.FACTORY).parent.mkdir(parents=True)
    shutil.copy(ROOT / "docker/airflow/dags/factory.py", rel / gp.FACTORY)  # the release's copy is this file
    return gp.factory_post(rel)


def test_the_factory_post_runs_alone_and_posts_one_event_to_the_lineage_topic(post):
    fake = Opener(json.dumps({"offsets": [{"partition": 0, "offset": 7}]}).encode())
    post.__globals__["OPENER"] = fake
    assert post({"eventType": "START"}) is None
    (req,) = fake.requests
    assert req.full_url == "http://redpanda:8082/topics/k2.governance.openlineage" and req.get_method() == "POST"
    assert req.headers["Content-type"] == "application/vnd.kafka.json.v2+json"
    assert json.loads(req.data) == {"records": [{"value": {"eventType": "START"}}]}


@pytest.mark.parametrize("answer", [
    json.dumps({"offsets": [{"partition": 0, "offset": -1, "error_code": 3}]}).encode(),
    json.dumps({"error_code": 40401, "message": "topic not found"}).encode(),
    OSError("connection refused"),
])
def test_a_post_the_proxy_did_not_take_says_why(post, answer):
    post.__globals__["OPENER"] = Opener(answer)
    assert post({"eventType": "START"})


def test_a_factory_without_post_is_refused(tmp_path):
    rel = tmp_path / "release"
    (rel / gp.FACTORY).parent.mkdir(parents=True)
    (rel / gp.FACTORY).write_text("PROXY = 'x'\n")
    with pytest.raises(ValueError, match="defines no OPENER, POST_TIMEOUT_S, _int, post"):
        gp.factory_post(rel)


def test_consume_reads_every_page_from_offset_zero_after_the_last_offset_read():
    page = [{"offset": 10, "value": {"a": 1}}, {"offset": 11, "value": {"a": 2}}]  # retention took 0 to 9
    fake = Opener(json.dumps(page).encode(), json.dumps([{"offset": 12, "value": {"a": 3}}]).encode(), b"[]")
    assert gp.consume("t", base="http://p", opener=fake) == [{"a": 1}, {"a": 2}, {"a": 3}]
    assert [r.full_url.split("offset=")[1].split("&")[0] for r in fake.requests] == ["0", "12", "13"]
    assert all(r.headers["Accept"] == "application/vnd.kafka.json.v2+json" and r.get_method() == "GET" for r in fake.requests)


def test_query_and_identity():
    assert gp.query_of({"eventPayload": {"metadata": {"queryId": "q1"}}, "eventMetadata": {}}) == "q1"
    assert gp.query_of({"metadata": {"queryId": "q1"}}) is None and gp.query_of("x") is None
    e = {"job": {"namespace": "k2", "name": "calendars.build.dbt"}, "run": {"runId": "r"}, "eventType": "COMPLETE"}
    assert gp.identity(e) == ("k2", "calendars.build.dbt", "r", "COMPLETE")


def test_query_id_follows_the_protocol_and_keeps_the_first_id(monkeypatch):
    pages = [{"id": "q1", "nextUri": "https://t/2"}, {"id": "q1", "data": [[3]], "nextUri": "https://t/3"}, {"id": "q1", "data": [[4]]}]
    seen = []

    def urlopen(req, context=None, timeout=None):
        seen.append(req)
        return Answer(json.dumps(pages.pop(0)).encode())
    monkeypatch.setattr(gp.urllib.request, "urlopen", urlopen)
    trino = type("T", (), {"url": "https://trino:8443", "ctx": None, "password": staticmethod(lambda u: "pw")})()
    assert gp.query_id(trino, "p.canary-full", "SELECT 1") == ("q1", [[3], [4]])
    assert seen[0].full_url == "https://trino:8443/v1/statement" and seen[0].headers["X-trino-user"] == "p.canary-full"
    pages[:] = [{"id": "q2", "error": {"errorName": "PERMISSION_DENIED", "message": "Access Denied"}}]
    with pytest.raises(RuntimeError, match="PERMISSION_DENIED"):
        gp.query_id(trino, "p.canary-full", "SELECT 1")


VIEW, READER, PRODUCT = "governance.access_canary.events", "p.canary-full", "access-canary"
Q = {"queryId": "q1", "marker": "usage-tick-abc", "seen": 1.5, "waited": 60}
ROWS = [{"session_user": READER, "query_state": "FINISHED", "schema_name": "access_canary__base", "table_name": "events", "product": PRODUCT}]
LANDED = {"records": 40, "with_query": 1, "with_marker": 0}


def test_usage_passes_on_the_query_its_event_its_rows_and_no_marker():
    assert all(ok for ok, _ in gp.usage_checks(Q, ROWS, LANDED, VIEW, READER, PRODUCT))


@pytest.mark.parametrize("q, rows, landed, says", [
    ({**Q, "queryId": None, "error": "RuntimeError: x"}, ROWS, LANDED, "RuntimeError"),
    ({**Q, "seen": None}, ROWS, LANDED, "the listener is off"),
    (Q, ROWS, {**LANDED, "with_query": 0}, "no landed bronze record"),
    (Q, [], LANDED, "query_usage's rows"),
    (Q, [{**ROWS[0], "session_user": "svc.api"}], LANDED, "query_usage's rows"),
    (Q, [{**ROWS[0], "product": "quality-results"}], LANDED, "query_usage's rows"),
    (Q, ROWS, {**LANDED, "with_marker": 1}, "did not drop it"),
    (Q, ROWS, {**LANDED, "with_marker": None}, "did not drop it"),
])
def test_usage_fails_on_each_missing_part(q, rows, landed, says):
    bad = [d for ok, d in gp.usage_checks(q, rows, landed, VIEW, READER, PRODUCT) if not ok]
    assert bad and says in bad[0]


PARENT = "5b1d2c3e-0000-4000-8000-000000000001"


def ev(name, run, kind, parent=PARENT):
    return {"eventType": kind, "eventTime": "2026-11-30T00:00:00Z", "job": {"namespace": "k2", "name": name},
            "run": {"runId": run, "facets": {"parent": {"run": {"runId": parent}}}}}


EVENTS = [ev("calendars.build.dbt", "r1", "START"), ev("calendars.build.dbt", "r1", "COMPLETE"),
          ev("calendars.build.dbt.target_days", "r2", "COMPLETE", parent="r1")]
STATE = {"bronze": 3, "rows": sorted([[*gp.identity(e), "2026-11-30 00:00:00.000000 UTC"] for e in EVENTS])}
POSTED = {"posted": 3, "errors": []}


def test_lineage_passes_on_the_events_posted_landed_once_and_a_repost_adding_no_row():
    assert all(ok for ok, _ in gp.lineage_checks(PARENT, EVENTS, POSTED, POSTED, STATE, {**STATE, "bronze": 6}))


@pytest.mark.parametrize("change, says", [
    ({"events": None}, "openlineage"),
    ({"events": []}, "openlineage"),
    ({"events": {"dropped": 9, "bytes": 600000}}, "openlineage"),
    ({"parent": "another"}, "names its build task's run"),
    ({"first": {"posted": 2, "errors": ["URLError: refused"]}}, "the first posting"),
    ({"s1": {**STATE, "bronze": 2}}, "after the first posting"),
    ({"s1": {**STATE, "rows": STATE["rows"][:2]}}, "run_event"),
    ({"second": {"posted": 0, "errors": ["x"]}}, "the repost"),
    ({"s2": {**STATE, "bronze": 3}}, "after the repost"),
    ({"s2": {"bronze": 6, "rows": STATE["rows"] + STATE["rows"][:1]}}, "run_event after the repost"),
])
def test_lineage_fails_on_each_missing_part(change, says):
    a = {"parent": PARENT, "events": EVENTS, "first": POSTED, "second": POSTED, "s1": STATE, "s2": {**STATE, "bronze": 6}} | change
    bad = [d for ok, d in gp.lineage_checks(a["parent"], a["events"], a["first"], a["second"], a["s1"], a["s2"]) if not ok]
    assert bad and says in bad[0]


# --- usage-tick.sh --live: its refusals, before any query or DAG run ------------------------------

@pytest.mark.parametrize("running, listed, says", [
    ("false", "[]", "k2-trino is not running"),
    ("true", '[{"dag_id": "query_usage", "is_paused": "True"}]', "DAG query_usage is paused"),
    ("true", '[{"dag_id": "other", "is_paused": "False"}]', "DAG query_usage is missing"),
])
def test_usage_tick_live_refuses_before_the_query(tmp_path, running, listed, says):
    import os
    import subprocess
    log = tmp_path / "docker.log"
    (tmp_path / "docker").write_text(f"""#!/bin/sh
echo "$*" >> {log}
case "$1" in
  inspect) echo {running} ;;
  exec) case "$*" in *"dags list -o json"*) echo '{listed}' ;; *) exit 9 ;; esac ;;
  *) exit 9 ;;
esac
""")
    (tmp_path / "docker").chmod(0o755)
    env = {**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}", "K2_SECRETS": str(tmp_path / "no-secrets")}
    done = subprocess.run(["bash", str(ROOT / "scripts/verify/usage-tick.sh"), "--live"], capture_output=True, text=True, env=env)
    assert done.returncode == 2 and f"usage-tick: REFUSED: {says}" in done.stderr, done.stderr
    assert "trigger" not in log.read_text() and not (tmp_path / "no-secrets").exists()
