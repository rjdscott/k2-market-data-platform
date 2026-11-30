"""The run path's two governance claims, their pure parts (scripts/verify/run-path.sh claims 23 and 24,
scripts/verify/usage-tick.sh): imported by scripts/lib/run_path_probe.py in the throwaway lake's tools
container, and by tests/test_governance_probe.py. Standard library only.

usage (I-2): a test principal's query, its completed event in the usage topic, then in query_usage after
one run of governance.query-usage; its text never in a landed record. lineage (I-4): a build's events in
its result line, each posted by the release's own factory.post, then run_event one row per event, and a
repost of the same events adding records to bronze and no row to run_event.
"""
from __future__ import annotations

import ast
import base64
import json
import urllib.request
from pathlib import Path

FACTORY = "platform/docker/airflow/dags/factory.py"  # in a release: the DAG factory, run code (model.PLATFORM_CODE)
POST_NAMES = ("PROXY", "OPENER", "POST_TIMEOUT_S", "_int", "post")  # factory.post and what it reads
PANDAPROXY = "http://redpanda:8082"  # docker-compose.yml's redpanda, --pandaproxy-addr; the throwaway's too
USAGE_TOPIC = "k2.governance.query-usage"  # I-2, docker/redpanda/init.sh


def factory_post(release: Path):
    """The release's own factory.post with the definitions it reads (POST_NAMES), executed alone: the
    helper `record` delivers each event with, without factory.py's Airflow imports. ValueError when the
    file no longer defines one of them."""
    tree = ast.parse((release / FACTORY).read_text())

    def names(node: ast.stmt) -> set[str]:
        if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
            return {node.name}
        targets = node.targets if isinstance(node, ast.Assign) else [node.target] if isinstance(node, ast.AnnAssign) else []
        return {t.id for t in targets if isinstance(t, ast.Name)}

    keep = [n for n in tree.body if names(n) & set(POST_NAMES)]
    if missing := set(POST_NAMES) - {x for n in keep for x in names(n)}:
        raise ValueError(f"{release / FACTORY} defines no {', '.join(sorted(missing))}: point run_path_probe at what posts now")
    ns: dict = {"json": json, "urllib": urllib}
    exec(compile(ast.Module(body=keep, type_ignores=[]), str(release / FACTORY), "exec"), ns)  # noqa: S102 - the release's own code
    return ns["post"]


def consume(topic: str, base: str = PANDAPROXY, opener=None) -> list:
    """Every record value of partition 0 of `topic` through the HTTP proxy, oldest first: read only,
    no consumer group, so nothing is committed."""
    opener = opener or urllib.request.build_opener(urllib.request.ProxyHandler({}))
    out, offset = [], 0
    while True:
        req = urllib.request.Request(f"{base}/topics/{topic}/partitions/0/records?offset={offset}&timeout=1000&max_bytes=4194304",
                                     headers={"Accept": "application/vnd.kafka.json.v2+json"})
        with opener.open(req, timeout=30) as r:
            got = json.loads(r.read() or b"[]")
        if not got:
            return out
        out += [x.get("value") for x in got]
        offset = max(x["offset"] for x in got) + 1


def query_id(trino, user: str, sql: str) -> tuple[str | None, list]:
    """`sql` run as `user` to its end by Trino's client protocol, on scripts/access_verify.py's client (its
    url, TLS context and password files): (the query id, which that client does not keep, and the rows).
    RuntimeError naming Trino's error."""
    auth = "Basic " + base64.b64encode(f"{user}:{trino.password(user)}".encode()).decode()
    req = urllib.request.Request(f"{trino.url}/v1/statement", sql.encode(), {"Authorization": auth, "X-Trino-User": user})
    qid, rows = None, []
    while req is not None:
        with urllib.request.urlopen(req, context=trino.ctx, timeout=60) as r:
            doc = json.load(r)
        qid, rows = qid or doc.get("id"), rows + doc.get("data", [])
        if "error" in doc:
            raise RuntimeError(f"{doc['error'].get('errorName')}: {doc['error'].get('message', '')[:200]}")
        req = urllib.request.Request(doc["nextUri"], headers={"Authorization": auth}) if doc.get("nextUri") else None
    return qid, rows


