"""The usage listener's guard (W0-1): Trino checks the usage topic once, at its start, and its
listener stays off until the next start when it cannot reach it. So (a) compose starts Trino only
after redpanda-init has created that topic, and (b), since a deploy (--no-deps) and a daemon
restart ignore compose's order, query_usage's usage_events_recent test fails the build once no
event has landed for 2 hours. (b)'s query is run here in DuckDB, as k2_quality wraps it
(platform/k2gen/k2gen/emit/dbt.py); scripts/verify/usage-listener.sh runs it on Trino."""

import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

import duckdb
import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
CONTRACT = ROOT / "contracts/governance/query-usage/query_usage.odcs.yaml"


def test_trino_starts_after_the_one_shot_that_creates_its_listeners_topic() -> None:
    services = yaml.safe_load((ROOT / "docker-compose.yml").read_text())["services"]
    assert services["trino"]["depends_on"]["redpanda-init"] == {"condition": "service_completed_successfully"}
    assert services["redpanda-init"]["depends_on"]["redpanda"] == {"condition": "service_healthy"}
    topic = re.search(r'^USAGE_TOPIC = "([^"]+)"', (ROOT / "platform/k2gen/k2gen/emit/trino_etc.py").read_text(), re.M)[1]
    created = re.search(r'^GOVERNANCE_TOPICS="([^"]*)"', (ROOT / "docker/redpanda/init.sh").read_text(), re.M)[1].split()
    assert topic in created


def guard() -> tuple[str, str, str]:
    (table,) = yaml.safe_load(CONTRACT.read_text())["schema"]
    (rule,) = [q for q in table["quality"] if q["name"] == "usage_events_recent"]
    body = rule["implementation"]["k2_quality"]
    return body["arguments"]["query"], body["arguments"]["holds"], body["config"]["severity"]


def failing_rows(ages: list[timedelta]) -> int:
    """What dbt's k2_quality test returns over a query_usage holding rows of these ages: 0 passes."""
    query, holds, _ = guard()
    db = duckdb.connect()
    db.execute("create table query_usage (created_at timestamptz)")
    now = datetime.now(UTC)
    for age in ages:
        db.execute("insert into query_usage values (?)", [now - age])
    test = f"select metric_value from ({query.replace('${table}', 'query_usage')}) as k2_quality (metric_value) where not coalesce({holds}, false)"
    return len(db.execute(test).fetchall())


def test_the_guard_fails_the_build() -> None:
    assert guard()[2] == "error"  # a warning would leave the run green: no ProductRunFailed alert


@pytest.mark.parametrize(("ages", "fails"), [
    ([], 0),  # never an event: a throwaway lake, or a stack before its first (usage-tick.sh)
    ([timedelta(minutes=10)], 0),  # the listener live
    ([timedelta(hours=3), timedelta(minutes=119)], 0),  # one event inside the window is enough
    ([timedelta(hours=3), timedelta(hours=26)], 1),  # nothing in 2 hours: the listener off
    ([timedelta(minutes=121)], 1),
])
def test_the_guard_fires_when_no_event_landed_for_two_hours(ages: list[timedelta], fails: int) -> None:
    assert failing_rows(ages) == fails
