"""The tools side of scripts/verify/retention.sh, in the throwaway lake's tools container
(scripts/lib/throwaway-lake.sh py): each claim's PASS or FAIL line, from what the Spark side left
under /work/rp and what Trino answers as svc.runs. A fixture table and synthetic rows only.

    retention_probe.py fixture    # the fixture as Spark wrote it (fixture.out)
    retention_probe.py young      # maintain at the real now (maintain.out, "young")
    retention_probe.py aged       # maintain two days on (maintain.out, "aged")
    retention_probe.py record     # that pass's run record as svc.runs, read back
"""

import json
import sys
from pathlib import Path

sys.path[:0] = ["/src/scripts", "/src/scripts/verify"]
import access_verify as av  # noqa: E402
from k2gen.model import sql_literal  # noqa: E402

RP = Path("/work/rp")
FIXTURE = "lake.retention_probe.fixture"
RECORD = "governance_build.run_records.run_record"
DETAIL_CUT = 1000  # k2runs.record keeps a detail's first 1000 characters
WRITES = 3  # the fixture's INSERTs, one snapshot each


def say(passed: bool, text: str) -> None:
    print(f"{'PASS' if passed else 'FAIL'} {text}")
    if not passed:
        sys.exit(1)


def spark_out(label: str) -> dict:
    """The Spark side's JSON, the last line of <label>.out."""
    lines = (RP / f"{label}.out").read_text().strip().splitlines()
    return json.loads(lines[-1]) if lines else {}


def summary(p: dict) -> str:
    return (f"exit {p.get('code')}, expired {p.get('result', {}).get('expired')}, "
            f"snapshots {p.get('before', {}).get('snapshots')} -> {p.get('after', {}).get('snapshots')}")


cmd = sys.argv[1]
if cmd == "fixture":
    got = spark_out("fixture")
    say(got.get("snapshots") == WRITES and got.get("rows") == WRITES and got.get("main") is not None,
        f"the fixture {FIXTURE}: {got.get('snapshots')} snapshots and {got.get('rows')} rows from {WRITES} INSERTs by Spark")
elif cmd == "young":  # at the real now: every snapshot younger than the day
    y = spark_out("maintain").get("young", {})
    say(y.get("code") == 0 and y.get("result", {}).get("expired") == {FIXTURE: 0} and y.get("after") == y.get("before"),
        f"maintain at the real now, one day's retention: {summary(y)}; none expired, each younger than the day")
elif cmd == "aged":  # two days on: the old ones expired, the newest kept with main and every row
    a = spark_out("maintain").get("aged", {})
    before, after = a.get("before", {}), a.get("after", {})
    say(a.get("code") == 0 and a.get("result", {}).get("expired") == {FIXTURE: WRITES - 1} and after.get("snapshots") == 1
        and after.get("main") == before.get("main") is not None and after.get("rows") == before.get("rows") == WRITES,
        f"maintain two days on: {summary(a)}; the newest kept, main where it was, {after.get('rows')} rows")
elif cmd == "record":  # the factory's record task: maintain's result as the detail, as svc.runs
    a = spark_out("maintain").get("aged", {})
    result = {"exit": a.get("code"), "task": "maintain", **a.get("result", {})}  # maintain.py's last line
    detail = json.dumps(result, separators=(",", ":"), default=str)[:DETAIL_CUT]  # factory.rows, then k2runs.record
    run = "retention_fixture/aged"
    trino, _ = av.connect(Path("/work/env.json"))
    trino.ok("svc.runs", f"INSERT INTO {RECORD} (run_id, product_id, release_id, task, event, detail, recorded_at) VALUES "
             f"({sql_literal(run)}, 'retention.fixture', 'retention', 'maintain', 'passed', {sql_literal(detail)}, current_timestamp)")
    [[back]] = trino.ok("svc.runs", f"SELECT detail FROM {RECORD} WHERE run_id = {sql_literal(run)}")
    named = json.loads(back).get("expired")
    say(named == {FIXTURE: WRITES - 1}, f"the run record of the pass two days on, read back as svc.runs: task maintain, "
        f"its detail's expired {named}")
else:
    sys.exit(f"unknown command {cmd!r}")
