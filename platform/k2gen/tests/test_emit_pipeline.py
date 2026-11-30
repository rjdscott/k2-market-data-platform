"""emit/pipeline.py (S16): pipelines, the DAG list and the one-shots, for the good fixture set and
the repository's products.

Goldens: `golden/pipeline/<release path>` for the good set; `golden/pipeline/repository/<release
path>` for each real product under contracts/ with a schedule, compared while that product exists;
`golden/pipeline/kafka-json-fixture/<release path>` for the JSON Kafka fixture product (I-3) laid
into the repository's set. Regenerate all three, then review the diff as code:

    cd platform/k2gen && uv run --locked python tests/test_emit_pipeline.py [<repository root>]
"""

import dataclasses
import hashlib
import json
import sys
from fnmatch import fnmatchcase
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml
from test_checks_connectors import FEED, FEED_ID, LIST_ID, connector, edited, kinds, run

from k2gen import model, release
from k2gen.emit import pipeline
from k2gen.model import DocumentError, DocumentSet, Model

GOOD = Path(__file__).parent / "fixtures" / "v2" / "good"
GOLDEN = Path(__file__).parent / "golden" / "pipeline"
REPOSITORY = GOLDEN / "repository"
# Made-up local builds, `<name>:<image id 12>` (manifest.schema.json#/$defs/imageRef).
IMAGES = {"tools": "tools:0a1b2c3d4e5f", "dbt-runner": "dbt-runner:5a6b7c8d9e0f", "fetch": "fetch:4008294739ab"}
STATION = "contracts/sensor-net/station-readings"
STATION_ID, DAILY_ID = "sensor-net.station-readings", "ops-insight.daily-load"
# The JSON Kafka fixture (I-3): a directory scripts/verify/kafka-path.sh's group j copies too.
JSON_FIXTURE = Path(__file__).parent / "fixtures" / "kafka-json-fixture"
JSON_GOLDEN = GOLDEN / "kafka-json-fixture"
JSON_ID, JSON_DIR = "market-capture.kafka-json-fixture", "contracts/market-capture/kafka-json-fixture"
JSON_PRODUCT, JSON_BRONZE = f"{JSON_DIR}/product.odps.yaml", f"{JSON_DIR}/bronze_events.odcs.yaml"


def good() -> dict[str, bytes]:
    return {p.relative_to(GOOD).as_posix(): p.read_bytes() for p in sorted(GOOD.rglob("*")) if p.is_file()}


def repository(root: Path = model.REPO) -> dict[str, bytes]:
    """The files under model.DOCUMENT_ROOTS at `root`, as a tag's document set holds them."""
    documents = {}
    for name in model.DOCUMENT_ROOTS:
        base = root / name
        paths = sorted(base.rglob("*")) if name.endswith("/") else [base]
        documents |= {p.relative_to(root).as_posix(): p.read_bytes() for p in paths if p.is_file()}
    return documents


def json_set(root: Path = model.REPO) -> dict[str, bytes]:
    """The repository's documents with the JSON fixture laid in as kafka-path.sh lays the Avro one
    into its scratch clone: the directory under contracts/market-capture/, its rows appended to the
    expectations, its own topic declared under market-capture."""
    documents = repository(root)
    for f in sorted((JSON_FIXTURE / "kafka-json-fixture").iterdir()):
        documents[f"{JSON_DIR}/{f.name}"] = f.read_bytes()
    documents[model.EXPECTATIONS] += (JSON_FIXTURE / "expectations.yaml").read_bytes()
    (topic,) = [c["value"]["topic"] for c in yaml.safe_load(documents[JSON_PRODUCT])["customProperties"] if c["property"] == "connector"]
    domains = model.parse(model.DOMAINS, documents[model.DOMAINS])
    domains["domains"]["market-capture"]["topics"].append(topic)
    documents[model.DOMAINS] = yaml.safe_dump(domains, sort_keys=False).encode()
    return documents


def loaded(documents: dict[str, bytes], images: dict[str, str] = IMAGES) -> Model:
    provenance = model.Provenance("git", "v3.0.0-alpha.3-rc.1", "0" * 40, "Example Owner <owner@example.org>",
                                  "2026-01-01T00:00:00Z", model.set_sha256(documents), ())
    return model.load(DocumentSet(documents, provenance), images)


