"""The versions check (S06) held to its rules.

A fixture case is `fixtures/v2/bad/versions/<code>/{previous,next}/`: each side is the good set
(`fixtures/v2/good/`) with that side's files laid over it, path for path; an empty file removes
the document there, and a side with nothing to lay over has no directory. A case that retires a
product also has a `usage.json`, deploy's usage file (I-7), and is checked as `k2gen check
--usage` checks it. Each case yields its code and nothing else. Every kind of change is also made in memory on the good set, so each
rule of the module has a test that fails when the rule breaks.
"""

import json
import posixpath
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import yaml

from k2gen import checks, cli, docset, model
from k2gen.checks import versions
from k2gen.model import DocumentSet, Finding, Provenance

FIXTURES = Path(__file__).parent / "fixtures" / "v2"
GOOD = FIXTURES / "good"
CASES = FIXTURES / "bad" / "versions"
STATION = "contracts/sensor-net/station-readings/product.odps.yaml"
DAILY = "contracts/ops-insight/daily-load/product.odps.yaml"
SILVER = "contracts/sensor-net/station-readings/silver_readings.odcs.yaml"
GOLD = "contracts/ops-insight/daily-load/gold_daily_load.odcs.yaml"
MAJOR, MINOR, PATCH = "versions.major-bump-missing", "versions.minor-bump-missing", "versions.version-reused"


def layered(*layers: Path) -> dict[str, bytes]:
    docs: dict[str, bytes] = {}
    for layer in layers:
        for path in sorted(layer.rglob("*")):
            if path.is_file():
                rel, data = path.relative_to(layer).as_posix(), path.read_bytes()
                if data:
                    docs[rel] = data
                else:
                    docs.pop(rel, None)
    return docs


def doc_set(documents: dict[str, bytes]) -> DocumentSet:
    return DocumentSet(documents, Provenance("git", "fixture", "0" * 40, "fixture", "2026-11-27T00:00:00Z",
                                             model.set_sha256(documents), ()))


def run(new: dict[str, bytes], old: dict[str, bytes] | None, usage: dict[str, Any] | None = None) -> list[Finding]:
    """versions.check; with `usage`, its two codes in place of the warning, as `k2gen check --usage`."""
    found = versions.check(doc_set(new), doc_set(old) if old is not None else None)
    if usage is None:
        return found
    return [f for f in found if f.code != versions.NOT_EVALUATED] + versions.retirement(
        doc_set(new), doc_set(old) if old is not None else None, usage)


def edited(path: str, change: Callable[[Any], object], docs: dict[str, bytes] | None = None) -> dict[str, bytes]:
    docs = dict(layered(GOOD) if docs is None else docs)
    doc = model.parse(path, docs[path])
    change(doc)
    docs[path] = yaml.safe_dump(doc, sort_keys=False).encode()
    return docs


def column(doc: Any, name: str) -> Any:
    return next(c for c in doc["schema"][0]["properties"] if c["name"] == name)


def policy(doc: Any, role: str = "delayed_reader") -> Any:
    return next(p["value"] for p in doc["customProperties"] if p["property"] == "policies")[role]


def lifecycle(**value: str) -> Callable[[Any], None]:
    return lambda d: d["customProperties"].append({"property": "lifecycleChange", "value": value})


def versioned(version: str) -> Callable[[Any], None]:
    return lambda d: d.update(version=version)


def without(docs: dict[str, bytes], product_file: str) -> dict[str, bytes]:
    home = posixpath.dirname(product_file) + "/"
    return {p: b for p, b in docs.items() if not p.startswith(home)}


def ungranted(docs: dict[str, bytes], product_file: str = DAILY) -> dict[str, bytes]:
    return docs | {posixpath.join(posixpath.dirname(product_file), "grants.yaml"): b"grants: []\n"}


