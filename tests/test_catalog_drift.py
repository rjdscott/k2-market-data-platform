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

    def base(refs: dict[str, int], columns: dict[int, tuple[str, ...]] | None = None) -> dict[str, Any]:
        """The base's metadata: snapshot n has schema n, whose fields are columns[n] (all of C by default)."""
        columns = columns or {}
        snaps = sorted({2, *refs.values()})
        return {"location": LOC, "current-schema-id": 2, "snapshot-log": [{"snapshot-id": s} for s in snaps],
                "refs": {"main": {"snapshot-id": 2, "type": "branch"},
                         **{name: {"snapshot-id": s, "type": "tag"} for name, s in refs.items()}},
                "snapshots": [{"snapshot-id": s, "schema-id": s, "manifest-list": f"{LOC}/metadata/snap-{s}.avro"} for s in snaps],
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

        def run(state: dict[str, Any], rel: Path = release) -> dict[str, list[str]]:
            FakeCatalog.state = state
            return cd.drift("http://fake/catalog", cd.expected(rel), newest_audited={RECORD: 2}.get, only=MINE, left=[])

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
        found = drift(lake_state(base({"audited": 2, "asof_3": 1}), at_rest()))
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
        found = drift(lake_state(base({"audited": 2, "asof_3": 1}), at_rest(**{f"{T}__asof_3": planted})))
        assert [d for d in found["differences"] if not d.startswith(f"DRIFT view {RELATION}__asof_3: ")] == [], found
        assert named(found, line), found

    def test_a_slot_view_is_held_to_the_columns_its_slots_snapshot_holds(drift: Any) -> None:
        older = {1: ("station_id", "read_at", "value", "region")}  # slot 3's day predates operator_note
        wide = drift(lake_state(base({"audited": 2, "asof_3": 1}, older), at_rest()))
        assert named(wide, f"DRIFT view {RELATION}__asof_3: SQL"), wide
        exact = drift(lake_state(base({"audited": 2, "asof_3": 1}, older), at_rest(**{f"{T}__asof_3": stored(view(3), older[1])})))
        assert exact["differences"] == [], exact

    def test_a_slot_view_mid_publish_may_hold_the_columns_main_holds_as_well(drift: Any) -> None:
        """The day's slot view narrowed before the tag commit: its slot's columns that main holds too
        (the new build, 2, dropped operator_note, which slot 3's old snapshot, 1, holds)."""
        four = ("station_id", "read_at", "value", "region")
        table = base({"audited": 2, "asof_3": 1}, {2: four})
        narrowed = at_rest(**{T: stored(view(), four), f"{T}__asof_3": stored(view(3), four)})
        assert drift(lake_state(table, narrowed))["differences"] == []
        assert drift(lake_state(table, at_rest(**{T: stored(view(), four)})))["differences"] == []  # or not yet narrowed
        below = at_rest(**{T: stored(view(), four), f"{T}__asof_3": stored(view(3), four[:3])})
        assert named(drift(lake_state(table, below)), f"DRIFT view {RELATION}__asof_3: SQL")

    def test_a_slot_tag_with_no_view_is_drift(drift: Any) -> None:
        found = drift(lake_state(base({"audited": 2, "asof_3": 1}), at_rest(**{f"{T}__asof_3": None})))
        assert found["differences"] == [f"DRIFT view {RELATION}__asof_3 ({W}.{NS}.{T}__asof_3): missing; its base holds its slot's tag asof_3"]

    def test_a_slot_whose_snapshot_holds_no_column_of_the_contract_has_no_view(drift: Any) -> None:
        table = base({"audited": 2, "asof_3": 1}, {1: ("renamed",)})
        standing = drift(lake_state(table, at_rest()))
        assert named(standing, "asof_3's snapshot 1 holds no column of the contract, so no view of that slot may stand")
        gone = drift(lake_state(table, at_rest(**{f"{T}__asof_3": None})))
        assert gone["differences"] == [] and any("asof_3's snapshot 1 holds no column" in p for p in gone["pending"])

    def test_a_planted_view_beside_the_slots_is_still_named(drift: Any) -> None:
        found = drift(lake_state(base({"audited": 2, "asof_3": 1}), at_rest(**{f"{T}__asof_8": stored(view(3))})))
        assert named(found, f"DRIFT view {W}.{NS}.{T}__asof_8: the release declares no such view")

    def test_a_release_without_slots_reads_as_before(drift: Any, slotless: Path) -> None:
        """No `slots` key: no slot line at all, every other line as with slots; a slot view in the
        catalog is then a view that release does not declare."""
        lines = drift(lake_state(base({"audited": 2}), at_rest(**{f"{T}__asof_3": None})), slotless)
        assert lines == {"differences": [], "pending": [], "skipped": [], "left": []}
        with_slots = drift(lake_state(base({"audited": 2}), at_rest(**{f"{T}__asof_3": None})))
        assert {k: [x for x in v if "__asof_" not in x] for k, v in with_slots.items()} == lines
        assert named(drift(lake_state(base({"audited": 2, "asof_3": 1}), at_rest()), slotless),
                     f"DRIFT view {W}.{NS}.{T}__asof_3: the release declares no such view")

    def test_left_by_lists_a_releases_slot_views_with_their_owner(release: Path, slotless: Path) -> None:
        (release / model.MANIFEST).write_text("{}\n")
        (slotless / model.MANIFEST).write_text("{}\n")
        left = cd.left_by(release)["views"]
        assert left[W, NS, f"{T}__asof_7"] == "pub_station_readings" and left[W, NS, T] == "pub_station_readings"
        assert not [v for v in cd.left_by(slotless)["views"] if "__asof_" in v[2]]
