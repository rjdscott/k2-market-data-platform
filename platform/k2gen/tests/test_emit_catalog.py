"""emit/catalog.py (S18): the catalog JSON of the good fixture set and of the repository's products.

Goldens: `golden/catalog/<release path>` for the good set; `golden/catalog/repository/<release
path>` for each real product under contracts/, compared while that product exists (none does
until S10's canary and hot-gold merge). Regenerate both, then review the diff as code:

    cd platform/k2gen && uv run --locked python tests/test_emit_catalog.py [<repository root>]
"""

import dataclasses
import json
import re
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import yaml

from k2gen import model
from k2gen.emit import catalog
from k2gen.model import DocumentSet, Model

GOOD = Path(__file__).parent / "fixtures" / "v2" / "good"
GOLDEN = Path(__file__).parent / "golden" / "catalog"
REPOSITORY = GOLDEN / "repository"
TAG = "v3.0.0-alpha.3-rc.1"
DAILY = "contracts/ops-insight/daily-load"
STATION = "contracts/sensor-net/station-readings"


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


def loaded(documents: dict[str, bytes]) -> Model:
    provenance = model.Provenance("git", TAG, "0" * 40, "Example Owner <owner@example.org>",
                                  "2026-01-01T00:00:00Z", model.set_sha256(documents), ())
    return model.load(DocumentSet(documents, provenance))


def edited(changes: dict[str, Callable[[Any], None]]) -> dict[str, bytes]:
    """The good set with each named document changed through its parsed form."""
    documents = good()
    for path, change in changes.items():
        doc = yaml.safe_load(documents[path])
        change(doc)
        documents[path] = yaml.safe_dump(doc, sort_keys=False).encode()
    return documents


def paused(product: Any) -> None:
    product["status"] = "paused"
    product["customProperties"].append({"property": "lifecycleChange", "value": {
        "since": "2026-11-26", "reason": "Nothing reads it.", "decision": "ADR-057", "resume": "Rebuilt from the tested gold."}})
    product["outputPorts"][0]["customProperties"] = [
        {"property": "serves", "value": {"engine": "clickhouse", "profile": "hot-load", "status": "paused"}}]


def serving(contract: Any) -> None:
    (build,) = [p for p in contract["customProperties"] if p["property"] == "build"]
    build["value"] = "serving"


def repository_products() -> dict[str, str]:
    """Each real product's catalog file; empty while contracts/ holds none."""
    documents = repository()
    if not any(model.document_kind(p) == "product" for p in documents):
        return {}
    return {p: text for p, text in catalog.emit(loaded(documents)).items() if p != model.CATALOG_INDEX}


def goldens(root: Path) -> dict[str, str]:
    return {p.relative_to(root).as_posix(): p.read_text() for p in sorted((root / "compiled").rglob("*.json"))}


def kind(path: str) -> str:
    return "catalog-index" if path == model.CATALOG_INDEX else "catalog-product"


def test_the_good_set_compiles_to_its_goldens() -> None:
    assert catalog.emit(loaded(good())) == goldens(GOLDEN)


def test_each_repository_product_compiles_to_its_golden() -> None:
    emitted = repository_products()
    if not emitted:
        pytest.skip("contracts/ holds no v2 product yet")
    kept = goldens(REPOSITORY)
    compared = {p: text for p, text in emitted.items() if p in kept}
    assert compared and compared == {p: kept[p] for p in compared}


def every_file() -> list[tuple[str, str]]:
    return sorted((catalog.emit(loaded(good())) | repository_products()).items())


@pytest.mark.parametrize(("path", "text"), every_file())
def test_every_file_validates_against_the_frozen_schema(path: str, text: str) -> None:
    assert model.schema_errors(kind(path), json.loads(text)) == []


def internal_names() -> list[re.Pattern[str]]:
    """A compose service or container as a host (`trino:8080`, `//lakekeeper`), an absolute path, a
    secret's file or mount, an object store URL."""
    compose = yaml.safe_load((model.REPO / model.COMPOSE).read_text())["services"]
    hosts = sorted(set(compose) | {s["container_name"] for s in compose.values() if "container_name" in s})
    secrets = [s.path.split("<", 1)[0] for s in model.SECRET_FILES] + [model.SECRETS_MOUNT, model.SECRETS_ENV, "password"]
    return ([re.compile(rf"(//{re.escape(h)}\b|\b{re.escape(h)}:[0-9])") for h in hosts]
            + [re.compile((r"(?<![\w.-])" if s.endswith("/") else "") + re.escape(s), re.I) for s in secrets if s]  # canary/, not access-canary/
            + [re.compile(r"""(^|[\s"'(])/[A-Za-z0-9_.-]+/"""), re.compile(r"\b(s3|file)://"),
               re.compile(re.escape(model.RELEASES_MOUNT)), re.compile(re.escape(model.LANDING_BUCKET))])