def goldens(root: Path) -> dict[str, str]:
    return {p.relative_to(root).as_posix(): p.read_text() for p in sorted((root / "compiled").rglob("*")) if p.is_file()}


def product(m: Model, pid: str) -> model.Product:
    (p,) = [p for p in m.products if p.id == pid]
    return p


def replaced(m: Model, pid: str, **changes: Any) -> Model:
    """The model with one product's fields changed."""
    return dataclasses.replace(m, products=tuple(dataclasses.replace(p, **changes) if p.id == pid else p for p in m.products))


def kind(path: str) -> str:
    """The schema of an emitted path, by the compiler's own table."""
    (found,) = [k for pattern, k in release.EMITTED_SCHEMAS.items() if fnmatchcase(path, pattern)]
    return found


def test_the_good_set_compiles_to_its_goldens() -> None:
    assert pipeline.emit(loaded(good())) == goldens(GOLDEN)


def test_each_repository_product_compiles_to_its_golden(capsys: pytest.CaptureFixture[str]) -> None:
    emitted = pipeline.emit(loaded(repository()))
    pipelines = {p for p in emitted if fnmatchcase(p, model.pipeline_path("*"))}
    if not pipelines:
        pytest.skip("contracts/ holds no v2 product with a schedule")
    kept = goldens(REPOSITORY)
    assert pipelines <= kept.keys(), "a new scheduled product: regenerate its golden and review it"
    assert {p: emitted[p] for p in pipelines} == {p: kept[p] for p in pipelines}
    # each DAG pinned on its own: the list grows with every product
    golden_dags = {d["dagId"]: d for d in json.loads(kept[model.DAGS])["dags"]}
    for dag in json.loads(emitted[model.DAGS])["dags"]:
        assert dag == golden_dags[dag["dagId"]]
    if "market-analytics.hot-gold" in {p.id for p in loaded(repository()).products}:
        assert "NO PIPELINE market-analytics.hot-gold: it has no schedule" in capsys.readouterr().err


@pytest.mark.parametrize("documents", [good(), repository()], ids=["good", "repository"])
def test_every_emitted_file_validates_against_its_frozen_schema(documents: dict[str, bytes]) -> None:
    emitted = pipeline.emit(loaded(documents))
    assert {model.DAGS, model.ONESHOTS} <= emitted.keys()
    for path, text in emitted.items():
        assert model.schema_errors(kind(path), json.loads(text)) == [], path


def test_the_output_is_deterministic() -> None:
    documents = good()
    first = pipeline.emit(loaded(documents))
    m = loaded(dict(reversed(documents.items())), dict(reversed(IMAGES.items())))
    assert pipeline.emit(dataclasses.replace(m, products=m.products[::-1])) == first


def test_the_seed_built_canary_has_a_build_and_no_fetch_or_landing() -> None:
    """A dbt-only product (the canary builds from its seed) has a pipeline the schema takes: no
    connector, landing or bronze, and a DAG without fetch, load, audit or publish."""
    m = loaded(repository())
    if "governance.access-canary" not in {p.id for p in m.products}:
        pytest.skip("the access canary is not in contracts/")
    emitted = pipeline.emit(m)
    doc = json.loads(emitted[model.pipeline_path("governance.access-canary")])
    assert not {"connector", "landing", "bronze"} & doc.keys() and doc["inputs"] == []
    assert doc["build"]["outputs"] == [model.build_relation("governance", "access-canary", "events")]
    (dag,) = [d for d in json.loads(emitted[model.DAGS])["dags"] if d["product"] == "governance.access-canary"]
    assert dag["tasks"] == ["resolve", "build", "expire", "record", "maintain"]