@pytest.mark.parametrize("case", sorted(p.name for p in CASES.iterdir()))
def test_each_pair_yields_exactly_its_code(case: str) -> None:
    usage = CASES / case / "usage.json"
    found = run(layered(GOOD, CASES / case / "next"), layered(GOOD, CASES / case / "previous"),
                json.loads(usage.read_text()) if usage.exists() else None)
    assert {f.code for f in found} == {f"versions.{case}"}, found
    assert all(f.severity == "error" and f.message.startswith("$.") for f in found), found


@pytest.mark.parametrize("side", sorted(f"{p.name}/{s}" for p in CASES.iterdir() for s in ("previous", "next")))
def test_each_side_is_a_document_set_the_model_loads(side: str) -> None:
    case, _, which = side.partition("/")
    model.load(doc_set(layered(GOOD, CASES / case / which)))  # raises on any schema error


def test_identical_sets_and_a_first_release_yield_nothing() -> None:
    good = layered(GOOD)
    assert run(good, good) == []
    assert run(good, None) == []


def add(required: bool) -> Callable[[Any], None]:
    new = {"name": "max_value", "physicalType": "decimal(12,3)", "required": required, "description": "The largest reading."}
    return lambda d: d["schema"][0]["properties"].append(new)


def swap_key(d: Any) -> None:
    column(d, "load_date")["primaryKeyPosition"], column(d, "station_id")["primaryKeyPosition"] = 2, 1


# (what, the table changed, the change, the code with both versions kept, what the message says)
CHANGES: list[tuple[str, str, Callable[[Any], object], str, str]] = [
    ("column dropped", GOLD, lambda d: d["schema"][0]["properties"].pop(), MAJOR, "column mean_value (decimal(12,3)) is gone"),
    ("column renamed", GOLD, lambda d: column(d, "readings").update(name="reading_count"), MAJOR, "column readings (bigint) is gone"),
    ("column retyped", GOLD, lambda d: column(d, "readings").update(physicalType="integer"), MAJOR, "retyped bigint -> integer"),
    ("required set", GOLD, lambda d: column(d, "mean_value").update(required=True), MAJOR, "mean_value required false -> true"),
    ("required unset", GOLD, lambda d: column(d, "readings").update(required=False), MAJOR, "readings required true -> false"),
    ("key shrunk", GOLD, lambda d: column(d, "station_id").update(primaryKey=False), MAJOR,
     "primary key (load_date, station_id) -> (load_date)"),
    ("key reordered", GOLD, swap_key, MAJOR, "primary key (load_date, station_id) -> (station_id, load_date)"),
    ("required column added", GOLD, add(required=True), MAJOR, "column max_value (decimal(12,3)) added as required"),
    ("nullable column added", GOLD, add(required=False), MINOR, "column max_value (decimal(12,3)) added nullable"),
    ("role removed", SILVER, lambda d: d["roles"].pop(), MAJOR, "role delayed_reader no longer offered"),
    ("role offered", GOLD, lambda d: d["roles"].append({"role": "public_reader", "access": "read"}), MINOR, "role public_reader offered"),
    ("delay lengthened", SILVER, lambda d: policy(d)["delay"].update(minutes=30), MAJOR, "tightened: delay read_at 20 min -> read_at 30 min"),
    ("delay moved", SILVER, lambda d: policy(d)["delay"].update(column="station_id"), MAJOR, "tightened: delay read_at 20 min -> station_id"),
    ("delay shortened", SILVER, lambda d: policy(d)["delay"].update(minutes=10), MINOR, "loosened: delay read_at 20 min -> read_at 10 min"),
    ("mask widened", SILVER, lambda d: policy(d)["mask"].append("region"), MAJOR, "tightened: mask adds region"),
    ("mask narrowed", SILVER, lambda d: policy(d)["mask"].clear(), MINOR, "loosened: mask drops operator_note"),
    ("row scope narrowed", SILVER, lambda d: policy(d)["rowScope"]["values"].pop(), MAJOR,
     "tightened: rowScope region in [north, south] -> region in [north]"),
    ("row scope widened", SILVER, lambda d: policy(d)["rowScope"]["values"].append("east"), MINOR,
     "loosened: rowScope region in [north, south] -> region in [north, south, east]"),
    ("row scope dropped", SILVER, lambda d: policy(d).pop("rowScope"), MINOR, "loosened: rowScope region in [north, south] -> every row"),
    ("row scope reordered", SILVER, lambda d: policy(d)["rowScope"]["values"].reverse(), PATCH, "the contract changed"),
    ("policy on an open role", GOLD, lambda d: d["customProperties"].append(
        {"property": "policies", "value": {"full_reader": {"mask": ["mean_value"]}}}), MAJOR, "role full_reader's policy tightened: mask adds mean_value"),
    ("description", GOLD, lambda d: d["description"].update(purpose="Reworded."), PATCH, "1.0.0 again, but a change: the contract changed"),
]