@pytest.mark.parametrize(("path", "text"), every_file())
def test_no_base_name_secret_internal_name_or_rule_text(path: str, text: str) -> None:
    assert model.BASE_SUFFIX not in text
    for pattern in internal_names():
        assert not pattern.search(text), (path, pattern.pattern)
    # A policy is described, never written as the rule enforcing it: no filter text, and no
    # file group (`<fence>__<role>`) the rules match readers by.
    assert "current_timestamp" not in text.lower() and not re.search(r"\bIN \(", text, re.I)
    m = loaded(good())
    for p in m.products:
        for role in m.roles:
            assert model.group(p.name, role.name) not in text


def test_a_policy_in_words() -> None:
    doc = json.loads(catalog.emit(loaded(good()))[model.catalog_path("sensor-net.station-readings")])
    silver = doc["outputs"][1]
    assert [(r["role"], r["inWords"]) for r in silver["roles"]] == [
        ("full_reader", "every row and column"),
        ("delayed_reader", "only rows whose region is north or south and whose read_at is at least 20 minutes old; "
                           "operator_note read as null")]
    assert silver["roles"][1]["policies"] == {"delay": {"column": "read_at", "minutes": 20}, "mask": ["operator_note"],
                                              "rowScope": {"column": "region", "values": ["north", "south"]}}
    assert "policies" not in silver["roles"][0]
    assert silver["readers"] == [{"principal": "p.analyst-full", "role": "full_reader"},
                                 {"principal": "p.analyst-delayed", "role": "delayed_reader"}]


@pytest.mark.parametrize(("policy", "words"), [
    (model.RolePolicy(model.Delay("event_ts", 1), (), None), "only rows whose event_ts is at least 1 minute old"),
    (model.RolePolicy(None, ("a", "b", "c"), None), "a, b and c read as null"),
    (model.RolePolicy(None, (), model.RowScope("station_no", (7,))), "only rows whose station_no is 7"),
    (model.RolePolicy(None, ("note",), model.RowScope("region", ("east", "north", "west"))),
     "only rows whose region is east, north or west; note read as null"),
    (None, "every row and column"),
])
def test_each_policy_kind_in_words(policy: model.RolePolicy | None, words: str) -> None:
    assert catalog.in_words(policy) == words


def test_a_paused_product_with_a_serving_copy() -> None:
    m = loaded(edited({f"{DAILY}/product.odps.yaml": paused, f"{DAILY}/gold_daily_load.odcs.yaml": serving}))
    doc = json.loads(catalog.emit(m)[model.catalog_path("ops-insight.daily-load")])
    assert model.schema_errors("catalog-product", doc) == []
    assert doc["status"] == "paused"
    assert doc["lifecycleChange"] == {"since": "2026-11-26", "reason": "Nothing reads it.", "decision": "ADR-057",
                                      "resume": "Rebuilt from the tested gold."}
    (out,) = doc["outputs"]
    assert out["relation"] is None and out["dbtDocs"] is None
    assert out["serves"] == {"engine": "clickhouse", "profile": "hot-load", "status": "paused"}
    assert doc["joinKeys"] == []  # a serving copy has no reader name to join from
    assert out["columns"][1]["references"] == [{"relation": "sensor_net.station_readings.silver_readings", "column": "station_id"}]
    assert doc["lineage"]["nodes"][1] == {"id": "ops-insight.daily-load.gold_daily_load", "product": "ops-insight.daily-load", "relation": None}
    assert doc["lineage"]["edges"] == [{"from": "sensor-net.station-readings.silver_readings", "to": "ops-insight.daily-load.gold_daily_load"}]
    index = json.loads(catalog.emit(m)[model.CATALOG_INDEX])
    assert [e["status"] for e in index["products"]] == ["paused", "active"]


