"""W3-4: GET /v1/data/{domain}/{product}/{table}, read through the reader relation as the caller,
at the tested snapshot svc.api reads from the base's `$refs` before and after."""

import ast
import base64
import json
import random
import re
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import pytest
from conftest import DELAYED, FULL, KEYS, RELEASE_ID, bearer, set_state
from fastapi.testclient import TestClient

from k2api import app as api

SILVER = "/v1/data/sensor-net/station-readings/silver_readings"
VIEW = "sensor_net.station_readings.silver_readings"
BASE = "sensor_net.station_readings__base.silver_readings"
REFS = ("svc.api", 'SELECT "snapshot_id" FROM "sensor_net"."station_readings__base"."silver_readings$refs" '
                   'WHERE "name" = ? AND "type" = ?', ["audited", "TAG"])
ALL = '"station_id", "read_at", "value", "region", "operator_note"'
BRONZE = "/v1/data/sensor-net/station-readings/bronze_readings"
GOLD = "/v1/data/ops-insight/daily-load/gold_daily_load"


def probe(user: str = "p.analyst-full") -> tuple:
    """The zero-row read as the caller that comes before anything else."""
    return (user, f'SELECT {ALL} FROM "sensor_net"."station_readings"."silver_readings" LIMIT 0', [])


SNAPSHOT = 5_000_000_000_000_000_001  # more than a JavaScript number holds exactly
ROWS = [
    {"station_id": "st-1", "read_at": datetime(2026, 1, 1, 0, 15, tzinfo=UTC), "value": Decimal("0E-3"),
     "region": "north", "operator_note": None},
    {"station_id": "st-2", "read_at": datetime(2026, 1, 1, 0, 30, 0, 123456, tzinfo=UTC), "value": Decimal("12.345"),
     "region": "south", "operator_note": "made up"},
    {"station_id": "st-3", "read_at": datetime(2026, 1, 1, 0, 45, tzinfo=UTC), "value": Decimal("-1.500"),
     "region": "north", "operator_note": None},
]


@pytest.fixture
def lake(trino):
    trino.rows[VIEW] = ROWS[::-1]  # stored out of key order: the page comes back sorted by the key
    trino.snapshots[BASE] = [SNAPSHOT]
    trino.snapshots["lake.station_readings.bronze_readings"] = [7]
    trino.snapshots["ops_insight.daily_load__base.gold_daily_load"] = [8]
    return trino


ORDER = ' ORDER BY "station_id", "read_at", "region"'  # the declared key, by primaryKeyPosition


def data(user: str, select: str, where: str = "", params: list | None = None, limit: int = 10001, order: str = ORDER) -> tuple:
    return (user, f'SELECT {select} FROM "sensor_net"."station_readings"."silver_readings"{where}{order} LIMIT {limit}', params or [])


def test_rows_of_the_view_as_the_caller_at_the_tested_snapshot(client: TestClient, lake) -> None:
    r = client.get(SILVER, headers=bearer(FULL))
    assert r.status_code == 200
    assert r.json() == {"release": RELEASE_ID, "snapshot": str(SNAPSHOT), "next": None, "rows": [
        {"station_id": "st-1", "read_at": "2026-01-01T00:15:00+00:00", "value": "0.000", "region": "north", "operator_note": None},
        {"station_id": "st-2", "read_at": "2026-01-01T00:30:00.123456+00:00", "value": "12.345", "region": "south",
         "operator_note": "made up"},
        {"station_id": "st-3", "read_at": "2026-01-01T00:45:00+00:00", "value": "-1.500", "region": "north", "operator_note": None}]}
    assert lake.calls == [probe(), REFS, data("p.analyst-full", ALL), REFS]  # a decimal is a string, never a float


def test_fields_filters_and_limit_shape_the_one_statement(client: TestClient, lake) -> None:
    r = client.get(SILVER, headers=bearer(DELAYED), params={
        "fields": "station_id,value", "filter.region": "north", "filter.value": "-1.5",
        "filter.read_at": "2026-01-01T10:45:00+10:00", "limit": "5"})
    assert r.status_code == 200 and r.json()["rows"] == [{"station_id": "st-3", "value": "-1.500"}]  # the one row all three filters match
    # the key's other columns are read for `next` and returned only as fields asks
    assert lake.calls[2] == data("p.analyst-delayed", '"station_id", "value", "read_at", "region"',
                                 ' WHERE "region" = ? AND "value" = ? AND "read_at" = ?',
                                 ["north", Decimal("-1.5"), datetime(2026, 1, 1, 0, 45, tzinfo=UTC)], limit=6)


