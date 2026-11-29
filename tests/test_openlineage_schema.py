"""OpenLineage's 2-0-2 spec schema, vendored as contracts/schema/openlineage-2-0-2.json (B1-L10):
spec/OpenLineage.json of https://github.com/OpenLineage/OpenLineage at tag 1.55.0 (commit
5ec09f180d0857327a58b85531b7447d069abf07), byte for byte, under the Apache License 2.0 (NOTICE).
Its $id is the schemaURL the Airflow provider's and dbt-ol's clients put on every event they emit.
The name has no .schema.json, so k2gen's schema registry (platform/k2gen/k2gen/model.py) never
loads it.

Every $ref in it is internal, so it validates with no network. A facet is checked as the spec's
BaseFacet (`_producer` and `_schemaURL`); each facet's own schema is a separate document, not
vendored.

The events are hand-written in the shapes the two producers emit, never captured. Each valid one
passes; each invalid one is a valid one with one defect, and fails with that defect as its only
error, so a schema that stops checking it fails here. Validation runs in a subprocess under
k2gen's jsonschema and referencing pins (platform/k2gen/uv.lock), so test-python's dependency line
stays as it is, as in tests/test_frozen_interfaces.py.
"""

import copy
import hashlib
import json
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCHEMA = ROOT / "contracts/schema/openlineage-2-0-2.json"
SHA256 = "69f68bee00b9beac88a87059c0102410e7bb05f3f43c46d02a0409831eceb0d2"
ID = "https://openlineage.io/spec/2-0-2/OpenLineage.json"
PINS = ("jsonschema==4.26.0", "referencing==0.37.0")

# Prints, per event on stdin, whether the whole document (its oneOf of the three event kinds)
# accepts it, and its errors as a RunEvent: [JSON path, keyword, message] of each leaf error.
# Formats are asserted: uuid by jsonschema itself, date-time here, since jsonschema checks it only
# with rfc3339-validator installed.
# ponytail: uri is unchecked (jsonschema needs rfc3987 for it); a producer and a schemaURL are
# constants of the emitting package, never a value of the data.
VALIDATE = r"""
import json, re, sys
from datetime import datetime
import jsonschema
from referencing import Registry, Resource

doc = json.load(open(sys.argv[1]))
checker = jsonschema.FormatChecker()

@checker.checks("date-time", raises=ValueError)
def date_time(s):  # RFC 3339's shape, an offset required; fromisoformat refuses a day that is not
    return bool(re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d+)?(Z|[+-]\d\d:\d\d)", s)) and bool(datetime.fromisoformat(s))

whole = jsonschema.Draft202012Validator(doc, format_checker=checker)
run_event = jsonschema.Draft202012Validator({"$ref": doc["$id"] + "#/$defs/RunEvent"},
                                            registry=Registry().with_resource(doc["$id"], Resource.from_contents(doc)),
                                            format_checker=checker)

def leaves(errors):
    for e in errors:
        yield from (leaves(e.context) if e.context else [e])

print(json.dumps([{"whole": whole.is_valid(ev),
                   "errors": sorted([e.json_path, e.validator, e.message] for e in leaves(run_event.iter_errors(ev)))}
                  for ev in json.load(sys.stdin)]))
"""

AIRFLOW = "https://github.com/apache/airflow/tree/providers-openlineage/2.20.1"
DBT = "https://github.com/OpenLineage/OpenLineage/tree/1.55.0/integration/dbt"
TRINO = "trino://trino:8443"  # dataset naming as dbt-ol gives it for the Trino profile


def facet(producer: str, name: str, version: str, **fields: object) -> dict:
    return {"_producer": producer,
            "_schemaURL": f"https://openlineage.io/spec/facets/{version}/{name}.json#/$defs/{name}", **fields}


def event(producer: str, event_type: str | None, run_id: str, job_name: str, run_facets: dict | None = None,
          job_facets: dict | None = None, **rest: object) -> dict:
    out = {"eventTime": "2026-11-30T01:02:03.456789+00:00", "producer": producer, "schemaURL": f"{ID}#/$defs/RunEvent",
           "run": {"runId": run_id} | ({"facets": run_facets} if run_facets else {}),
           "job": {"namespace": "k2", "name": job_name} | ({"facets": job_facets} if job_facets else {})}
    return out | ({"eventType": event_type} if event_type else {}) | rest


PARENT = facet(AIRFLOW, "ParentRunFacet", "1-2-0",
               run={"runId": "01937a4e-0000-7000-8000-000000000001"},
               job={"namespace": "k2", "name": "fixture_product.build"},
               root={"run": {"runId": "01937a4e-0000-7000-8000-000000000000"},
                     "job": {"namespace": "k2", "name": "fixture_product"}})
TASK_START = event(AIRFLOW, "START", "01937a4e-0000-7000-8000-000000000002", "fixture_product.land")
TASK_COMPLETE = event(
    AIRFLOW, "COMPLETE", "01937a4e-0000-7000-8000-000000000002", "fixture_product.land",
    inputs=[], outputs=[{"namespace": TRINO, "name": "lake.fixture_domain.bronze_rows",
                         "facets": {"schema": facet(AIRFLOW, "SchemaDatasetFacet", "1-2-0",
                                                    fields=[{"name": "payload", "type": "varchar"}])}}])
MODEL_COMPLETE = event(
    DBT, "COMPLETE", "01937a4e-0000-7000-8000-000000000003", "fixture_domain.silver.rows.build.run",
    run_facets={"parent": PARENT},
    job_facets={"sql": facet(DBT, "SQLJobFacet", "1-1-0", query="select 1 as n", dialect="trino"),
                "jobType": facet(DBT, "JobTypeJobFacet", "2-0-4", processingType="BATCH", integration="DBT",
                                 jobType="MODEL")},
    eventTime="2026-11-30T01:02:04Z",
    inputs=[{"namespace": TRINO, "name": "fixture_domain.staging.rows", "inputFacets": {}}],
    outputs=[{"namespace": TRINO, "name": "fixture_domain.silver.rows", "outputFacets": {}}])