def test_quality_results_alone_expires_the_run_records_and_hourly() -> None:
    """The run records grew one snapshot per row, never expired, until Lakekeeper met its memory
    limit (2026-11-29): one product of their domain, run every hour, lists them as `platform`."""
    m = loaded(repository())
    if model.QUALITY_RESULTS not in {p.id for p in m.products}:
        pytest.skip("quality-results is not in contracts/")
    emitted = pipeline.emit(m)
    docs = {p: json.loads(t) for p, t in emitted.items() if fnmatchcase(p, model.pipeline_path("*"))}
    hosts = {d["product"]: d["maintain"] for d in docs.values() if "platform" in d["maintain"]}
    assert hosts == {model.QUALITY_RESULTS: {"cron": "53 * * * *", "platform": [
        "governance_build.run_records.holds", "governance_build.run_records.run_record"]}}
    assert sorted(hosts[model.QUALITY_RESULTS]["platform"]) == sorted(pipeline.RUN_RECORDS)
    # the same minute as its daily slot would have been, every hour
    assert pipeline.maintain_cron(model.QUALITY_RESULTS).split()[0] == "53"
    q = product(m, model.QUALITY_RESULTS)
    assert q.schedule
    daily = replaced(m, model.QUALITY_RESULTS, schedule=dataclasses.replace(q.schedule, cron="50 4 * * *"))
    with pytest.raises(ValueError, match="runs every hour"):
        pipeline.emit(daily)
    no_domain = dataclasses.replace(m, domains=tuple(d for d in m.domains if d.name != "governance"))
    assert "platform" not in pipeline.product_pipeline(no_domain, q)["maintain"]  # no domain, no run-records tables


def test_a_product_without_a_schedule_emits_nothing_and_says_so(capsys: pytest.CaptureFixture[str]) -> None:
    emitted = pipeline.emit(replaced(loaded(good()), DAILY_ID, schedule=None))
    assert model.pipeline_path(DAILY_ID) not in emitted
    assert [d["product"] for d in json.loads(emitted[model.DAGS])["dags"]] == [STATION_ID]
    assert f"NO PIPELINE {DAILY_ID}: it has no schedule, so no DAG runs it" in capsys.readouterr().err


def test_the_connector_is_copied_never_rendered_and_a_forbidden_macro_never_passes() -> None:
    m = loaded(good())
    doc = json.loads(pipeline.emit(m)[model.pipeline_path(STATION_ID)])
    assert doc["connector"]["url"] == "https://data.example.org/readings/{{ds}}.csv"  # {{ds}} as written

    url = "https://data.example.org/{{ var.value.token }}.csv"  # a macro that could read a secret
    documents = good()
    documents[f"{STATION}/product.odps.yaml"] = documents[f"{STATION}/product.odps.yaml"].replace(
        b"https://data.example.org/readings/{{ds}}.csv", url.encode())
    with pytest.raises(DocumentError, match=r"customProperties/0/value/url: .* does not match"):
        loaded(documents)  # refused upstream, at load
    # A model built around the loader gets the macro copied verbatim, and the release's schema
    # check on pipeline.json refuses it: the emitter is never the guard, and never renders.
    station = product(m, STATION_ID)
    assert station.connector
    forged = replaced(m, STATION_ID, connector=model.Connector("https-file", {**station.connector.settings, "url": url}))
    doc = json.loads(pipeline.emit(forged)[model.pipeline_path(STATION_ID)])
    assert doc["connector"]["url"] == url
    assert [e for e in model.schema_errors("pipeline", doc) if "$.connector.url" in e]


def test_bronze_follows_the_contract() -> None:
    (bronze,) = json.loads(pipeline.emit(loaded(good()))[model.pipeline_path(STATION_ID)])["bronze"]
    assert bronze["key"] == ["station_id", "read_at", model.LINEAGE_COLUMN]  # primaryKeyPosition order
    assert model.LINEAGE_COLUMN not in bronze["values"] and bronze["patterns"] == {"station_id": "^s-[0-9]+$"}
    assert bronze["audits"] == ["value_parses"] and bronze["branch"] == model.AUDIT_BRANCH
    # the lineage column is never a value, in the key or not
    m = loaded(good())
    (table,) = [t for t in product(m, STATION_ID).tables if t.build.kind == "connector"]
    unkeyed = dataclasses.replace(table, columns=tuple(
        dataclasses.replace(c, primary_key=False, primary_key_position=None) if c.name == model.LINEAGE_COLUMN else c for c in table.columns))
    tables = tuple(unkeyed if t is table else t for t in product(m, STATION_ID).tables)
    (bronze,) = json.loads(pipeline.emit(replaced(m, STATION_ID, tables=tables))[model.pipeline_path(STATION_ID)])["bronze"]
    assert bronze["key"] == ["station_id", "read_at"] and bronze["values"] == ["value_text", "region", "operator_note"]