@pytest.mark.parametrize("value", ["north') OR (1=1", "x' OR '1'='1", "a\"; DROP TABLE x; --", "?", "' UNION SELECT 1 --"])
def test_a_value_is_bound_never_part_of_the_statement(client: TestClient, lake, value: str) -> None:
    r = client.get(SILVER, headers=bearer(FULL), params={"filter.region": value})
    assert r.status_code == 200
    assert lake.calls[2] == data("p.analyst-full", ALL, ' WHERE "region" = ?', [value])


@pytest.mark.parametrize("filter_, typed", [
    ({"filter.station_id": "st-1"}, "st-1"),
    ({"filter.value": "12.345"}, Decimal("12.345")),
    ({"filter.read_at": "2026-01-01T00:15:00Z"}, datetime(2026, 1, 1, 0, 15, tzinfo=UTC)),
])
def test_a_value_is_typed_by_its_declared_column(client: TestClient, lake, filter_: dict, typed) -> None:
    assert client.get(SILVER, headers=bearer(FULL), params=filter_).status_code == 200
    assert lake.calls[2][2] == [typed] and type(lake.calls[2][2][0]) is type(typed)


@pytest.mark.parametrize("params", [
    {"fields": "*"}, {"fields": ""}, {"fields": "station_id,"}, {"fields": "station_id,station_id"},
    {"fields": "nothing"}, {"fields": '"station_id"'}, {"fields": "station_id;drop"}, {"fields": "STATION_ID"},
    {"filter.nothing": "1"}, {'filter.region"': "x"}, {"filter.": "x"}, {"filter.region OR 1=1": "x"},
    {"filter.value": "abc"}, {"filter.value": "1e5"}, {"filter.value": "1.5.5"}, {"filter.read_at": "yesterday"},
    {"filter.read_at": "2026-01-01T00:15:00"},  # a timestamp with time zone needs its offset
    {"filter.region": "north\x00"},
    {"limit": "-1"}, {"limit": "0"}, {"limit": "10001"}, {"limit": "abc"}, {"limit": "5.0"}, {"limit": "+5"},
    {"limit": ""}, {"limit": "1e3"},
    {"sql": "SELECT 1"}, {"region": "north"}, {"Fields": "station_id"}, {"filter": "region"},
    {"cursor": "anything"},  # no page has a `next` until phase 007
])
def test_an_undeclared_name_or_a_malformed_value_is_400_with_no_query(client: TestClient, lake, params: dict) -> None:
    r = client.get(SILVER, headers=bearer(FULL), params=params)
    assert r.status_code == 400 and set(r.json()) == {"error", "message"}
    assert lake.calls == []
    assert all(v not in r.json()["message"] for v in params.values() if len(v) > 2)  # a value is never echoed


def test_a_parameter_given_twice_is_400(client: TestClient, lake) -> None:
    for query in ("limit=1&limit=2", "filter.region=north&filter.region=south", "fields=value&fields=region"):
        assert client.get(f"{SILVER}?{query}", headers=bearer(FULL)).status_code == 400
    assert lake.calls == []


def test_the_limit_is_up_to_10000(client: TestClient, lake) -> None:
    assert client.get(SILVER, headers=bearer(FULL), params={"limit": "10000"}).status_code == 200
    assert lake.calls[2] == data("p.analyst-full", ALL, limit=10001)


def test_more_rows_than_the_limit_is_a_page_and_a_next_that_holds_its_last_key(client: TestClient, lake) -> None:
    r = client.get(SILVER, headers=bearer(FULL), params={"limit": "2"})
    assert r.status_code == 200 and [row["station_id"] for row in r.json()["rows"]] == ["st-1", "st-2"]
    assert decode(r.json()["next"]) == {"v": 1, "snapshot": str(SNAPSHOT), "slot": None, "asOf": None,
                                        "key": ["st-2", "2026-01-01T00:30:00.123456+00:00", "south"]}
    assert "=" not in r.json()["next"]
    assert client.get(SILVER, headers=bearer(FULL), params={"limit": "3"}).json()["next"] is None  # exactly limit: the last page


def test_the_next_page_reads_after_the_cursors_key_with_every_value_bound(client: TestClient, lake) -> None:
    first = client.get(SILVER, headers=bearer(FULL), params={"limit": "1", "filter.region": "north"}).json()
    lake.calls.clear()
    r = client.get(SILVER, headers=bearer(FULL), params={"limit": "1", "filter.region": "north", "cursor": first["next"]})
    assert r.status_code == 200 and [row["station_id"] for row in r.json()["rows"]] == ["st-3"] and r.json()["next"] is None
    at = datetime(2026, 1, 1, 0, 15, tzinfo=UTC)
    assert lake.calls[2] == data("p.analyst-full", ALL, ' WHERE "region" = ? AND (("station_id" > ?) OR ("station_id" = ? AND "read_at" > ?)'
                                 ' OR ("station_id" = ? AND "read_at" = ? AND "region" > ?))',
                                 ["north", "st-1", "st-1", at, "st-1", at, "north"], limit=2)