@pytest.mark.parametrize(("table", "change", "code", "says"), [c[1:] for c in CHANGES], ids=[c[0] for c in CHANGES])
def test_each_change_needs_its_bump_of_the_table_and_its_product(table: str, change: Callable[[Any], object], code: str, says: str) -> None:
    found = run(edited(table, change), layered(GOOD))
    product = posixpath.join(posixpath.dirname(table), model.V2_PRODUCT_FILE)
    assert sorted((f.code, f.path) for f in found) == sorted([(code, table), (code, product)]), found
    (on_table,) = [f for f in found if f.path == table]
    assert says in on_table.message


def dropped_with(table: str, product: str) -> dict[str, bytes]:
    docs = edited(GOLD, lambda d: (d["schema"][0]["properties"].pop(), d.update(version=table)))
    return edited(DAILY, versioned(product), docs)


@pytest.mark.parametrize(("table", "product", "expected"), [
    ("2.0.0", "2.0.0", []),
    ("3.1.4", "2.0.0", []),  # higher than needed is fine
    ("1.1.0", "2.0.0", [(MAJOR, GOLD)]),
    ("2.0.0", "1.9.0", [(MAJOR, DAILY)]),  # a table's major change is its product's too
    ("0.9.0", "2.0.0", [("versions.version-backwards", GOLD)]),
])
def test_a_major_change_passes_only_with_major_bumps(table: str, product: str, expected: list[tuple[str, str]]) -> None:
    assert [(f.code, f.path) for f in run(dropped_with(table, product), layered(GOOD))] == expected


def test_outputs_removed_added_and_other_files_bump_the_product() -> None:
    good = layered(GOOD)
    bronze = "contracts/sensor-net/station-readings/bronze_readings.odcs.yaml"
    removed = edited(STATION, lambda d: d["outputPorts"].pop(0))
    del removed[bronze]
    (found,) = run(removed, good)
    assert (found.code, found.path) == (MAJOR, STATION)
    assert "$.outputPorts: output sensor-net.station-readings.bronze_readings 1.0.0 removed" in found.message

    extra = "contracts/ops-insight/daily-load/gold_extra.odcs.yaml"
    added = edited(DAILY, lambda d: d["outputPorts"].append(
        {"name": "gold_extra", "version": "1.0.0", "contractId": "ops-insight.daily-load.gold_extra"}))
    added[extra] = good[GOLD].replace(b"gold_daily_load", b"gold_extra")
    (found,) = run(added, good)
    assert (found.code, found.path) == (MINOR, DAILY)
    assert "$.outputPorts[1]: output ops-insight.daily-load.gold_extra added" in found.message
    assert run(edited(DAILY, versioned("1.1.0"), added), good) == []

    grants = "contracts/ops-insight/daily-load/grants.yaml"
    regranted = dict(good, **{grants: good[grants].replace(b"svc.load-dashboard", b"svc.other-dashboard")})
    (found,) = run(regranted, good)
    assert (found.code, found.path, found.message) == (
        PATCH, DAILY, "$.version: 1.0.0 again, but a change: grants.yaml changed; make it 1.0.1 or higher")