def test_a_kafka_product_compiles_to_what_kafka_py_reads() -> None:
    """I-1's pipeline: the connector as declared, the landing table, one bronze table staged by
    offset whose values leave out the landing batch's lineage columns, and no fetch task."""
    emitted = pipeline.emit(loaded(kinds()))
    doc = json.loads(emitted[model.pipeline_path(FEED_ID)])
    assert doc["connector"] == {"kind": "kafka", "brokers": "redpanda:9092", "registry": "http://redpanda:8081",
                                "topic": "example.station.frames",
                                "envelope": {"format": "avro-confluent", "contract": "sensor-net.station-feed.bronze_frames"},
                                "filter": {"field": "stream", "in": ["reading"]}, "payload": "json",
                                "startFrom": "earliest-retained", "maxOffsetsPerPartition": 1000}
    assert doc["landing"] == {"table": "lake.station_feed.landing"}
    assert doc["bronze"] == [{"table": "lake.station_feed.bronze_frames", "key": ["kafka_partition", "kafka_offset"],
                              "values": ["kafka_timestamp", "schema_id", "stream", "payload"], "decimal": [], "patterns": {},
                              "audits": [], "branch": model.AUDIT_BRANCH, "checks": "lake.station_feed.audit_checks"}]
    landing = [c.name for c in model.PLATFORM_TABLES[model.KAFKA_LANDING].columns]
    assert [*doc["bronze"][0]["key"], doc["bronze"][0]["values"][0]] == landing[:3] and pipeline.KAFKA_LINEAGE == tuple(landing[5:])
    assert model.schema_errors("pipeline", doc) == []
    for values in (["kafka_timestamp", "schema_id"], ["kafka_timestamp", "schema_id", "record_value"],
                   ["kafka_timestamp", "record_key", "record_value"], ["schema_id", "kafka_timestamp", "stream"],
                   ["kafka_timestamp", "schema_id", "stream", "batch_id"]):  # no envelope column, the bytes, the old shape, out of order, lineage
        doc["bronze"][0]["values"] = values
        assert [e for e in model.schema_errors("pipeline", doc) if "$.bronze[0].values" in e], values
    dags = {d["product"]: d["tasks"] for d in json.loads(emitted[model.DAGS])["dags"]}
    assert dags[FEED_ID] == ["resolve", "load", "audit", "publish", "record", "maintain"]


def test_the_pipeline_schema_refuses_a_kafka_pipeline_over_a_file_bronze() -> None:
    """The enforcing rule for kind kafka: a fetch kind's bronze, or its landing, under a kafka
    connector fails the release's schema check on pipeline.json."""
    m = loaded(good())
    kafka = product(loaded(kinds()), FEED_ID).connector
    doc = json.loads(pipeline.emit(replaced(m, STATION_ID, connector=kafka))[model.pipeline_path(STATION_ID)])
    errors = model.schema_errors("pipeline", doc)
    assert [e for e in errors if "$.bronze[0].key" in e] and [e for e in errors if "$.bronze[0].values" in e], errors
    doc["bronze"] = json.loads(pipeline.emit(loaded(kinds()))[model.pipeline_path(FEED_ID)])["bronze"]
    assert model.schema_errors("pipeline", doc) == []
    doc["landing"] = {"bucket": model.LANDING_BUCKET, "prefix": "sensor-net/station-readings/", "log": "lake.station_readings.landing_files"}
    assert model.schema_errors("pipeline", doc)
    doc["landing"] = {"table": "lake.station_readings.landing"}
    doc["bronze"] = doc["bronze"] * 2
    assert [e for e in model.schema_errors("pipeline", doc) if "$.bronze" in e]


def test_the_json_fixture_passes_every_check_and_compiles_to_its_golden() -> None:
    """I-3: a json Kafka product, no registry, envelope contract or filter, passes every check in
    the repository's set and compiles to bronze values kafka_timestamp and payload, no fetch task.
    The Avro goldens are the tests above, unchanged."""
    documents = json_set()
    assert [f"{f.code} {f.path}: {f.message}" for f in run(documents)] == []
    emitted = pipeline.emit(loaded(documents))
    path = model.pipeline_path(JSON_ID)
    assert {path: emitted[path]} == goldens(JSON_GOLDEN)
    doc = json.loads(emitted[path])
    assert doc["connector"]["envelope"] == {"format": "json"} and not {"registry", "filter"} & doc["connector"].keys()
    assert doc["landing"] == {"table": "lake.kafka_json_fixture.landing"}
    assert doc["bronze"][0]["key"] == ["kafka_partition", "kafka_offset"] and doc["bronze"][0]["values"] == ["kafka_timestamp", "payload"]
    assert model.schema_errors("pipeline", doc) == []
    (dag,) = [d for d in json.loads(emitted[model.DAGS])["dags"] if d["product"] == JSON_ID]
    assert dag["tasks"] == ["resolve", "load", "audit", "publish", "record", "maintain"]