def test_a_cursor_key_value_is_bound_never_part_of_the_statement(client: TestClient, lake) -> None:
    value = "st') OR (1=1 --"
    r = client.get(SILVER, headers=bearer(FULL), params={"cursor": token(key=[value, "2026-01-01T00:15:00+00:00", "north"])})
    assert r.status_code == 200 and value not in lake.calls[2][1] and lake.calls[2][2][:2] == [value, value]


def token(**over) -> str:
    """A cursor in I-5's shape, as k2-api writes one, with `over` in place."""
    body = {"v": 1, "snapshot": str(SNAPSHOT), "slot": None, "asOf": None,
            "key": ["st-2", "2026-01-01T00:30:00.123456+00:00", "south"]} | over
    return base64.urlsafe_b64encode(json.dumps(body, separators=(",", ":")).encode()).rstrip(b"=").decode()


def decode(next_: str) -> dict:
    return json.loads(base64.urlsafe_b64decode(next_ + "=" * (-len(next_) % 4)))


@pytest.mark.parametrize("cursor", [
    "anything", "", "!!!!", token() + "=", base64.urlsafe_b64encode(b"[1]").decode().rstrip("="),
    token(v=2), token(v="1"), token(snapshot=SNAPSHOT), token(snapshot="1e3"), token(slot=0), token(asOf="2026-01-01"),
    token(key=["st-2", "2026-01-01T00:30:00+00:00"]), token(key=["st-2", "2026-01-01T00:30:00+00:00", "south", "x"]),
    token(key=[2, "2026-01-01T00:30:00+00:00", "south"]), token(key=["st-2", "2026-01-01T00:30:00", "south"]),
    token(key=["st-2", "yesterday", "south"]), token(key=["st-2\x00", "2026-01-01T00:30:00+00:00", "south"]),
    token(key=None), token(extra=1), "x" * 5000,
    base64.urlsafe_b64encode(b"[" * 3000).decode(),
])
def test_a_cursor_this_output_could_not_have_given_is_400_bad_cursor_with_no_query(client: TestClient, lake, cursor: str) -> None:
    r = client.get(SILVER, headers=bearer(FULL), params={"cursor": cursor})
    assert (r.status_code, r.json()["error"]) == (400, "bad_cursor")
    assert lake.calls == []


@pytest.mark.parametrize("change", ["no key", "a key column not required", "a key column no filter takes"])
def test_an_output_whose_key_no_cursor_can_walk_takes_no_cursor(client: TestClient, releases: Path, lake, change: str) -> None:
    path = releases / RELEASE_ID / "compiled/catalog/products/sensor-net.station-readings.json"
    doc = json.loads(path.read_text())
    for c in doc["outputs"][1]["columns"]:
        if change == "no key":
            c["primaryKey"] = False
            c.pop("primaryKeyPosition", None)
        elif c["name"] == "region" and change == "a key column not required":
            c["required"] = False
        elif c["name"] == "region":
            c["type"] = "varbinary"
    path.write_text(json.dumps(doc))
    r = client.get(SILVER, headers=bearer(FULL), params={"cursor": token()})
    assert (r.status_code, r.json()["error"]) == (400, "bad_cursor") and lake.calls == []


@pytest.mark.parametrize("value", ["2026-11-31", "2026-02-29", "2026-1-01", "20261129", "", "2026-11-29T00:00:00Z",
                                   "yesterday", "2026-11-29 ", "+2026-11-29"])
def test_as_of_not_a_real_day_is_400_bad_as_of_with_no_query(client: TestClient, lake, value: str) -> None:
    r = client.get(SILVER, headers=bearer(FULL), params={"as_of": value})
    assert (r.status_code, r.json()["error"]) == (400, "bad_as_of") and lake.calls == []


def test_without_a_key_it_is_401_before_anything_else(client: TestClient, lake) -> None:
    for path in (SILVER, "/v1/data/nothing/nothing/nothing", f"{SILVER}?as_of=x"):
        assert client.get(path).status_code == 401
    assert lake.calls == []


@pytest.mark.parametrize("published", [True, False])
@pytest.mark.parametrize("untagged", [None, "INVALID_VIEW"])
@pytest.mark.parametrize("path, relation", [
    (BRONZE, '"lake"."station_readings"."bronze_readings"'),  # bronze offers no role: the plan's bronze_daily line
    (GOLD, '"ops_insight"."daily_load"."gold_daily_load"'),  # a view granted to another reader only
])
def test_a_caller_trino_denies_is_403_whatever_the_publication_state(
        client: TestClient, lake, path: str, relation: str, published: bool, untagged: str | None) -> None:
    if not published:
        lake.snapshots.clear()
    lake.untagged = untagged
    r = client.get(path, headers=bearer(FULL))
    assert r.status_code == 403 and r.json()["error"] == "forbidden"
    (call,) = lake.calls  # the caller's probe alone: svc.api never reads `$refs` for a caller Trino denies
    assert call[0] == "p.analyst-full" and call[1].endswith(f" FROM {relation} LIMIT 0") and call[2] == []


