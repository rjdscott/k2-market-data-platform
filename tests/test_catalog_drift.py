"""The catalog drift check's day slots (I-9; scripts/verify/catalog_drift.py), on a release the
lake emitter compiles from k2gen's good fixture set and a catalog faked in memory.

Each slot view is held as its reader view is, over the columns its own tag `asof_<i>` holds; a
slot view whose tag is absent is PENDING, never drift; a release with no `slots` key reads as
it always did. The root suite has no k2gen, so the module reruns itself in platform/k2gen's
locked environment (as tests/test_deploy.py does).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import date
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parent.parent

try:
    import k2gen  # noqa: F401
except ImportError:
    if os.environ.get("K2_DRIFT_TESTS_INNER"):  # the rerun itself lacks it: fail, never recurse
        raise

    def test_catalog_drift_cases_in_the_k2gen_environment() -> None:
        p = subprocess.run(["uv", "run", "--project", "platform/k2gen", "--locked", "-q", "python", "-m", "pytest", "-q",
                            "-p", "no:cacheprovider", str(Path(__file__).relative_to(ROOT))],
                           cwd=ROOT, capture_output=True, text=True, env={**os.environ, "K2_DRIFT_TESTS_INNER": "1"})
        assert p.returncode == 0, p.stdout[-8000:] + p.stderr[-2000:]
else:
    from k2gen import docset, model
    from k2gen.emit import lake

    sys.path.insert(0, str(ROOT / "scripts" / "verify"))
    sys.path.insert(0, str(ROOT / "platform" / "k2gen" / "tests"))
    import catalog_drift as cd
    from test_release import write_set  # the good fixture set as `k2gen docset` writes it

    W, NS, BASE_NS, T = "sensor_net", "station_readings", "station_readings__base", "silver_readings"
    RELATION, BASE = f"{W}.{NS}.{T}", f"{W}.{BASE_NS}.{T}"
    RECORD = f"{W}_build.{BASE_NS}.{T}"
    MINE = {(W, NS), (W, BASE_NS)}
    C = ("station_id", "read_at", "value", "region", "operator_note")
    LOC = "s3://lake/sensor_net/silver-uuid"

    @pytest.fixture(scope="module")
    def release(tmp_path_factory: pytest.TempPathFactory) -> Path:
        """The good set compiled by the lake emitter, beside a rules file granting nothing."""
        root = tmp_path_factory.mktemp("release")
        write_set(root / model.DOCUMENTS_DIR, {})
        for path, text in lake.emit(model.load(docset.read(root / model.DOCUMENTS_DIR))).items():
            (root / path).parent.mkdir(parents=True, exist_ok=True)
            (root / path).write_text(text)
        (root / "compiled/trino/rules.json").write_text('{"tables": []}\n')
        return root

    @pytest.fixture(scope="module")
    def slotless(release: Path, tmp_path_factory: pytest.TempPathFactory) -> Path:
        """The same release as one compiled before I-9: views.json has no `slots` key."""
        root = tmp_path_factory.mktemp("slotless")
        subprocess.run(["cp", "-a", f"{release}/.", str(root)], check=True)
        views = json.loads((root / model.VIEWS).read_text())
        (root / model.VIEWS).write_text(json.dumps({"views": views["views"]}, indent=2, sort_keys=True) + "\n")
        return root

    def view(i: int | None = None) -> model.View:
        if i is None:
            return model.View(RELATION, BASE, C, "pub_station_readings")
        return model.View(model.slot_view_relation(RELATION, i), BASE, C, "pub_station_readings", i, RELATION)

    def stored(v: model.View, columns: tuple[str, ...] = C, owner: str | None = "pub_station_readings",
               dialects: tuple[str, ...] = ("trino",)) -> dict[str, Any]:
        """A view's metadata as Lakekeeper serves it: Trino stores the SQL reformatted, here upper-cased."""
        sql = lake.view_sql(v, list(columns)).replace("SELECT", "select\n ")
        return {"current-version-id": 1, "properties": {cd.OWNER_PROPERTY: owner} if owner else {},
                "versions": [{"version-id": 1, "representations": [{"type": "sql", "sql": sql, "dialect": d} for d in dialects]}]}

    # At rest: audited on 2, today's (2026-11-30's) slot 3 on 1, an earlier publish, under its marker.
    TODAY = date(2026, 11, 30)
    SLOT3 = {"audited": 2, "asof_3": 1, "asof_3_20261130": 1}

    def base(refs: dict[str, int], columns: dict[int, tuple[str, ...]] | None = None, types: dict[str, str] | None = None,
             log: tuple[int, ...] | None = None, foreign: tuple[int, ...] = ()) -> dict[str, Any]:
        """The base's metadata: snapshot n has schema n, whose fields are columns[n] (all of C by default);
        every ref a tag unless `types` says otherwise; the log every snapshot unless `log` says; a
        snapshot in `foreign` another table's files."""
        columns, types = columns or {}, types or {}
        snaps = sorted({2, *refs.values()})
        def where(s: int) -> str:
            return f"{'s3://lake/other-uuid' if s in foreign else LOC}/metadata/snap-{s}.avro"
        return {"location": LOC, "current-schema-id": 2, "snapshot-log": [{"snapshot-id": s} for s in (snaps if log is None else log)],
                "refs": {"main": {"snapshot-id": 2, "type": "branch"},
                         **{name: {"snapshot-id": s, "type": types.get(name, "tag")} for name, s in refs.items()}},
                "snapshots": [{"snapshot-id": s, "schema-id": s, "manifest-list": where(s)} for s in snaps],
                "schemas": [{"schema-id": s, "fields": [{"name": c} for c in columns.get(s, C)]} for s in snaps]}

    class FakeCatalog:
        """One warehouse in memory: {namespace: {"tables": {name: metadata}, "views": {name: metadata}}}."""

        state: dict[str, Any] = {}

        def __init__(self, uri: str, warehouse: str) -> None:
            self.w = self.state[warehouse]

        def namespaces(self) -> list[str]:
            return list(self.w)

        def tables(self, ns: str) -> list[str]:
            return list(self.w[ns]["tables"])

        def views(self, ns: str) -> list[str]:
            return list(self.w[ns]["views"])

        def table(self, ns: str, t: str) -> dict[str, Any] | None:
            return self.w.get(ns, {}).get("tables", {}).get(t)

        def view(self, ns: str, v: str) -> dict[str, Any] | None:
            return self.w.get(ns, {}).get("views", {}).get(v)

    def lake_state(table: dict[str, Any], views: dict[str, Any]) -> dict[str, Any]:
        return {W: {NS: {"tables": {}, "views": views}, BASE_NS: {"tables": {T: table}, "views": {}}}}

    def at_rest(**views: Any) -> dict[str, Any]:
        """Published, the main view over `audited` (2) and slot 3's view over asof_3 (1); `views` adds or
        (None) removes a view by name."""
        found = {T: stored(view()), f"{T}__asof_3": stored(view(3))}
        for name, meta in views.items():
            if meta is None:
                found.pop(name)
            else:
                found[name] = meta
        return found

    @pytest.fixture
    def drift(monkeypatch: pytest.MonkeyPatch, release: Path) -> Any:
        monkeypatch.setattr(cd, "Catalog", FakeCatalog)
        monkeypatch.delenv(cd.LEFT_ENV, raising=False)

        def run(state: dict[str, Any], rel: Path = release, audited: set[int] | None = frozenset({1, 2}),
                today: date = TODAY) -> dict[str, list[str]]:
            FakeCatalog.state = state
            snapshots = None if audited is None else {RECORD: set(audited)}.__getitem__
            return cd.drift("http://fake/catalog", cd.expected(rel), newest_audited={RECORD: 2}.get, only=MINE, left=[],
                            audited_snapshots=snapshots, today=today)

        return run

    def named(found: dict[str, list[str]], text: str) -> bool:
        return any(text in line for line in found["differences"])

    # --- the slot views (B1-S6a) -------------------------------------------------------------

    def test_the_slot_views_are_read_from_views_json_slots_and_held_to_their_own_tag(release: Path) -> None:
        want = cd.expected(release)
        slots = want["slots"][W, NS]
        assert sorted(slots) == [f"{T}__asof_{i}" for i in range(8)]
        assert slots[f"{T}__asof_5"] == {"view": view(5), "base": (BASE_NS, T), "record": RECORD, "tag": "asof_5"}
        assert set(want["views"][W, NS]) == {T}  # never among the reader views

    def test_a_catalog_at_rest_is_clean_and_each_slot_without_its_tag_is_pending(drift: Any) -> None:
        found = drift(lake_state(base(SLOT3), at_rest()))
        assert found["differences"] == [], found
        assert sorted(found["pending"]) == sorted(
            f"PENDING view {RELATION}__asof_{i}: its base {BASE} holds no asof_{i} tag, so the view fails closed at its guard"
            for i in range(8) if i != 3)

    def test_a_slot_view_without_its_tag_is_pending_never_drift(drift: Any) -> None:
        """A base a full refresh or a restore recreated has lost its slots; the view fails closed."""
        found = drift(lake_state(base({"audited": 2}), at_rest()))
        assert found["differences"] == [] and len(found["pending"]) == 8

    def test_the_generated_sql_takes_the_tag_from_the_view_never_a_snapshot_id() -> None:
        """The signature line: view_sql keeps two parameters, so the drift check never passes it the
        tagged snapshot id, and a slot view's SQL names its slot's tag."""
        assert cd.generated_sql(view(3), list(C), 1) == lake.view_sql(view(3), list(C))
        assert "FOR VERSION AS OF 'asof_3'" in cd.generated_sql(view(3), list(C), 1)
        assert cd.generated_sql(view(), list(C), 1) == lake.view_sql(view(), list(C))

    @pytest.mark.parametrize(("planted", "line"), [
        (stored(view()), "SQL"),  # the main view's SQL, over `audited`: today's rows served as the slot's day
        (stored(view(4)), "SQL"),  # another slot's tag
        (stored(view(3), owner="pub_x"), "trino.run-as-owner 'pub_x'"),
        (stored(view(3), owner=None), "an invoker view"),
        (stored(view(3), dialects=("trino", "spark")), "representations"),
        (stored(view(3), columns=("station_id", "value")), "SQL"),  # narrowed below what its snapshot holds
    ], ids=["audited", "other slot", "owner", "invoker", "dialects", "narrowed"])
    def test_each_wrong_slot_view_is_named(drift: Any, planted: dict[str, Any], line: str) -> None:
        found = drift(lake_state(base(SLOT3), at_rest(**{f"{T}__asof_3": planted})))
        assert [d for d in found["differences"] if not d.startswith(f"DRIFT view {RELATION}__asof_3: ")] == [], found
        assert named(found, line), found

    def test_a_slot_view_is_held_to_the_columns_its_slots_snapshot_holds(drift: Any) -> None:
        older = {1: ("station_id", "read_at", "value", "region")}  # slot 3's day predates operator_note
        wide = drift(lake_state(base(SLOT3, older), at_rest()))
        assert named(wide, f"DRIFT view {RELATION}__asof_3: SQL"), wide
        exact = drift(lake_state(base(SLOT3, older), at_rest(**{f"{T}__asof_3": stored(view(3), older[1])})))
        assert exact["differences"] == [], exact

    def test_a_slot_view_mid_publish_may_hold_the_columns_main_holds_as_well(drift: Any) -> None:
        """The day's slot view narrowed before the tag commit: its slot's columns that main holds too
        (the new build, 2, dropped operator_note, which slot 3's old snapshot, 1, holds)."""
        four = ("station_id", "read_at", "value", "region")
        table = base(SLOT3, {2: four})
        narrowed = at_rest(**{T: stored(view(), four), f"{T}__asof_3": stored(view(3), four)})
        assert drift(lake_state(table, narrowed))["differences"] == []
        assert drift(lake_state(table, at_rest(**{T: stored(view(), four)})))["differences"] == []  # or not yet narrowed
        below = at_rest(**{T: stored(view(), four), f"{T}__asof_3": stored(view(3), four[:3])})
        assert named(drift(lake_state(table, below)), f"DRIFT view {RELATION}__asof_3: SQL")

    def test_a_slot_tag_with_no_view_is_drift(drift: Any) -> None:
        found = drift(lake_state(base(SLOT3), at_rest(**{f"{T}__asof_3": None})))
        assert found["differences"] == [f"DRIFT view {RELATION}__asof_3 ({W}.{NS}.{T}__asof_3): missing; its base holds its slot's tag asof_3"]

    def test_a_slot_whose_snapshot_holds_no_column_of_the_contract_has_no_view(drift: Any) -> None:
        table = base(SLOT3, {1: ("renamed",)})
        standing = drift(lake_state(table, at_rest()))
        assert named(standing, "asof_3's snapshot 1 holds no column of the contract, so no view of that slot may stand")
        gone = drift(lake_state(table, at_rest(**{f"{T}__asof_3": None})))
        assert gone["differences"] == [] and any("asof_3's snapshot 1 holds no column" in p for p in gone["pending"])

    def test_a_planted_view_beside_the_slots_is_still_named(drift: Any) -> None:
        found = drift(lake_state(base(SLOT3), at_rest(**{f"{T}__asof_8": stored(view(3))})))
        assert named(found, f"DRIFT view {W}.{NS}.{T}__asof_8: the release declares no such view")

    def test_a_release_without_slots_reads_as_before(drift: Any, slotless: Path) -> None:
        """No `slots` key: no slot line at all, every other line as with slots; a slot view in the
        catalog is then a view that release does not declare."""
        lines = drift(lake_state(base({"audited": 2}), at_rest(**{f"{T}__asof_3": None})), slotless)
        assert lines == {"differences": [], "pending": [], "skipped": [], "left": []}
        with_slots = drift(lake_state(base({"audited": 2}), at_rest(**{f"{T}__asof_3": None})))
        assert {k: [x for x in v if "__asof_" not in x] for k, v in with_slots.items()} == lines
        assert named(drift(lake_state(base(SLOT3), at_rest()), slotless),
                     f"DRIFT view {W}.{NS}.{T}__asof_3: the release declares no such view")

    def test_left_by_lists_a_releases_slot_views_with_their_owner(release: Path, slotless: Path) -> None:
        (release / model.MANIFEST).write_text("{}\n")
        (slotless / model.MANIFEST).write_text("{}\n")
        left = cd.left_by(release)["views"]
        assert left[W, NS, f"{T}__asof_7"] == "pub_station_readings" and left[W, NS, T] == "pub_station_readings"
        assert not [v for v in cd.left_by(slotless)["views"] if "__asof_" in v[2]]

    # --- the slots' refs (B1-S6b) ------------------------------------------------------------

    WHERE = f"DRIFT tag {BASE}: "

    def refs_only(found: dict[str, list[str]]) -> list[str]:
        return [d for d in found["differences"] if d.startswith(f"DRIFT tag {BASE}")]

    def test_a_slot_tag_is_held_to_the_snapshots_its_audited_run_records_name(drift: Any) -> None:
        assert drift(lake_state(base(SLOT3), at_rest()), audited={1, 2})["differences"] == []
        moved = drift(lake_state(base(SLOT3), at_rest()), audited={2})
        assert moved["differences"] == [f"DRIFT tag {BASE} asof_3 = 1: no audited run record of {RECORD} names that "
                                        "snapshot; a slot no recorded publish moved"]

    def test_without_an_audited_snapshots_reader_each_slot_tag_is_a_skip_never_a_pass(drift: Any) -> None:
        found = drift(lake_state(base(SLOT3), at_rest()), audited=None)
        assert found["differences"] == [] and found["skipped"] == [
            f"SKIP tag {BASE} asof_3 = 1 against its audited run records: no audited-snapshots reader given (k2runs.audited_snapshots)"]

    def test_the_run_records_are_read_once_per_base(monkeypatch: pytest.MonkeyPatch, release: Path) -> None:
        monkeypatch.setattr(cd, "Catalog", FakeCatalog)
        FakeCatalog.state = lake_state(base(SLOT3 | {"asof_2": 1, "asof_2_20261129": 1}), at_rest())
        asked: list[str] = []
        found = cd.drift("http://fake/catalog", cd.expected(release), newest_audited={RECORD: 2}.get, only=MINE, left=[],
                         audited_snapshots=lambda t: asked.append(t) or {1, 2}, today=TODAY)
        assert asked == [RECORD] and refs_only(found) == []

    @pytest.mark.parametrize(("refs", "types", "line"), [
        ({"asof_4_20261123": 1}, {}, "marker 'asof_4_20261123' with no slot tag asof_4"),
        ({"asof_3_20261130": 2}, {}, "marker 'asof_3_20261130' on snapshot 2, its slot tag asof_3 on 1"),
        ({"asof_3_20261122": 1}, {}, "slot 3 has 2 markers (asof_3_20261122, asof_3_20261130); a slot holds one day"),
        ({"asof_3_20261131": 1, "asof_3_20261130": None}, {}, "marker 'asof_3_20261131': 20261131 is not a real day"),
        ({"asof_3_20261129": 1, "asof_3_20261130": None}, {}, "marker 'asof_3_20261129': 2026-11-29 is a day of slot 2, not 3"),
        ({"asof_3_20261208": 1, "asof_3_20261130": None}, {}, "marker 'asof_3_20261208': 2026-12-08 is after today, 2026-11-30"),
        ({"asof_3_20261130": 1}, {"asof_3_20261130": "branch"}, "'asof_3_20261130' is a branch, not a tag"),
        ({}, {"asof_3": "branch"}, "'asof_3' is a branch, not a tag"),
        ({"asof_8": 1}, {}, "'asof_8' is neither a day slot's tag"),
        ({"asof_03": 1}, {}, "'asof_03' is neither"),
        ({"asof_3_2026113": 1}, {}, "'asof_3_2026113' is neither"),
        ({"asof_03_20261130": 1}, {}, "'asof_03_20261130' is neither"),
        ({"asof_3_20261130_x": 1}, {}, "'asof_3_20261130_x' is neither"),
        ({"asof_": 1}, {}, "'asof_' is neither"),
    ], ids=["marker without slot", "marker elsewhere", "second marker", "not a day", "other slot's day", "after today",
            "marker branch", "slot branch", "slot 8", "padded slot", "short date", "padded marker", "suffix", "bare prefix"])
    def test_each_wrong_slot_ref_is_named(drift: Any, refs: dict[str, int | None], types: dict[str, str], line: str) -> None:
        held = {k: v for k, v in (SLOT3 | refs).items() if v is not None}  # None: SLOT3's ref taken away
        found = drift(lake_state(base(held, types=types), at_rest()))
        assert any(d.startswith(WHERE) and line in d for d in found["differences"]), found
        assert len(refs_only(found)) == 1, found

    def test_a_grafted_slot_tag_is_named(drift: Any) -> None:
        found = drift(lake_state(base(SLOT3, foreign=(1,)), at_rest()))
        assert any("'asof_3' names snapshot 1, whose manifest list is outside" in d for d in refs_only(found)), found

    def test_a_slot_tag_out_of_the_snapshot_log_is_no_drift(drift: Any) -> None:
        """Expiry drops every log entry before an expired snapshot, so a slot days old leaves the log;
        `audited` is still held to it."""
        assert drift(lake_state(base(SLOT3, log=(2,)), at_rest()))["differences"] == []
        assert any("never this table's main" in d for d in drift(lake_state(base(SLOT3, log=(1,)), at_rest()))["differences"])

    def test_a_slot_tag_with_no_marker_is_pending_never_drift(drift: Any) -> None:
        found = drift(lake_state(base({"audited": 2, "asof_3": 1}), at_rest()))
        assert found["differences"] == []
        assert f"PENDING tag {BASE} asof_3: no marker names the day it holds, so k2-api never picks it" in found["pending"]

    def test_a_marker_of_today_and_one_of_a_past_day_in_its_own_slot_pass(drift: Any) -> None:
        past = {"asof_4": 1, "asof_4_20261123": 1, "asof_2": 2, "asof_2_20261129": 2}
        assert drift(lake_state(base(SLOT3 | past), at_rest(**{f"{T}__asof_4": stored(view(4)), f"{T}__asof_2": stored(view(2))})),
                     today=TODAY)["differences"] == []
        assert drift(lake_state(base(SLOT3), at_rest()), today=date(2026, 11, 29))["differences"] == [
            f"{WHERE}marker 'asof_3_20261130': 2026-11-30 is after today, 2026-11-29"]

    def test_a_base_of_a_release_without_slots_has_its_refs_unchecked(drift: Any, slotless: Path) -> None:
        """A release before I-9 reads as it always did: its bases' `asof_` refs are not its own."""
        found = drift(lake_state(base({"audited": 2, "asof_9": 1}), at_rest(**{f"{T}__asof_3": None})), slotless)
        assert found == {"differences": [], "pending": [], "skipped": [], "left": []}

    def test_a_checkout_script_reads_a_release_before_i9_with_that_releases_k2gen(monkeypatch: pytest.MonkeyPatch,
                                                                                  slotless: Path) -> None:
        """deploy runs this file from its checkout with the release's own k2gen (deploy.drift), whose View
        has the four fields alone when the release predates I-9: a rollback to one still reads."""
        import dataclasses

        @dataclasses.dataclass(frozen=True)
        class OldView:
            relation: str
            base: str
            columns: tuple[str, ...]
            owner: str

        monkeypatch.setattr(model, "View", OldView)
        assert cd.expected(slotless)["views"][W, NS][T]["view"] == OldView(RELATION, BASE, C, "pub_station_readings")

    def test_runs_gives_both_readers_on_one_connection_as_svc_runs(monkeypatch: pytest.MonkeyPatch) -> None:
        sys.path.insert(0, str(ROOT / "platform" / "runs"))
        import k2runs

        class Cur:
            def execute(self, sql: str, params: list[str]) -> None:
                self.sql = sql

            def fetchall(self) -> list[tuple[int]]:
                return [(1,), (2,)] if "DISTINCT" in self.sql else [(2,)]

        made: list[str] = []
        monkeypatch.setattr(k2runs, "connect", lambda user, password_file, ca: made.append(user) or type("C", (), {"cursor": lambda s: Cur()})())
        monkeypatch.delenv("K2_RUNS_USER", raising=False)
        readers = cd.runs_readers("pw", "ca")
        assert readers["newest_audited"](RECORD) == 2 and readers["audited_snapshots"](RECORD) == {1, 2} and made == ["svc.runs"]

    # --- a slot past its life (B1-S9) --------------------------------------------------------

    SLOT2 = {"asof_2": 1, "asof_2_20261121": 1}  # slot 2's day, 2026-11-21: nine days before TODAY, eight before the 29th

    def test_a_slot_past_eight_days_with_no_view_is_pending_and_at_eight_its_view_is_still_due(drift: Any) -> None:
        stale = drift(lake_state(base(SLOT3 | SLOT2), at_rest()))
        assert stale["differences"] == [], stale
        assert f"PENDING view {RELATION}__asof_2: its day 2026-11-21 is more than 8 days before 2026-11-30; maintain drops the slot" \
            in stale["pending"]
        due = drift(lake_state(base(SLOT3 | SLOT2), at_rest()), today=date(2026, 11, 29))  # slot 3's marker is then a day ahead too
        assert f"DRIFT view {RELATION}__asof_2 ({W}.{NS}.{T}__asof_2): missing; its base holds its slot's tag asof_2" in due["differences"]
        assert not any("__asof_2: its day" in p for p in due["pending"])

    def test_a_slot_view_standing_past_its_life_is_pending_until_maintain_and_still_held_to_its_sql(drift: Any) -> None:
        standing = drift(lake_state(base(SLOT3 | SLOT2), at_rest(**{f"{T}__asof_2": stored(view(2))})))
        assert standing["differences"] == [] and any("__asof_2: its day 2026-11-21" in p for p in standing["pending"])
        tampered = drift(lake_state(base(SLOT3 | SLOT2), at_rest(**{f"{T}__asof_2": stored(view(2), owner="pub_x")})))
        assert any(f"DRIFT view {RELATION}__asof_2: trino.run-as-owner 'pub_x'" in d for d in tampered["differences"]), tampered