def test_the_pipeline_schema_holds_each_envelope_format_to_its_own_bronze_values() -> None:
    """json: exactly kafka_timestamp, payload; avro-confluent: the schema id and a decoded column,
    as before, so neither shape passes under the other format."""
    doc = json.loads(pipeline.emit(loaded(json_set()))[model.pipeline_path(JSON_ID)])
    for values in (["kafka_timestamp", "schema_id", "payload"], ["kafka_timestamp"], ["payload", "kafka_timestamp"],
                   ["kafka_timestamp", "payload", "query_id"], ["kafka_timestamp", "payload", "batch_id"]):
        doc["bronze"][0]["values"] = values
        assert [e for e in model.schema_errors("pipeline", doc) if "$.bronze[0].values" in e], values
    avro = json.loads(pipeline.emit(loaded(kinds()))[model.pipeline_path(FEED_ID)])
    avro["bronze"][0]["values"] = ["kafka_timestamp", "payload"]
    assert [e for e in model.schema_errors("pipeline", avro) if "$.bronze[0].values" in e]


@pytest.mark.parametrize("path, change, error", [
    (JSON_PRODUCT, connector(registry="http://redpanda:8081"), "value.registry: 'http://redpanda:8081' should not be valid under {}"),
    (JSON_PRODUCT, connector(filter={"field": "stream", "in": ["query"]}), "value.filter: {'field': 'stream', 'in': ['query']} should not be valid under {}"),
    (JSON_PRODUCT, connector(envelope={"format": "json", "contract": f"{JSON_ID}.bronze_events"}), "value.envelope.contract: 'market-capture.kafka-json-fixture.bronze_events' should not be valid under {}"),
    (f"{FEED}/product.odps.yaml", connector(registry=None), "'registry' is a required property"),
    (f"{FEED}/product.odps.yaml", connector(envelope={"format": "avro-confluent"}), "'contract' is a required property"),
    (f"{FEED}/product.odps.yaml", connector(onMalformed="set-aside"), "value.onMalformed: 'fail' was expected"),
    (JSON_PRODUCT, connector(onMalformed="drop"), "value.onMalformed: 'drop' is not one of ['fail', 'set-aside']"),
], ids=["json with a registry", "json with a filter", "json with an envelope contract", "avro without a registry",
        "avro without an envelope contract", "avro setting a record aside", "an action that is not one"])
def test_the_product_schema_keeps_registry_contract_and_filter_to_avro(path: str, change: Any, error: str) -> None:
    found = run(edited(path, change, json_set() if path == JSON_PRODUCT else kinds()))
    assert {f.code for f in found} == {"docs.schema-invalid"} and [f for f in found if error in f.message], found


def _swap_key(props: list) -> None:
    props[0]["primaryKeyPosition"], props[1]["primaryKeyPosition"] = 2, 1


JSON_BRONZE_CASES = {
    "the schema id kept": lambda p: p.insert(3, {"name": "schema_id", "physicalType": "integer", "description": "An id."}),
    "a decoded column": lambda p: p.insert(4, {"name": "query_id", "physicalType": "varchar", "description": "Decoded."}),
    "the payload as bytes": lambda p: p[3].update(physicalType="varbinary"),
    "the payload required": lambda p: p[3].update(required=True),
    "no payload": lambda p: p.pop(3),
    "no lineage column": lambda p: p.pop(),
    "keyed offset first": _swap_key,
}


@pytest.mark.parametrize("name", JSON_BRONZE_CASES)
def test_a_json_bronze_of_any_other_shape_fails_kafka_bronze_shape(name: str) -> None:
    found = run(edited(JSON_BRONZE, lambda d: JSON_BRONZE_CASES[name](d["schema"][0]["properties"]), json_set()))
    assert {f.code for f in found} == {"connectors.kafka-bronze-shape"}, found
    assert "a json kafka product's bronze table holds exactly kafka_partition integer" in found[0].message