@pytest.mark.parametrize("path", [
    "/v1/data/sensor-net/station-readings/nothing", "/v1/data/sensor-net/nothing/silver_readings",
    "/v1/data/nothing/station-readings/silver_readings", "/v1/data/sensor-net/station-readings/Silver_readings",
    "/v1/data/sensor-net/station-readings/gold_daily_load", "/v1/data/sensor-net/station-readings/silver_readings$refs",
    "/v1/data/sensor-net/station-readings/station_readings__base.silver_readings",
    "/v1/data/sensor-net/station-readings/..%2F..%2Fops-insight%2Fdaily-load%2Fgold_daily_load",
])
def test_a_table_not_in_the_release_is_404(client: TestClient, lake, path: str) -> None:
    r = client.get(path, headers=bearer(FULL))
    assert r.status_code == 404 and set(r.json()) == {"error", "message"}
    assert lake.calls == []


def test_an_output_with_no_reader_relation_is_404(client: TestClient, releases: Path, lake) -> None:
    path = releases / RELEASE_ID / "compiled/catalog/products/sensor-net.station-readings.json"
    doc = json.loads(path.read_text())
    doc["outputs"][1] |= {"relation": None, "build": "serving", "testedRef": None}
    path.write_text(json.dumps(doc))
    assert client.get(SILVER, headers=bearer(FULL)).status_code == 404
    assert lake.calls == []


# None: the view reads zero rows; else the error the probe of a view over an untagged base is taken to raise.
@pytest.mark.parametrize("untagged", [None, "INVALID_VIEW", "INVALID_ARGUMENTS", "TABLE_NOT_FOUND"])
def test_a_table_never_published_is_404_not_published_to_a_caller_allowed_it(client: TestClient, lake, untagged) -> None:
    lake.snapshots[BASE] = []
    lake.untagged = untagged
    r = client.get(SILVER, headers=bearer(FULL))
    assert r.status_code == 404 and r.json()["error"] == "not_published"
    assert lake.calls == [probe(), REFS]  # the caller first, then svc.api; the caller's read never ran


def test_a_probe_failing_for_another_reason_is_503_with_no_refs_read(client: TestClient, lake) -> None:
    lake.snapshots[BASE] = []
    lake.untagged = "COLUMN_NOT_FOUND"
    r = client.get(SILVER, headers=bearer(FULL))
    assert r.status_code == 503 and r.json()["error"] == "query_failed"
    assert lake.calls == [probe()]


def test_a_tag_moved_during_the_read_reads_once_more(client: TestClient, lake) -> None:
    lake.snapshots[BASE] = [1, 2, 2]
    r = client.get(SILVER, headers=bearer(FULL))
    assert r.status_code == 200 and r.json()["snapshot"] == "2"
    assert lake.calls == [probe(), REFS, data("p.analyst-full", ALL), REFS, data("p.analyst-full", ALL), REFS]


def test_a_tag_that_keeps_moving_is_503(client: TestClient, lake) -> None:
    lake.snapshots[BASE] = [1, 2, 3, 3]
    r = client.get(SILVER, headers=bearer(FULL))
    assert r.status_code == 503 and r.json()["error"] == "snapshot_moving"


def test_trino_down_is_503(client: TestClient, lake) -> None:
    lake.down = True
    r = client.get(SILVER, headers=bearer(FULL))
    assert r.status_code == 503 and r.json()["error"] == "trino_unavailable"


def test_the_query_runs_as_the_keys_principal_and_never_another(client: TestClient, releases: Path, lake) -> None:
    callers = json.loads((releases / RELEASE_ID / "compiled/api/principals.json").read_text())["principals"]
    for key in (FULL, DELAYED):
        client.get(SILVER, headers=bearer(key))
    users = [user for user, sql, _ in lake.calls if "$refs" not in sql]
    assert users == ["p.analyst-full"] * 2 + ["p.analyst-delayed"] * 2  # each caller's probe, then its read
    assert {user for user, sql, _ in lake.calls if "$refs" in sql} == {"svc.api"}
    assert set(users) <= set(callers) and set(KEYS.values()) - set(callers) == {"p.not-served", "svc.api"}


def test_the_release_lets_svc_api_become_exactly_its_principals(releases: Path, lake) -> None:
    callers = json.loads((releases / RELEASE_ID / "compiled/api/principals.json").read_text())["principals"]
    for user in [*callers, "p.not-served", "svc.api", "svc.platform", "pub_station_readings", "dbt_station_readings"]:
        rule = [r for r in lake.rules["impersonation"] if re.fullmatch(r["new_user"], user)]
        assert bool(rule) == (user in callers), user


