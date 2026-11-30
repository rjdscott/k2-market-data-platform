import copy
import datetime
import importlib.util
import json
from pathlib import Path

import pytest
import yaml

HERE = Path(__file__).parent
REPO = HERE.parents[2]


def load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


PARSER = HERE.parent / "parsers" / "world_bank_indicator.py"
wbi = load("k2_world_bank_indicator", PARSER)
fetch = load("k2_fetch", REPO / "docker" / "fetch" / "fetch.py")  # the stop test and the parse step, as run

PAGES = [(HERE / "fixtures" / f"indicator-page-{n}-synthetic.json").read_bytes() for n in (1, 2, 3)]
BRONZES = sorted((REPO / "contracts" / "macro-economy").glob("*/bronze_observations.odcs.yaml"))
SET_BY_CONNECTOR = {"source_file_sha256", "fetched_at"}


def raw(doc) -> bytes:
    return json.dumps(doc).encode()


def page(n: int) -> list:
    return json.loads(PAGES[n - 1])


def rows_of_all_pages() -> list[dict]:
    return [r for data in PAGES for r in wbi.parse(data)]


def test_the_pages_give_one_row_per_economy_and_year_the_numbers_as_written():
    rows = rows_of_all_pages()
    assert [(r["economy_id"], r["year"], r["page"]) for r in rows] == [
        ("A1", 2021, 1), ("A1", 2020, 1), ("B2", 2021, 1), ("B2", 2020, 1), ("Z9", 2021, 2), ("Z9", 2020, 2)]
    assert rows[0] == {"indicator_id": "NY.GDP.MKTP.CD", "economy_id": "A1", "economy_iso3": "AAA",
                       "economy_name": "Economy Alpha", "year": 2021, "value": "1000000.5", "obs_status": None,
                       "last_updated": "2026-01-15", "page": 1, "per_page": 4, "publisher_total": 6}
    by = {(r["economy_id"], r["year"]): r for r in rows}
    assert by["B2", 2021]["value"] == "2.5E+12"  # the text, never a float's repr
    assert by["B2", 2020]["value"] is None
    assert by["Z9", 2020]["value"] == "3500000"
    assert (by["Z9", 2021]["economy_iso3"], by["Z9", 2021]["obs_status"]) == (None, "E")


@pytest.mark.parametrize("bronze", BRONZES, ids=lambda p: p.parent.name)
def test_rows_are_the_bronze_columns_but_those_the_connector_sets(bronze):
    columns = {c["name"] for c in yaml.safe_load(bronze.read_text())["schema"][0]["properties"]}
    assert SET_BY_CONNECTOR <= columns
    assert all(set(r) == columns - SET_BY_CONNECTOR for r in rows_of_all_pages())


@pytest.mark.parametrize("bronze", BRONZES, ids=lambda p: p.parent.name)
def test_each_declared_audit_is_a_function_of_the_parser(bronze):
    quality = yaml.safe_load(bronze.read_text())["schema"][0]["quality"]
    assert {q["implementation"] for q in quality} == {"complete_against_total", "no_future_year"}


def test_fetch_stops_on_the_page_after_the_last_and_the_parser_takes_it():
    assert [fetch.has_records(data, "/1") for data in PAGES] == [True, True, False]
    assert wbi.parse(PAGES[2]) == []
    stop = page(3)
    stop[1] = None  # null at /1 stops the run too (I-10)
    assert not fetch.has_records(raw(stop), "/1")
    assert wbi.parse(raw(stop)) == []


def test_fetch_parse_step_writes_every_row_and_both_audits_pass(tmp_path):
    for n, data in enumerate(PAGES, 1):
        (tmp_path / f"raw.{n}.json").write_bytes(data)
    raws = ["raw.1.json", "raw.2.json", "raw.3.json"]
    assert fetch.parse(PARSER, tmp_path, raws, ["complete_against_total", "no_future_year"]) == 0
    assert len((tmp_path / "rows.jsonl").read_text().splitlines()) == 6
    audits = json.loads((tmp_path / "audits.json").read_text())["audits"]
    assert [(a["name"], a["passed"]) for a in audits] == [("complete_against_total", True), ("no_future_year", True)]


def test_an_error_body_fails_the_fetch():
    error = [{"message": [{"id": "120", "key": "Invalid value", "value": "The provided parameter value is not valid"}]}]
    with pytest.raises(ValueError, match="answered with an error"):
        wbi.parse(raw(error))
    assert not fetch.has_records(raw(error), "/1")  # it stops the run, so the parser is what fails it