STATES = ("active", "paused", "deprecated", "retired")
# ARCHITECTURE-V2 4.5, written out here so a change to the module's table fails this test.
DIAGRAM = {(s, s) for s in STATES} | {
    (None, "active"), (None, "paused"), ("active", "paused"), ("paused", "active"), ("active", "deprecated"),
    ("paused", "deprecated"), ("deprecated", "active"), ("deprecated", "retired"), ("retired", None)}


def daily_at(status: str | None, version: str) -> dict[str, bytes]:
    if status is None:
        return without(layered(GOOD), DAILY)
    return edited(DAILY, lambda d: d.update(status=status, version=version))


@pytest.mark.parametrize(("was", "now"), [(w, n) for w in (None, *STATES) for n in (*STATES, None) if (w, n) != (None, None)])
def test_transitions_follow_the_lifecycle_diagram(was: str | None, now: str | None) -> None:
    found = [f for f in run(daily_at(now, "1.0.1"), daily_at(was, "1.0.0")) if f.code == "versions.transition-not-allowed"]
    assert bool(found) == ((was, now) not in DIAGRAM), found
    assert all(f.path == DAILY for f in found)


@pytest.mark.parametrize(("since", "early"), [("2026-12-31", True), ("2027-01-01", False), ("2027-02-01", False)])
def test_retirement_waits_for_the_announced_sunset(since: str, early: bool) -> None:
    deprecated = edited(DAILY, lambda d: (d.update(status="deprecated"), lifecycle(
        since="2026-11-01", reason="r", decision="ADR-056", successor="ops-insight.next", sunset="2027-01-01")(d)))
    retired = edited(DAILY, lambda d: (d.update(status="retired", version="1.0.1"), lifecycle(
        since=since, reason="r", decision="ADR-056")(d)), ungranted(layered(GOOD)))
    found = run(retired, deprecated)
    assert [f.code for f in found] == (["versions.retired-before-sunset"] if early else []) + [versions.NOT_EVALUATED]
    if early:
        assert found[0].message == (f"$.customProperties[2].value.since: retired since {since}, before the sunset 2027-01-01 "
                                    "the previous release announced; retire on or after 2027-01-01")


def test_only_a_live_reader_holds_a_retirement_back() -> None:
    retired = edited(STATION, lambda d: d.update(status="retired"))
    assert "versions.retired-while-input" in {f.code for f in run(retired, None)}
    both = edited(DAILY, lambda d: d.update(status="retired"), retired)
    assert "versions.retired-while-input" not in {f.code for f in run(both, None)}


def test_a_deprecated_product_keeps_its_readers_and_takes_no_new_one() -> None:
    deprecated = edited(STATION, lambda d: (d.update(status="deprecated"), lifecycle(
        since="2026-11-01", reason="r", decision="ADR-056", successor="sensor-net.next", sunset="2027-01-01")(d)))
    assert run(deprecated, deprecated) == []
    found = [f for f in run(deprecated, without(deprecated, DAILY)) if f.code == "versions.new-reader-of-deprecated"]
    assert [(f.path, f.message) for f in found] == [(DAILY, "$.inputPorts[0]: sensor-net.station-readings is deprecated (sunset "
                                                     "2027-01-01, successor sensor-net.next) and takes no new reader; read sensor-net.next instead")]


def test_a_reader_that_acknowledges_the_new_major_passes() -> None:
    case = CASES / "input-major-unacknowledged" / "next"
    (found,) = run(layered(GOOD, case), layered(GOOD))
    assert found.message == ("$.inputPorts[0].version: input port silver_readings was written against "
                             "sensor-net.station-readings.silver_readings 1.0.0, but the set has it at 2.0.0, 1.0.0 in the "
                             "previous release; read what major 2 changed, then set this version to 2.0.0")
    acknowledged = edited(DAILY, lambda d: d.update(version="1.0.1", inputPorts=[{**d["inputPorts"][0], "version": "2.0.0"}]),
                          layered(GOOD, case))
    assert run(acknowledged, layered(GOOD)) == []