def test_a_join_key_carries_its_as_of() -> None:
    def as_of(contract: Any) -> None:
        contract["schema"][0]["properties"][1]["relationships"][0]["customProperties"] = [
            {"property": "asOf", "value": "valid"}, {"property": "asOfColumn", "value": "load_date"}]

    doc = json.loads(catalog.emit(loaded(edited({f"{DAILY}/gold_daily_load.odcs.yaml": as_of})))[
        model.catalog_path("ops-insight.daily-load")])
    assert model.schema_errors("catalog-product", doc) == []
    silver = {"relation": "sensor_net.station_readings.silver_readings", "column": "station_id"}
    assert doc["outputs"][0]["columns"][1]["references"] == [silver | {"asOf": "valid"}]  # as before: the page's joinable to has the rest
    assert doc["joinKeys"] == [{"from": {"relation": "ops_insight.daily_load.gold_daily_load", "column": "station_id"},
                                "to": silver, "asOf": "valid", "asOfColumn": "load_date", "product": "sensor-net.station-readings"}]


def test_a_relationship_is_a_join_key_to_its_product_and_none_is_an_empty_list() -> None:
    docs = catalog.emit(loaded(good()))
    daily, station = (json.loads(docs[model.catalog_path(p)]) for p in ("ops-insight.daily-load", "sensor-net.station-readings"))
    assert daily["joinKeys"] == [{"from": {"relation": "ops_insight.daily_load.gold_daily_load", "column": "station_id"},
                                  "to": {"relation": "sensor_net.station_readings.silver_readings", "column": "station_id"},
                                  "product": "sensor-net.station-readings"}]  # no asOf: the target keeps no history
    assert station["joinKeys"] == []  # stated as none, as every release so far has it


def test_the_index_lists_every_product_once_sorted_by_id() -> None:
    m = loaded(good())
    for products in (m.products, m.products[::-1]):
        index = json.loads(catalog.emit(dataclasses.replace(m, products=products))[model.CATALOG_INDEX])
        assert [e["id"] for e in index["products"]] == ["ops-insight.daily-load", "sensor-net.station-readings"]
        assert index["tag"] == TAG
    with pytest.raises(ValueError, match="share an id"):
        catalog.emit(dataclasses.replace(m, products=m.products + m.products[:1]))


def test_the_output_is_deterministic() -> None:
    documents = good()
    first = catalog.emit(loaded(documents))
    assert catalog.emit(loaded(dict(reversed(documents.items())))) == first
    assert list(first) == [model.catalog_path("ops-insight.daily-load"), model.catalog_path("sensor-net.station-readings"),
                           model.CATALOG_INDEX]


def test_a_base_name_anywhere_is_refused() -> None:
    def example(product: Any) -> None:
        (prop,) = [p for p in product["customProperties"] if p["property"] == "examples"]
        prop["value"][0]["sql"] = "SELECT * FROM sensor_net.station_readings__base.silver_readings"

    with pytest.raises(ValueError, match="__base"):
        catalog.emit(loaded(edited({f"{STATION}/product.odps.yaml": example})))


def test_an_input_no_contract_declares_is_refused() -> None:
    def stray(product: Any) -> None:
        product["inputPorts"][0]["contractId"] = "sensor-net.station-readings.gone"

    with pytest.raises(ValueError, match="sensor-net.station-readings.gone, which no contract of the set declares"):
        catalog.emit(loaded(edited({f"{DAILY}/product.odps.yaml": stray})))


# --- The dbt manifest's model edges (I-4, B1-C1) ---------------------------------------------

SILVER_NODE, GOLD_NODE = "model.k2.station_readings__silver_readings", "model.k2.daily_load__gold_daily_load"
SILVER_ID, GOLD_ID = "sensor-net.station-readings.silver_readings", "ops-insight.daily-load.gold_daily_load"


def manifest(m: Model, parents: dict[str, list[str]]) -> dict[str, Any]:
    """A manifest in dbt parse's shape (checked on dbt 1.12.7: raw_code is the file stripped): a
    node per dbt model of `m` and the nodes dbt adds beside them, and `parents` as its parent_map."""
    nodes: dict[str, Any] = {f"model.k2.{model.dbt_model(p.name, t.name)}": {"resource_type": "model", "raw_code": p.models[f"{t.name}.sql"].strip()}
                             for p in m.products for t in p.tables if t.build.kind == "dbt"}
    nodes |= {"seed.k2.daily_load__stations": {"resource_type": "seed"}, "test.k2.not_null_x.1": {"resource_type": "test"}}
    return {"metadata": {"project_name": "k2"}, "nodes": nodes, "sources": {}, "macros": {}, "parent_map": parents}


def model_kinds(doc: Any) -> list[tuple[str, str]]:
    return [(e["from"], e["to"]) for side in ("up", "down") for e in doc["lineage"][side]["edges"] if e["kind"] == "model"]


