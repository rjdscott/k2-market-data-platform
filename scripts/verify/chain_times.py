#!/usr/bin/env python3
"""The chain's run times from the run records (B1-T3; W0-7, W5-1b): p50 and p90 with n per step and per
run, clean runs and overlapped ones apart, and plan 004's rule as a check.

    chain_times.py --since <UTC> [--until <UTC>] [--overlaps <soak-overlaps.log>] [--release <dir>]

A step is one task-level run-record row the factory's `record` writes (docker/airflow/dags/factory.py,
rows(): `passed` or `failed`, with the task's duration_s); a run is a run_id, `<dagId>/<runId>`, and its
time the sum of its steps' durations: the time in its tasks, not resolve's or record's, nor the
scheduler's gaps between them. A run with a failed step is counted apart, never timed. Percentiles are
nearest-rank: p50 the ceil(n/2)-th smallest, p90 the ceil(0.9 n)-th.

A run is overlapped when a job of the overlaps log ran during it: one line per job beside the live stack,
`<start> <end> <job ...>`, both UTC ISO-8601 (2026-11-30T16:30:00Z), `#` a comment. A run's span is its
earliest row's recorded_at less its time, so a job that ended before its first task or began after
`record` does not count. Without a log every run is in one group, `all`.

Plan 004's rule (004-kraken-trades-instruments-security-master.md, "The 48-hour soak"): every five-minute
DAG of the release (compiled/airflow/dags.json, a schedule `*/5` or `<m>-59/5` in the minute and `*`
elsewhere) has a run p90 at or under 200 s over its clean runs (`all` without a log); one with no such
run fails. Read as svc.catalog through the read-only reader catalog, its exact table rule
(platform/k2gen/k2gen/emit/trino_rules.py, the run record's readers), over HTTPS on
localhost:${K2_TRINO_PORT:-8443} with its password file under ${K2_SECRETS:-~/k2-secrets}/principals,
through the access suite's client (scripts/access_verify.py, connect); one SELECT, nothing written, no
secret printed. --release defaults to the trino pointer of ${K2_RELEASES:-~/k2-releases}.

Lines: `chain-times: <dag> <group> <step|run> n=<n> p50=<s> p90=<s>`, `chain-times: <dag> failed runs
<n>`, then `chain-times: PASS|FAIL <dag> run p90 ...` per five-minute DAG and `chain-times: PASS|FAIL
plan 004 ...`. Exits: 0 PASS; 1 FAIL; 2 refused (no release, no answer, a bad overlaps line).
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path

LIMIT_S = 200  # plan 004: a chain p90 over 200 s takes the escapes
FIVE_MINUTES = re.compile(r"(\*|[0-4]-59)/5 \* \* \* \*")
UTC = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ")
RUNS = '"governance"."run_records"."run_record"'  # svc.catalog's exact rule, read-only at the connector
USER = "svc.catalog"


def utc(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def percentile(values: list[float], q: float) -> float:
    """Nearest rank: the ceil(q n)-th smallest."""
    s = sorted(values)
    return s[max(1, math.ceil(q * len(s))) - 1]


def overlaps(text: str) -> list[tuple[datetime, datetime]]:
    """The (start, end) of each job of a soak-overlaps.log; ValueError naming a line that is not one."""
    jobs = []
    for i, line in enumerate(text.splitlines(), 1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        parts = line.split()
        if len(parts) < 3 or not (UTC.fullmatch(parts[0]) and UTC.fullmatch(parts[1])) or parts[1] < parts[0]:
            raise ValueError(f"overlaps line {i}: not `<start UTC> <end UTC> <job>`: {line!r}")
        jobs.append((utc(parts[0]), utc(parts[1])))
    return jobs


def runs(rows: list[tuple[str, str, str, float, str]]) -> dict[str, dict]:
    """Rows (run_id, task, event, duration_s, recorded_at) by run: {dag, steps {task: s}, failed, first}."""
    out: dict[str, dict] = {}
    for run_id, task, event, duration, recorded in rows:
        r = out.setdefault(run_id, {"dag": run_id.split("/", 1)[0], "steps": {}, "failed": False, "first": utc(recorded)})
        r["failed"] |= event == "failed"
        r["steps"][task] = r["steps"].get(task, 0.0) + float(duration)
        r["first"] = min(r["first"], utc(recorded))
    return out


def report(rows, jobs: list[tuple[datetime, datetime]] | None, dags: dict[str, str]) -> tuple[list[str], bool]:
    """The lines and whether plan 004's rule holds, for run-record rows, the overlaps log's jobs (None:
    no log) and the release's {dagId: schedule}."""
    groups: dict[tuple[str, str], list[dict]] = defaultdict(list)
    failed: dict[str, int] = defaultdict(int)
    for r in runs(rows).values():
        if r["failed"]:
            failed[r["dag"]] += 1
            continue
        r["time"] = sum(r["steps"].values())
        start, end = r["first"] - timedelta(seconds=r["time"]), r["first"]
        group = "all" if jobs is None else "overlapped" if any(a < end and b > start for a, b in jobs) else "clean"
        groups[r["dag"], group].append(r)
    lines = []
    for (dag, group), rs in sorted(groups.items()):
        for step in sorted({s for r in rs for s in r["steps"]}):
            v = [r["steps"][step] for r in rs if step in r["steps"]]
            lines.append(f"chain-times: {dag} {group} {step} n={len(v)} p50={percentile(v, 0.5):.1f} p90={percentile(v, 0.9):.1f}")
        v = [r["time"] for r in rs]
        lines.append(f"chain-times: {dag} {group} run n={len(v)} p50={percentile(v, 0.5):.1f} p90={percentile(v, 0.9):.1f}")
    lines += [f"chain-times: {dag} failed runs {n}" for dag, n in sorted(failed.items())]
    judged = "all" if jobs is None else "clean"
    ok = True
    chain = sorted(d for d, cron in dags.items() if FIVE_MINUTES.fullmatch(cron))
    for dag in chain:
        v = [r["time"] for r in groups.get((dag, judged), [])]
        if not v:
            lines.append(f"chain-times: FAIL {dag} no {judged} run to judge")
            ok = False
            continue
        p90 = percentile(v, 0.9)
        ok &= p90 <= LIMIT_S
        lines.append(f"chain-times: {'PASS' if p90 <= LIMIT_S else 'FAIL'} {dag} run p90 {p90:.1f} s "
                     f"{'<=' if p90 <= LIMIT_S else '>'} {LIMIT_S} s over {len(v)} {judged} run(s)")
    if not chain:
        lines.append("chain-times: FAIL the release has no five-minute DAG to judge")
        ok = False
    lines.append(f"chain-times: {'PASS' if ok else 'FAIL'} plan 004: every five-minute DAG's run p90 at or under "
                 f"{LIMIT_S} s ({', '.join(chain) or 'none'}; {judged} runs)")
    return lines, ok