@pytest.mark.parametrize("doc", [{"page": 1}, [], [page(1)[0]], [page(1)[0], page(1)[1], []], [[], []]],
                         ids=["object", "empty", "metadata-only", "three", "no-metadata"])
def test_not_metadata_and_records_fails(doc):
    with pytest.raises(ValueError, match="not an indicator page"):
        wbi.parse(raw(doc))


@pytest.mark.parametrize("field,value", [("page", "1"), ("pages", -1), ("per_page", 1.5), ("total", None),
                                         ("total", True), ("per_page", 0), ("lastupdated", "2026-13-40"),
                                         ("lastupdated", 20260115)])
def test_bad_metadata_fails(field, value):
    doc = page(1)
    doc[0][field] = value
    with pytest.raises(ValueError):
        wbi.parse(raw(doc))


def test_a_page_within_the_stated_pages_with_no_record_fails():
    doc = page(2)
    doc[1] = []
    with pytest.raises(ValueError, match="holds no record"):
        wbi.parse(raw(doc))


def test_a_page_past_the_stated_pages_with_records_fails():
    doc = page(3)
    doc[1] = page(2)[1]
    with pytest.raises(ValueError, match="past the 2 stated"):
        wbi.parse(raw(doc))


@pytest.mark.parametrize("change", [
    {"date": "2021Q1"}, {"date": 2021}, {"value": "1000.5"}, {"value": True}, {"countryiso3code": None},
    {"obs_status": None}, {"indicator": {"id": "", "value": "x"}}, {"country": {"id": " A1", "value": "Economy Alpha"}},
    {"country": {"id": "A1"}}, {"country": "A1"},
], ids=lambda c: next(iter(c)))
def test_a_bad_record_fails(change):
    doc = page(1)
    doc[1][0].update(change)
    with pytest.raises(ValueError):
        wbi.parse(raw(doc))


def test_an_economy_and_year_twice_on_a_page_fails():
    doc = page(1)
    doc[1][1] = copy.deepcopy(doc[1][0])
    with pytest.raises(ValueError, match="twice on one page"):
        wbi.parse(raw(doc))


@pytest.mark.parametrize("text", [b'{"a": 1, "a": 2}', b"[NaN]", b"not json"])
def test_not_strict_json_fails(text):
    with pytest.raises(ValueError):
        wbi.parse(text)


def test_complete_against_total_passes_every_page_and_any_one_page_alone():
    rows = rows_of_all_pages()
    assert wbi.complete_against_total(rows) == []
    for n in (1, 2):  # fetch parses only the pages that changed: each alone is complete
        assert wbi.complete_against_total([r for r in rows if r["page"] == n]) == []
    assert wbi.complete_against_total([]) == []


def test_complete_against_total_fails_a_short_page():
    rows = [r for r in rows_of_all_pages() if (r["economy_id"], r["year"]) != ("Z9", 2020)]
    assert wbi.complete_against_total(rows) == ["page 2: 1 rows, the publisher states 2 (total 6, 4 a page)"]
    rows = rows_of_all_pages()[1:]
    assert wbi.complete_against_total(rows) == ["page 1: 3 rows, the publisher states 4 (total 6, 4 a page)"]


def test_complete_against_total_fails_pages_stating_different_totals():
    rows = rows_of_all_pages()
    rows[-1] = {**rows[-1], "publisher_total": 7}
    [failure] = wbi.complete_against_total(rows)
    assert "different totals" in failure


def test_complete_against_total_fails_rows_on_a_page_past_the_total():
    rows = [{**r, "page": 3} for r in rows_of_all_pages() if r["page"] == 2]
    assert wbi.complete_against_total(rows) == ["page 3: 2 rows, the publisher states 0 (total 6, 4 a page)"]


def test_no_future_year(monkeypatch):
    monkeypatch.setattr(wbi, "today", lambda: datetime.date(2021, 6, 1))
    assert wbi.no_future_year(rows_of_all_pages()) == []
    monkeypatch.setattr(wbi, "today", lambda: datetime.date(2020, 12, 31))
    assert wbi.no_future_year(rows_of_all_pages()) == [
        "A1 2021: a year after this one (2020, UTC)", "B2 2021: a year after this one (2020, UTC)",
        "Z9 2021: a year after this one (2020, UTC)"]