def test_rows_are_sorted_by_the_declared_key_in_its_positions(client: TestClient, releases: Path, lake) -> None:
    path = releases / RELEASE_ID / "compiled/catalog/products/sensor-net.station-readings.json"
    doc = json.loads(path.read_text())
    columns = doc["outputs"][1]["columns"]  # silver: station_id 1, read_at 2, region 3
    positions = {"region": 1, "station_id": 2}
    for c in columns:
        c["primaryKey"] = c["name"] in (*positions, "value")  # value: a key column with no position sorts last
        c.pop("primaryKeyPosition", None)
        if c["name"] in positions:
            c["primaryKeyPosition"] = positions[c["name"]]
    path.write_text(json.dumps(doc))
    r = client.get(SILVER, headers=bearer(FULL), params={"fields": "station_id"})
    assert lake.calls[2] == data("p.analyst-full", '"station_id", "region", "value"', order=' ORDER BY "region", "station_id", "value"')
    assert [row["station_id"] for row in r.json()["rows"]] == ["st-1", "st-3", "st-2"]  # north before south


def test_a_table_with_no_declared_key_has_no_order_by(client: TestClient, releases: Path, lake) -> None:
    path = releases / RELEASE_ID / "compiled/catalog/products/sensor-net.station-readings.json"
    doc = json.loads(path.read_text())
    for c in doc["outputs"][1]["columns"]:
        c["primaryKey"] = False
        c.pop("primaryKeyPosition", None)
    path.write_text(json.dumps(doc))
    assert client.get(SILVER, headers=bearer(FULL)).status_code == 200
    assert lake.calls[2] == data("p.analyst-full", ALL, order="")


def test_every_data_answer_once_the_product_is_found_carries_its_state(client: TestClient, releases: Path, lake) -> None:
    set_state(releases, "sensor-net.station-readings", "deprecated", {
        "since": "2026-06-01", "reason": "Replaced.", "decision": "ADR-001", "successor": "ops-insight.daily-load",
        "sunset": "2027-08-01"})
    for path, status in ((SILVER, 200), (BRONZE, 403), (f"{SILVER}?limit=0", 400), ("/v1/data/sensor-net/station-readings/nothing", 404)):
        r = client.get(path, headers=bearer(FULL))
        assert r.status_code == status, path
        assert (r.headers["k2-product-state"], r.headers["deprecation"], r.headers["sunset"]) == (
            "deprecated", "@1780272000", "Sun, 01 Aug 2027 00:00:00 GMT"), path
    assert "k2-product-state" not in client.get(SILVER).headers  # 401 comes before the product is read


def test_a_retired_product_is_410_before_any_query(client: TestClient, releases: Path, lake) -> None:
    set_state(releases, "sensor-net.station-readings", "retired", {"since": "2026-06-01", "reason": "Gone.", "decision": "ADR-001"})
    for path in (SILVER, f"{SILVER}?as_of=2026-01-01", "/v1/data/sensor-net/station-readings/nothing"):
        r = client.get(path, headers=bearer(FULL))
        assert (r.status_code, r.json()["error"], r.headers["k2-product-state"]) == (410, "retired", "retired"), path
    assert lake.calls == []
    assert client.get(SILVER).status_code == 401  # no key: 401, whatever the state


def no_key(releases: Path) -> None:
    path = releases / RELEASE_ID / "compiled/catalog/products/sensor-net.station-readings.json"
    doc = json.loads(path.read_text())
    for c in doc["outputs"][1]["columns"]:
        c["primaryKey"] = False
        c.pop("primaryKeyPosition", None)
    path.write_text(json.dumps(doc))


def test_more_rows_than_the_limit_on_an_output_with_no_cursor_is_422_result_too_large(client: TestClient, releases: Path, lake) -> None:
    no_key(releases)
    r = client.get(SILVER, headers=bearer(FULL), params={"limit": "2"})
    assert (r.status_code, r.json()["error"]) == (422, "result_too_large")
    r = client.get(SILVER, headers=bearer(FULL), params={"limit": "3"})
    assert r.status_code == 200 and r.json()["next"] is None


def test_a_cursor_from_before_a_publish_is_422_snapshot_moved_and_reads_no_row(client: TestClient, lake) -> None:
    first = client.get(SILVER, headers=bearer(FULL), params={"limit": "1"}).json()
    lake.snapshots[BASE] = [SNAPSHOT + 1]  # a publish
    lake.calls.clear()
    r = client.get(SILVER, headers=bearer(FULL), params={"limit": "1", "cursor": first["next"]})
    assert (r.status_code, r.json()["error"]) == (422, "snapshot_moved")
    assert lake.calls == [probe(), REFS]


