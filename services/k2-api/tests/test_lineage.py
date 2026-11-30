"""W2-1: GET /v1/lineage/{product}?direction=up|down, the catalog document's closure by the
product's name alone, with the catalog site's run facts and their time (I-4)."""

import json
from pathlib import Path

import pytest
from conftest import FULL, RELEASE_ID, bearer, generate
from fastapi.testclient import TestClient

GOLD = "ops-insight.daily-load"
STATION = "sensor-net.station-readings"


def doc(releases: Path, product: str) -> dict:
    return json.loads((releases / RELEASE_ID / f"compiled/catalog/products/{product}.json").read_text())


def facts(**over) -> str:
    """A run-facts file in I-4's shape, values made up."""
    run = {"runId": "daily_load/scheduled__2026-01-01", "at": "2026-01-01T00:00:00Z", "ok": True, "failedTasks": "",
           "lastOkAt": "2026-01-01T00:00:00Z"}
    body = {"schema": 1, "release": "v3.0.0-alpha.3-rc.0-000000000000", "generatedAt": "2026-01-01T01:00:00Z",
            "available": True, "products": {GOLD: {"lastRun": run, "inputsRead": None, "jobs": []},
                                            STATION: {"lastRun": None, "inputsRead": None, "jobs": []},
                                            "other.product": {"lastRun": None, "inputsRead": None, "jobs": []}}}
    return json.dumps(body | over)


@pytest.mark.parametrize("name, product, direction", [
    ("daily-load", GOLD, "up"), ("daily-load", GOLD, "down"),
    ("station-readings", STATION, "up"), ("station-readings", STATION, "down"),
])
def test_the_closure_is_the_documents_with_no_facts_before_the_site(
        client: TestClient, releases: Path, site: Path, trino, name: str, product: str, direction: str) -> None:
    r = client.get(f"/v1/lineage/{name}", params={"direction": direction})
    lineage = doc(releases, product)["lineage"]
    assert r.status_code == 200
    assert r.json() == {"release": RELEASE_ID, "product": product, "direction": direction, "modelEdges": "notCompiled",
                        "nodes": lineage[direction]["nodes"], "edges": lineage[direction]["edges"], "facts": None}
    assert trino.calls == []  # the release and the site's file: nothing is asked of Trino


def test_up_of_the_gold_product_crosses_into_the_sensor_domain(client: TestClient, site: Path) -> None:
    body = client.get("/v1/lineage/daily-load?direction=up").json()
    assert {n["domain"] for n in body["nodes"]} == {"ops-insight", "sensor-net"}
    assert {(e["from"], e["kind"]) for e in body["edges"] if e["to"] == f"{GOLD}.gold_daily_load"} == {
        (f"{STATION}.silver_readings", "declared"), (f"{STATION}.silver_readings", "read")}


def test_facts_are_the_sites_file_narrowed_to_the_nodes_products(client: TestClient, site: Path) -> None:
    generate(site, "catalog", "tree-a", {"index.html": "<p>one</p>", "run-facts.json": facts()})
    held = json.loads(facts())
    up = client.get("/v1/lineage/daily-load?direction=up").json()["facts"]
    assert up == {"release": held["release"], "generatedAt": held["generatedAt"],
                  "products": {GOLD: held["products"][GOLD], STATION: held["products"][STATION]}}
    down = client.get("/v1/lineage/daily-load?direction=down").json()["facts"]
    assert down["products"] == {GOLD: held["products"][GOLD]}  # its own product alone downstream
    generate(site, "catalog", "tree-b", {"run-facts.json": facts(products={})})  # the next tree, seen at once
    assert client.get("/v1/lineage/daily-load?direction=up").json()["facts"]["products"] == {}


@pytest.mark.parametrize("text", [
    "not json", "[]", facts(available=False), facts(schema=2), facts(products=[]), facts(release=None),
    json.dumps({k: v for k, v in json.loads(facts()).items() if k != "generatedAt"}),
])
def test_facts_not_of_the_files_shape_or_not_available_are_null(client: TestClient, site: Path, text: str) -> None:
    generate(site, "catalog", "tree-a", {"run-facts.json": text})
    r = client.get("/v1/lineage/daily-load?direction=up")
    assert r.status_code == 200 and r.json()["facts"] is None


def test_a_run_facts_link_out_of_the_tree_is_never_followed(client: TestClient, site: Path, tmp_path: Path) -> None:
    outside = tmp_path / "outside.json"
    outside.write_text(facts())
    tree = generate(site, "catalog", "tree-a", {"index.html": "<p>one</p>"})
    (tree / "run-facts.json").symlink_to(outside)
    assert client.get("/v1/lineage/daily-load?direction=up").json()["facts"] is None
    (tree / "run-facts.json").unlink()
    (site / "catalog" / "current").unlink()
    (site / "catalog" / "current").symlink_to(tmp_path)  # a `current` out of the site
    (tmp_path / "run-facts.json").write_text(facts())
    assert client.get("/v1/lineage/daily-load?direction=up").json()["facts"] is None


@pytest.mark.parametrize("query, error", [
    ("", "bad_direction"), ("direction=", "bad_direction"), ("direction=Up", "bad_direction"),
    ("direction=sideways", "bad_direction"), ("direction=up&direction=up", "bad_direction"),
    ("direction=up&direction=down", "bad_direction"),
    ("direction=up&depth=2", "unknown_parameter"), ("Direction=up", "unknown_parameter"),
])
def test_a_direction_not_up_or_down_once_or_another_parameter_is_400(client: TestClient, query: str, error: str) -> None:
    r = client.get(f"/v1/lineage/daily-load?{query}")
    assert (r.status_code, r.json()["error"]) == (400, error) and set(r.json()) == {"error", "message"}


@pytest.mark.parametrize("path", [
    "/v1/lineage/nothing", "/v1/lineage/ops-insight.daily-load", "/v1/lineage/Daily-load",
    "/v1/lineage/ops-insight%2Fdaily-load", "/v1/lineage/..%2F..%2Fmanifest",
])
def test_a_product_not_in_the_release_is_404(client: TestClient, path: str) -> None:
    r = client.get(path, params={"direction": "up"})
    assert (r.status_code, r.json()["error"]) == (404, "not_found")


def test_a_document_compiled_before_the_closures_is_404(client: TestClient, releases: Path) -> None:
    path = releases / RELEASE_ID / f"compiled/catalog/products/{GOLD}.json"
    before = doc(releases, GOLD)
    before["lineage"] = {k: before["lineage"][k] for k in ("nodes", "edges")}  # as a release before B1-C1 holds it
    path.write_text(json.dumps(before))
    for direction in ("up", "down"):
        r = client.get("/v1/lineage/daily-load", params={"direction": direction})
        assert (r.status_code, r.json()["error"]) == (404, "not_found")


def test_a_key_changes_nothing(client: TestClient, site: Path, trino) -> None:
    anonymous = client.get("/v1/lineage/daily-load?direction=up")
    keyed = client.get("/v1/lineage/daily-load?direction=up", headers=bearer(FULL))
    assert (keyed.status_code, keyed.json()) == (200, anonymous.json()) and trino.calls == []