def test_a_json_connector_has_its_brokers_held_to_the_stack() -> None:
    """host-outside-stack reads the brokers alone for json: no registry to resolve."""
    found = run(edited(JSON_PRODUCT, connector(brokers="redpanda:9092,broker.example.org:9092"), json_set()))
    assert [(f.code, f.message.split(":")[0]) for f in found] == [("connectors.host-outside-stack", "$.customProperties[0].value.brokers")]


def test_a_public_api_product_compiles_to_what_fetch_py_reads() -> None:
    """The connector as declared, pagination none, a file kind's landing and bronze, and the fetch
    one-shot on k2-egress as the file kind has it."""
    emitted = pipeline.emit(loaded(kinds()))
    doc = json.loads(emitted[model.pipeline_path(LIST_ID)])
    assert doc["connector"] == {"kind": "public-api", "url": "https://api.example.org/stations", "allowHosts": ["api.example.org"],
                                "params": {"region": "all"}, "pagination": "none", "minIntervalS": 1, "records": "result",
                                "recordKey": "code", "volatileFields": ["generated_at"], "parser": "station_list_json"}
    assert doc["landing"] == {"bucket": model.LANDING_BUCKET, "prefix": "sensor-net/station-list/", "log": "lake.station_list.landing_files"}
    (bronze,) = doc["bronze"]
    assert bronze["key"] == ["code", model.LINEAGE_COLUMN] and bronze["values"] == ["station_name"]
    assert bronze["audits"] == ["code_present"] and model.schema_errors("pipeline", doc) == []
    dags = {d["product"]: d["tasks"] for d in json.loads(emitted[model.DAGS])["dags"]}
    assert dags[LIST_ID] == ["resolve", "fetch", "load", "audit", "publish", "record", "maintain"]
    assert json.loads(emitted[model.ONESHOTS])["oneshots"]["fetch"]["networks"] == ["k2-egress"]


def test_an_unresolved_input_or_a_code_build_is_refused() -> None:
    m = loaded(good())
    port = dataclasses.replace(product(m, DAILY_ID).input_ports[0], contract_id="sensor-net.station-readings.gone")
    with pytest.raises(ValueError, match="input sensor-net.station-readings.gone is no table"):
        pipeline.emit(replaced(m, DAILY_ID, input_ports=(port,)))
    table = dataclasses.replace(product(m, DAILY_ID).tables[0], build=model.Build("code", "daily@1"))
    with pytest.raises(ValueError, match="gold_daily_load built by code"):
        pipeline.emit(replaced(m, DAILY_ID, tables=(table,)))


def _cron_fields(cron: str) -> list[str]:
    fields = cron.split()
    assert len(fields) == 5, cron
    return fields


def test_schedules_are_the_products_and_maintenance_is_daily_in_its_window() -> None:
    m = loaded(good())
    emitted = pipeline.emit(m)
    crons = set()
    for dag in json.loads(emitted[model.DAGS])["dags"]:
        p = product(m, dag["product"])
        assert p.schedule and dag["schedule"] == p.schedule.cron
        doc = json.loads(emitted[dag["pipeline"]])
        assert doc["schedule"]["cron"] == p.schedule.cron and doc["dagId"] == dag["dagId"] == model.dag_id(p.name)
        minute, hour, *rest = _cron_fields(doc["maintain"]["cron"])
        assert rest == ["*", "*", "*"] and 0 <= int(minute) < 60
        assert pipeline.MAINTAIN_FIRST_HOUR <= int(hour) < pipeline.MAINTAIN_FIRST_HOUR + pipeline.MAINTAIN_HOURS
        crons.add(doc["maintain"]["cron"])
    assert len(crons) == 2  # staggered: the two fixture products draw different minutes
    # pools and the one-active-run lock are the factory's constants: no DAG entry can carry one
    assert json.loads((model.SCHEMA_DIR / "dags.schema.json").read_text())["properties"]["dags"]["items"]["additionalProperties"] is False