def read_rows(trino, since: str, until: str | None) -> list[tuple[str, str, str, float, str]]:
    """The task-level rows recorded in [since, until), through the access suite's client."""
    window = f"recorded_at >= from_iso8601_timestamp('{since}')" + (
        f" AND recorded_at < from_iso8601_timestamp('{until}')" if until else "")
    a = trino.run(USER, f"SELECT run_id, task, event, duration_s, to_iso8601(recorded_at) FROM {RUNS} "
                        f"WHERE {window} AND event IN ('passed', 'failed') AND duration_s IS NOT NULL")
    if a.error:
        raise RuntimeError(f"the run records as {USER}: {a.says()}")
    return [tuple(r) for r in a.rows]


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--since", required=True)
    ap.add_argument("--until")
    ap.add_argument("--overlaps", type=Path)
    root = Path(os.environ.get("K2_RELEASES") or Path.home() / "k2-releases")
    ap.add_argument("--release", type=Path, default=root / "pointers" / "trino")
    a = ap.parse_args(argv)
    try:
        if not all(UTC.fullmatch(t) for t in (a.since, a.until) if t is not None):
            raise ValueError("--since and --until are UTC, YYYY-MM-DDTHH:MM:SSZ")
        dags = {d["dagId"]: d["schedule"] for d in json.loads((a.release / "compiled/airflow/dags.json").read_text())["dags"]}
        jobs = overlaps(a.overlaps.read_text()) if a.overlaps else None
        sys.path[:0] = [str(Path(__file__).resolve().parent.parent)]
        # the access suite's client: HTTPS, each password read from its file
        from access_verify import connect

        trino, _ = connect(None)
        rows = read_rows(trino, a.since, a.until)
    except Exception as e:  # noqa: BLE001 - anything that stops a reading is a refusal, never a pass
        print(f"chain-times: refused: {type(e).__name__}: {e}", file=sys.stderr)
        return 2
    lines, ok = report(rows, jobs, dags)
    print("\n".join(lines))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