def test_a_paused_product_may_change_what_needs_no_build() -> None:
    paused = edited(STATION, lambda d: d.update(status="paused"))
    reworded = edited(SILVER, lambda d: d.update(version="1.0.1", description={"purpose": "Reworded."}), paused)
    assert run(edited(STATION, versioned("1.0.1"), reworded), paused) == []


# --- Retirement: readers and usage (I-7) ------------------------------------------------

DEPRECATED = lifecycle(since="2026-11-01", reason="r", decision="ADR-056", successor="ops-insight.next", sunset="2027-01-01")
RETIRED = lifecycle(since="2027-01-01", reason="r", decision="ADR-056")
NOW = "2027-03-01T00:00:00Z"  # readAt: with 30 days, the window opens 2027-01-30T00:00:00Z


def retiring() -> tuple[dict[str, bytes], dict[str, bytes]]:
    """(next, previous): daily-load deprecated, then retired on its sunset with no grant."""
    previous = edited(DAILY, lambda d: (d.update(status="deprecated"), DEPRECATED(d)))
    return edited(DAILY, lambda d: (d.update(status="retired", version="1.0.1"), RETIRED(d)), ungranted(layered(GOOD))), previous


def usage(newest: str | None = None, start: str | None = "2026-12-01T00:00:00Z", days: int = 30, listed: bool = True) -> dict[str, Any]:
    return {"windowDays": days, "readAt": NOW, "historyStart": start,
            "products": {"ops-insight.daily-load": {"newestQuery": newest}} if listed else {}}


def test_a_retirement_with_grants_names_each_and_warns_without_usage() -> None:
    retired, previous = retiring()
    granted = dict(retired, **{"contracts/ops-insight/daily-load/grants.yaml": b"grants:\n  - principal: p.a\n    role: full_reader\n"
                                                                                b"  - principal: svc.b\n    role: delayed_reader\n"})
    found = run(granted, previous)
    assert [(f.code, f.severity, f.path) for f in found] == [
        ("versions.retired-with-readers", "error", DAILY), (versions.NOT_EVALUATED, "warning", DAILY)]
    assert "still grants full_reader to p.a, delayed_reader to svc.b;" in found[0].message
    assert [f.code for f in run(retired, previous)] == [versions.NOT_EVALUATED]
    assert run(retired, previous, usage()) == []  # with the file: the rule evaluated and met, no warning


@pytest.mark.parametrize(("file", "codes"), [
    (usage(), []),
    (usage(newest="2027-01-29T23:59:59Z"), []),  # just before the window
    (usage(newest="2027-01-30T00:00:00Z"), ["versions.retired-while-queried"]),  # at its start: in it
    (usage(newest="2027-02-28T12:00:00Z", days=10), ["versions.retired-while-queried"]),
    (usage(newest="2027-02-17T12:00:00Z", days=10), []),  # the window is the file's, not 30
    (usage(start="2027-01-30T00:00:00Z"), []),  # history exactly as long as the window
    (usage(start="2027-01-30T00:00:01Z"), ["versions.usage-history-short"]),
    (usage(start=None), ["versions.usage-history-short"]),  # the view empty or not built
    (usage(listed=False), ["versions.usage-history-short"]),  # not listed: fail closed, never read as unqueried
    (usage(newest="2027-02-20T08:00:00Z", start="2027-02-01T00:00:00Z"), ["versions.usage-history-short", "versions.retired-while-queried"]),
])
def test_the_usage_rule_at_its_edges(file: dict[str, Any], codes: list[str]) -> None:
    found = versions.retirement(doc_set(retiring()[0]), doc_set(retiring()[1]), file)
    assert [f.code for f in found] == codes
    assert all(f.severity == "error" and f.path == DAILY and f.message.startswith("$.status: retired, but") for f in found)