def test_without_a_manifest_no_model_edge_is_compiled() -> None:
    for path, text in catalog.emit(loaded(good())).items():
        if path != model.CATALOG_INDEX:
            doc = json.loads(text)
            assert doc["lineage"]["modelEdges"] == "notCompiled" and model_kinds(doc) == [], path


def test_the_manifest_s_edges_between_two_contract_models_only_sorted() -> None:
    m = loaded(good())
    # every kind of parent dbt lists: a source, a seed, a test, a macro, and another model of the set
    parents = {GOLD_NODE: ["source.k2.station_readings.silver_readings", "seed.k2.daily_load__stations", SILVER_NODE,
                           "macro.k2.k2_input", "test.k2.not_null_x.1"],
               SILVER_NODE: ["source.k2.station_readings.bronze_readings"], "test.k2.not_null_x.1": [GOLD_NODE]}
    assert catalog.model_edges(m, manifest(m, parents)) == [(SILVER_ID, GOLD_ID)]
    both = {SILVER_NODE: [GOLD_NODE], GOLD_NODE: [SILVER_NODE]}  # listed child-first, in the wrong order
    assert catalog.model_edges(m, manifest(m, both)) == [(GOLD_ID, SILVER_ID), (SILVER_ID, GOLD_ID)]

    docs = catalog.with_manifest(m, manifest(m, parents))
    daily, station = (json.loads(docs[model.catalog_path(p)]) for p in ("ops-insight.daily-load", "sensor-net.station-readings"))
    assert daily["lineage"]["modelEdges"] == station["lineage"]["modelEdges"] == "compiled"
    assert model_kinds(daily) == [(SILVER_ID, GOLD_ID)]  # into its table: up
    assert model_kinds(station) == [(SILVER_ID, GOLD_ID)]  # from its table: down
    assert all(model.schema_errors(kind(p), json.loads(t)) == [] for p, t in docs.items())
    assert {p: t for p, t in docs.items() if "modelEdges" not in t} == {model.CATALOG_INDEX: catalog.emit(m)[model.CATALOG_INDEX]}


def test_the_manifest_s_edges_come_out_in_one_order_whatever_dbt_lists() -> None:
    m = loaded(repository())
    chain = [(f"model.k2.{model.dbt_model(p.name, t.name)}", t.contract_id) for p in m.products for t in p.tables if t.build.kind == "dbt"]
    assert len(chain) >= 3, "the repository's dbt tables, so the order is tested over more than two edges"
    parents = {child: [parent] for (parent, _), (child, _) in zip(chain[1:], chain[:-1], strict=True)}  # each table's parent the next
    want = [(parent, child) for (_, parent), (_, child) in zip(chain[1:], chain[:-1], strict=True)]
    assert catalog.model_edges(m, manifest(m, parents)) == sorted(want) != want


@pytest.mark.parametrize(("change", "says"), [
    (lambda d: d["nodes"].pop(SILVER_NODE), r"only in the set: \['model.k2.station_readings__silver_readings'\]"),
    (lambda d: d["nodes"].update({"model.k2.daily_load__gone": {"raw_code": "select 1"}}), r"only in the manifest: \['model.k2.daily_load__gone'\]"),
    (lambda d: d["nodes"][GOLD_NODE].update(raw_code="select 1"), "model.k2.daily_load__gold_daily_load parsed from other SQL"),
    (lambda d: d.pop("parent_map"), "not a dbt manifest"),
])
def test_a_manifest_of_another_tree_is_refused(change: Callable[[Any], object], says: str) -> None:
    m = loaded(good())
    other = manifest(m, {})
    change(other)
    with pytest.raises(ValueError, match=says):
        catalog.with_manifest(m, other)


# --- The closures over every product (I-4, B1-C2) ---------------------------------------------

BRONZE_ID = "sensor-net.station-readings.bronze_readings"


def closure(doc: Any, side: str) -> tuple[list[str], list[tuple[str, str, str]]]:
    c = doc["lineage"][side]
    return [n["id"] for n in c["nodes"]], [(e["from"], e["to"], e["kind"]) for e in c["edges"]]