def shape_changed(old: Model, new: Model, tmp: Path) -> bool:
    """The compiler's needs.dagShapeChange (release.needs) from `old`'s dags.json to `new`'s."""
    before, after, compose = pipeline.emit(old)[model.DAGS].encode(), pipeline.emit(new)[model.DAGS].encode(), b"services: {}\n"
    for path, data in ((model.DAGS, before), (model.RELEASE_COMPOSE, compose)):
        (tmp / path).parent.mkdir(parents=True, exist_ok=True)
        (tmp / path).write_bytes(data)
    files = {model.DAGS: hashlib.sha256(before).hexdigest(), model.RELEASE_COMPOSE: hashlib.sha256(compose).hexdigest()}
    previous = SimpleNamespace(root=tmp, manifest=SimpleNamespace(files=files, images={}))
    return release.needs(previous, {model.DAGS: after, model.RELEASE_COMPOSE: compose}, {}).dag_shape_change


def test_the_dag_shape_changes_with_its_tasks_and_not_with_a_description(tmp_path: Path) -> None:
    m = loaded(good())
    described = replaced(m, STATION_ID, purpose="Another synthetic purpose.")
    assert pipeline.emit(described)[model.DAGS] == pipeline.emit(m)[model.DAGS]
    assert not shape_changed(m, described, tmp_path / "a")
    station = product(m, STATION_ID)
    assert station.schedule
    recron = replaced(m, STATION_ID, schedule=dataclasses.replace(station.schedule, cron="45 * * * *"))
    assert not shape_changed(m, recron, tmp_path / "b")  # a new cron, the same tasks
    no_connector = replaced(m, STATION_ID, connector=None, tables=tuple(t for t in station.tables if t.build.kind == "dbt"))
    assert shape_changed(m, no_connector, tmp_path / "c")  # fetch, load, audit, publish gone


def test_a_one_shot_kind_without_an_image_is_left_out_and_said(capsys: pytest.CaptureFixture[str]) -> None:
    emitted = pipeline.emit(loaded(good(), {"tools": IMAGES["tools"]}))
    assert list(json.loads(emitted[model.ONESHOTS])["oneshots"]) == ["tools"]
    err = capsys.readouterr().err
    assert "NO ONESHOT fetch" in err and "NO ONESHOT dbt-runner" in err
    assert model.ONESHOTS not in pipeline.emit(loaded(good(), {}))  # the schema needs at least one kind


def test_the_one_shot_kinds_agree_with_the_compose_stubs() -> None:
    """Limits and networks as docker-compose.yml declares each stub; fetch on k2-egress alone and
    without a secret, no other kind on k2-egress; dbt-runner's env is the wrapper's exact list (the phase page)."""
    services = yaml.safe_load((model.REPO / model.COMPOSE).read_text())["services"]
    for name, spec in pipeline.ONESHOT_KINDS.items():
        limits = services[name]["deploy"]["resources"]["limits"]
        assert (spec["cpus"], spec["memory"], spec["networks"]) == (limits["cpus"], limits["memory"], services[name]["networks"]), name
    assert pipeline.ONESHOT_KINDS["fetch"]["networks"] == ["k2-egress"] and pipeline.ONESHOT_KINDS["fetch"]["secrets"] == []
    assert not [k for k, spec in pipeline.ONESHOT_KINDS.items() if k != "fetch" and "k2-egress" in spec["networks"]]
    page = (model.REPO / "docs/development/phase-001-interfaces.md").read_text()
    assert "Its environment is exactly `" + " ".join(pipeline.ONESHOT_KINDS["dbt-runner"]["env"]) + "`" in page.replace("\n  ", " ")


def regenerate(root: Path) -> None:
    for out, documents in ((GOLDEN, good()), (REPOSITORY, repository(root))):
        for path, text in pipeline.emit(loaded(documents)).items():
            if out == REPOSITORY and path == model.ONESHOTS:
                continue  # the good set's: it depends on the images only
            (out / path).parent.mkdir(parents=True, exist_ok=True)
            (out / path).write_text(text)
    path = model.pipeline_path(JSON_ID)  # the fixture's own pipeline; the rest is the repository's
    (JSON_GOLDEN / path).parent.mkdir(parents=True, exist_ok=True)
    (JSON_GOLDEN / path).write_text(pipeline.emit(loaded(json_set(root)))[path])


if __name__ == "__main__":
    regenerate(Path(sys.argv[1]) if len(sys.argv) > 1 else model.REPO)