def query_of(event: object) -> object:
    """A Trino completed event's query id (the listener's record: {eventPayload, eventMetadata})."""
    payload = event.get("eventPayload") if isinstance(event, dict) else None
    return ((payload or {}).get("metadata") or {}).get("queryId") if isinstance(payload, dict) else None


def identity(event: dict) -> tuple:
    """An OpenLineage event's identity (I-4): job namespace, job name, run id, event type."""
    job, run = event.get("job") or {}, event.get("run") or {}
    return job.get("namespace"), job.get("name"), run.get("runId"), event.get("eventType")


def usage_checks(q: dict, rows: list[dict], landed: dict, view: str, reader: str, product: str) -> list[tuple[bool, str]]:
    """Claim 23's checks beyond the tasks' exits. `q`: the query's facts (queryId, marker, error, waited,
    seen: the seconds until its event was in the topic, or None); `rows`: query_usage's rows of that
    query id; `landed`: bronze's records, those holding the query id and those holding the marker."""
    schema, table = view.split(".")[1:]
    return [
        (bool(q.get("queryId")) and q.get("error") is None, f"{reader}'s query on {view}: {q.get('error') or 'no query id'}"),
        (q.get("seen") is not None, f"no event of query {q.get('queryId')} in {USAGE_TOPIC} within {q.get('waited')} s "
                                    f"({q.get('proxy') or 'the proxy answered'}): the listener is off, or Trino started before the broker"),
        (bool(landed.get("with_query")), f"no landed bronze record of {landed.get('records')} holds query {q.get('queryId')}"),
        (bool(rows) and all(r.get("session_user") == reader and r.get("query_state") == "FINISHED" for r in rows)
         and any((r.get("schema_name"), r.get("table_name"), r.get("product")) == (schema + "__base", table, product) for r in rows),  # Trino names a view read's input as the base
         f"query_usage's rows of {q.get('queryId')}: {rows[:3]}, want {reader} FINISHED reading {schema}__base.{table} as {product}"),
        (landed.get("with_marker") == 0, f"the query's text (its marker {q.get('marker')}) in {landed.get('with_marker')} landed "
                                         "record(s): the listener did not drop it"),
    ]


def lineage_checks(parent_run: str, events: object, first: dict, second: dict, s1: dict, s2: dict) -> list[tuple[bool, str]]:
    """Claim 24's checks beyond the tasks' exits. `events`: the build's result line's `openlineage`;
    `first`, `second`: each posting's {"posted", "errors"}; `s1`, `s2`: the lineage state after each
    run of governance.lineage-events ({"rows": [[namespace, name, run id, type, time]], "bronze": n})."""
    ok = isinstance(events, list) and bool(events) and all(isinstance(e, dict) for e in events)
    evs = events if ok else []
    want = sorted({identity(e) for e in evs})
    rows1, rows2 = sorted(tuple(r[:4]) for r in s1.get("rows", [])), sorted(tuple(r[:4]) for r in s2.get("rows", []))
    parented = [e for e in evs if ((e.get("run") or {}).get("facets") or {}).get("parent", {}).get("run", {}).get("runId") == parent_run]
    return [
        (ok, f"the build's result line's openlineage: {json.dumps(events)[:200] if not ok else len(evs)}"),
        (bool(parented), f"no event of the build names its build task's run {parent_run} as its parent"),
        (first.get("posted") == len(evs) and not first.get("errors"), f"the first posting: {first}"),
        (s1.get("bronze") == len(evs), f"bronze_run_event holds {s1.get('bronze')} records after the first posting, want {len(evs)}"),
        (rows1 == want and len(s1.get("rows", [])) == len(evs), f"run_event {len(s1.get('rows', []))} rows {rows1[:3]}, want one per event {want[:3]}"),
        (second.get("posted") == len(evs) and not second.get("errors"), f"the repost: {second}"),
        (s2.get("bronze") == 2 * len(evs), f"bronze_run_event holds {s2.get('bronze')} records after the repost, want {2 * len(evs)}"),
        (s2.get("rows") == s1.get("rows") and rows2 == want, f"run_event after the repost {len(s2.get('rows', []))} rows, was {len(s1.get('rows', []))}"),
    ]
