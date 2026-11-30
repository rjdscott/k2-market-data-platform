"""The run path's governance claims, their pure parts (scripts/verify/run-path.sh claim 23,
scripts/verify/usage-tick.sh): imported by scripts/lib/run_path_probe.py in the throwaway lake's tools
container, and by tests/test_governance_probe.py. Standard library only.

usage (I-2): a test principal's query, its completed event in the usage topic, then in query_usage after
one run of governance.query-usage; its text never in a landed record.
"""
from __future__ import annotations

import base64
import json
import urllib.request

PANDAPROXY = "http://redpanda:8082"  # docker-compose.yml's redpanda, --pandaproxy-addr; the throwaway's too
USAGE_TOPIC = "k2.governance.query-usage"  # I-2, docker/redpanda/init.sh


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
         and any((r.get("schema_name"), r.get("table_name"), r.get("product")) == (schema, table, product) for r in rows),
         f"query_usage's rows of {q.get('queryId')}: {rows[:3]}, want {reader} FINISHED reading {schema}.{table} as {product}"),
        (landed.get("with_marker") == 0, f"the query's text (its marker {q.get('marker')}) in {landed.get('with_marker')} landed "
                                         "record(s): the listener did not drop it"),
    ]