def test_a_publish_during_a_cursor_pages_read_is_snapshot_moved_never_a_reread_at_the_new_one(client: TestClient, lake) -> None:
    first = client.get(SILVER, headers=bearer(FULL), params={"limit": "1"}).json()
    lake.snapshots[BASE] = [SNAPSHOT, SNAPSHOT + 1]
    lake.calls.clear()
    r = client.get(SILVER, headers=bearer(FULL), params={"limit": "1", "cursor": first["next"]})
    assert (r.status_code, r.json()["error"]) == (422, "snapshot_moved")
    assert [call[0] for call in lake.calls] == ["p.analyst-full", "svc.api", "p.analyst-full", "svc.api"]  # one read, then refused


def walk(client: TestClient, params: dict) -> tuple[list[dict], int]:
    """Every page from the first, each request carrying the first one's parameters and the last
    page's next; the rows in order, and the number of pages."""
    rows, cursor = [], None
    for pages in range(1, 100):  # a walk that never ends fails here, not by hanging
        page = client.get(SILVER, headers=bearer(FULL), params=params | ({"cursor": cursor} if cursor else {}))
        assert page.status_code == 200, page.json()
        rows, cursor = rows + page.json()["rows"], page.json()["next"]
        if cursor is None:
            return rows, pages
    raise AssertionError("the walk did not end")


