"""docker/lake/connector.py and docker/lake/expire.py: the Spark connector's land, load, audit
and publish tasks and the expire task, their pure cores and their flows over fakes.

No Spark and no network beyond loopback: `Store` fakes the landing bucket's conditional PUT,
`FakeLake` the few Iceberg facts the flows read (refs, ancestry, a snapshot's batch, the platform
tables) and records every check's SQL, and the `catalog` fixture serves Lakekeeper's REST API on a
loopback port, checking each commit's requirements against the fake's refs. The shells over Spark,
S3 and the catalog run on a throwaway lake in scripts/verify/run-path.sh. Values are synthetic.
"""

import ast
import copy
import hashlib
import http.server
import importlib.util
import json
import os
import re
import shutil
import threading
import types
from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import connector as C  # docker/lake is on sys.path (tests/conftest.py)
import expire as E
import pytest

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("fetch", ROOT / "docker" / "fetch" / "fetch.py")
FETCH = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(FETCH)  # its audit(), so the two sides of audits.json agree


def _k2gen_model():
    """The names the connector repeats, executed from k2gen's own model.py, so the two cannot
    drift. The release carries no k2gen and this runner has no jsonschema, so only these
    top-level definitions are run, not the module."""
    want = {"LAKE", "LANDING_BUCKET", "LANDING_FILES", "AUDIT_CHECKS", "KAFKA_LANDING", "LINEAGE_COLUMN",
            "AUDIT_BRANCH", "SNAPSHOT_SUMMARY_KEYS", "fence", "lake_relation", "landing_prefix", "landing_key",
            "PlatformColumn", "PlatformTable", "_RUN", "PLATFORM_TABLES"}
    tree = ast.parse((ROOT / "platform/k2gen/k2gen/model.py").read_text())
    body = [n for n in tree.body
            if (isinstance(n, (ast.FunctionDef, ast.ClassDef)) and n.name in want)
            or (isinstance(n, ast.Assign) and {getattr(t, "id", None) for t in n.targets} & want)
            or (isinstance(n, ast.AnnAssign) and getattr(n.target, "id", None) in want)]
    ns = {"dataclass": dataclass, "Mapping": Mapping, "__name__": "k2gen_model_subset"}
    exec(compile(ast.Module(body, []), "model.py", "exec"), ns)  # noqa: S102 - the repository's own file
    return types.SimpleNamespace(**ns)


model = _k2gen_model()

GOLDEN = ROOT / "platform/k2gen/tests/golden/pipeline/compiled/products/sensor-net.station-readings/pipeline.json"
PRODUCT = "sensor-net.station-readings"
RELEASE = "v3.0.0-alpha.4-rc.1-0123456789ab"
RUN = "station_readings/scheduled__2026-11-27T15:15:00+00:00"
RAW = b"station_id,read_at,value_text\ns-1,2026-11-27T15:00:00Z,1.5\n"
SHA = hashlib.sha256(RAW).hexdigest()
ROWS = [{"station_id": "s-1", "read_at": "2026-11-27T15:00:00Z", "value_text": "1.5",
         "region": "north", "operator_note": None}]
TABLE = "lake.station_readings.bronze_readings"
LOG = "lake.station_readings.landing_files"
CHECKS = "lake.station_readings.audit_checks"


class Store:
    """The landing bucket: put_if_absent refuses an existing key, as If-None-Match: * does."""

    def __init__(self):
        self.objects, self.puts = {}, []

    def put_if_absent(self, key, data):
        self.puts.append(key)
        if key in self.objects:
            return False
        self.objects[key] = data
        return True

    def get(self, key):
        return self.objects[key]


class FakeLake:
    """main and audit as snapshot ids, each snapshot's batch, the rows per snapshot; the
    platform tables as lists; every check's SQL recorded with its arguments."""

    def __init__(self):
        self.next_id = 100
        self.refs_, self.batch, self.rows, self.parent = {}, {}, {}, {}
        self.tables, self.cols = defaultdict(list), [*ROWS[0], model.LINEAGE_COLUMN]
        self.sql, self.answers, self.calls = [], {}, []

    def _commit(self, parent_rows, new_rows, batch, parent=None):
        self.next_id += 1
        self.rows[self.next_id] = parent_rows + new_rows
        self.batch[self.next_id], self.parent[self.next_id] = batch, parent
        return self.next_id

    def publish_main(self, rows, batch):  # a published batch, as a test's starting state
        main = self.refs_.get("main")
        self.refs_["main"] = self.refs_["audit"] = self._commit(self.rows.get(main, []), rows, batch, main)

    def refs(self, table):
        return dict(self.refs_)

    def published(self, table, snapshot):
        s = self.refs_.get("main")
        while s is not None and s != snapshot:
            s = self.parent[s]
        return s is not None

    def parents(self, table):
        return {s: (self.parent[s], self.batch[s]) for s in self.batch}

    def catalog(self, table):
        return C.Catalog(self.catalog_uri, "k2")

    def batch_of(self, table, snapshot):
        return self.batch.get(snapshot)

    def has_object(self, log, key, fetched_at=None):
        return any(r["object_key"] == key and fetched_at in (None, r["fetched_at"]) for r in self.tables[log])

    def published_rows(self, table, sha, fetched_at=None):
        return sum(r[model.LINEAGE_COLUMN] == sha and fetched_at in (None, r.get("fetched_at"))
                   for r in self.rows.get(self.refs_.get("main"), []))

    def create_branch(self, table):
        self.calls.append(("create_branch", self.refs_.get("main")))
        self.refs_["audit"] = self.refs_.get("main")

    def reset_branch(self, table, snapshot):
        self.calls.append(("reset_branch", snapshot))
        self.refs_["audit"] = snapshot

    def append(self, table, records, props):
        self.tables[table].extend(records)

    def append_rows(self, table, lines, sha, props, fetched_at=None):
        stamp = {model.LINEAGE_COLUMN: sha, **({} if fetched_at is None else {"fetched_at": fetched_at})}
        rows = [{**json.loads(line), **stamp} for line in lines]
        audit = self.refs_.get("audit")
        self.refs_["audit"] = self._commit(self.rows.get(audit, []), rows, props["k2.batch-id"], audit)

    def columns(self, table):
        return self.cols

    def count(self, check, text, args):
        """A check's problem count: as set in `answers`; else row_count counts the batch's rows at
        the snapshot the SQL names (one fetch's, if it binds fetched_at), and every other check finds nothing."""
        self.sql.append((check, text, args))
        if check in self.answers:
            return self.answers[check]
        if check == "row_count":
            snapshot = int(re.search(r"VERSION AS OF (\d+) ", text)[1])
            return sum(r[model.LINEAGE_COLUMN] == args["sha"] and args.get("fetched_at") in (None, r.get("fetched_at"))
                       for r in self.rows[snapshot])
        return 0

    def checks_of(self, checks, table, batch, snapshot):
        return [(r["check_name"], r["passed"], r["checked_at"]) for r in self.tables[checks]
                if r["table_name"] == table and r["batch_id"] == batch and r["snapshot_id"] == snapshot]


PREFIX = "0d6a1c2e-5b7f-4c1a-9e3d-2f8b6a4c0e11"  # a warehouse id, as Lakekeeper's config gives it
TABLE_PATH = f"/catalog/v1/{PREFIX}/namespaces/station_readings/tables/bronze_readings"


@pytest.fixture
def catalog(monkeypatch):
    """Lakekeeper's REST API on a loopback port: the warehouse's config, a table's metadata (its
    refs, from `state.lake`) and the table commit, which applies its set-snapshot-ref updates only
    if every assert-ref-snapshot-id holds (a null one: no such ref), else 409, as the Iceberg REST
    spec says. `before_commit` moves a ref between the task's read and the commit; `force` makes
    the catalog answer 409 with that message."""
    for var in ("http_proxy", "HTTP_PROXY"):
        monkeypatch.delenv(var, raising=False)
    state = types.SimpleNamespace(lake=None, requests=[], before_commit=None, force=None)

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def send(self, status, doc):
            body = json.dumps(doc).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def metadata(self):
            return {"metadata": {"refs": {r: {"snapshot-id": s, "type": "branch"}
                                          for r, s in state.lake.refs_.items() if s is not None}}}

        def do_GET(self):
            state.requests.append(("GET", self.path, None))
            if self.path == "/catalog/v1/config?warehouse=k2":
                return self.send(200, {"defaults": {}, "overrides": {"prefix": PREFIX}})
            return self.send(200, self.metadata()) if self.path == TABLE_PATH else self.send(404, {})

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            state.requests.append(("POST", self.path, body))
            if self.path != TABLE_PATH:
                return self.send(404, {})
            if state.before_commit:
                state.before_commit()
            refs = state.lake.refs_
            failed = [r for r in body["requirements"]
                      if r["type"] != "assert-ref-snapshot-id" or refs.get(r["ref"]) != r["snapshot-id"]]
            if state.force or failed:
                return self.send(409, {"error": {"message": state.force or f"Requirement failed: {failed}",
                                                 "type": "CommitFailedException", "code": 409}})
            for u in body["updates"]:
                assert (u["action"], u["type"]) == ("set-snapshot-ref", "branch")
                refs[u["ref-name"]] = u["snapshot-id"]
            self.send(200, self.metadata())

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    state.uri = f"http://127.0.0.1:{server.server_address[1]}/catalog"
    yield state
    server.shutdown()
    server.server_close()


def commits(catalog):
    """`(path, body)` of every commit the catalog was sent."""
    return [(path, body) for method, path, body in catalog.requests if method == "POST"]


@pytest.fixture
def pipeline():
    return json.loads(GOLDEN.read_text())


