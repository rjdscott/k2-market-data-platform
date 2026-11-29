"""scripts/verify/chain_times.py (B1-T3): p50 and p90 with n per step and per run, clean and overlapped
apart, plan 004's 200 s rule PASS or FAIL. Rows as the factory's `record` writes them; a fake client."""

import importlib.util
import json
import sys
import types
from dataclasses import dataclass, field
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("chain_times", ROOT / "scripts/verify/chain_times.py")
ct = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ct)

DAGS = {"kraken_trades": "*/5 * * * *", "canonical_trades": "2-59/5 * * * *", "kraken_instruments": "17 * * * *"}


def run(dag: str, n: int, at: str, steps: dict, event: str = "passed") -> list[tuple]:
    """One run's task-level rows, recorded at `at`."""
    return [(f"{dag}/scheduled__{n}", task, event if i == len(steps) - 1 else "passed", s, at)
            for i, (task, s) in enumerate(steps.items())]


def chain(times: list[float], dag: str = "kraken_trades", start_minute: int = 0) -> list[tuple]:
    """Runs of `dag` five minutes apart from 2026-11-30T00:<start_minute>, each `t` s in load then build."""
    rows = []
    for i, t in enumerate(times):
        m = start_minute + 5 * i
        rows += run(dag, i, f"2026-11-30T{m // 60:02d}:{m % 60:02d}:00Z", {"load": t / 2, "build": t / 2})
    return rows


def test_percentiles_are_nearest_rank():
    assert ct.percentile(list(range(1, 11)), 0.5) == 5
    assert ct.percentile(list(range(1, 11)), 0.9) == 9
    assert ct.percentile([3.0, 1.0, 2.0], 0.9) == 3
    assert ct.percentile([7.0], 0.5) == ct.percentile([7.0], 0.9) == 7


def test_per_step_and_per_run_with_n():
    rows = chain([100, 120, 140, 160, 180, 190, 150, 130, 110, 200]) + chain([20] * 4, "canonical_trades", 2)
    lines, ok = ct.report(rows, None, DAGS)
    assert "chain-times: kraken_trades all load n=10 p50=70.0 p90=95.0" in lines
    assert "chain-times: kraken_trades all build n=10 p50=70.0 p90=95.0" in lines
    assert "chain-times: kraken_trades all run n=10 p50=140.0 p90=190.0" in lines
    assert "chain-times: canonical_trades all run n=4 p50=20.0 p90=20.0" in lines
    assert "chain-times: PASS kraken_trades run p90 190.0 s <= 200 s over 10 all run(s)" in lines
    assert ok and lines[-1].startswith("chain-times: PASS plan 004")
    assert "canonical_trades, kraken_trades" in lines[-1]  # the hourly DAG is not judged


@pytest.mark.parametrize("p90, ok", [(200.0, True), (200.2, False)])
def test_the_200_s_line(p90, ok):
    rows = chain([100] * 8 + [p90, 900]) + chain([20] * 10, "canonical_trades", 2)
    lines, held = ct.report(rows, None, DAGS)
    assert held is ok
    assert lines[-1].startswith("chain-times: PASS" if ok else "chain-times: FAIL")
    assert any(line.startswith(f"chain-times: {'PASS' if ok else 'FAIL'} kraken_trades run p90 {p90:.1f} s") for line in lines)


def test_overlapped_runs_are_apart_and_the_rule_reads_the_clean_ones():
    # three slow runs ending 00:10, 00:15, 00:20 overlap a job from 00:08 to 00:19
    rows = chain([100, 100, 300, 300, 300, 100, 100]) + chain([20] * 7, "canonical_trades", 2)
    jobs = ct.overlaps("# start end job\n2026-11-30T00:08:00Z 2026-11-30T00:19:00Z make test-dbt\n\n")
    lines, ok = ct.report(rows, jobs, DAGS)
    assert "chain-times: kraken_trades overlapped run n=3 p50=300.0 p90=300.0" in lines
    assert "chain-times: kraken_trades clean run n=4 p50=100.0 p90=100.0" in lines
    assert ok, lines
    lines, ok = ct.report(chain([100, 100, 300, 300, 300, 100, 100]) + chain([20] * 7, "canonical_trades", 2), None, DAGS)
    assert not ok  # the same runs with no log: all of them judged


