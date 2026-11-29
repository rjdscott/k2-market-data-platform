"""The tools side of scripts/verify/runrecord-expiry.sh, in the throwaway lake's tools container
(scripts/lib/throwaway-lake.sh py): each claim's PASS or FAIL line, from what Trino answers as the
run records' own principals and what the Spark side left under /work/rp. Synthetic rows only.

    runrecord_expiry_probe.py write <n>          # n run-record rows as svc.runs, 4 holds rows as svc.operator
    runrecord_expiry_probe.py maintain <run>     # maintain.py's result for <run> (<run>.maintain.{rc,out})
    runrecord_expiry_probe.py expire             # the Spark side's expiry at now + 2 hours (expire.out)
    runrecord_expiry_probe.py again              # one more row as svc.runs, read back
"""

import json
import sys
from pathlib import Path

sys.path[:0] = ["/src/scripts", "/src/scripts/verify"]
import access_verify as av  # noqa: E402
from k2gen.model import sql_literal  # noqa: E402

RP = Path("/work/rp")
RECORD, HOLDS = "governance_build.run_records.run_record", "governance_build.run_records.holds"
HOLDS_READ = "governance.run_records.holds"  # k2runs.HOLDS_READ: every read of the holds
ROWS = RP / "rows.json"  # what write wrote, for the later claims
trino, _ = av.connect(Path("/work/env.json"))
cmd, args = sys.argv[1], sys.argv[2:]


def say(passed: bool, text: str) -> None:
    print(f"{'PASS' if passed else 'FAIL'} {text}")
    if not passed:
        sys.exit(1)


def record(run: str) -> None:
    """One row as every run writes it: one INSERT, so one commit and one snapshot (k2runs.record)."""
    trino.ok("svc.runs", f"INSERT INTO {RECORD} (run_id, product_id, release_id, task, event, recorded_at) VALUES "
             f"({sql_literal(run)}, 'governance.quality-results', 'rr-expiry', 'record', 'passed', current_timestamp)")


def counts() -> tuple[int, int]:
    return (trino.ok("svc.runs", f"SELECT count(*) FROM {RECORD}")[0][0],
            trino.ok("svc.operator", f"SELECT count(*) FROM {HOLDS_READ}")[0][0])


if cmd == "write":
    n = int(args[0])
    for i in range(n):
        record(f"quality_results/rr-{i}")
    for i, product in enumerate(("governance.access-canary", "governance.quality-results")):
        at = f"TIMESTAMP '2026-01-0{i + 1} 00:00:00 UTC'"
        trino.ok("svc.operator", f"INSERT INTO {HOLDS} (product_id, kind, reason, held_by, held_at, released_at, released_by) "
                 f"VALUES ({sql_literal(product)}, 'operator', 'synthetic', 'rr-expiry', {at}, NULL, NULL)")
        trino.ok("svc.operator", f"INSERT INTO {HOLDS} (product_id, kind, reason, held_by, held_at, released_at, released_by) "
                 f"VALUES ({sql_literal(product)}, 'operator', 'synthetic', 'rr-expiry', {at}, {at}, 'rr-expiry')")
    rows = counts()
    ROWS.write_text(json.dumps({"record": rows[0], "holds": rows[1]}))
    say(rows == (n, 4), f"write: {rows[0]} run-record rows as svc.runs and {rows[1]} holds rows as svc.operator, "
        "one INSERT each, as every run writes them")
elif cmd == "maintain":  # the factory's maintain task for governance.quality-results, at the real now
    run = args[0]
    rc = (RP / f"{run}.maintain.rc").read_text().strip()
    lines = (RP / f"{run}.maintain.out").read_text().strip().splitlines()
    result = json.loads(lines[-1]) if lines else {}
    expired = result.get("expired") or {}
    say(rc == "0" and expired.get(RECORD) == 0 and expired.get(HOLDS) == 0
        and {RECORD, HOLDS} <= set(result.get("orphansRemoved") or {}),
        f"maintain.py for governance.quality-results: exit {rc}, expired {expired}, not built {result.get('notBuilt')}: "
        "both run-records tables in the pass, none of their snapshots expired, every one younger than its in-flight hour")
elif cmd == "expire":  # the Spark side's expire_snapshots at now + 2 hours, its JSON the last line of expire.out
    lines = (RP / "expire.out").read_text().strip().splitlines()
    got = json.loads(lines[-1]) if lines else {}
    rows = json.loads(ROWS.read_text())
    before, after = got.get("before") or {}, got.get("after") or {}
    want = {RECORD: rows["record"], HOLDS: rows["holds"]}
    # Trino's CREATE TABLE commits one empty snapshot (deploy's DDL), then one per INSERT.
    ok = got.get("code") == 0 and all(
        before.get(t, {}).get("snapshots") == n + 1 and after.get(t, {}).get("snapshots") == 1
        and before[t]["rows"] == after[t]["rows"] == n and before[t]["main"] == after[t]["main"] is not None
        for t, n in want.items())
    moved = ", ".join(f"{t} {before.get(t, {}).get('snapshots')} -> {after.get(t, {}).get('snapshots')} snapshots" for t in want)
    say(ok and counts() == (rows["record"], rows["holds"]),
        f"expiry two hours on: {moved}; main where it was, every row there, through Spark and through Trino")
elif cmd == "again":  # the next run's row still records and reads back
    rows = json.loads(ROWS.read_text())
    record("quality_results/rr-after")
    seen = trino.ok("svc.runs", f"SELECT count(*) FROM {RECORD} WHERE run_id = 'quality_results/rr-after'")[0][0]
    say(seen == 1 and counts()[0] == rows["record"] + 1, f"a following row as svc.runs: recorded and read back, {counts()[0]} rows")
else:
    sys.exit(f"unknown command {cmd!r}")