def test_the_closures_of_the_good_set() -> None:
    docs = catalog.emit(loaded(good()))
    daily, station = (json.loads(docs[model.catalog_path(p)]) for p in ("ops-insight.daily-load", "sensor-net.station-readings"))
    sibling = (BRONZE_ID, SILVER_ID, "declared")  # silver reads its bronze through a source, so declared alone
    into_gold = [(SILVER_ID, GOLD_ID, "declared"), (SILVER_ID, GOLD_ID, "read")]  # the port, and the model's k2_input: once per kind
    assert closure(daily, "up") == ([GOLD_ID, BRONZE_ID, SILVER_ID], [sibling, *into_gold])  # two hops up: bronze too
    assert closure(daily, "down") == ([GOLD_ID], [])  # nothing reads it: its own table alone
    assert closure(station, "up") == ([BRONZE_ID, SILVER_ID], [sibling])
    assert closure(station, "down") == ([GOLD_ID, BRONZE_ID, SILVER_ID], [sibling, *into_gold])
    assert daily["lineage"]["up"]["nodes"] == [
        {"id": GOLD_ID, "product": "ops-insight.daily-load", "domain": "ops-insight",
         "relation": "ops_insight.daily_load.gold_daily_load", "layer": "gold", "build": "dbt"},
        {"id": BRONZE_ID, "product": "sensor-net.station-readings", "domain": "sensor-net",
         "relation": "lake.station_readings.bronze_readings", "layer": "bronze", "build": "connector"},
        {"id": SILVER_ID, "product": "sensor-net.station-readings", "domain": "sensor-net",
         "relation": "sensor_net.station_readings.silver_readings", "layer": "silver", "build": "dbt"}]


def test_candles_eur_up_crosses_three_domains_through_its_inputs_inputs() -> None:
    doc = json.loads(catalog.emit(loaded(repository()))[model.catalog_path("market-analytics.candles-eur")])
    nodes, edges = closure(doc, "up")
    assert {n["domain"] for n in doc["lineage"]["up"]["nodes"]} >= {"market-analytics", "reference-data", "fx-reference"}
    # three products upstream: candles reads canonical-trades, which reads kraken-trades
    assert ("market-capture.kraken-trades.silver_trade", "market-analytics.canonical-trades.trades", "read") in edges
    assert nodes == sorted(nodes) and edges == sorted(set(edges))


def test_every_closure_is_its_endpoints_and_own_tables_each_edge_once_sorted_none_astray() -> None:
    m = loaded(repository())
    docs = catalog.emit(m)
    for p in m.products:
        doc = json.loads(docs[model.catalog_path(p.id)])
        own = {t.contract_id for t in p.tables}
        for side in ("up", "down"):
            nodes, edges = closure(doc, side)
            assert nodes == sorted(own | {a for a, _, _ in edges} | {b for _, b, _ in edges}), (p.id, side)
            assert edges == sorted(set(edges)) and all(e[2] in ("declared", "read") for e in edges), (p.id, side)
            reached, grew = set(own), True  # every edge leads to (up) or from (down) the product along the closure's own edges
            while grew:
                more = {a if side == "up" else b for a, b, _ in edges if (b if side == "up" else a) in reached}
                grew, reached = not more <= reached, reached | more
            assert all((b if side == "up" else a) in reached for a, b, _ in edges), (p.id, side)


def test_an_expression_k2gen_cannot_read_reads_every_input_port() -> None:
    gold_sql = f"{DAILY}/models/gold_daily_load.sql"

    def reads(sql: bytes) -> list[tuple[str, str, str]]:
        doc = json.loads(catalog.emit(loaded(good() | {gold_sql: sql}))[model.catalog_path("ops-insight.daily-load")])
        return [e for e in closure(doc, "up")[1] if e[2] == "read"]

    text = (GOOD / gold_sql).read_bytes()
    assert reads(text.replace(b"{{ k2_input('station_readings', 'silver_readings') }}", b"{{ var('relation') }}")) == [
        (SILVER_ID, GOLD_ID, "read")]
    assert reads(text.replace(b"{{ k2_input('station_readings', 'silver_readings') }}", b"station_readings.silver_readings")) == []
    with pytest.raises(ValueError, match="names nowhere/silver_readings, which no contract of the set declares"):
        reads(text.replace(b"k2_input('station_readings',", b"k2_input('nowhere',"))


def regenerate(root: Path) -> None:
    for out, documents in ((GOLDEN, good()), (REPOSITORY, repository(root))):
        if out == REPOSITORY and not any(model.document_kind(p) == "product" for p in documents):
            continue
        for path, text in catalog.emit(loaded(documents)).items():
            if out == REPOSITORY and path == model.CATALOG_INDEX:
                continue  # the repository's index grows with every product; each product is pinned
            (out / path).parent.mkdir(parents=True, exist_ok=True)
            (out / path).write_text(text)


if __name__ == "__main__":
    regenerate(Path(sys.argv[1]) if len(sys.argv) > 1 else model.REPO)