@pytest.mark.parametrize("limit", [1, 2, 5, 7, 23, 24, 25])
@pytest.mark.parametrize("fields", [None, "value"])  # the key left out of fields: read for next, never returned
def test_a_walk_with_no_publish_across_it_repeats_and_skips_no_row(client: TestClient, lake, limit: int, fields) -> None:
    table = [{"station_id": f"st-{s}", "read_at": datetime(2026, 1, 1, h, tzinfo=UTC), "value": Decimal(f"{s}{h}{r}.5"),
              "region": region, "operator_note": None}
             for s in (1, 2, 10) for h in (0, 1, 2, 3) for r, region in enumerate(("north", "south"))]  # ties on every key prefix
    lake.rows[VIEW] = random.Random(7).sample(table, len(table))
    ordered = sorted(table, key=lambda row: (row["station_id"], row["read_at"], row["region"]))
    rows, pages = walk(client, {"limit": str(limit)} | ({"fields": fields} if fields else {}))
    assert [row["value"] for row in rows] == [format(row["value"], "f") for row in ordered]  # every row once, in key order
    assert pages == max(1, -(-len(table) // limit)) and all(set(row) == {fields} for row in rows if fields)
    north = walk(client, {"limit": str(limit), "filter.region": "north"})[0]
    assert [row["value"] for row in north] == [format(row["value"], "f") for row in ordered if row["region"] == "north"]


TODAY = date(2026, 11, 30)  # its slot is 3: 11-27 is slot 0, 11-29 slot 2, 11-22 slot 3, 11-21 slot 2
TAGS = ("svc.api", 'SELECT "name", "snapshot_id" FROM "sensor_net"."station_readings__base"."silver_readings$refs" '
                   'WHERE "type" = ?', ["TAG"])
HELD = {"audited": SNAPSHOT, "asof_0": 70, "asof_0_20261127": 70, "asof_2": 90, "asof_2_20261129": 90}


@pytest.fixture
def days(lake, monkeypatch):
    monkeypatch.setattr(api, "today", lambda: TODAY)
    lake.tags[BASE] = [HELD]
    return lake


def silver(releases: Path) -> dict:
    return json.loads((releases / RELEASE_ID / "compiled/catalog/products/sensor-net.station-readings.json").read_text())["outputs"][1]


def test_the_slot_constants_are_k2gens_literals() -> None:
    """k2-api's image holds no k2gen: its copies are held to model.py's own literals."""
    model = Path(__file__).parents[3] / "platform/k2gen/k2gen/model.py"
    found = {n.targets[0].id: ast.literal_eval(n.value) for n in ast.parse(model.read_text()).body
             if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name)
             and n.targets[0].id in ("ASOF_SLOTS", "ASOF_MAX_AGE_DAYS")}
    assert (api.ASOF_SLOTS, api.ASOF_MAX_AGE_DAYS) == (found["ASOF_SLOTS"], found["ASOF_MAX_AGE_DAYS"]) == (8, 8)
    assert api.marker_day("asof_3_20261130") == (3, TODAY) and api.marker_day("asof_4_20261130") is None
    assert api.marker_day("asof_3_20261131") is None and api.marker_day("asof_8_20261208") is None


@pytest.mark.parametrize("path, value", [
    (SILVER, "2026-11-30"), (SILVER, "2026-11-22"), (SILVER, "2026-12-01"), (SILVER, "2025-11-29"),  # outside the window
    (BRONZE, "2026-11-29"),  # a main-ref output: a connector table has no slots
])
def test_as_of_outside_the_window_or_on_a_main_ref_output_is_422_with_no_query(client: TestClient, days, path: str, value: str) -> None:
    r = client.get(path, headers=bearer(FULL), params={"as_of": value})
    assert (r.status_code, r.json()["error"]) == (422, "as_of_unavailable") and days.calls == []


def test_as_of_on_an_output_whose_release_compiled_no_slot_views_is_422(client: TestClient, releases: Path, days) -> None:
    path = releases / RELEASE_ID / "compiled/trino/views.json"
    path.write_text(json.dumps({"views": json.loads(path.read_text())["views"]}))  # a release before B1-S1
    r = client.get(SILVER, headers=bearer(FULL), params={"as_of": "2026-11-29"})
    assert (r.status_code, r.json()["error"]) == (422, "as_of_unavailable") and days.calls == []


@pytest.mark.parametrize("value, expected", [
    ("2026-11-29", (2, date(2026, 11, 29), 90)), ("2026-11-28", (0, date(2026, 11, 27), 70)),
    ("2026-11-27", (0, date(2026, 11, 27), 70)), ("2026-11-26", None), ("2026-11-23", None),
])
def test_the_newest_marker_at_or_before_the_day_names_the_slot(releases: Path, days, value: str, expected) -> None:
    rel = releases / RELEASE_ID
    if expected is None:
        with pytest.raises(api.Refused) as e:
            api.day_slot(rel, silver(releases), date.fromisoformat(value), TODAY)
        assert (e.value.status, e.value.error) == (422, "as_of_unavailable")
    else:
        assert api.day_slot(rel, silver(releases), date.fromisoformat(value), TODAY) == expected
    assert days.calls == [TAGS]  # as svc.api, every tag of the base, nothing bound but the type


@pytest.mark.parametrize("tags, expected", [
    ({"asof_3": 50, "asof_3_20261122": 50}, (3, date(2026, 11, 22), 50)),  # dated exactly today - 8: it stands
    ({"asof_2": 40, "asof_2_20261121": 40}, None),  # today - 9: never trusted
    ({"asof_0_20261127": 70}, None),  # no slot tag
    ({"asof_0": 71, "asof_0_20261127": 70}, None),  # the slot tag on another snapshot than its marker
    ({"asof_1": 70, "asof_1_20261127": 70}, None),  # a marker not of its slot (11-27 is slot 0)
    ({"asof_0": 70, "asof_0_20261131": 70}, None),  # not a real day
    ({"asof_0": 70, "asof_0_20261127": 70, "asof_4": 80, "asof_4_20261123": 80}, (0, date(2026, 11, 27), 70)),
    ({}, None),  # a base never built, or with no slot yet
])
def test_a_slot_is_trusted_only_within_its_life_and_under_its_own_tag(releases: Path, days, tags: dict, expected) -> None:
    days.tags[BASE] = [tags]
    rel, day = releases / RELEASE_ID, date(2026, 11, 28)
    if expected is None:
        with pytest.raises(api.Refused) as e:
            api.day_slot(rel, silver(releases), day, TODAY)
        assert e.value.error == "as_of_unavailable"
    else:
        assert api.day_slot(rel, silver(releases), day, TODAY) == expected


def test_as_of_reads_the_slots_only_after_the_caller_is_let_read_the_view(client: TestClient, days) -> None:
    r = client.get(GOLD, headers=bearer(FULL), params={"as_of": "2026-11-29"})  # a view granted to another reader only
    assert r.status_code == 403 and [call[0] for call in days.calls] == ["p.analyst-full"]
    days.calls.clear()
    client.get(SILVER, headers=bearer(FULL), params={"as_of": "2026-11-29"})
    assert days.calls[:2] == [probe(), TAGS]


def slot_read(slot: int, where: str = "", params: list | None = None, limit: int = 10001) -> tuple:
    """The caller's read of a day slot's view: the view beside the reader view, never the base."""
    return ("p.analyst-full", f'SELECT {ALL} FROM "sensor_net"."station_readings"."silver_readings__asof_{slot}"{where}{ORDER} LIMIT {limit}',
            params or [])


SLOT0 = "sensor_net.station_readings.silver_readings__asof_0"


def test_as_of_reads_the_days_slot_view_as_the_caller_at_its_snapshot(client: TestClient, days) -> None:
    days.rows[SLOT0] = ROWS[:2]  # the rows of the publish of 11-27; the reader view's (ROWS) are never the answer
    r = client.get(SILVER, headers=bearer(FULL), params={"as_of": "2026-11-28"})
    assert r.status_code == 200 and r.headers["k2-product-state"] == "active"
    assert r.json() | {"rows": None} == {"release": RELEASE_ID, "snapshot": "70", "rows": None, "next": None,
                                         "asOf": {"requested": "2026-11-28", "published": "2026-11-27"}}
    assert [row["station_id"] for row in r.json()["rows"]] == ["st-1", "st-2"]
    assert days.calls == [probe(), TAGS, slot_read(0), TAGS]
    reads = [(user, sql) for user, sql, _ in days.calls if "$refs" not in sql]
    assert {user for user, _ in reads} == {"p.analyst-full"} and {user for user, sql, _ in days.calls if "$refs" in sql} == {"svc.api"}
    assert not [sql for _, sql in reads if "__base" in sql or "FOR VERSION" in sql or "FOR TIMESTAMP" in sql]


def test_a_slot_overwritten_during_the_read_is_never_answered(client: TestClient, days) -> None:
    # as_of=11-23 is held by the marker of 11-22 (today - 8, slot 3); today's publish takes slot 3 meanwhile
    days.tags[BASE] = [{"asof_3": 50, "asof_3_20261122": 50}, {"asof_3": 99, "asof_3_20261130": 99}]
    days.rows["sensor_net.station_readings.silver_readings__asof_3"] = ROWS
    r = client.get(SILVER, headers=bearer(FULL), params={"as_of": "2026-11-23"})
    assert (r.status_code, r.json()["error"]) == (422, "as_of_unavailable")
    assert days.calls == [probe(), TAGS, slot_read(3), TAGS]


def test_a_slot_moved_during_the_read_is_read_once_more_then_503(client: TestClient, days) -> None:
    moved = [{"asof_0": 70, "asof_0_20261127": 70}, {"asof_0": 71, "asof_0_20261127": 71}]
    days.tags[BASE] = [*moved, moved[1]]
    r = client.get(SILVER, headers=bearer(FULL), params={"as_of": "2026-11-28"})
    assert r.status_code == 200 and r.json()["snapshot"] == "71"
    assert days.calls == [probe(), TAGS, slot_read(0), TAGS, slot_read(0), TAGS]
    days.tags[BASE] = [*moved, {"asof_0": 72, "asof_0_20261127": 72}]
    r = client.get(SILVER, headers=bearer(FULL), params={"as_of": "2026-11-28"})
    assert (r.status_code, r.json()["error"]) == (503, "snapshot_moving")


def test_a_cursor_with_as_of_walks_its_slot_and_is_pinned_to_it(client: TestClient, days) -> None:
    days.rows[SLOT0] = ROWS
    first = client.get(SILVER, headers=bearer(FULL), params={"as_of": "2026-11-28", "limit": "2"}).json()
    assert decode(first["next"]) == {"v": 1, "snapshot": "70", "slot": 0, "asOf": "2026-11-28",
                                     "key": ["st-2", "2026-01-01T00:30:00.123456+00:00", "south"]}
    days.calls.clear()
    second = client.get(SILVER, headers=bearer(FULL), params={"as_of": "2026-11-28", "limit": "2", "cursor": first["next"]})
    assert second.status_code == 200 and [row["station_id"] for row in second.json()["rows"]] == ["st-3"]
    assert second.json()["next"] is None and second.json()["asOf"] == first["asOf"]
    assert days.calls[2][1].startswith('SELECT ' + ALL + ' FROM "sensor_net"."station_readings"."silver_readings__asof_0" WHERE (("station_id" > ?)')
    plain = client.get(SILVER, headers=bearer(FULL), params={"limit": "2"}).json()["next"]
    for params in ({"cursor": first["next"]}, {"as_of": "2026-11-29", "cursor": first["next"]}, {"as_of": "2026-11-28", "cursor": plain}):
        r = client.get(SILVER, headers=bearer(FULL), params={"limit": "2"} | params)
        assert (r.status_code, r.json()["error"]) == (400, "bad_cursor"), params  # a cursor carries its as_of, and only it


@pytest.mark.parametrize("tags, cursor", [
    ({"asof_0": 71, "asof_0_20261127": 71}, None),  # the slot moved since the first page
    (HELD, token(snapshot="70", slot=2, asOf="2026-11-28")),  # another slot than the one the day reads
])
def test_a_cursor_whose_slot_is_not_the_days_now_is_422_snapshot_moved(client: TestClient, days, tags: dict, cursor) -> None:
    days.rows[SLOT0] = ROWS
    cursor = cursor or client.get(SILVER, headers=bearer(FULL), params={"as_of": "2026-11-28", "limit": "1"}).json()["next"]
    days.tags[BASE] = [tags]
    days.calls.clear()
    r = client.get(SILVER, headers=bearer(FULL), params={"as_of": "2026-11-28", "limit": "1", "cursor": cursor})
    assert (r.status_code, r.json()["error"]) == (422, "snapshot_moved") and days.calls == [probe(), TAGS]