@pytest.fixture
def spool(tmp_path, monkeypatch):
    """A run's spool entry as fetch.py leaves it after exit 0: raw, fetch.json, rows.jsonl."""
    monkeypatch.setattr(C, "SPOOL", tmp_path)

    def make(raw=RAW, rows=ROWS, run=RUN, sha=None, audits=None):
        entry = tmp_path / run
        entry.mkdir(parents=True)
        (entry / "raw.csv").write_bytes(raw)
        record = {"url": "https://data.example.org/readings/2026-11-27.csv",
                  "finalUrl": "https://data.example.org/readings/2026-11-27.csv",
                  "sha256": sha or hashlib.sha256(raw).hexdigest(), "bytes": len(raw),
                  "fetchedAt": "2026-11-27T23:59:58.000001+00:00", "httpStatus": 200,
                  "address": "93.184.215.14"}
        (entry / "fetch.json").write_text(json.dumps(record))
        if rows is not None:
            (entry / "rows.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
        if audits is not None:
            (entry / "audits.json").write_text(json.dumps({"audits": audits}))
        return entry
    return make


def ctx(pipeline, run=RUN):
    return C.Run(release=RELEASE, product=PRODUCT, run_id=run, pipeline=pipeline)


# --- W1-9: land ---------------------------------------------------------------------------


def test_the_landing_key_is_k2gens(pipeline, spool):
    spool()
    record = json.loads((C.SPOOL / RUN / "fetch.json").read_text())
    key = C.object_key(pipeline, record, SHA)
    assert f"s3://{C.LANDING_BUCKET}/{key}" == model.landing_key("sensor-net", "station-readings", "2026-11-27", SHA, "csv")
    assert (C.LANDING_BUCKET, C.LINEAGE, C.AUDIT, C.SUMMARY_KEYS) == (
        model.LANDING_BUCKET, model.LINEAGE_COLUMN, model.AUDIT_BRANCH, model.SNAPSHOT_SUMMARY_KEYS)
    assert tuple(C.LANDING_COLUMNS) == tuple(c.name for c in model.PLATFORM_TABLES[model.LANDING_FILES].columns)
    assert tuple(C.CHECK_COLUMNS) == tuple(c.name for c in model.PLATFORM_TABLES[model.AUDIT_CHECKS].columns)


def test_the_landing_day_is_the_fetch_days_in_utc(pipeline):
    record = {"fetchedAt": "2026-11-28T09:30:00+10:00"}
    assert C.object_key(pipeline, record, SHA).startswith("sensor-net/station-readings/2026-11-27/")


def test_a_sha_mismatch_is_refused_and_nothing_is_put(pipeline, spool):
    spool(sha="0" * 64)
    store, lake = Store(), FakeLake()
    assert C.load(ctx(pipeline), store, lake)[0] == C.EXIT_REFUSED
    assert store.puts == [] and lake.tables[LOG] == []


def test_a_size_mismatch_is_refused(pipeline, spool):
    entry = spool()
    record = json.loads((entry / "fetch.json").read_text())
    with pytest.raises(C.Refused, match="bytes"):
        C.verify({**record, "bytes": 1}, RAW)


def test_a_landing_is_one_conditional_put_and_one_landing_files_row(pipeline, spool):
    spool()
    store, lake = Store(), FakeLake()
    assert C.load(ctx(pipeline), store, lake)[0] == C.EXIT_OK
    key = C.object_key(pipeline, json.loads((C.SPOOL / RUN / "fetch.json").read_text()), SHA)
    assert store.objects == {key: RAW}
    [row] = lake.tables[LOG]
    assert list(row) == list(C.LANDING_COLUMNS)
    assert (row["object_key"], row["sha256"], row["bytes"], row["parsed"], row["run_id"], row["release_id"]) == (
        f"s3://k2-landing/{key}", SHA, len(RAW), True, RUN, RELEASE)
    assert row["batch_id"] == RUN and row["http_status"] == 200 and row["fetched_at"].tzinfo is not None


def test_the_same_bytes_under_the_same_key_land_once(pipeline, spool):
    spool()
    store, lake = Store(), FakeLake()
    C.load(ctx(pipeline), store, lake)
    assert C.load(ctx(pipeline), store, lake)[0] == C.EXIT_OK  # a retry of the task
    assert len(store.objects) == 1 and len(lake.tables[LOG]) == 1


def test_different_bytes_under_a_landed_key_are_refused():
    store = Store()
    store.objects["k"] = b"tampered"
    with pytest.raises(C.Refused, match="different bytes"):
        C.land(store, "k", RAW)
    assert store.objects["k"] == b"tampered"


def test_a_parse_failed_fetch_still_lands(pipeline, spool):
    spool(rows=None)  # fetch exit 30: no rows.jsonl
    store, lake = Store(), FakeLake()
    assert C.load(ctx(pipeline), store, lake)[0] == C.EXIT_OK
    assert len(store.objects) == 1 and lake.tables[LOG][0]["parsed"] is False


def test_a_relation_is_validated_and_quoted():
    assert C.rel("lake.station_readings.bronze_readings") == "`lake`.`station_readings`.`bronze_readings`"
    for bad in ("lake.x.y`; DROP TABLE t; --", "lake.x", "lake.x.y.z", "lake.X.y", "lake.x.current_user()",
                "lake.x.y z"):
        with pytest.raises(ValueError):
            C.rel(bad)


def test_arguments_are_plain_names_and_a_bad_one_exits_1_not_refused(pipeline, spool):
    for argv in (["load", "--release", "../x", "--product", PRODUCT, "--run-id", RUN],
                 ["load", "--release", RELEASE, "--product", "../x", "--run-id", RUN],
                 ["load", "--release", RELEASE, "--product", PRODUCT, "--run-id", "station_readings/../x"],
                 ["load", "--release", RELEASE, "--product", PRODUCT, "--run-id", "other_dag/r1"],
                 ["load", "--release", RELEASE, "--product", PRODUCT],  # argparse's own: a missing argument
                 ["land", "--release", RELEASE, "--product", PRODUCT, "--run-id", RUN],
                 ["audit", "--release", RELEASE, "--product", PRODUCT, "--run-id", RUN, "--accept-data-loss"]):
        with pytest.raises(SystemExit) as e:
            C.parse_args(argv, lambda product: pipeline)
        assert e.value.code == C.EXIT_ERROR, argv  # 2 is refused, which the DAG does not retry (MED 28)


# --- W1-10: load onto `audit`, and the batch's audits ----------------------------------------

OTHER = "station_readings/scheduled__2026-11-27T14:15:00+00:00"


def staged(lake):
    """The rows on `audit` that `main` does not hold."""
    return lake.rows.get(lake.refs_.get("audit"), [])[len(lake.rows.get(lake.refs_.get("main"), [])):]


def test_load_stages_the_rows_on_audit_tagged_with_the_batch(pipeline, spool):
    spool()
    store, lake = Store(), FakeLake()
    code, result = C.load(ctx(pipeline), store, lake)
    assert code == C.EXIT_OK and result["rows"] == 1
    assert ("create_branch", None) in lake.calls and lake.refs_.get("main") is None
    head = lake.refs_["audit"]
    assert lake.batch[head] == RUN and staged(lake) == [{**ROWS[0], model.LINEAGE_COLUMN: SHA}]


def test_a_retry_of_load_stages_nothing_twice(pipeline, spool):
    spool()
    store, lake = Store(), FakeLake()
    C.load(ctx(pipeline), store, lake)
    head = lake.refs_["audit"]
    assert C.load(ctx(pipeline), store, lake)[0] == C.EXIT_OK
    assert lake.refs_["audit"] == head and len(staged(lake)) == 1


def test_an_unpublished_batch_on_audit_blocks_the_next_but_not_its_landing(pipeline, spool):
    spool()
    store, lake = Store(), FakeLake()
    lake.publish_main([], "station_readings/first")
    lake.refs_["audit"] = lake._commit([], [{"station_id": "s-9"}], OTHER)  # failed its audit, kept
    code, _ = C.load(ctx(pipeline), store, lake)
    assert code == C.EXIT_REFUSED
    assert len(store.objects) == 1 and len(lake.tables[LOG]) == 1  # landed and logged all the same
    assert lake.batch[lake.refs_["audit"]] == OTHER  # nothing appended behind the failed batch


def test_the_same_bytes_already_published_load_no_row(pipeline, spool):
    spool()
    store, lake = Store(), FakeLake()
    lake.publish_main([{**ROWS[0], model.LINEAGE_COLUMN: SHA}], OTHER)
    head = lake.refs_["audit"]
    code, result = C.load(ctx(pipeline), store, lake)
    assert code == C.EXIT_OK and result["rows"] == 0 and lake.refs_["audit"] == head


def test_an_audit_branch_behind_main_is_reset_to_main_before_staging(pipeline, spool):
    spool()
    store, lake = Store(), FakeLake()
    lake.publish_main([], OTHER)
    behind = lake.refs_["audit"]
    lake.publish_main([], "maintenance")  # main moved on (compaction), audit left behind
    lake.refs_["audit"] = behind
    assert C.load(ctx(pipeline), store, lake)[0] == C.EXIT_OK
    assert ("reset_branch", lake.refs_["main"]) in lake.calls and len(staged(lake)) == 1


def test_a_parse_failed_batch_lands_loads_nothing_and_fails_its_audit(pipeline, spool):
    spool(rows=None)
    store, lake = Store(), FakeLake()
    assert C.load(ctx(pipeline), store, lake)[0] == C.EXIT_OK
    assert lake.refs_.get("audit") is None and len(store.objects) == 1
    assert C.audit(ctx(pipeline), store, lake)[0] == C.EXIT_FAILED
    [row] = lake.tables[CHECKS]
    assert (row["check_name"], row["passed"], row["batch_id"], row["table_name"]) == ("parses", False, RUN, TABLE)
    assert list(row) == list(C.CHECK_COLUMNS) and lake.sql == []


def test_a_batch_that_passes_records_every_check_at_the_audit_head(pipeline, spool):
    spool()
    pipeline["bronze"][0]["audits"] = []  # parser audits are refused below
    store, lake = Store(), FakeLake()
    C.load(ctx(pipeline), store, lake)
    assert C.audit(ctx(pipeline), store, lake)[0] == C.EXIT_OK
    rows = lake.tables[CHECKS]
    assert [r["check_name"] for r in rows] == C.check_names(pipeline["bronze"][0])
    assert {r["snapshot_id"] for r in rows} == {lake.refs_["audit"]} and all(r["passed"] for r in rows)


def test_a_row_count_short_of_the_parsers_fails_the_audit(pipeline, spool):
    spool()
    pipeline["bronze"][0]["audits"] = []
    store, lake = Store(), FakeLake()
    C.load(ctx(pipeline), store, lake)
    lake.answers["row_count"] = 0
    assert C.audit(ctx(pipeline), store, lake)[0] == C.EXIT_FAILED
    [failed] = [r for r in lake.tables[CHECKS] if not r["passed"]]
    assert failed["check_name"] == "row_count" and "parser wrote 1" in failed["detail"]


def test_a_row_whose_columns_are_not_the_tables_fails_parses(pipeline, spool):
    spool(rows=[{**ROWS[0], "extra": 1}])
    store, lake = Store(), FakeLake()
    C.load(ctx(pipeline), store, lake)
    assert C.audit(ctx(pipeline), store, lake)[0] == C.EXIT_FAILED
    assert lake.tables[CHECKS][0]["check_name"] == "parses" and not lake.tables[CHECKS][0]["passed"]


def audited(pipeline, spool, audits):
    spool(audits=audits)
    store, lake = Store(), FakeLake()
    C.load(ctx(pipeline), store, lake)
    code, _ = C.audit(ctx(pipeline), store, lake)
    return code, {r["check_name"]: r for r in lake.tables[CHECKS]}


def test_the_golden_products_parser_audit_passes_when_fetch_ran_it_clean(pipeline, spool):
    module = types.SimpleNamespace(value_parses=lambda rows: [f"row {i}" for i, r in enumerate(rows)
                                                               if not r["value_text"].replace(".", "").isdigit()])
    entry = FETCH.audit(module, "value_parses", "".join(json.dumps(r) + "\n" for r in ROWS))
    code, rows = audited(pipeline, spool, [entry])
    assert code == C.EXIT_OK and rows["value_parses"]["passed"]
    assert list(rows) == C.check_names(pipeline["bronze"][0])


@pytest.mark.parametrize("audits", [None, []])  # no audits.json; one without the declared audit
def test_a_parser_audit_with_no_result_fails_closed(pipeline, spool, audits):
    code, rows = audited(pipeline, spool, audits)
    assert code == C.EXIT_FAILED and not rows["value_parses"]["passed"]
    assert "no result" in rows["value_parses"]["detail"]


def test_a_failed_parser_audit_fails_the_batch_with_its_detail(pipeline, spool):
    code, rows = audited(pipeline, spool, [{"name": "value_parses", "passed": False, "failures": 2,
                                            "detail": "row 0: x; row 3: y"}])
    assert code == C.EXIT_FAILED and not rows["value_parses"]["passed"]
    assert rows["value_parses"]["detail"] == "2 failing rows: row 0: x; row 3: y"


@pytest.mark.parametrize("entry", [
    {"name": "value_parses", "passed": True, "failures": 1, "detail": ""},  # passed, yet a failure
    {"name": "value_parses", "passed": "yes", "failures": 0, "detail": ""},
    {"name": "value_parses", "passed": True, "failures": "0", "detail": ""},
])
def test_a_malformed_parser_audit_entry_fails_closed(pipeline, spool, entry):
    code, rows = audited(pipeline, spool, [entry])
    assert code == C.EXIT_FAILED and not rows["value_parses"]["passed"]


def test_an_undeclared_parser_audit_is_ignored_and_logged(pipeline, spool, capsys):
    clean = {"name": "value_parses", "passed": True, "failures": 0, "detail": ""}
    code, rows = audited(pipeline, spool, [clean, {**clean, "name": "extra_check", "passed": False}])
    assert code == C.EXIT_OK and "extra_check" not in rows
    assert "extra_check" in capsys.readouterr().out


# --- A spool entry is this run's own files, never a link (audit 2026-11-27, HIGH 6) -----------
# fetch mounts only its DAG's spool directory, but Spark mounts the whole volume: a parser that
# leaves a link in its own entry must not make this product land and stage another's files.

OTHER = "other_dag/scheduled__2026-11-27T15:15:00+00:00"
SECRET_ROWS = [{**ROWS[0], "station_id": "another-products-row"}]


def other_products_entry(spool):
    """Another DAG's run, spooled whole: the target a planted link points at."""
    return spool(run=OTHER, rows=SECRET_ROWS)


def refused_load(pipeline, capsys):
    store, lake = Store(), FakeLake()
    code, _ = C.load(ctx(pipeline), store, lake)
    err = capsys.readouterr().err
    assert code == C.EXIT_REFUSED and store.puts == [] and lake.tables[LOG] == [] and lake.rows == {}
    assert "another-products-row" not in err  # names the entry, never what its target holds
    return err


def test_a_symlinked_raw_file_is_refused_and_nothing_lands(pipeline, spool, capsys):
    other = other_products_entry(spool)
    entry = spool()
    (entry / "raw.csv").unlink()
    (entry / "raw.csv").symlink_to(Path("../..") / OTHER / "raw.csv")
    assert (entry / "raw.csv").read_bytes() == (other / "raw.csv").read_bytes()  # the link does resolve
    assert "raw.csv" in refused_load(pipeline, capsys)


@pytest.mark.parametrize("level", ["run", "dag"])
def test_a_symlinked_run_or_dag_directory_is_refused(pipeline, spool, capsys, tmp_path, level):
    other_products_entry(spool)
    dag, run = RUN.split("/")
    if level == "run":
        (tmp_path / dag).mkdir()
        (tmp_path / dag / run).symlink_to(Path("..") / OTHER)
    else:
        (tmp_path / dag).symlink_to(OTHER.split("/")[0])
    assert (C.SPOOL / RUN / "rows.jsonl").exists()  # it resolves to the other product's entry
    refused_load(pipeline, capsys)


def test_a_hard_linked_rows_file_is_refused(pipeline, spool, capsys):
    other = other_products_entry(spool)
    entry = spool()
    (entry / "rows.jsonl").unlink()
    (entry / "rows.jsonl").hardlink_to(other / "rows.jsonl")
    assert "rows.jsonl" in refused_load(pipeline, capsys)


def test_a_fifo_is_refused_without_blocking(pipeline, spool, capsys):
    entry = spool()
    (entry / "rows.jsonl").unlink()
    os.mkfifo(entry / "rows.jsonl")  # opened blocking, a read would wait for a writer forever
    assert "rows.jsonl" in refused_load(pipeline, capsys)


def test_a_symlinked_audits_file_is_refused_at_audit(pipeline, spool):
    other = spool(run=OTHER, audits=[{"name": "value_parses", "passed": True, "failures": 0, "detail": ""}])
    entry = spool()
    (entry / "audits.json").symlink_to(Path("../..") / OTHER / "audits.json")
    assert (other / "audits.json").exists()
    store, lake = Store(), FakeLake()
    assert C.load(ctx(pipeline), store, lake)[0] == C.EXIT_OK
    with pytest.raises(C.Refused, match="audits.json"):  # main() exits 2 on Refused
        C.audit(ctx(pipeline), store, lake)
    assert lake.tables[CHECKS] == []


def test_fetchs_own_files_have_one_link_each(tmp_path):
    FETCH.write_new(tmp_path / "rows.jsonl", "{}\n")
    assert (tmp_path / "rows.jsonl").stat().st_nlink == 1 and [p.name for p in tmp_path.iterdir()] == ["rows.jsonl"]


def test_the_connector_imports_no_product_code():
    text = (ROOT / "docker/lake/connector.py").read_text()
    assert "importlib" not in text and "domains/" not in text and "exec_module" not in text


def test_each_declared_check_renders_batch_scoped_sql(pipeline):
    bronze = pipeline["bronze"][0]
    src = ("`lake`.`station_readings`.`bronze_readings` VERSION AS OF 7 "
           "WHERE `source_file_sha256` = :sha")
    got = {n: (text, args, want) for n, text, args, want in C.check_sql(bronze, 7, SHA, 3)}
    assert got == {
        "row_count": (f"SELECT count(*) FROM {src}", {"sha": SHA}, 3),
        "keys_unique": (f"SELECT count(*) FROM (SELECT 1 FROM {src} "
                        "GROUP BY `station_id`, `read_at`, `source_file_sha256` HAVING count(*) > 1)", {"sha": SHA}, 0),
        "in_domain:station_id": (f"SELECT count(*) FROM {src} AND `station_id` IS NOT NULL "
                                 "AND NOT (CAST(`station_id` AS STRING) RLIKE :pattern)",
                                 {"sha": SHA, "pattern": "^(?:^s-[0-9]+$)$"}, 0),
        "values_unchanged": (
            "SELECT count(*) FROM `lake`.`station_readings`.`bronze_readings` VERSION AS OF 7 AS b "
            "JOIN `lake`.`station_readings`.`bronze_readings` VERSION AS OF 7 AS o "
            "ON b.`station_id` = o.`station_id` AND b.`read_at` = o.`read_at` "
            "WHERE b.`source_file_sha256` = :sha AND o.`source_file_sha256` <> :sha "
            "AND NOT (b.`value_text` <=> o.`value_text` AND b.`region` <=> o.`region` "
            "AND b.`operator_note` <=> o.`operator_note`)", {"sha": SHA}, 0),
    }
    assert all(":sha" in text and "VERSION AS OF 7" in text for text, _, _ in got.values())


@pytest.mark.parametrize("field,value", [
    ("key", ["station_id`) OR 1=1 --"]),
    ("values", ["current_user()"]),
    ("patterns", {"x` = 1 OR `y": "^a$"}),
    ("table", "lake.station_readings.bronze_readings; DROP TABLE x"),
])
def test_an_identifier_injection_in_the_pipeline_is_refused(pipeline, field, value):
    bronze = copy.deepcopy(pipeline["bronze"][0])
    bronze[field] = value
    with pytest.raises(ValueError):
        C.check_sql(bronze, 7, SHA, 1)


def test_a_snapshot_must_be_an_integer(pipeline):
    for bad in ("7 OR 1=1", True, None):
        with pytest.raises(ValueError):
            C.check_sql(pipeline["bronze"][0], bad, SHA, 1)


def test_a_check_value_is_bound_never_spliced(pipeline):
    bronze = copy.deepcopy(pipeline["bronze"][0])
    bronze["patterns"] = {"station_id": "x') OR ('1'='1"}
    [(_, text, args, _)] = [c for c in C.check_sql(bronze, 7, SHA, 1) if c[0].startswith("in_domain")]
    assert "OR ('1'" not in text and args["pattern"] == "^(?:x') OR ('1'='1)$"


# --- W1-11, W1-4: publish by one catalog commit requiring both refs, and expire ----------------


def passed_batch(pipeline, spool, catalog):
    spool()
    pipeline["bronze"][0]["audits"] = []
    store, lake = Store(), FakeLake()
    catalog.lake, lake.catalog_uri = lake, catalog.uri
    lake.publish_main([], OTHER)
    C.load(ctx(pipeline), store, lake)
    assert C.audit(ctx(pipeline), store, lake)[0] == C.EXIT_OK
    return store, lake


def test_publish_is_one_commit_requiring_main_and_audit_as_read(pipeline, spool, catalog):
    store, lake = passed_batch(pipeline, spool, catalog)
    main, head = lake.refs_["main"], lake.refs_["audit"]
    assert lake.parent[head] == main
    code, result = C.publish(ctx(pipeline), store, lake)
    assert code == C.EXIT_OK and lake.refs_["main"] == head
    assert commits(catalog) == [(TABLE_PATH, {
        "identifier": {"namespace": ["station_readings"], "name": "bronze_readings"},
        "requirements": [{"type": "assert-ref-snapshot-id", "ref": "main", "snapshot-id": main},
                         {"type": "assert-ref-snapshot-id", "ref": "audit", "snapshot-id": head}],
        "updates": [{"action": "set-snapshot-ref", "ref-name": "main", "type": "branch", "snapshot-id": head}]})]
    assert (result["snapshotBefore"], result["snapshotAfter"], result["table"]) == (main, head, TABLE)
    assert C.publish(ctx(pipeline), store, lake)[0] == C.EXIT_OK  # a retry: nothing left to move
    assert len(commits(catalog)) == 1


def test_the_first_publish_of_a_table_requires_it_to_have_no_main(pipeline, spool, catalog):
    spool()
    pipeline["bronze"][0]["audits"] = []
    store, lake = Store(), FakeLake()
    catalog.lake, lake.catalog_uri = lake, catalog.uri
    base = lake._commit([], [], None)  # the branch's own snapshot on a table with no main
    lake.refs_["audit"] = lake._commit([], [{**ROWS[0], model.LINEAGE_COLUMN: SHA}], RUN, base)
    assert C.audit(ctx(pipeline), store, lake)[0] == C.EXIT_OK
    assert C.publish(ctx(pipeline), store, lake)[0] == C.EXIT_OK and lake.refs_["main"] == lake.refs_["audit"]
    [(_, body)] = commits(catalog)
    assert body["requirements"][0] == {"type": "assert-ref-snapshot-id", "ref": "main", "snapshot-id": None}


def test_publish_refuses_when_main_moved_since_staging(pipeline, spool, catalog, capsys):
    store, lake = passed_batch(pipeline, spool, catalog)
    head = lake.refs_["audit"]
    lake.refs_["main"] = moved = lake._commit([], [], "maintenance", lake.refs_["main"])  # a compaction on main
    assert C.publish(ctx(pipeline), store, lake)[0] == C.EXIT_REFUSED
    assert commits(catalog) == [] and lake.refs_ == {"main": moved, "audit": head}
    assert "main moved since staging" in capsys.readouterr().err


def test_publish_refuses_an_audit_head_that_does_not_descend_from_main(pipeline, spool, catalog, capsys):
    store, lake = passed_batch(pipeline, spool, catalog)
    main = lake.refs_["main"]
    elsewhere = lake._commit([], [], "elsewhere")  # another lineage, which main never held
    lake.refs_["audit"] = lake._commit([], [{**ROWS[0], model.LINEAGE_COLUMN: SHA}], RUN, elsewhere)
    assert C.audit(ctx(pipeline), store, lake)[0] == C.EXIT_OK  # the batch's own checks pass at the new head
    assert C.publish(ctx(pipeline), store, lake)[0] == C.EXIT_REFUSED
    assert commits(catalog) == [] and lake.refs_["main"] == main
    assert "no fast-forward" in capsys.readouterr().err


@pytest.mark.parametrize("ref", ["main", "audit"])
def test_a_ref_moved_between_the_read_and_the_commit_publishes_nothing_and_is_named(pipeline, spool, catalog,
                                                                                      capsys, ref):
    store, lake = passed_batch(pipeline, spool, catalog)
    main, head = lake.refs_["main"], lake.refs_["audit"]
    later = lake._commit([], [], "a concurrent writer", lake.refs_[ref])
    catalog.before_commit = lambda: lake.refs_.update({ref: later})
    code, result = C.publish(ctx(pipeline), store, lake)
    assert code == C.EXIT_REFUSED and result["snapshotAfter"] == main and len(commits(catalog)) == 1
    assert lake.refs_ == {"main": main, "audit": head, ref: later}  # the commit changed nothing
    err = capsys.readouterr().err
    assert "HTTP 409" in err and f"{ref} (read {main if ref == 'main' else head}, now {later})" in err
    assert ("audit (read" in err) == (ref == "audit") and ("main (read" in err) == (ref == "main")


def test_a_409_with_neither_ref_moved_is_a_clear_failure_a_retry_decides(pipeline, spool, catalog, capsys):
    store, lake = passed_batch(pipeline, spool, catalog)
    main = lake.refs_["main"]
    catalog.force = "Requirement failed: a concurrent commit"
    assert C.publish(ctx(pipeline), store, lake)[0] == C.EXIT_ERROR and lake.refs_["main"] == main
    err = capsys.readouterr().err
    assert "HTTP 409" in err and "a concurrent commit" in err and "read back unmoved" in err and "nothing published" in err
    catalog.force = None
    assert C.publish(ctx(pipeline), store, lake)[0] == C.EXIT_OK  # the retry the DAG makes of exit 1


def test_publish_refuses_a_batch_with_a_failed_check(pipeline, spool, catalog):
    store, lake = passed_batch(pipeline, spool, catalog)
    main = lake.refs_["main"]
    lake.tables[CHECKS][2]["passed"] = False
    assert C.publish(ctx(pipeline), store, lake)[0] == C.EXIT_FAILED
    assert lake.refs_["main"] == main and commits(catalog) == []


def test_publish_refuses_a_branch_that_moved_after_its_audit(pipeline, spool, catalog):
    store, lake = passed_batch(pipeline, spool, catalog)
    head = lake.refs_["audit"]
    lake.refs_["audit"] = lake._commit(staged(lake), [{"station_id": "s-2"}], RUN, head)  # written after the audit
    assert C.publish(ctx(pipeline), store, lake)[0] == C.EXIT_FAILED
    assert commits(catalog) == []


def test_publish_refuses_a_parse_failed_batch(pipeline, spool):
    spool(rows=None)
    store, lake = Store(), FakeLake()
    C.load(ctx(pipeline), store, lake)
    C.audit(ctx(pipeline), store, lake)
    assert C.publish(ctx(pipeline), store, lake)[0] == C.EXIT_FAILED


def test_a_kafka_batch_publishes_on_kafkas_own_checks_not_the_file_kinds(pipeline, catalog):
    import kafka as K

    pipeline["connector"] = {"kind": "kafka"}
    lake = FakeLake()
    catalog.lake, lake.catalog_uri = lake, catalog.uri
    lake.publish_main([], OTHER)
    main = lake.refs_["main"]
    lake.refs_["audit"] = head = lake._commit([], [{"station_id": "s-1"}], RUN, main)

    def audited(names):
        lake.tables[CHECKS][:] = [{"table_name": TABLE, "batch_id": RUN, "snapshot_id": head, "check_name": c,
                                   "passed": True, "checked_at": "2026-11-28T00:00:00"} for c in names]

    audited(K.CHECKS[:2])  # keys_unique missing: refused
    assert C.publish(ctx(pipeline), Store(), lake)[0] == C.EXIT_FAILED and lake.refs_["main"] == main
    audited(K.CHECKS)  # no parses-of-rows.jsonl, row_count or non_empty: a Kafka audit writes none of them
    assert C.publish(ctx(pipeline), Store(), lake)[0] == C.EXIT_OK and lake.refs_["main"] == head


def test_publish_of_bytes_already_published_moves_nothing(pipeline, spool, catalog):
    spool()
    pipeline["bronze"][0]["audits"] = []
    store, lake = Store(), FakeLake()
    catalog.lake, lake.catalog_uri = lake, catalog.uri
    lake.publish_main([{**ROWS[0], model.LINEAGE_COLUMN: SHA}], OTHER)
    C.load(ctx(pipeline), store, lake)
    assert C.audit(ctx(pipeline), store, lake)[0] == C.EXIT_OK
    assert C.publish(ctx(pipeline), store, lake)[0] == C.EXIT_OK
    assert catalog.requests == []


def test_the_newest_audit_of_the_snapshot_decides():
    names = ["parses", "row_count"]
    old, new = "2026-11-27T10:00:00", "2026-11-27T11:00:00"
    assert C.unaudited([("parses", False, old), ("parses", True, new), ("row_count", True, new)], names) is None
    assert "row_count" in C.unaudited([("parses", True, old), ("row_count", True, old),
                                       ("parses", True, new), ("row_count", False, new)], names)
    assert "lacks" in C.unaudited([("parses", True, new)], names)
    assert "no audit" in C.unaudited([], names)


def test_a_string_literal_is_one_token():
    assert C.string_literal("a'b\\c") == "'a\\'b\\\\c'"
    with pytest.raises(ValueError):
        C.string_literal("a\nb")


OUT = "sensor_net_build.station_readings__base.silver_readings"


def test_expire_renders_by_id_with_older_than_the_epoch():
    assert E.statement(OUT, [11, 12]) == (
        "CALL `sensor_net_build`.`system`.`expire_snapshots`("
        "table => 'station_readings__base.silver_readings', snapshot_ids => array(11L, 12L), "
        "older_than => TIMESTAMP '1970-01-01 00:00:00')")


def test_expire_takes_only_the_products_outputs_and_integer_ids(pipeline):
    assert E.plan(pipeline, [{"table": OUT, "ids": [11, 12]}]) == [(OUT, [11, 12])]
    for bad in ([{"table": "other_build.x__base.y", "ids": [1]}],
                [{"table": TABLE, "ids": [1]}],
                [{"table": OUT, "ids": ["1); DROP TABLE x; --"]}],
                [{"table": OUT, "ids": [True]}],
                [{"table": OUT, "ids": []}],
                [{"table": OUT, "ids": [1, 1]}]):
        with pytest.raises(ValueError):
            E.plan(pipeline, bad)


def test_expire_fails_unless_the_deleted_manifest_lists_cover_the_ids(pipeline):
    answers = []

    def spark_sql(text):
        answers.append(text)
        return {"deleted_manifest_lists_count": 1, "deleted_data_files_count": 0}

    code, result = E.expire(pipeline, [{"table": OUT, "ids": [11, 12]}], spark_sql)
    assert code == E.EXIT_ERROR and result[0]["deletedManifestLists"] == 1 and len(answers) == 1
    assert E.expire(pipeline, [{"table": OUT, "ids": [11]}], spark_sql)[0] == E.EXIT_OK
    assert E.expire(pipeline, [], spark_sql) == (E.EXIT_OK, [])


def test_expire_runs_with_the_maintenance_key():
    assert E.KEY_ENV == ("K2_MAINTENANCE_S3_ACCESS_KEY", "K2_MAINTENANCE_S3_SECRET_KEY")
    policy = json.loads((ROOT / "docker/lake/minio/policies/maintenance.json").read_text())
    actions = {a for s in policy["Statement"] for a in s["Action"]}
    assert "s3:DeleteObject" in actions and "s3:PutObject" not in actions


# --- The public-api kind: one page per run, each observation staged at its own fetch time -------
# kraken-instruments as k2gen compiles it (no `format`; fetched_at in the key), spooled by fetch.py's
# own main() over a faked download and the product's real parser, on the synthetic AssetPairs fixture.

KRAKEN = json.loads((ROOT / "platform/k2gen/tests/golden/pipeline/repository/compiled/products/"
                     "market-capture.kraken-instruments/pipeline.json").read_text())
API_PRODUCT = "market-capture.kraken-instruments"
API_LOG, API_CHECKS = "lake.kraken_instruments.landing_files", "lake.kraken_instruments.audit_checks"
PAIRS_A = (ROOT / "domains/market-capture/tests/fixtures/asset-pairs-synthetic.json").read_bytes()
_b = json.loads(PAIRS_A)
_b["result"]["ALPHAUSD"]["tick_size"] = "0.5"
PAIRS_B = json.dumps(_b).encode()
N_PAIRS = len(_b["result"])  # the fixture's pairs, one bronze row each


def api_run(hour):
    return f"kraken_instruments/scheduled__2026-11-28T{hour:02d}:17:00+00:00"


def actx(hour, pipeline=KRAKEN):
    return C.Run(release=RELEASE, product=API_PRODUCT, run_id=api_run(hour), pipeline=pipeline)


def api_lake():
    lake = FakeLake()
    lake.cols = list(KRAKEN["bronze"][0]["key"])  # every bronze_pairs column is in its key
    return lake


@pytest.fixture
def api(tmp_path, monkeypatch):
    """`fetch(body, hour)`: fetch.py's main() for the product's run at that hour, the response
    `body`; its exit code, the spool entry as a public-api run leaves it."""
    release = tmp_path / "releases" / RELEASE
    (release / "compiled/products" / API_PRODUCT).mkdir(parents=True)
    (release / "compiled/products" / API_PRODUCT / "pipeline.json").write_text(json.dumps(KRAKEN))
    (release / "platform/domains/market-capture/parsers").mkdir(parents=True)
    shutil.copy(ROOT / "domains/market-capture/parsers/kraken_asset_pairs.py", release / "platform/domains/market-capture/parsers")
    for var in [n for n in os.environ if n.lower() in FETCH.PROXY_VARS]:
        monkeypatch.delenv(var)  # main() deletes them; restored after the test
    monkeypatch.setattr(FETCH, "RELEASES", tmp_path / "releases")
    monkeypatch.setattr(FETCH, "SPOOL", tmp_path / "spool")
    monkeypatch.setattr(C, "SPOOL", tmp_path / "spool")

    def fetch(body, hour):
        def download(url, allow, cap, out):
            out.write_bytes(body)
            return {"url": url, "finalUrl": url, "sha256": hashlib.sha256(body).hexdigest(), "bytes": len(body),
                    "fetchedAt": f"2026-11-28T{hour:02d}:17:00.000001+00:00", "httpStatus": 200,
                    "address": "93.184.215.14"}
        monkeypatch.setattr(FETCH, "download", download)
        return FETCH.main(["--release", RELEASE, "--product", API_PRODUCT, "--run-id", api_run(hour),
                           "--ds", "2026-11-28"])
    return fetch


def test_a_public_api_page_lands_as_json_and_stages_its_rows_at_its_fetch_time(api):
    assert api(PAIRS_A, 10) == FETCH.EXIT_OK
    record = json.loads((C.SPOOL / api_run(10) / "fetch.json").read_text())
    assert "format" not in KRAKEN["connector"] and "sha256" not in record and "url" not in record  # per page only
    [page] = record["pages"]
    store, lake = Store(), api_lake()
    code, result = C.load(actx(10), store, lake)
    sha, at = hashlib.sha256(PAIRS_A).hexdigest(), datetime.fromisoformat(page["fetchedAt"])
    uri = model.landing_key("market-capture", "kraken-instruments", "2026-11-28", sha, "json")
    assert code == C.EXIT_OK and result["objectKey"] == uri and list(store.objects.values()) == [PAIRS_A]
    [row] = lake.tables[API_LOG]
    assert (row["object_key"], row["url"], row["final_url"], row["http_status"], row["sha256"], row["bytes"],
            row["fetched_at"]) == (uri, page["url"], page["finalUrl"], 200, sha, len(PAIRS_A), at)
    rows = staged(lake)
    assert len(rows) == N_PAIRS and all(r["fetched_at"] == at and r[model.LINEAGE_COLUMN] == sha for r in rows)
    assert C.audit(actx(10), store, lake)[0] == C.EXIT_OK  # parses: fetched_at is the connector's column
    assert [r["check_name"] for r in lake.tables[API_CHECKS]] == C.check_names(KRAKEN["bronze"][0])


@pytest.mark.parametrize("edit,why", [
    (lambda r: r["pages"].append({**r["pages"][0], "page": 2, "raw": "raw.2.json"}), "lists 2 pages"),
    (lambda r: r["pages"].clear(), "lists 0 pages"),
    (lambda r: r.pop("pages"), "lists no pages"),  # an https-file record
    (lambda r: r["pages"][0].update(raw="rows.jsonl"), "not page 1 spooled as raw.1.json"),
])
def test_a_run_that_is_not_one_page_at_raw_1_is_refused_and_nothing_lands(api, capsys, edit, why):
    assert api(PAIRS_A, 10) == FETCH.EXIT_OK
    path = C.SPOOL / api_run(10) / "fetch.json"
    record = json.loads(path.read_text())
    edit(record)
    path.write_text(json.dumps(record))
    store, lake = Store(), api_lake()
    assert C.load(actx(10), store, lake)[0] == C.EXIT_REFUSED
    assert store.puts == [] and lake.tables[API_LOG] == [] and lake.rows == {}
    assert why in capsys.readouterr().err


def test_a_listing_seen_again_after_another_is_a_new_observation_staged_at_its_own_time(api):
    store, lake = Store(), api_lake()
    for hour, body in ((10, PAIRS_A), (11, PAIRS_B), (12, PAIRS_A)):  # A, B, A
        assert api(body, hour) == FETCH.EXIT_OK  # the third A differs from B, the newest earlier fetch
        assert C.load(actx(hour), store, lake)[0] == C.EXIT_OK
        assert C.audit(actx(hour), store, lake)[0] == C.EXIT_OK  # row_count: this fetch's rows, not A's twice over
        lake.refs_["main"] = lake.refs_["audit"]  # published
    a, b = (hashlib.sha256(x).hexdigest() for x in (PAIRS_A, PAIRS_B))
    assert len(store.objects) == 2 and len(store.puts) == 3  # A stored once
    log = lake.tables[API_LOG]
    assert [(r["sha256"], r["fetched_at"].hour) for r in log] == [(a, 10), (b, 11), (a, 12)]
    assert log[0]["object_key"] == log[2]["object_key"]
    published = sorted((r[model.LINEAGE_COLUMN], r["fetched_at"].hour) for r in lake.rows[lake.refs_["main"]])
    assert published == sorted([(a, 10)] * N_PAIRS + [(b, 11)] * N_PAIRS + [(a, 12)] * N_PAIRS)
    _, text, args = [s for s in lake.sql if s[0] == "row_count"][-1]
    assert text.endswith("WHERE `source_file_sha256` = :sha AND `fetched_at` = :fetched_at")
    assert args == {"sha": a, "fetched_at": log[2]["fetched_at"]}
    head = lake.refs_["audit"]
    assert C.load(actx(12), store, lake)[0] == C.EXIT_OK  # a retry after the publish adds nothing
    assert len(log) == 3 and lake.refs_["audit"] == head


def test_an_unchanged_refetch_never_reaches_the_connector(api):
    assert api(PAIRS_A, 10) == FETCH.EXIT_OK
    assert api(PAIRS_A, 11) == FETCH.EXIT_UNCHANGED  # A, A: fetch decides it, against its newest earlier fetch
    assert not (C.SPOOL / api_run(11)).exists()


def test_a_public_api_key_without_fetched_at_lands_but_stages_nothing(api, capsys):
    assert api(PAIRS_A, 10) == FETCH.EXIT_OK
    pipeline = copy.deepcopy(KRAKEN)
    pipeline["bronze"][0]["key"].remove("fetched_at")
    store, lake = Store(), api_lake()
    assert C.load(actx(10, pipeline), store, lake)[0] == C.EXIT_REFUSED
    assert len(store.objects) == 1 and len(lake.tables[API_LOG]) == 1 and lake.rows == {}
    assert "no fetched_at in its key" in capsys.readouterr().err


def test_a_file_seen_again_after_another_stages_nothing_as_before(pipeline, spool):
    """https-file keeps its rule: the same bytes after other bytes (A, B, A) are the same batch,
    its key has no fetched_at, so the third run lands, logs and stages nothing new."""
    store, lake = Store(), FakeLake()
    b = (RAW + b"s-2,2026-11-27T15:00:00Z,2.5\n", [*ROWS, {**ROWS[0], "station_id": "s-2", "value_text": "2.5"}])
    for n, (raw, rows) in enumerate(((RAW, ROWS), b, (RAW, ROWS))):
        run = f"station_readings/r{n}"
        spool(raw=raw, rows=rows, run=run)
        assert C.load(ctx(pipeline, run), store, lake)[0] == C.EXIT_OK
        lake.refs_["main"] = lake.refs_["audit"]  # published
    assert len(store.objects) == 2 and len(lake.tables[LOG]) == 2
    assert [lake.batch[s] for s in sorted(lake.batch)] == ["station_readings/r0", "station_readings/r1"]


# --- The `none` path, pinned (B1-P3) ---------------------------------------------------------
# ECB, the calendars, the currency master (https-file) and kraken-instruments (public-api,
# pagination none) run this every day on live. These pins were taken from connector.py before the
# paged path was added and hold after it: each task's result and printed lines, and every call it
# made to the store and the lake with its arguments (a long one as its length and digest).


class Recorded:
    """`inner` with every method call logged as `<label>.<name>(<args>) -> <result>`."""

    def __init__(self, inner, label, log):
        self._inner, self._label, self._log = inner, label, log

    def __getattr__(self, attr):
        value = getattr(self._inner, attr)
        if not callable(value):
            return value

        def call(*args, **kwargs):
            out = value(*args, **kwargs)
            self._log.append(f"{self._label}.{attr}{_shown([*args, kwargs] if kwargs else list(args))} -> {_shown(out)}")
            return out
        return call


def _shown(value) -> str:
    text = json.dumps(value, sort_keys=True, default=lambda v: v.hex() if isinstance(v, bytes) else str(v))
    return text if len(text) <= 160 else f"<{len(text)} chars, sha256 {hashlib.sha256(text.encode()).hexdigest()[:16]}>"


def none_transcript(pipeline, spool, api, capsys, monkeypatch):
    """https-file: a batch landed, staged and audited, its retry, the same bytes again once
    published, a parse that failed; then public-api, pagination none: A, then B, each landed,
    staged and audited. One line per task, its printed lines, then its calls."""
    monkeypatch.setattr(C, "now", lambda: datetime.fromisoformat("2026-11-28T00:30:00+00:00"))
    out = []
    capsys.readouterr()

    def task(label, f, run, store, lake):
        log = []
        code, result = f(run, Recorded(store, "store", log), Recorded(lake, "lake", log))
        printed = capsys.readouterr()
        out.extend([f"{label}: exit {code} {_shown(result)}", *(f"  out {x}" for x in printed.out.splitlines()),
                    *(f"  err {x}" for x in printed.err.splitlines()), *(f"  {c}" for c in log)])

    store, lake = Store(), FakeLake()
    monkeypatch.setattr(C, "SPOOL", spool().parent.parent)  # the api fixture points it at fetch's spool
    task("file load", C.load, ctx(pipeline), store, lake)
    task("file audit", C.audit, ctx(pipeline), store, lake)
    task("file load again", C.load, ctx(pipeline), store, lake)
    lake.refs_["main"] = lake.refs_["audit"]
    spool(run="station_readings/r2")
    task("file same bytes", C.load, ctx(pipeline, "station_readings/r2"), store, lake)
    spool(raw=RAW + b"s-2,2026-11-27T15:00:00Z,2.5\n", rows=None, run="station_readings/r3")
    task("file parse failed", C.load, ctx(pipeline, "station_readings/r3"), store, lake)
    task("file parse failed audit", C.audit, ctx(pipeline, "station_readings/r3"), store, lake)
    store, lake = Store(), api_lake()
    monkeypatch.setattr(C, "SPOOL", FETCH.SPOOL)
    for hour, body in ((10, PAIRS_A), (11, PAIRS_B)):
        assert api(body, hour) == FETCH.EXIT_OK
        capsys.readouterr()
        task(f"api load {hour}", C.load, actx(hour), store, lake)
        task(f"api audit {hour}", C.audit, actx(hour), store, lake)
        lake.refs_["main"] = lake.refs_["audit"]
    return out


NONE_PINNED = [  # none_transcript() on connector.py as it was before the paged path
    'file load: exit 0 <260 chars, sha256 fcfc584d932d37a1>',
    '  out load: landed s3://k2-landing/sensor-net/station-readings/2026-11-27/d99aff5b624c0017bad288e77622d0075a45ab08f4b9896ce08dfa98e8e31e3d.csv, 59 bytes, parsed True',
    '  out load: 1 rows staged on audit of lake.station_readings.bronze_readings, snapshot 101',
    '  store.put_if_absent<233 chars, sha256 aa3531788d3b3536> -> true',
    '  lake.has_object<172 chars, sha256 4e267d581c8e5565> -> false',
    '  lake.append<995 chars, sha256 210d7240c1f0aa9b> -> null',
    '  lake.refs["lake.station_readings.bronze_readings"] -> {}',
    '  lake.published_rows["lake.station_readings.bronze_readings", "d99aff5b624c0017bad288e77622d0075a45ab08f4b9896ce08dfa98e8e31e3d", null] -> 0',
    '  lake.create_branch["lake.station_readings.bronze_readings"] -> null',
    '  lake.append_rows<540 chars, sha256 2db80cb7ed0cdf5b> -> null',
    '  lake.refs["lake.station_readings.bronze_readings"] -> {"audit": 101}',
    'file audit: exit 3 {"failed": ["value_parses"], "snapshot": 101, "table": "lake.station_readings.bronze_readings"}',
    '  out   pass  parses                   1 rows',
    '  out   pass  non_empty                ',
    '  out   pass  row_count                1 rows on audit, the parser wrote 1',
    '  out   pass  keys_unique              ',
    '  out   pass  in_domain:station_id     ',
    '  out   pass  values_unchanged         ',
    "  out   FAIL  value_parses             not run: no result for it in fetch's audits.json",
    '  out audit: batch station_readings/scheduled__2026-11-27T15:15:00+00:00 at audit snapshot 101: FAILED value_parses; main not moved',
    '  lake.refs["lake.station_readings.bronze_readings"] -> {"audit": 101}',
    '  lake.published["lake.station_readings.bronze_readings", 101] -> false',
    '  lake.batch_of["lake.station_readings.bronze_readings", 101] -> "station_readings/scheduled__2026-11-27T15:15:00+00:00"',
    '  lake.columns["lake.station_readings.bronze_readings"] -> ["station_id", "read_at", "value_text", "region", "operator_note", "source_file_sha256"]',
    '  lake.count<210 chars, sha256 f44d14a137bb0a3f> -> 1',
    '  lake.count<303 chars, sha256 cc30c1ff6debf94f> -> 0',
    '  lake.count<335 chars, sha256 24eb92abde049190> -> 0',
    '  lake.count<514 chars, sha256 ca9ed0b1e66daf87> -> 0',
    '  lake.append<2973 chars, sha256 978ddf1245dc9709> -> null',
    'file load again: exit 0 <237 chars, sha256 442566f1a6ea1ab6>',
    '  out load: already landed s3://k2-landing/sensor-net/station-readings/2026-11-27/d99aff5b624c0017bad288e77622d0075a45ab08f4b9896ce08dfa98e8e31e3d.csv, 59 bytes, parsed True',
    '  out load: batch station_readings/scheduled__2026-11-27T15:15:00+00:00 is on audit already (snapshot 101); nothing staged',
    '  store.put_if_absent<233 chars, sha256 aa3531788d3b3536> -> false',
    '  store.get["sensor-net/station-readings/2026-11-27/d99aff5b624c0017bad288e77622d0075a45ab08f4b9896ce08dfa98e8e31e3d.csv"] -> "73746174696f6e5f69642c726561645f61742c76616c75655f746578740a732d312c323032362d31312d32375431353a30303a30305a2c312e350a"',
    '  lake.has_object<172 chars, sha256 4e267d581c8e5565> -> true',
    '  lake.refs["lake.station_readings.bronze_readings"] -> {"audit": 101}',
    '  lake.published["lake.station_readings.bronze_readings", 101] -> false',
    '  lake.batch_of["lake.station_readings.bronze_readings", 101] -> "station_readings/scheduled__2026-11-27T15:15:00+00:00"',
    'file same bytes: exit 0 <237 chars, sha256 442566f1a6ea1ab6>',
    '  out load: already landed s3://k2-landing/sensor-net/station-readings/2026-11-27/d99aff5b624c0017bad288e77622d0075a45ab08f4b9896ce08dfa98e8e31e3d.csv, 59 bytes, parsed True',
    '  out load: d99aff5b624c0017bad288e77622d0075a45ab08f4b9896ce08dfa98e8e31e3d is published in lake.station_readings.bronze_readings already; nothing staged',
    '  store.put_if_absent<233 chars, sha256 aa3531788d3b3536> -> false',
    '  store.get["sensor-net/station-readings/2026-11-27/d99aff5b624c0017bad288e77622d0075a45ab08f4b9896ce08dfa98e8e31e3d.csv"] -> "73746174696f6e5f69642c726561645f61742c76616c75655f746578740a732d312c323032362d31312d32375431353a30303a30305a2c312e350a"',
    '  lake.has_object<172 chars, sha256 4e267d581c8e5565> -> true',
    '  lake.refs["lake.station_readings.bronze_readings"] -> {"audit": 101, "main": 101}',
    '  lake.published["lake.station_readings.bronze_readings", 101] -> true',
    '  lake.published_rows["lake.station_readings.bronze_readings", "d99aff5b624c0017bad288e77622d0075a45ab08f4b9896ce08dfa98e8e31e3d", null] -> 1',
    'file parse failed: exit 0 <164 chars, sha256 5df121674a6dd906>',
    '  out load: landed s3://k2-landing/sensor-net/station-readings/2026-11-27/702d9dd909e1e13d2d1cf59c99b95822013ca3b697595cffd987a6131b3d702d.csv, 88 bytes, parsed False',
    '  out load: the parse failed, so nothing is staged; the audit fails the batch',
    '  store.put_if_absent<291 chars, sha256 dcdcfdd1a72a32ab> -> true',
    '  lake.has_object<172 chars, sha256 f1397e011284d33a> -> false',
    '  lake.append<860 chars, sha256 2712b609ed1f6deb> -> null',
    'file parse failed audit: exit 3 {"failed": ["parses"], "snapshot": 101, "table": "lake.station_readings.bronze_readings"}',
    '  out   FAIL  parses                   fetch could not parse the file; its bytes are landed',
    '  out audit: batch station_readings/r3 at audit snapshot 101: FAILED parses; main not moved',
    '  lake.refs["lake.station_readings.bronze_readings"] -> {"audit": 101, "main": 101}',
    '  lake.published["lake.station_readings.bronze_readings", 101] -> true',
    '  lake.append<599 chars, sha256 5433657c15e6c7b4> -> null',
    'api load 10: exit 0 <268 chars, sha256 22f2008f7eb2a585>',
    '  out load: landed s3://k2-landing/market-capture/kraken-instruments/2026-11-28/3d9a0001f455adf6c3762131b45a714f7c104b086e9544a62d32c35c13e70a2a.json, 2728 bytes, parsed True',
    '  out load: 4 rows staged on audit of lake.kraken_instruments.bronze_pairs, snapshot 101',
    '  store.put_if_absent<5578 chars, sha256 c44713066f61db98> -> true',
    '  lake.has_object<211 chars, sha256 0862bd13dfd7097f> -> false',
    '  lake.append<1002 chars, sha256 a26c9a064a1ee92b> -> null',
    '  lake.refs["lake.kraken_instruments.bronze_pairs"] -> {}',
    '  lake.published_rows["lake.kraken_instruments.bronze_pairs", "3d9a0001f455adf6c3762131b45a714f7c104b086e9544a62d32c35c13e70a2a", "2026-11-28 10:17:00.000001+00:00"] -> 0',
    '  lake.create_branch["lake.kraken_instruments.bronze_pairs"] -> null',
    '  lake.append_rows<1324 chars, sha256 b79dd5e37d858bc7> -> null',
    '  lake.refs["lake.kraken_instruments.bronze_pairs"] -> {"audit": 101}',
    'api audit 10: exit 0 {"failed": [], "snapshot": 101, "table": "lake.kraken_instruments.bronze_pairs"}',
    '  out   pass  parses                   4 rows',
    '  out   pass  non_empty                ',
    '  out   pass  row_count                4 rows on audit, the parser wrote 4',
    '  out   pass  keys_unique              ',
    '  out audit: batch kraken_instruments/scheduled__2026-11-28T10:17:00+00:00 at audit snapshot 101: passed',
    '  lake.refs["lake.kraken_instruments.bronze_pairs"] -> {"audit": 101}',
    '  lake.published["lake.kraken_instruments.bronze_pairs", 101] -> false',
    '  lake.batch_of["lake.kraken_instruments.bronze_pairs", 101] -> "kraken_instruments/scheduled__2026-11-28T10:17:00+00:00"',
    '  lake.columns["lake.kraken_instruments.bronze_pairs"] -> ["pair_code", "ws_name", "base", "quote", "tick_size", "pair_decimals", "lot_decimals", "order_min", "status", "fetched_at", "source_file_sha256"]',
    '  lake.count<290 chars, sha256 9b83f0ac279f55dd> -> 4',
    '  lake.count<482 chars, sha256 aa35952d66fb19c8> -> 0',
    '  lake.append<1832 chars, sha256 f44a3fc5dc782199> -> null',
    'api load 11: exit 0 <267 chars, sha256 dbf31e2e52fdf76d>',
    '  out load: landed s3://k2-landing/market-capture/kraken-instruments/2026-11-28/1d896322826dbdcd877319a0b7f799b398391060bd3224facef866d36401cc0b.json, 2137 bytes, parsed True',
    '  out load: 4 rows staged on audit of lake.kraken_instruments.bronze_pairs, snapshot 102',
    '  store.put_if_absent<4396 chars, sha256 a9fe452fe2a01a2a> -> true',
    '  lake.has_object<211 chars, sha256 2a0d22651ee1656d> -> false',
    '  lake.append<1002 chars, sha256 2e48af3d4ae013a1> -> null',
    '  lake.refs["lake.kraken_instruments.bronze_pairs"] -> {"audit": 101, "main": 101}',
    '  lake.published["lake.kraken_instruments.bronze_pairs", 101] -> true',
    '  lake.published_rows["lake.kraken_instruments.bronze_pairs", "1d896322826dbdcd877319a0b7f799b398391060bd3224facef866d36401cc0b", "2026-11-28 11:17:00.000001+00:00"] -> 0',
    '  lake.append_rows<1324 chars, sha256 6ee4f260b835e136> -> null',
    '  lake.refs["lake.kraken_instruments.bronze_pairs"] -> {"audit": 102, "main": 101}',
    'api audit 11: exit 0 {"failed": [], "snapshot": 102, "table": "lake.kraken_instruments.bronze_pairs"}',
    '  out   pass  parses                   4 rows',
    '  out   pass  non_empty                ',
    '  out   pass  row_count                4 rows on audit, the parser wrote 4',
    '  out   pass  keys_unique              ',
    '  out audit: batch kraken_instruments/scheduled__2026-11-28T11:17:00+00:00 at audit snapshot 102: passed',
    '  lake.refs["lake.kraken_instruments.bronze_pairs"] -> {"audit": 102, "main": 101}',
    '  lake.published["lake.kraken_instruments.bronze_pairs", 102] -> false',
    '  lake.batch_of["lake.kraken_instruments.bronze_pairs", 102] -> "kraken_instruments/scheduled__2026-11-28T11:17:00+00:00"',
    '  lake.columns["lake.kraken_instruments.bronze_pairs"] -> ["pair_code", "ws_name", "base", "quote", "tick_size", "pair_decimals", "lot_decimals", "order_min", "status", "fetched_at", "source_file_sha256"]',
    '  lake.count<290 chars, sha256 aaf52e3b20cb8c7d> -> 4',
    '  lake.count<482 chars, sha256 9b600eec524bb56f> -> 0',
    '  lake.append<1832 chars, sha256 a79da365176397bd> -> null',
]


def test_the_none_path_is_pinned_call_for_call(pipeline, spool, api, capsys, monkeypatch):
    assert none_transcript(pipeline, spool, api, capsys, monkeypatch) == NONE_PINNED


# --- The public-api kind, pagination page: each page its own file (B1-P3, I-10's note) -------
# A synthetic paged product (an array page, records at /1, as the World Bank's), spooled by
# fetch.py's own main() over a faked download, then landed, staged and audited.

PAGED = copy.deepcopy(KRAKEN)
PAGED["connector"] = {"kind": "public-api", "url": "https://api.example.org/v2/indicator", "allowHosts": ["api.example.org"],
                      "params": {"format": "json"}, "pagination": "page", "maxPages": 5, "minIntervalS": 0,
                      "records": "/1", "parser": "pages"}
PAGED["bronze"][0].update(key=["id", "fetched_at", model.LINEAGE_COLUMN], values=[], patterns={}, audits=[])
PAGED_PARSER = ("import json\ndef parse(data):\n    page = json.loads(data)\n"
                "    return [{'id': r} for r in (page[1] if len(page) > 1 and page[1] else [])]\n")


def body(n, ids):
    return json.dumps([{"page": n, "pages": 2}, ids]).encode()


class PagedLake(FakeLake):
    """FakeLake with append_pages, one commit of every page's rows, and a row_count that counts a
    page batch's rows by its pages' (sha256, fetched_at) pairs, as pages_sql selects them."""

    def __init__(self):
        super().__init__()
        self.cols = list(PAGED["bronze"][0]["key"])
        self.commits = 0

    def append_pages(self, table, pages, props):
        rows = [{**json.loads(line), model.LINEAGE_COLUMN: sha, "fetched_at": at} for lines, sha, at in pages for line in lines]
        audit = self.refs_.get("audit")
        self.refs_["audit"] = self._commit(self.rows.get(audit, []), rows, props["k2.batch-id"], audit)
        self.commits += 1

    def append_rows(self, table, lines, sha, props, fetched_at=None):
        super().append_rows(table, lines, sha, props, fetched_at)
        self.commits += 1

    def count(self, check, text, args):
        if check == "row_count" and "sha0" in args:
            self.sql.append((check, text, args))
            pairs = {(args[f"sha{i}"], args[f"fetched_at{i}"]) for i in range(len(args) // 2)}
            snapshot = int(re.search(r"VERSION AS OF (\d+) ", text)[1])
            return sum((r[model.LINEAGE_COLUMN], r.get("fetched_at")) in pairs for r in self.rows[snapshot])
        return super().count(check, text, args)


@pytest.fixture
def paged(tmp_path, monkeypatch):
    """`fetch(pages, hour, parser)`: fetch.py's main() for a run of PAGED at that hour, `pages`
    {n: body} served for page=n, each page's fetchedAt a second after the last; its exit code."""
    release = tmp_path / "releases" / RELEASE
    (release / "compiled/products" / API_PRODUCT).mkdir(parents=True)
    (release / "compiled/products" / API_PRODUCT / "pipeline.json").write_text(json.dumps(PAGED))
    parsers = release / "platform/domains/market-capture/parsers"
    parsers.mkdir(parents=True)
    for var in [n for n in os.environ if n.lower() in FETCH.PROXY_VARS]:
        monkeypatch.delenv(var)
    monkeypatch.setattr(FETCH, "RELEASES", tmp_path / "releases")
    monkeypatch.setattr(FETCH, "SPOOL", tmp_path / "spool")
    monkeypatch.setattr(C, "SPOOL", tmp_path / "spool")
    monkeypatch.setattr(FETCH, "sleep", lambda s: None)

    def fetch(pages, hour, parser=PAGED_PARSER):
        (parsers / "pages.py").write_text(parser)
        second = iter(range(60))

        def download(url, allow, cap, out):
            data = pages[int(url.rsplit("page=", 1)[1])]
            out.write_bytes(data)
            return {"url": url, "finalUrl": url, "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data),
                    "fetchedAt": f"2026-11-28T{hour:02d}:17:{next(second):02d}.000001+00:00", "httpStatus": 200,
                    "address": "93.184.215.14"}
        monkeypatch.setattr(FETCH, "download", download)
        return FETCH.main(["--release", RELEASE, "--product", API_PRODUCT, "--run-id", api_run(hour), "--ds", "2026-11-28"])
    return fetch


def pctx(hour, pipeline=PAGED):
    return C.Run(release=RELEASE, product=API_PRODUCT, run_id=api_run(hour), pipeline=pipeline)


PAGES = {1: body(1, ["A", "B"]), 2: body(2, ["C"]), 3: body(3, [])}  # page 3 the stop page


def test_each_data_page_lands_as_its_own_file_and_its_rows_stage_at_its_own_sha_and_time(paged, capsys):
    assert paged(PAGES, 10) == FETCH.EXIT_OK
    listed = json.loads((C.SPOOL / api_run(10) / "fetch.json").read_text())["pages"]
    store, lake = Store(), PagedLake()
    code, result = C.load(pctx(10), store, lake)
    sha = {n: hashlib.sha256(PAGES[n]).hexdigest() for n in PAGES}
    at = {p["page"]: datetime.fromisoformat(p["fetchedAt"]) for p in listed}
    keys = {n: model.landing_key("market-capture", "kraken-instruments", "2026-11-28", sha[n], "json") for n in (1, 2)}
    assert code == C.EXIT_OK and (result["pages"], result["stopPage"], result["rows"]) == ([1, 2], 3, 3)
    assert store.objects == {k.removeprefix("s3://k2-landing/"): PAGES[n] for n, k in keys.items()}  # the stop page: not
    assert [(r["object_key"], r["sha256"], r["fetched_at"], r["parsed"]) for r in lake.tables[API_LOG]] == [
        (keys[1], sha[1], at[1], True), (keys[2], sha[2], at[2], True)]
    assert sorted((r["id"], r[model.LINEAGE_COLUMN], r["fetched_at"]) for r in staged(lake)) == [
        ("A", sha[1], at[1]), ("B", sha[1], at[1]), ("C", sha[2], at[2])]
    assert lake.commits == 1  # one commit: a killed load stages all of the batch or none of it
    assert "the walk ended at page 3, which holds no records and is not landed" in capsys.readouterr().out
    assert C.audit(pctx(10), store, lake)[0] == C.EXIT_OK
    [(_, text, args)] = [s for s in lake.sql if s[0] == "row_count"]
    assert text.endswith("WHERE ((`source_file_sha256` = :sha0 AND `fetched_at` = :fetched_at0) OR "
                         "(`source_file_sha256` = :sha1 AND `fetched_at` = :fetched_at1))")
    assert args == {"sha0": sha[1], "fetched_at0": at[1], "sha1": sha[2], "fetched_at1": at[2]}
    assert [r["check_name"] for r in lake.tables[API_CHECKS]] == C.check_names(PAGED["bronze"][0])


def test_a_rerun_lands_only_the_pages_that_changed_and_an_unchanged_one_lands_nothing(paged):
    store, lake = Store(), PagedLake()
    assert paged(PAGES, 10) == FETCH.EXIT_OK
    assert C.load(pctx(10), store, lake)[0] == C.EXIT_OK and C.audit(pctx(10), store, lake)[0] == C.EXIT_OK
    lake.refs_["main"] = lake.refs_["audit"]  # published
    assert paged(PAGES, 11) == FETCH.EXIT_UNCHANGED  # every page as before: fetch decides it, nothing spooled
    assert not (C.SPOOL / api_run(11)).exists()
    changed = {**PAGES, 2: body(2, ["C", "D"])}
    assert paged(changed, 12) == FETCH.EXIT_OK
    code, result = C.load(pctx(12), store, lake)
    assert code == C.EXIT_OK and result["pages"] == [2] and len(store.objects) == 3 and len(lake.tables[API_LOG]) == 3
    new = [r for r in staged(lake) if r["fetched_at"].hour == 12]
    assert sorted(r["id"] for r in new) == ["C", "D"] and {r[model.LINEAGE_COLUMN] for r in new} == {
        hashlib.sha256(changed[2]).hexdigest()}
    assert C.audit(pctx(12), store, lake)[0] == C.EXIT_OK  # row_count: page 2's rows of this run alone


def test_a_page_runs_retry_stages_nothing_twice_and_after_its_publish_nothing_again(paged, capsys):
    store, lake = Store(), PagedLake()
    assert paged(PAGES, 10) == FETCH.EXIT_OK
    C.load(pctx(10), store, lake)
    head = lake.refs_["audit"]
    assert C.load(pctx(10), store, lake)[0] == C.EXIT_OK and lake.refs_["audit"] == head  # a retry
    lake.refs_["main"] = head
    assert C.load(pctx(10), store, lake)[0] == C.EXIT_OK and lake.refs_["audit"] == head and lake.commits == 1
    assert "is published in" in capsys.readouterr().out
    assert len(lake.tables[API_LOG]) == 2  # each page logged once


def test_a_page_run_whose_parse_failed_lands_its_pages_and_stages_nothing(paged):
    assert paged(PAGES, 10, parser="def parse(data):\n    raise ValueError('bad page')\n") == FETCH.EXIT_PARSE_FAILED
    store, lake = Store(), PagedLake()
    code, result = C.load(pctx(10), store, lake)
    assert code == C.EXIT_OK and len(store.objects) == 2 and [r["parsed"] for r in lake.tables[API_LOG]] == [False, False]
    assert lake.rows == {} and C.audit(pctx(10), store, lake)[0] == C.EXIT_FAILED


def test_a_stop_page_that_holds_rows_is_refused_and_nothing_lands(paged, capsys):
    parser = PAGED_PARSER + "_parse = parse\ndef parse(data):\n    return _parse(data) or [{'id': 'none here'}]\n"
    assert paged(PAGES, 10, parser=parser) == FETCH.EXIT_OK
    store, lake = Store(), PagedLake()
    assert C.load(pctx(10), store, lake)[0] == C.EXIT_REFUSED
    assert store.puts == [] and lake.tables[API_LOG] == [] and "the stop page, page 3, holds rows" in capsys.readouterr().err


def test_a_page_run_with_no_fetched_at_in_its_key_lands_but_stages_nothing(paged, capsys):
    assert paged(PAGES, 10) == FETCH.EXIT_OK
    pipeline = copy.deepcopy(PAGED)
    pipeline["bronze"][0]["key"].remove("fetched_at")
    store, lake = Store(), PagedLake()
    assert C.load(pctx(10, pipeline), store, lake)[0] == C.EXIT_REFUSED
    assert len(store.objects) == 2 and lake.rows == {} and "no fetched_at in its key" in capsys.readouterr().err


def test_a_page_batchs_checks_bind_every_page_and_values_unchanged_looks_outside_it():
    at = datetime.fromisoformat("2026-11-28T10:17:00+00:00")
    bronze = {**PAGED["bronze"][0], "values": ["value"], "patterns": {"id": "[A-Z]"}}
    pages = [("a" * 64, at), ("b" * 64, at)]
    found = {c: (sql, args) for c, sql, args, _ in C.check_sql(bronze, 7, "ignored", 3, at, pages)}
    scope = ("((`source_file_sha256` = :sha0 AND `fetched_at` = :fetched_at0) OR "
             "(`source_file_sha256` = :sha1 AND `fetched_at` = :fetched_at1))")
    assert all(scope in sql for c, (sql, _) in found.items() if c != "values_unchanged")
    assert set(found) == {"row_count", "keys_unique", "in_domain:id", "values_unchanged"}
    assert not any("a" * 64 in sql for sql, _ in found.values())  # values bound, never spliced
    sql, args = found["values_unchanged"]
    assert "WHERE ((b.`source_file_sha256` = :sha0 AND b.`fetched_at` = :fetched_at0) OR" in sql
    assert "AND NOT ((o.`source_file_sha256` = :sha0 AND o.`fetched_at` = :fetched_at0) OR" in sql
    assert args == {"sha0": "a" * 64, "fetched_at0": at, "sha1": "b" * 64, "fetched_at1": at}
    assert C.pages_sql([]) == ("false", {})  # a batch of no page selects nothing