def test_only_a_retirement_is_held_to_usage() -> None:
    good, (retired, previous) = layered(GOOD), retiring()
    empty = usage(start=None, listed=False)  # what would refuse any retirement
    assert versions.retirement(doc_set(good), doc_set(good), empty) == []
    assert versions.retirement(doc_set(retired), None, empty) == []  # no previous release (CI): no transition
    assert versions.retirement(doc_set(retired), doc_set(retired), empty) == []  # retired already: not a retirement
    assert [f.code for f in versions.retirement(doc_set(retired), doc_set(previous), empty)] == ["versions.usage-history-short"]


@pytest.mark.parametrize(("file", "says"), [
    ([], "not an object of exactly windowDays, readAt, historyStart, products"),
    ({k: v for k, v in usage().items() if k != "readAt"}, "not an object of exactly"),
    (usage() | {"extra": 1}, "not an object of exactly"),
    (usage(days=0), "windowDays is 0, not an integer of at least 1"),
    (usage() | {"windowDays": True}, "windowDays is True"),
    (usage() | {"windowDays": 30.0}, "windowDays is 30.0"),
    (usage() | {"readAt": None}, "readAt is None, not an RFC 3339 time in UTC ending Z"),
    (usage() | {"readAt": "2027-03-01T00:00:00+00:00"}, "readAt is '2027-03-01T00:00:00+00:00'"),
    (usage() | {"readAt": "2027-02-30T00:00:00Z"}, "readAt is '2027-02-30T00:00:00Z'"),
    (usage(start="2026-12-01"), "historyStart is '2026-12-01', not an RFC 3339 time in UTC ending Z or null"),
    (usage() | {"products": []}, "products is not an object"),
    (usage() | {"products": {"ops-insight.daily-load": {}}}, "products.ops-insight.daily-load is not an object of exactly newestQuery"),
    (usage(newest="yesterday"), "products.ops-insight.daily-load.newestQuery is 'yesterday'"),
])
def test_a_usage_file_not_of_its_shape_is_refused(file: Any, says: str) -> None:
    assert says in (versions.usage_problem(file) or "")
    with pytest.raises(ValueError, match="usage: "):
        versions.retirement(doc_set(layered(GOOD)), None, file)


def test_k2gen_check_with_and_without_usage(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    case = CASES / "retired-while-queried"
    sets = {Path("next"): doc_set(layered(GOOD, case / "next")), Path("previous"): doc_set(layered(GOOD, case / "previous"))}
    monkeypatch.setattr(docset, "read", lambda path: sets[path])
    check = ["check", "--set", "next", "--previous", "previous"]
    assert cli.main(check) == 0  # without the file: a warning alone
    assert [line.split(" ", 2)[:2] for line in capsys.readouterr().err.splitlines()] == [["warning", versions.NOT_EVALUATED]]
    assert cli.main([*check, "--usage", str(case / "usage.json")]) == 1
    assert [line.split(" ", 2)[:2] for line in capsys.readouterr().err.splitlines()] == [["error", "versions.retired-while-queried"]]
    (tmp_path / "bad.json").write_text(json.dumps(usage(days=0)))
    (tmp_path / "text.json").write_text("not json")
    for bad, says in ((tmp_path / "bad.json", "windowDays is 0"), (tmp_path / "text.json", "Expecting value"), (tmp_path / "gone.json", "No such file")):
        assert cli.main([*check, "--usage", str(bad)]) == 2
        err = capsys.readouterr().err
        assert err.startswith(f"k2gen check: --usage {bad}: ") and says in err and len(err.splitlines()) == 1
    # a set the documents check refuses: the usage rule, like every other check, does not run on it
    monkeypatch.setattr(checks, "run", lambda docs, previous: [Finding("docs.x", "error", "p", "m")])
    assert cli.main([*check, "--usage", str(case / "usage.json")]) == 1
    assert capsys.readouterr().err == "error docs.x p: m\n"