BUILD_FAIL = event(
    DBT, "FAIL", "01937a4e-0000-7000-8000-000000000004", "dbt-run-k2",
    run_facets={"parent": PARENT,
                "errorMessage": facet(DBT, "ErrorMessageRunFacet", "1-0-1", message="dbt exited 1",
                                      programmingLanguage="python")})
MINIMAL = event(DBT, None, "01937a4e-0000-7000-8000-000000000005", "fixture_product.land")  # eventType is optional

VALID = {"airflow task start": TASK_START, "airflow task complete": TASK_COMPLETE,
         "dbt model complete": MODEL_COMPLETE, "dbt build fail": BUILD_FAIL, "required fields only": MINIMAL}


def broken(base: dict, change) -> dict:
    out = copy.deepcopy(base)
    change(out)
    return out


# name: (event, (JSON path, keyword, a part of the message)), the event's one and only error.
INVALID = {
    "no eventTime": (broken(TASK_START, lambda e: e.pop("eventTime")), ("$", "required", "'eventTime'")),
    "eventTime with no offset": (broken(TASK_START, lambda e: e.update(eventTime="2026-11-30T01:02:03")),
                                 ("$.eventTime", "format", "date-time")),
    "eventTime on no real day": (broken(TASK_START, lambda e: e.update(eventTime="2026-02-30T01:02:03Z")),
                                 ("$.eventTime", "format", "date-time")),
    "no producer": (broken(TASK_START, lambda e: e.pop("producer")), ("$", "required", "'producer'")),
    "no schemaURL": (broken(TASK_START, lambda e: e.pop("schemaURL")), ("$", "required", "'schemaURL'")),
    "an eventType the spec lacks": (broken(TASK_START, lambda e: e.update(eventType="SUCCESS")),
                                    ("$.eventType", "enum", "'SUCCESS'")),
    "a runId that is no UUID": (broken(TASK_START, lambda e: e["run"].update(runId="manual__2026-11-30")),
                                ("$.run.runId", "format", "uuid")),
    "no runId": (broken(TASK_START, lambda e: e["run"].pop("runId")), ("$.run", "required", "'runId'")),
    "no job name": (broken(TASK_START, lambda e: e["job"].pop("name")), ("$.job", "required", "'name'")),
    "no job namespace": (broken(TASK_START, lambda e: e["job"].pop("namespace")),
                         ("$.job", "required", "'namespace'")),
    "a run facet with no _producer": (broken(BUILD_FAIL, lambda e: e["run"]["facets"]["parent"].pop("_producer")),
                                      ("$.run.facets.parent", "required", "'_producer'")),
    "a job facet with no _schemaURL": (broken(MODEL_COMPLETE, lambda e: e["job"]["facets"]["sql"].pop("_schemaURL")),
                                       ("$.job.facets.sql", "required", "'_schemaURL'")),
    "a dataset facet with no _producer": (
        broken(TASK_COMPLETE, lambda e: e["outputs"][0]["facets"]["schema"].pop("_producer")),
        ("$.outputs[0].facets.schema", "required", "'_producer'")),
    "an output with no name": (broken(MODEL_COMPLETE, lambda e: e["outputs"][0].pop("name")),
                               ("$.outputs[0]", "required", "'name'")),
    "inputs that are no array": (broken(MODEL_COMPLETE, lambda e: e.update(inputs={})),
                                 ("$.inputs", "type", "'array'")),
}


@pytest.fixture(scope="module")
def results() -> dict[str, dict]:
    names = [*VALID, *INVALID]
    events = [*VALID.values(), *(ev for ev, _ in INVALID.values())]
    out = subprocess.run(["uv", "run", "--no-project", "-q", *(a for p in PINS for a in ("--with", p)),
                          "python", "-I", "-c", VALIDATE, str(SCHEMA)],
                         input=json.dumps(events), cwd=ROOT, capture_output=True, text=True)
    assert out.returncode == 0, out.stdout + out.stderr
    return dict(zip(names, json.loads(out.stdout), strict=True))


def test_the_file_is_the_spec_unmodified_and_needs_no_network():
    assert hashlib.sha256(SCHEMA.read_bytes()).hexdigest() == SHA256
    doc = json.loads(SCHEMA.read_text())
    assert doc["$id"] == ID and doc["$schema"] == "https://json-schema.org/draft/2020-12/schema"
    assert not SCHEMA.name.endswith(".schema.json")  # k2gen's registry globs *.schema.json

    def refs(node):
        if isinstance(node, dict):
            yield from ([node["$ref"]] if "$ref" in node else [])
            for v in node.values():
                yield from refs(v)
        elif isinstance(node, list):
            for v in node:
                yield from refs(v)

    found = set(refs(doc))
    assert found and all(r.startswith("#/$defs/") for r in found), sorted(found)


@pytest.mark.parametrize("name", VALID)
def test_a_valid_event_passes(results, name):
    assert results[name] == {"whole": True, "errors": []}


@pytest.mark.parametrize("name", INVALID)
def test_an_invalid_event_fails_for_its_reason(results, name):
    path, keyword, part = INVALID[name][1]
    got = results[name]
    assert got["whole"] is False
    assert [(p, k) for p, k, _ in got["errors"]] == [(path, keyword)], got["errors"]
    assert part in got["errors"][0][2], got["errors"]
