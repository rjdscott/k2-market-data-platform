"""The access suite's day slots (I-9, B1-S8; scripts/access_verify.py): a row's stand-in for the newest
slot, resolved from the base's refs; the stage's slots, a publish's own and each one a row names by
number; a slot view a release declares is a relation of it and never a planted view. The root suite
has no k2gen, so the module reruns itself in platform/k2gen's locked environment."""

from __future__ import annotations

import dataclasses
import json
import os
import subprocess
import sys
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]

try:
    import k2gen  # noqa: F401
except ImportError:
    if os.environ.get("K2_SLOT_ROWS_INNER"):
        raise

    def test_slot_rows_in_the_k2gen_environment() -> None:
        p = subprocess.run(["uv", "run", "--project", "platform/k2gen", "--locked", "-q", "python", "-m", "pytest", "-q",
                            "-p", "no:cacheprovider", str(Path(__file__).relative_to(ROOT))],
                           cwd=ROOT, capture_output=True, text=True, env={**os.environ, "K2_SLOT_ROWS_INNER": "1"})
        assert p.returncode == 0, p.stdout[-8000:] + p.stderr[-2000:]
else:
    from k2gen import model

    sys.path.insert(0, str(ROOT / "scripts"))
    sys.path.insert(0, str(ROOT / "platform/k2gen/tests"))
    import access_verify as av
    from test_emit_lake import load, repository_set

    TODAY = date(2026, 11, 30)  # slot 3
    VIEW, BASE = "governance.access_canary.events", "governance.access_canary__base.events"

    def test_the_newest_slot_is_the_newest_marker_standing_on_its_tag_within_eight_days() -> None:
        refs = {"main": 9, "audited": 9, "asof_3": 9, "asof_3_20261130": 9, "asof_1": 7, "asof_1_20261128": 7}
        assert av.newest_slot(refs, TODAY) == 3
        assert av.newest_slot({**refs, "asof_3": 8}, TODAY) == 1  # slot 3's marker is not on its tag's snapshot
        assert av.newest_slot({"asof_2": 5, "asof_2_20261121": 5}, TODAY) is None  # nine days: past its life (B1-S9)
        assert av.newest_slot({"asof_2": 5, "asof_2_20261121": 5}, TODAY - timedelta(days=1)) == 2  # eight days stands
        assert av.newest_slot({"asof_3": 9}, TODAY) is None and av.newest_slot({}, TODAY) is None  # no marker: never picked

    def test_a_rows_stand_in_is_resolved_in_its_table_and_its_statement_or_it_says_why() -> None:
        newest = {BASE: 3}.get
        read = model.TableExpectation("p.canary-full", f"{VIEW}__asof_newest", ("sql",), ("id",), (), None, None)
        done, why = av.resolve(read, newest, {VIEW: BASE})
        assert why is None and done.table == f"{VIEW}__asof_3" and done.visible == ("id",)
        versioned = model.StatementExpectation("p.canary-full", f"SELECT * FROM {VIEW}__asof_newest FOR VERSION AS OF 1", "error", {})
        assert av.resolve(versioned, newest, {VIEW: BASE})[0].sql == f"SELECT * FROM {VIEW}__asof_3 FOR VERSION AS OF 1"
        by_tag = model.StatementExpectation("p.canary-full", f"SELECT * FROM {BASE} FOR VERSION AS OF 'asof_newest'", "denied", {})
        assert av.resolve(by_tag, newest, {VIEW: BASE})[0].sql == f"SELECT * FROM {BASE} FOR VERSION AS OF 'asof_3'"
        kept, why = av.resolve(read, {BASE: None}.get, {VIEW: BASE})
        assert kept is read and "no day slot of governance.access_canary__base.events holds a marker" in why
        def unreadable(base: str) -> int | None:
            raise LookupError(f"svc.platform could not read {base}$refs: PERMISSION_DENIED")
        assert av.resolve(by_tag, unreadable, {})[1] == f"svc.platform could not read {BASE}$refs: PERMISSION_DENIED"
        assert "no day slot of governance.access_canary.other" in av.resolve(
            dataclasses.replace(read, table="governance.access_canary.other__asof_newest"), newest, {VIEW: BASE})[1]  # no base listed
        plain = model.DeniedExpectation("p.canary-full", BASE, ("sql",))
        assert av.resolve(plain, newest, {}) == (plain, None)
        assert av.NEWEST == model.SLOT_NEWEST and f"{VIEW}__{model.slot_tag(model.SLOT_NEWEST)}" == f"{VIEW}__asof_newest"

    def test_the_stage_sets_todays_slot_and_each_one_a_row_names_on_its_newest_day() -> None:
        rows = [model.TableExpectation("p.canary-full", f"{VIEW}__asof_4", ("sql",), ("id",), (), None, None),
                model.StatementExpectation("p.canary-full", f"SELECT * FROM {BASE} FOR VERSION AS OF 'asof_6'", "denied", {}),
                model.DeniedExpectation("p.canary-full", BASE, ("sql",))]
        named = av.named_slots(rows, {VIEW: BASE})
        assert named == {BASE: {4, 6}}
        slots = av.day_slots(TODAY, named[BASE] | {3})
        assert model.slot_of(TODAY) == 3  # 2026-11-30
        assert slots == [(3, TODAY), (4, date(2026, 11, 23)), (6, date(2026, 11, 25))]  # each on its newest day, 7 and 5 back
        assert all(model.marker_day(model.slot_marker(i, d)) == (i, d) and not model.slot_stale(d, TODAY) for i, d in slots)
        change = av.first_publish("access_canary__base", "events", 41, slots[:2])
        assert [r["ref"] for r in change["requirements"]] == ["main", "audited", "asof_3", "asof_4"]
        assert all(r["snapshot-id"] is None for r in change["requirements"][1:])
        assert [(u["ref-name"], u["snapshot-id"]) for u in change["updates"]] == [
            ("audited", 41), ("asof_3", 41), ("asof_3_20261130", 41), ("asof_4", 41), ("asof_4_20261123", 41)]

    @pytest.fixture(scope="module")
    def m():
        return load(repository_set())

    def test_a_slot_view_is_a_relation_of_the_release_and_never_a_planted_view(m) -> None:
        rels = av.relations(m)
        t = rels[VIEW]
        assert all(rels[model.slot_view_relation(VIEW, i)] is t for i in range(model.ASOF_SLOTS))
        for name in ("events__asof_3", "events__asof_newest"):
            assert av.planted(model.DeniedExpectation("svc.platform", f"governance.access_canary.{name}", ("sql",)), m) is None
        assert av.planted(model.DeniedExpectation("p.canary-full", "governance.access_canary.foreign_view", ("sql",)), m) is not None
        assert av.unknown(model.DeniedExpectation("svc.platform", f"{VIEW}__asof_3", ("sql",)), m) is None

    class Trino:
        """Each statement answered by `answer(user, sql)`; records (user, sql)."""

        def __init__(self, answer):
            self.answer, self.seen = answer, []

        def run(self, user, sql, session=None):
            self.seen.append((user, sql))
            return self.answer(user, sql)

        def ok(self, user, sql):
            return self.run(user, sql).rows

    def test_the_resolver_reads_each_bases_refs_once_as_a_refs_reader_and_says_why_it_cannot(tmp_path, monkeypatch) -> None:
        assert av.REFS_READER in model.REFS_READERS
        (tmp_path / model.VIEWS).parent.mkdir(parents=True)
        (tmp_path / model.VIEWS).write_text(json.dumps({"views": [{"relation": VIEW, "base": BASE}]}))
        day = datetime.now(UTC).date()  # the resolver's day: UTC, not this host's
        refs = [["audited", "9"], [model.slot_tag(model.slot_of(day)), "9"], [model.slot_marker(model.slot_of(day), day), "9"]]
        trino = Trino(lambda user, sql: av.Answer(rows=refs))
        newest, base_of = av.resolver(trino, tmp_path)
        assert base_of == {VIEW: BASE} and newest(BASE) == newest(BASE) == model.slot_of(day)
        assert trino.seen == [("svc.platform", 'SELECT name, snapshot_id FROM "governance"."access_canary__base"."events$refs" WHERE type = \'TAG\'')]
        newest, _ = av.resolver(Trino(lambda user, sql: av.Answer(error="PERMISSION_DENIED", message="no")), tmp_path)
        with pytest.raises(LookupError, match="could not read governance.access_canary__base.events.refs"):
            newest(BASE)

        def locked(user, sql):
            raise av.NoPassword("svc.platform.password")
        newest, _ = av.resolver(Trino(locked), tmp_path)
        with pytest.raises(LookupError, match="no password for svc.platform"):
            newest(BASE)

    def test_a_row_reads_the_slot_its_stand_in_stands_for_or_fails_saying_why(m) -> None:
        read = next(e for e in m.expectations if isinstance(e, model.TableExpectation) and e.table == VIEW)
        read = dataclasses.replace(read, table=f"{VIEW}__asof_newest", via=("sql",))
        trino = Trino(lambda user, sql: av.Answer(rows=[[0]], columns=[(c, "varchar") for c in read.visible]))
        v, why = av.verdict(trino, {}, m, Path("."), "release", read, ({BASE: 5}.get, {VIEW: BASE}))
        assert trino.seen and all('"events__asof_5"' in sql for _, sql in trino.seen), trino.seen
        assert why.endswith(f"(read as {VIEW}__asof_5)"), why
        v, why = av.verdict(Trino(lambda user, sql: pytest.fail(sql)), {}, m, Path("."), "release", read, ({BASE: None}.get, {VIEW: BASE}))
        assert v == "FAIL" and why.startswith("its day slot stand-in: no day slot of governance.access_canary__base.events"), why
        v, why = av.verdict(Trino(lambda user, sql: pytest.fail(sql)), {}, m, Path("."), "live",
                            dataclasses.replace(read, principal="p.analyst-a"), ({BASE: None}.get, {VIEW: BASE}))
        assert v == "SKIP" and "password is its owner's" in why, why  # a row the live run skips stays skipped

    def test_a_release_whose_own_k2gen_predates_the_slots_still_runs(m, monkeypatch) -> None:
        """The live suite runs this file from the checkout with the release's own k2gen (its tools image):
        one from before I-9 names no slot, and one from before the stand-in (B1-S8) only the slots."""
        monkeypatch.delattr(model, "SLOT_NEWEST")
        assert av.slot_names(VIEW, newest=True) == [*(f"{VIEW}__asof_{i}" for i in range(8)), f"{VIEW}__asof_newest"]
        monkeypatch.delattr(model, "ASOF_SLOTS")
        assert av.slot_names(VIEW) == [] and f"{VIEW}__asof_3" not in av.relations(m) and VIEW in av.relations(m)
        assert av.planted(model.DeniedExpectation("p.canary-full", "governance.access_canary.foreign_view", ("sql",)), m) is not None