def test_a_job_outside_a_run_does_not_overlap_it():
    rows = run("kraken_trades", 0, "2026-11-30T00:05:00Z", {"load": 60.0})  # spans 00:04:00 to 00:05:00
    for start, end, group in [("2026-11-30T00:00:00Z", "2026-11-30T00:04:00Z", "clean"),
                              ("2026-11-30T00:05:00Z", "2026-11-30T00:09:00Z", "clean"),
                              ("2026-11-30T00:04:30Z", "2026-11-30T00:04:40Z", "overlapped")]:
        lines, _ = ct.report(rows, ct.overlaps(f"{start} {end} job"), DAGS)
        assert f"chain-times: kraken_trades {group} run n=1 p50=60.0 p90=60.0" in lines
    # record writes a run's rows one after another: its span ends at the first of them
    rows = [("kraken_trades/r", "load", "passed", 30.0, "2026-11-30T00:05:00Z"),
            ("kraken_trades/r", "build", "passed", 30.0, "2026-11-30T00:05:30Z")]
    lines, _ = ct.report(rows, ct.overlaps("2026-11-30T00:05:10Z 2026-11-30T00:05:20Z job"), DAGS)
    assert "chain-times: kraken_trades clean run n=1 p50=60.0 p90=60.0" in lines


def test_a_failed_run_is_counted_never_timed():
    rows = chain([100] * 5) + run("kraken_trades", 99, "2026-11-30T09:00:00Z", {"load": 900.0, "build": 1.0}, "failed")
    rows += chain([20] * 5, "canonical_trades", 2)
    lines, ok = ct.report(rows, None, DAGS)
    assert "chain-times: kraken_trades failed runs 1" in lines
    assert "chain-times: kraken_trades all run n=5 p50=100.0 p90=100.0" in lines
    assert ok


def test_a_five_minute_dag_with_no_run_fails():
    lines, ok = ct.report(chain([100] * 5), None, DAGS)
    assert not ok
    assert "chain-times: FAIL canonical_trades no all run to judge" in lines
    lines, ok = ct.report(chain([100] * 5), None, {"kraken_instruments": "17 * * * *"})
    assert not ok and "no five-minute DAG" in lines[-2]


@pytest.mark.parametrize("cron, five", [("*/5 * * * *", True), ("2-59/5 * * * *", True), ("4-59/5 * * * *", True),
                                        ("*/10 * * * *", False), ("17 * * * *", False), ("*/5 1 * * *", False)])
def test_which_dags_are_the_chain(cron, five):
    assert bool(ct.FIVE_MINUTES.fullmatch(cron)) is five


@pytest.mark.parametrize("line", ["2026-11-30T00:08:00Z make test", "2026-11-30 00:08 2026-11-30 00:09 job",
                                  "2026-11-30T00:09:00Z 2026-11-30T00:08:00Z backwards"])
def test_a_bad_overlaps_line_is_refused(line):
    with pytest.raises(ValueError, match="overlaps line 1"):
        ct.overlaps(line)


@dataclass
class Answer:
    rows: list = field(default_factory=list)
    error: str | None = None

    def says(self):
        return f"{self.error}: denied"


class Fake:
    def __init__(self, answer):
        self.answer, self.sql = answer, []

    def run(self, user, sql):
        self.sql.append((user, sql))
        return self.answer


def test_the_read_is_one_select_as_svc_catalog_through_the_reader_catalog():
    fake = Fake(Answer([["kraken_trades/x", "load", "passed", 1.5, "2026-11-30T00:05:00.000Z"]]))
    rows = ct.read_rows(fake, "2026-11-30T00:00:00Z", "2026-12-02T00:00:00Z")
    assert rows == [("kraken_trades/x", "load", "passed", 1.5, "2026-11-30T00:05:00.000Z")]
    (user, sql), = fake.sql
    assert user == "svc.catalog" and sql.startswith("SELECT ") and '"governance"."run_records"."run_record"' in sql
    assert "event IN ('passed', 'failed') AND duration_s IS NOT NULL" in sql  # the factory's task rows alone
    assert "from_iso8601_timestamp('2026-11-30T00:00:00Z')" in sql and "< from_iso8601_timestamp('2026-12-02T00:00:00Z')" in sql
    with pytest.raises(RuntimeError, match="ACCESS_DENIED"):
        ct.read_rows(Fake(Answer(error="ACCESS_DENIED")), "2026-11-30T00:00:00Z", None)


def test_main_reads_the_release_and_exits_by_the_rule(tmp_path, monkeypatch, capsys):
    (tmp_path / "compiled/airflow").mkdir(parents=True)
    (tmp_path / "compiled/airflow/dags.json").write_text(json.dumps({"dags": [{"dagId": d, "schedule": s} for d, s in DAGS.items()]}))
    rows = [list(r) for r in chain([100] * 5) + chain([300] * 5, "canonical_trades", 2)]
    fake = types.ModuleType("access_verify")
    fake.connect = lambda env: (Fake(Answer(rows)), {})
    monkeypatch.setitem(sys.modules, "access_verify", fake)
    assert ct.main(["--since", "2026-11-30T00:00:00Z", "--release", str(tmp_path)]) == 1
    assert "chain-times: FAIL canonical_trades run p90 300.0 s > 200 s over 5 all run(s)" in capsys.readouterr().out
    assert ct.main(["--since", "2026-11-30", "--release", str(tmp_path)]) == 2
    assert "refused" in capsys.readouterr().err
