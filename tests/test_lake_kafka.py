"""docker/lake/kafka.py: the Kafka connector's plan, land and stage, their pure cores and their flows
over fakes.

No Spark and no broker: `Topic` fakes the product's topic (log start, end, records), `Lake` the
landing table and the bronze table's main and `audit`. The filter's predicate and the stage's range
predicate run in DuckDB, so the SQL Spark runs is the SQL tested. The shells over Spark are for the
throwaway-lake proof. Values are synthetic.
"""

import io
import json
import urllib.error
from pathlib import Path

import connector as C
import duckdb
import kafka as K
import pytest
from conftest import import_lake_module
from test_lake_connector import model  # k2gen's names, executed from model.py

import offsets as O
import wire

TOPIC = "test.raw.sample"
LANDING = "lake.sample_trades.landing"
BRONZE = "lake.sample_trades.bronze_trade"
RELEASE = "v3.0.0-alpha.6-rc.1-0123456789ab"
PIPELINE = {
    "product": "market-capture.sample-trades", "fence": "sample_trades", "domain": "market-capture",
    "status": "active", "dagId": "sample_trades", "schedule": {"cron": "*/5 * * * *"}, "inputs": [],
    "maintain": {"cron": "17 3 * * *"},
    "connector": {"kind": "kafka", "brokers": "redpanda:9092", "registry": "http://redpanda:8081", "topic": TOPIC,
                  "envelope": {"format": "avro-confluent", "contract": "market-capture.raw-message.raw_message"},
                  "filter": {"field": "stream", "in": ["trade"]}, "payload": "json",
                  "startFrom": "earliest-retained", "maxOffsetsPerPartition": 100},
    "landing": {"table": LANDING},
    "bronze": [{"table": BRONZE, "key": ["kafka_partition", "kafka_offset"], "values": [], "audits": [],
                "branch": "audit", "checks": "lake.sample_trades.audit_checks"}],
}


def run_id(n):
    return f"sample_trades/scheduled__2026-11-28T00:{n:02d}:00+00:00"


def ctx(n=0, accept=False, pipeline=PIPELINE):
    return C.Run(release=RELEASE, product=pipeline["product"], run_id=run_id(n), pipeline=pipeline,
                 accept_data_loss=accept)


def frame(stream, sid=1, **fields):
    """A record's value: a synthetic stand-in for a framed envelope under writer schema `sid`, its
    fields readable by the fake lake; None makes bytes that are not framed at all."""
    if stream is None:
        return b"not framed"
    return b"\x00" + sid.to_bytes(4, "big") + json.dumps({"stream": stream, **fields}).encode()


# The writer schemas the fake registry serves as RawMessage, by id, as Spark types their decoded
# fields: 1 the current one, 2 one without symbol, 3 one with symbol retyped, 4 one with a field added.
WRITERS = {1: {"stream": "string", "symbol": "string"}, 2: {"stream": "string"},
           3: {"stream": "string", "symbol": "bigint"}, 4: {"stream": "string", "symbol": "string", "seq": "bigint"}}
ENVELOPE_COLUMNS = {"stream": "string", "symbol": "string"}  # the fake bronze's, as its contract declares them
BRONZE_COLUMNS = [*K.BRONZE_LEAD, *ENVELOPE_COLUMNS, *K.LANDING_RUN]


def decode(value):
    """`(schema id, envelope)`: the id None when unframed; the envelope None as Spark's PERMISSIVE
    read and decoded_sql have it, for an id the registry does not serve as RawMessage or a body
    that does not read."""
    try:
        sid, body = wire.parse_confluent(value)
    except ValueError:
        return None, None
    try:
        return sid, (json.loads(body) if sid in WRITERS else None)
    except ValueError:
        return sid, None


def envelope(value):
    return decode(value)[1]


def duck_keep(keep, envelopes):
    """The filter's verdict per envelope, by DuckDB running keep_sql's predicate (Spark's backtick
    quoting as DuckDB's double quotes)."""
    con = duckdb.connect()
    con.execute("CREATE TABLE t (i INTEGER, envelope STRUCT(stream VARCHAR, symbol VARCHAR))")
    for i, e in enumerate(envelopes):
        con.execute("INSERT INTO t VALUES (?, ?)", [i, None if e is None else {"stream": None, "symbol": None, **e}])
    return [r[0] for r in con.execute(f"SELECT {keep.replace('`', chr(34))} FROM t ORDER BY i").fetchall()]


class Topic:
    """One topic: per partition a log start and records at dense offsets, each (stream, key, value)."""

    def __init__(self, partitions=2):
        self.records = {p: {} for p in range(partitions)}
        self.log_start = {p: 0 for p in range(partitions)}
        self.reads = []

    def produce(self, partition, *streams):
        """Each a stream name, None (unframed), or the value's bytes as given."""
        for s in streams:
            offset = self.end(partition)
            self.records[partition][offset] = (s, f"k{offset}".encode(), s if isinstance(s, bytes) else frame(s))

    def evict(self, partition, below):
        self.log_start[partition] = below
        self.records[partition] = {o: r for o, r in self.records[partition].items() if o >= below}

    def end(self, partition):
        return max(self.records[partition], default=self.log_start[partition] - 1) + 1

    def offsets(self, topic):
        return ({topic: dict(self.log_start)}, {topic: {p: self.end(p) for p in self.records}})

    def frames(self, topic, starts, ends):
        self.reads.append((starts, ends))
        return [{"partition": p, "offset": o, "timestamp": f"2026-11-28T00:00:{o % 60:02d}+00:00",
                 "key": r[1], "value": r[2]}
                for p in sorted(ends[topic]) for o, r in sorted(self.records[p].items())
                if starts[topic][p] <= o < ends[topic][p]]

    @staticmethod
    def counts(frames):
        out = {}
        for f in frames:
            n, lo, hi = out.get(f["partition"], (0, f["offset"], f["offset"]))
            out[f["partition"]] = (n + 1, min(lo, f["offset"]), max(hi, f["offset"]))
        return [(p, *v) for p, v in sorted(out.items())]


class Lake:
    """The landing (main only) and bronze (main and audit): snapshots with parent, summary and the
    table's rows at each."""

    def __init__(self):
        self.next_id, self.snaps, self.checks = 0, {}, []
        self.refs_ = {LANDING: {}, BRONZE: {}}

    def _commit(self, table, parent, rows, summary):
        self.next_id += 1
        self.snaps[self.next_id] = {"table": table, "parent": parent, "summary": summary,
                                    "rows": (self.snaps[parent]["rows"] if parent else []) + rows}
        return self.next_id

    def lineage(self, head):
        out = []
        while head:
            out.append(head)
            head = self.snaps[head]["parent"]
        return out

    def rows(self, table, ref="main"):
        head = self.refs_[table].get(ref)
        return self.snaps[head]["rows"] if head else []

    def history(self, table):
        head = self.refs_[table].get("main")
        return head, [(s, self.snaps[s]["summary"]) for s in self.lineage(head)]

    def land(self, table, frames, values, props, parent):
        """As SparkLanding.land: K.LAND set to `parent` (no main: an empty root, as Iceberg makes
        one), then the commit on whatever K.LAND's head is then, as Iceberg retries an append.
        `during_write` runs once between the two: another load at once."""
        rows = [{**{dst: f[src] for dst, src in K.LANDING_SOURCE}, **values} for f in frames]
        self.refs_[table][K.LAND] = parent if parent is not None else self._commit(table, None, [], {})
        hook, self.during_write = getattr(self, "during_write", None), None
        if hook:
            hook()
        self.refs_[table][K.LAND] = head = self._commit(table, self.refs_[table][K.LAND], rows, props)
        return head

    def parents(self, table):
        return {s: (x["parent"], x["summary"].get("k2.batch-id")) for s, x in self.snaps.items() if x["table"] == table}

    def catalog(self, table):
        return Catalog(self)

    def refresh(self, table):
        pass

    def maintain(self, table, summary=None):
        """A compaction or expiry snapshot: the same rows, no k2 properties."""
        main = self.refs_[table]["main"]
        self.refs_[table]["main"] = self._commit(table, main, [], summary or {"operation": "replace"})
        if self.refs_[table].get("audit") == main:
            self.refs_[table]["audit"] = self.refs_[table]["main"]

    # bronze, as connector.SparkLake and kafka.SparkLanding have it
    def refs(self, table):
        return dict(self.refs_[table])

    def published(self, table, snapshot):
        return snapshot in self.lineage(self.refs_[table].get("main"))

    def batch_of(self, table, snapshot):
        return self.snaps[snapshot]["summary"].get("k2.batch-id")

    def create_branch(self, table):
        self.refs_[table]["audit"] = self.refs_[table].get("main")

    def reset_branch(self, table, snapshot):
        self.refs_[table]["audit"] = snapshot

    def landed(self, landing, snapshot, ranges, keep, bronze):
        """As SparkLanding.landed: schema_id, and each envelope column by name where the writer
        schema's field reads as it (kafka.compatible), else null."""
        assert bronze == BRONZE
        rows = [r for r in self.snaps[snapshot]["rows"]
                if r["kafka_partition"] in ranges
                and ranges[r["kafka_partition"]][0] <= r["kafka_offset"] < ranges[r["kafka_partition"]][1]]
        out = []
        for r, k in zip(rows, duck_keep(keep, [envelope(r["record_value"]) for r in rows])):
            sid, e = decode(r["record_value"])
            fields = WRITERS[sid] if e is not None else {}
            out.append({**r, "schema_id": sid, K.KEPT: k,
                        **{n: e.get(n) if K.compatible(fields.get(n), t) else None for n, t in ENVELOPE_COLUMNS.items()}})
        return out

    @staticmethod
    def stage_counts(frames):
        out = {}
        for f in frames:
            n, kept, skipped, lo, hi = out.get(f["kafka_partition"], (0, 0, 0, f["kafka_offset"], f["kafka_offset"]))
            out[f["kafka_partition"]] = (n + 1, kept + (f[K.KEPT] is True), skipped + (f[K.KEPT] is False),
                                         min(lo, f["kafka_offset"]), max(hi, f["kafka_offset"]))
        return [(p, *v) for p, v in sorted(out.items())]

    def stage_rows(self, table, frames, props):
        rows = [{k: f[k] for k in BRONZE_COLUMNS} for f in frames if f[K.KEPT]]  # by name, as Spark's select
        self.refs_[table]["audit"] = self._commit(table, self.refs_[table].get("audit"), rows,
                                                  {**props, "added-records": str(len(rows))})  # as Iceberg adds it
        return len(rows)

    def publish(self, table=BRONZE):  # what connector.publish's fast-forward does, once audited
        self.refs_[table]["main"] = self.refs_[table]["audit"]

    # the audit, as kafka.SparkLanding has it
    def summary_of(self, table, snapshot):
        return dict(self.snaps[snapshot]["summary"])

    def _in(self, snapshot, ranges):
        return [r for r in (self.snaps[snapshot]["rows"] if snapshot else [])
                if r["kafka_partition"] in ranges
                and ranges[r["kafka_partition"]][0] <= r["kafka_offset"] < ranges[r["kafka_partition"]][1]]

    def firsts(self, table, snapshot, partitions):
        found = {}
        for r in self.snaps[snapshot]["rows"]:
            if r["kafka_partition"] in partitions:
                found[r["kafka_partition"]] = min(found.get(r["kafka_partition"], r["kafka_offset"]), r["kafka_offset"])
        return found

    def offset_counts(self, table, snapshot, ranges):
        found = {}
        for r in self._in(snapshot, ranges):
            found.setdefault(r["kafka_partition"], []).append(r["kafka_offset"])
        return [(p, len(o), len(set(o)), min(o), max(o)) for p, o in sorted(found.items())]

    def unparsed(self, landing, src, table, snapshot, ranges, keep):
        """As SparkLanding.unparsed: bronze's frames, their bytes read again from the landing at `src`."""
        assert landing == LANDING
        staged = {(r["kafka_partition"], r["kafka_offset"]): r for r in self._in(snapshot, ranges)}
        rows = sorted((r for r in self._in(src, ranges) if (r["kafka_partition"], r["kafka_offset"]) in staged),
                      key=lambda r: (r["kafka_partition"], r["kafka_offset"]))
        envelopes = [envelope(r["record_value"]) for r in rows]
        bad = []
        for r, e, kept in zip(rows, envelopes, duck_keep(keep, envelopes)):
            sid = decode(r["record_value"])[0]
            problem = ", and ".join(K.problems(WRITERS[sid], ENVELOPE_COLUMNS)) or None if e is not None else None
            row = staged[(r["kafka_partition"], r["kafka_offset"])]
            want = {n: e.get(n) if K.compatible(WRITERS[sid].get(n), t) else None
                    for n, t in ENVELOPE_COLUMNS.items()} if e is not None else {}
            differs = ", ".join(n for n in want if row[n] != want[n]) or None
            if e is None or not kept or problem or differs:
                bad.append((r["kafka_partition"], r["kafka_offset"], sid, sid in WRITERS, e is not None, problem, differs))
        return len(bad), bad[:K.LISTED]

    def append(self, table, records, props):  # audit_checks
        assert table == PIPELINE["bronze"][0]["checks"] and props["k2.job"] == K.JOB_CONNECTOR
        self.checks.extend(records)

    def checks_of(self, checks, table, batch, snapshot):  # as connector.SparkLake
        assert checks == PIPELINE["bronze"][0]["checks"]
        return [(r["check_name"], r["passed"], r["checked_at"]) for r in self.checks
                if r["table_name"] == table and r["batch_id"] == batch and r["snapshot_id"] == snapshot]


class Catalog:
    """The catalog's table commit over the fake's refs, as tests/test_lake_connector.py's REST fake
    has it: the set-snapshot-ref updates applied only if every assert-ref-snapshot-id holds (null:
    no such ref), else 409. `lake.during_commit` runs once before the check: another load at once."""

    def __init__(self, lake):
        self.lake = lake

    def commit(self, table, change):
        hook, self.lake.during_commit = getattr(self.lake, "during_commit", None), None
        if hook:
            hook()
        refs = self.lake.refs_[table]
        if any(refs.get(r["ref"]) != r["snapshot-id"] for r in change["requirements"]):
            return 409, {"error": {"message": "Requirement failed", "code": 409}}
        for u in change["updates"]:
            refs[u["ref-name"]] = u["snapshot-id"]
        return 200, {"metadata": {"refs": {r: {"snapshot-id": s} for r, s in refs.items()}}}

    def refs(self, table):
        return dict(self.lake.refs_[table])


def offsets_of(rows):
    return sorted((r["kafka_partition"], r["kafka_offset"]) for r in rows)


def newest_summary(lake, table, ref="main"):
    return lake.snaps[lake.refs_[table][ref]]["summary"]


# --- plan ------------------------------------------------------------------------------------


def connector_snapshot(ends):
    return {"k2.job": K.JOB_CONNECTOR, "k2.kafka-offsets": O.encode({TOPIC: ends})}


def test_resume_is_the_newest_connector_snapshot_walking_back_past_offsetless_ones():
    history = [
        (1, connector_snapshot({0: 10, 1: 20})),
        (2, connector_snapshot({0: 30, 1: 40})),
        (3, {"operation": "replace"}),  # compaction
        (4, {"operation": "delete"}),  # expiry
        (5, {"k2.job": K.JOB_CONNECTOR}),  # a connector commit without offsets
        (6, {"k2.job": O.JOB_MAINTENANCE, "k2.kafka-offsets": O.encode({TOPIC: {0: 99, 1: 99}})}),
        (7, None),
    ]
    p = K.plan(history, {TOPIC: {0: 0, 1: 0}}, {TOPIC: {0: 50, 1: 50}}, 100)
    assert p.starts == {TOPIC: {0: 30, 1: 40}} and p.ends == {TOPIC: {0: 50, 1: 50}}
    assert p.offsets == {TOPIC: {0: 50, 1: 50}} and p.gaps == []


def test_no_connector_snapshot_starts_at_the_log_start():
    p = K.plan([(1, {"operation": "replace"})], {TOPIC: {0: 7, 1: 0}}, {TOPIC: {0: 9, 1: 3}}, 100)
    assert p.starts == {TOPIC: {0: 7, 1: 0}} and p.ends == {TOPIC: {0: 9, 1: 3}}


def test_each_partition_is_bounded_and_the_rest_is_backlog():
    p = K.plan([(1, connector_snapshot({0: 10, 1: 10}))], {TOPIC: {0: 0, 1: 0}}, {TOPIC: {0: 500, 1: 15}}, 100)
    assert p.ends == {TOPIC: {0: 110, 1: 15}} and p.backlog == {TOPIC: 390}


def test_below_the_log_start_is_refused_naming_each_partition():
    history = [(1, connector_snapshot({0: 5, 1: 50, 2: 3}))]
    with pytest.raises(C.Refused) as e:
        K.plan(history, {TOPIC: {0: 10, 1: 0, 2: 8}}, {TOPIC: {0: 60, 1: 60, 2: 60}}, 100)
    text = str(e.value)
    assert f"{TOPIC}/0 committed 5, log start 10, 5 records gone" in text
    assert f"{TOPIC}/2 committed 3, log start 8, 5 records gone" in text
    assert f"{TOPIC}/1 " not in text


def test_accept_data_loss_resumes_at_the_log_start_and_returns_the_gap():
    history = [(1, connector_snapshot({0: 5, 1: 50, 2: 3}))]
    p = K.plan(history, {TOPIC: {0: 10, 1: 0, 2: 8}}, {TOPIC: {0: 60, 1: 60, 2: 60}}, 100, accept_data_loss=True)
    assert p.starts == {TOPIC: {0: 10, 1: 50, 2: 8}}
    assert p.gaps == [(TOPIC, 0, 5, 10, 5), (TOPIC, 2, 3, 8, 5)]
    assert json.loads(K.gaps_json(K.carried_gaps({}, p.gaps))) == {TOPIC: {"0": [[5, 10]], "2": [[3, 8]]}}


# --- land ------------------------------------------------------------------------------------


def test_every_record_lands_byte_for_byte_with_its_end_offsets_in_the_same_commit():
    topic, lake = Topic(), Lake()
    topic.produce(0, "trade", "heartbeat", "trade", None)
    topic.produce(1, "subscriptions", "trade")
    code, result = K.land(ctx(), topic, lake)
    assert code == C.EXIT_OK and result["landed"] == 6
    rows, props = lake.rows(LANDING), newest_summary(lake, LANDING)
    assert offsets_of(rows) == [(0, 0), (0, 1), (0, 2), (0, 3), (1, 0), (1, 1)]  # control frames too
    assert all(r["record_value"] == topic.records[r["kafka_partition"]][r["kafka_offset"]][2] for r in rows)
    assert all(r["record_key"] == topic.records[r["kafka_partition"]][r["kafka_offset"]][1] for r in rows)
    assert O.decode(props["k2.kafka-offsets"]) == {TOPIC: {0: 4, 1: 2}}
    assert O.decode(props[K.KAFKA_STARTS]) == {TOPIC: {0: 0, 1: 0}}
    assert (props["k2.job"], props["k2.batch-id"], props["k2.run-id"], props["k2.release"]) == (
        K.JOB_CONNECTOR, run_id(0), run_id(0), RELEASE)
    assert {r["batch_id"] for r in rows} == {run_id(0)} and K.KAFKA_GAPS not in props


def test_a_read_short_of_its_span_commits_nothing():
    topic, lake = Topic(), Lake()
    topic.produce(0, "trade", "trade", "trade")
    del topic.records[0][1]  # a hole the broker's offsets do not show
    topic.records[0][3] = topic.records[0][2]
    assert K.land(ctx(), topic, lake)[0] == C.EXIT_REFUSED
    assert lake.refs_[LANDING] == {}


def test_a_load_reads_at_most_the_pipelines_bound_per_partition():
    topic, lake = Topic(partitions=1), Lake()
    topic.produce(0, *["trade"] * 5)
    bounded = {**PIPELINE, "connector": {**PIPELINE["connector"], "maxOffsetsPerPartition": 2}}
    assert K.land(ctx(1, pipeline=bounded), topic, lake)[1]["landed"] == 2
    assert K.land(ctx(2, pipeline=bounded), topic, lake)[1]["backlog"] == {TOPIC: 1}
    assert offsets_of(lake.rows(LANDING)) == [(0, 0), (0, 1), (0, 2), (0, 3)]


def test_a_retry_lands_only_what_is_new():
    topic, lake = Topic(), Lake()
    topic.produce(0, "trade", "trade")
    K.land(ctx(1), topic, lake)
    assert K.land(ctx(1), topic, lake)[1]["landed"] == 0  # the same run again: nothing new
    topic.produce(0, "trade")
    assert K.land(ctx(1), topic, lake)[1]["landed"] == 1
    assert offsets_of(lake.rows(LANDING)) == [(0, 0), (0, 1), (0, 2)]


def test_below_the_log_start_load_lands_nothing_and_accept_data_loss_commits_the_gap_with_the_skip():
    topic, lake = Topic(partitions=1), Lake()
    topic.produce(0, "trade", "trade")
    K.load(ctx(1), topic, lake)
    lake.publish()
    topic.produce(0, "trade", "trade", "trade")
    topic.evict(0, 5)  # everything past the landing's end, 2, evicted: nothing new survives
    code, _ = K.load(ctx(2), topic, lake)
    head = lake.refs_[LANDING]["main"]
    assert code == C.EXIT_REFUSED and lake.refs_[LANDING]["main"] == head
    code, result = K.load(ctx(3, accept=True), topic, lake)
    assert code == C.EXIT_OK and result["offsetGaps"] == [
        {"topic": TOPIC, "partition": 0, "committed": 2, "logStart": 5, "lost": 3}]
    props = newest_summary(lake, LANDING)  # a commit of no rows: the skip and its record in one
    assert lake.refs_[LANDING]["main"] != head and json.loads(props[K.KAFKA_GAPS]) == {TOPIC: {"0": [[2, 5]]}}
    assert O.decode(props["k2.kafka-offsets"]) == {TOPIC: {0: 5}}
    lake.publish()
    topic.produce(0, "trade")
    assert K.load(ctx(4), topic, lake)[0] == C.EXIT_OK  # no flag needed past a recorded gap
    assert offsets_of(lake.rows(LANDING)) == [(0, 0), (0, 1), (0, 5)]


def gaps_now(lake):
    return json.loads(newest_summary(lake, LANDING).get(K.KAFKA_GAPS, "null"))


def test_an_accepted_gap_is_carried_on_every_later_landing_commit_and_none_ever_means_no_key():
    topic, lake = Topic(partitions=2), Lake()
    for n in range(1, 4):  # no loss yet: no key on any commit
        topic.produce(0, "trade")
        K.load(ctx(n), topic, lake)
        lake.publish()
        assert gaps_now(lake) is None
    topic.produce(0, "trade", "trade", "trade")
    topic.evict(0, 5)  # offsets 3 and 4 gone
    K.load(ctx(4, accept=True), topic, lake)  # run N
    lake.publish()
    for n in range(5, 8):  # runs N+1 to N+3, clean, the loss's commit no longer the newest
        topic.produce(1, "trade")
        assert K.load(ctx(n), topic, lake)[0] == C.EXIT_OK
        lake.publish()
        assert gaps_now(lake) == {TOPIC: {"0": [[3, 5]]}}
    assert K.accepted_losses(lake.history(LANDING)[1], TOPIC) == {0: [(3, 4)]}  # once, though seven commits read


def test_two_gaps_in_one_partition_are_both_carried_and_adjacent_ones_merge():
    topic, lake = Topic(partitions=1), Lake()
    topic.produce(0, "trade", "trade")
    K.load(ctx(1), topic, lake)
    lake.publish()
    for n, below in ((2, 4), (3, 7)):  # a loss, a clean landing of what survived, then another loss
        topic.produce(0, "trade", "trade", "trade")
        topic.evict(0, below)
        K.load(ctx(n, accept=True), topic, lake)
        lake.publish()
    assert gaps_now(lake) == {TOPIC: {"0": [[2, 4], [5, 7]]}}
    assert K.accepted_losses(lake.history(LANDING)[1], TOPIC) == {0: [(2, 3), (5, 6)]}
    assert K.carried_gaps({TOPIC: {0: [(2, 4)]}}, [(TOPIC, 0, 4, 7, 3), (TOPIC, 1, 0, 2, 2)]) == {
        TOPIC: {0: [(2, 7)], 1: [(0, 2)]}}  # one that starts where the last ended is one gap


@pytest.mark.parametrize("first", [True, False])
@pytest.mark.parametrize("when", ["write", "commit"])
def test_of_two_loads_at_once_one_lands_and_the_other_lands_nothing(capsys, when, first):
    """The other load runs start to end inside this one: during its branch write (Iceberg rebases
    this write on the other's), or between that write and its catalog commit (main moved)."""
    topic, lake = Topic(partitions=1), Lake()
    topic.produce(0, "trade")
    if not first:  # else the race is the landing's first commit, on no main
        K.land(ctx(1), topic, lake)
    topic.produce(0, "trade", "trade")
    winner = []
    setattr(lake, f"during_{when}", lambda: winner.append(K.land(ctx(3), topic, lake)[0]))
    code, result = K.land(ctx(2), topic, lake)
    assert winner == [C.EXIT_OK] and code == C.EXIT_REFUSED and "nothing landed" in capsys.readouterr().err
    assert offsets_of(lake.rows(LANDING)) == [(0, 0), (0, 1), (0, 2)]  # each offset once: the winner's
    assert newest_summary(lake, LANDING)["k2.batch-id"] == run_id(3)
    topic.produce(0, "trade")
    assert K.land(ctx(4), topic, lake)[1]["landed"] == 1  # the next plans from the winner's offsets
    assert offsets_of(lake.rows(LANDING)) == [(0, 0), (0, 1), (0, 2), (0, 3)]


def test_a_landing_commit_written_on_main_as_planned_lands_and_one_written_elsewhere_does_not():
    parents = {5: (4, "a"), 4: (None, "b"), 9: (None, None), 10: (9, "c"), 11: (10, "d")}
    assert K.landed_on(parents, 5, 4) and not K.landed_on(parents, 5, 3)
    assert K.landed_on(parents, 10, None) and K.landed_on(parents, 4, None)  # no main: an empty root, or none
    assert not K.landed_on(parents, 11, None)  # on another load's commit


def test_a_paused_product_lands_nothing():
    topic, lake = Topic(), Lake()
    topic.produce(0, "trade")
    assert K.load(ctx(pipeline={**PIPELINE, "status": "paused"}), topic, lake)[0] == C.EXIT_OK
    assert lake.refs_[LANDING] == {} and topic.reads == []


# --- stage -----------------------------------------------------------------------------------


def test_bronze_takes_the_kept_records_and_staged_plus_skipped_is_the_range_read():
    topic, lake = Topic(), Lake()
    topic.produce(0, "trade", "heartbeat", "trade", None)
    topic.produce(1, "subscriptions", "trade")
    code, result = K.load(ctx(), topic, lake)
    assert code == C.EXIT_OK and (result["rows"], result["skipped"]) == (4, 2)
    assert offsets_of(lake.rows(BRONZE, "audit")) == [(0, 0), (0, 2), (0, 3), (1, 1)]  # trades, and the unframed
    props = newest_summary(lake, BRONZE, "audit")
    assert O.decode(props[K.KAFKA_SKIPPED]) == {TOPIC: {0: 1, 1: 1}}
    assert props["k2.src-snapshot-id"] == str(lake.refs_[LANDING]["main"]) and props["k2.batch-id"] == run_id(0)
    assert O.decode(props["k2.kafka-offsets"]) == O.decode(newest_summary(lake, LANDING)["k2.kafka-offsets"])
    assert lake.rows(BRONZE) == []  # staged, not published


def test_a_kill_after_the_landing_commit_is_staged_by_the_next_run():
    topic, lake = Topic(), Lake()
    topic.produce(0, "trade", "trade")
    topic.produce(1, "trade")
    K.land(ctx(1), topic, lake)  # killed here: landed, never staged
    topic.produce(0, "trade")
    code, result = K.load(ctx(2), topic, lake)
    assert code == C.EXIT_OK and result["landed"] == 1
    assert offsets_of(lake.rows(BRONZE, "audit")) == [(0, 0), (0, 1), (0, 2), (1, 0)]  # no hole, nothing twice


def test_a_tail_of_control_frames_advances_the_through_offset():
    topic, lake = Topic(partitions=1), Lake()
    topic.produce(0, "trade", "heartbeat", "heartbeat")
    K.load(ctx(1), topic, lake)
    lake.publish()
    assert O.decode(newest_summary(lake, BRONZE)["k2.kafka-offsets"]) == {TOPIC: {0: 3}}
    code, result = K.load(ctx(2), topic, lake)  # nothing new: the two heartbeats are not read again
    assert code == C.EXIT_OK and result["rows"] == 0 and lake.refs_[BRONZE]["audit"] == lake.refs_[BRONZE]["main"]


def test_two_landed_ranges_one_staged_the_second_stages_alone():
    topic, lake = Topic(partitions=1), Lake()
    topic.produce(0, "trade", "trade")
    K.load(ctx(1), topic, lake)
    lake.publish()
    lake.maintain(LANDING)  # a compaction between: no offsets on the landing's newest snapshot
    topic.produce(0, "trade", "trade", "trade")
    K.land(ctx(2), topic, lake)
    lake.maintain(BRONZE)
    code, result = K.stage(ctx(2), lake)
    assert code == C.EXIT_OK and result["rows"] == 3
    assert offsets_of(lake.rows(BRONZE, "audit")) == [(0, 0), (0, 1), (0, 2), (0, 3), (0, 4)]
    lake.publish()  # after a clean run the through-offsets are the landing's end offsets
    assert O.decode(newest_summary(lake, BRONZE)["k2.kafka-offsets"]) == {TOPIC: {0: 5}}


def test_a_failed_bronze_blocks_bronze_never_the_landing():
    topic, lake = Topic(partitions=1), Lake()
    topic.produce(0, "trade", None)
    K.load(ctx(1), topic, lake)
    assert K.audit(ctx(1), None, lake)[0] == C.EXIT_FAILED  # the unframed frame: the batch waits on `audit`
    topic.produce(0, "trade", "trade")
    code, result = K.load(ctx(2), topic, lake)
    assert code == C.EXIT_REFUSED and result["landed"] == 2
    assert topic.reads[-1] == ({TOPIC: {0: 2}}, {TOPIC: {0: 4}})  # after the landed end, never again from 0
    assert offsets_of(lake.rows(LANDING)) == [(0, 0), (0, 1), (0, 2), (0, 3)]
    lake.reset_branch(BRONZE, lake.refs_[BRONZE].get("main"))  # the failed batch discarded
    topic.evict(0, 4)  # the topic no longer holds any of it; the landing does
    code, result = K.load(ctx(3), topic, lake)
    assert code == C.EXIT_OK and result["landed"] == 0 and result["rows"] == 4
    assert offsets_of(lake.rows(BRONZE, "audit")) == [(0, 0), (0, 1), (0, 2), (0, 3)]


@pytest.mark.parametrize("published_before", [False, True])
def test_a_run_killed_between_stage_and_audit_is_restaged_by_the_next_run(published_before):
    """No main yet is the live first run: a backlog past the run's timeout."""
    topic, lake = Topic(partitions=1), Lake()
    if published_before:
        topic.produce(0, "trade")
        K.load(ctx(1), topic, lake)
        K.audit(ctx(1), None, lake)
        lake.publish()
    topic.produce(0, "trade", "heartbeat")
    K.load(ctx(2), topic, lake)  # its run killed here: staged, never audited
    topic.produce(0, "trade")
    code, result = K.load(ctx(3), topic, lake)
    assert code == C.EXIT_OK and result["landed"] == 1 and result["rows"] == 2
    assert lake.batch_of(BRONZE, lake.refs_[BRONZE]["audit"]) == run_id(3)
    assert audited(lake, 3)[0] == C.EXIT_OK
    lake.publish()
    assert offsets_of(lake.rows(BRONZE)) == ([(0, 0), (0, 1), (0, 3)] if published_before else [(0, 0), (0, 2)])


def test_a_batch_audited_and_passed_but_never_published_is_restaged_by_the_next_run():
    topic, lake = Topic(partitions=1), Lake()
    topic.produce(0, "trade")
    K.load(ctx(1), topic, lake)
    assert audited(lake, 1)[0] == C.EXIT_OK  # its publish killed
    topic.produce(0, "trade")
    code, result = K.load(ctx(2), topic, lake)
    assert code == C.EXIT_OK and result["rows"] == 2 and audited(lake, 2)[0] == C.EXIT_OK
    lake.publish()
    assert offsets_of(lake.rows(BRONZE)) == [(0, 0), (0, 1)]


@pytest.mark.parametrize("published_before", [False, True])
def test_a_batch_that_failed_its_audit_is_never_reset_and_the_refusal_names_its_checks_and_the_clearing(
        capsys, published_before):
    topic, lake = Topic(partitions=1), Lake()
    if published_before:
        topic.produce(0, "trade")
        K.load(ctx(1), topic, lake)
        K.audit(ctx(1), None, lake)
        lake.publish()
    topic.produce(0, None)
    K.load(ctx(2), topic, lake)
    K.audit(ctx(2), None, lake)
    refs = lake.refs(BRONZE)
    topic.produce(0, "trade")
    code, result = K.load(ctx(3), topic, lake)
    assert code == C.EXIT_REFUSED and result["landed"] == 1 and lake.refs(BRONZE) == refs
    err = capsys.readouterr().err
    clear = (f"REPLACE BRANCH audit AS OF VERSION {refs['main']}" if published_before else "DROP BRANCH audit")
    assert f"holds batch {run_id(2)}" in err and "failed ['parses']" in err and f"ALTER TABLE {BRONZE} {clear}" in err


def test_a_head_on_audit_no_kafka_stage_wrote_is_never_reset():
    topic, lake = Topic(partitions=1), Lake()
    lake.refs_[BRONZE]["audit"] = lake._commit(BRONZE, None, [], {"k2.batch-id": "an operator's"})
    topic.produce(0, "trade")
    assert K.load(ctx(1), topic, lake)[0] == C.EXIT_REFUSED and lake.rows(BRONZE, "audit") == []
    assert K.restageable([], {"k2.job": K.JOB_CONNECTOR}) == (False, "no Kafka stage wrote it")


def test_a_retry_of_a_staged_batch_stages_nothing_twice():
    topic, lake = Topic(partitions=1), Lake()
    topic.produce(0, "trade")
    K.load(ctx(1), topic, lake)
    head = lake.refs_[BRONZE]["audit"]
    assert K.load(ctx(1), topic, lake)[0] == C.EXIT_OK and lake.refs_[BRONZE]["audit"] == head


def test_bronze_past_the_landing_is_refused():
    with pytest.raises(C.Refused, match=r"partitions \[1\]"):
        K.stage_ranges({TOPIC: {0: 3, 1: 9}}, {TOPIC: {0: 5, 1: 4}}, {})
    assert K.stage_ranges({TOPIC: {0: 3}}, {TOPIC: {0: 5, 1: 4}}, {1: 0}) == {0: (3, 5), 1: (0, 4)}


def test_a_partition_bronze_never_staged_starts_at_the_landings_first_offset_never_0():
    assert K.stage_ranges({TOPIC: {0: 3}}, {TOPIC: {0: 5, 1: 9, 2: 7}}, {1: 6}) == {0: (3, 5), 1: (6, 9)}
    assert K.stage_ranges({}, {TOPIC: {0: 5}}, {0: 2}) == {0: (2, 5)}  # 2 holds no landing row: nothing


def trimmed(partitions, produced, log_start):
    """A topic whose every partition holds `produced` records, those below `log_start` evicted."""
    topic = Topic(partitions)
    for p in range(partitions):
        topic.produce(p, *["trade", "heartbeat"] * (produced // 2))
        topic.evict(p, log_start)
    return topic


def test_a_topic_trimmed_before_the_first_run_lands_audits_and_publishes_from_its_log_start():
    topic, lake = trimmed(2, 8, 5), Lake()
    code, result = K.load(ctx(1), topic, lake)
    assert code == C.EXIT_OK and result["starts"] == {TOPIC: {0: 5, 1: 5}} and result["landed"] == 6
    assert offsets_of(lake.rows(BRONZE, "audit")) == [(0, 6), (1, 6)]  # the trades, from the log start
    code, checks = audited(lake, 1)
    assert code == C.EXIT_OK and checks["accounting"] == (True, "2 staged + 4 skipped = 6 landed over 2 partitions")
    lake.publish()
    topic.produce(0, "trade")
    K.load(ctx(2), topic, lake)  # the next resumes at the through-offsets, as every later run
    assert audited(lake, 2)[0] == C.EXIT_OK and offsets_of(lake.rows(BRONZE, "audit")) == [(0, 6), (0, 8), (1, 6)]


def test_a_partition_added_later_with_its_log_start_above_0_stages_from_it():
    topic, lake = Topic(partitions=1), Lake()
    topic.produce(0, "trade")
    K.load(ctx(1), topic, lake)
    K.audit(ctx(1), None, lake)
    lake.publish()
    topic.records[1], topic.log_start[1] = {}, 0  # partition 1 added, and trimmed before any run read it
    topic.produce(1, *["trade"] * 6)
    topic.evict(1, 4)
    K.load(ctx(2), topic, lake)
    code, checks = audited(lake, 2)
    assert code == C.EXIT_OK and checks["accounting"] == (True, "2 staged + 0 skipped = 2 landed over 1 partitions")
    assert offsets_of(lake.rows(BRONZE, "audit")) == [(0, 0), (1, 4), (1, 5)]


def test_an_accept_data_loss_run_that_is_bronzes_first_stage_plans_from_the_landings_first_offset():
    topic, lake = trimmed(1, 4, 2), Lake()  # log start 2
    K.land(ctx(1, accept=True), topic, lake)  # the first run, the flag a no-op on it; killed before its stage
    topic.produce(0, "trade", "trade", "trade")
    topic.evict(0, 6)  # 4 and 5 gone before they landed
    code, result = K.load(ctx(2, accept=True), topic, lake)
    assert code == C.EXIT_OK and result["offsetGaps"][0]["committed"] == 4
    code, checks = audited(lake, 2)
    assert code == C.EXIT_OK and checks["accounting"] == (True, "2 staged + 1 skipped = 3 landed over 1 partitions")
    assert offsets_of(lake.rows(BRONZE, "audit")) == [(0, 2), (0, 6)]


def test_the_stage_refuses_a_row_neither_kept_nor_skipped_or_outside_its_range():
    with pytest.raises(C.Refused, match="3 read, 2 kept, 0 skipped"):
        K.stage_account(TOPIC, {0: (0, 3)}, [(0, 3, 2, 0, 0, 2)])
    with pytest.raises(C.Refused, match="offsets 0..3"):
        K.stage_account(TOPIC, {0: (0, 3)}, [(0, 4, 4, 0, 0, 3)])
    assert K.stage_account(TOPIC, {0: (0, 3)}, [(0, 3, 2, 1, 0, 2)]) == {TOPIC: {0: 1}}


# --- audit -----------------------------------------------------------------------------------


def audited(lake, n):
    """The audit's exit and its newest audit_checks rows, `{check: (passed, detail)}`."""
    code, _ = K.audit(ctx(n), None, lake)
    return code, {r["check_name"]: (r["passed"], r["detail"]) for r in lake.checks[-len(K.CHECKS):]}


def bronze_head(lake):
    return lake.snaps[lake.refs_[BRONZE]["audit"]]


def test_a_clean_batch_passes_every_check_one_row_each_at_the_audit_head():
    topic, lake = Topic(), Lake()
    topic.produce(0, "trade", "heartbeat", "trade")
    topic.produce(1, "subscriptions", "trade")
    K.load(ctx(1), topic, lake)
    code, checks = audited(lake, 1)
    assert code == C.EXIT_OK and [r["check_name"] for r in lake.checks] == list(K.CHECKS)
    assert checks == {"accounting": (True, "3 staged + 2 skipped = 5 landed over 2 partitions"),
                      "parses": (True, "3 frames parse"), "keys_unique": (True, "3 keys, each once, none on main")}
    row = lake.checks[0]
    assert tuple(row) == C.CHECK_COLUMNS
    assert (row["table_name"], row["batch_id"], row["snapshot_id"], row["release_id"]) == (
        BRONZE, run_id(1), lake.refs_[BRONZE]["audit"], RELEASE)
    found = [(r["check_name"], r["passed"], r["checked_at"]) for r in lake.checks]
    assert C.unaudited(found, list(K.CHECKS)) is None  # what publish needs of a Kafka batch


def test_a_batch_of_only_control_frames_stages_nothing_and_passes_accounting():
    topic, lake = Topic(partitions=1), Lake()
    topic.produce(0, "heartbeat", "subscriptions", "heartbeat")
    K.load(ctx(1), topic, lake)
    assert lake.rows(BRONZE, "audit") == []
    code, checks = audited(lake, 1)
    assert code == C.EXIT_OK and checks["accounting"] == (True, "0 staged + 3 skipped = 3 landed over 1 partitions")


def test_a_hole_or_a_repeat_in_the_landing_range_fails_accounting():
    topic, lake = Topic(partitions=1), Lake()
    topic.produce(0, "trade", "trade", "trade")
    K.load(ctx(1), topic, lake)
    landing = lake.snaps[lake.refs_[LANDING]["main"]]["rows"]
    landing[1] = {**landing[2]}  # offset 1 gone, 2 twice: count, first and last still match
    code, checks = audited(lake, 1)
    assert code == C.EXIT_FAILED and checks["accounting"] == (
        False, f"{TOPIC}/0: the landing holds 3 rows, 2 offsets, at 0..2 of 0..2; planned 3")
    del landing[1]
    assert audited(lake, 1)[1]["accounting"][1] == f"{TOPIC}/0: the landing holds 2 rows, 2 offsets, at 0..2 of 0..2; planned 3"


def test_staged_plus_skipped_short_of_the_range_fails_accounting():
    topic, lake = Topic(partitions=1), Lake()
    topic.produce(0, "trade", "heartbeat", "trade")
    K.load(ctx(1), topic, lake)
    bronze_head(lake)["rows"].pop()
    code, checks = audited(lake, 1)
    assert code == C.EXIT_FAILED and checks["accounting"] == (
        False, f"{TOPIC}/0: 1 staged + 1 skipped, planned 3; the batch's commit added 2 rows, 1 of them in its range")
    assert checks["parses"][0] and checks["keys_unique"][0]


def test_an_accepted_loss_is_accounted_and_a_hole_nobody_recorded_is_not():
    topic, lake = Topic(partitions=1), Lake()
    topic.produce(0, "trade", "trade")
    K.load(ctx(1), topic, lake)
    lake.publish()
    topic.produce(0, "trade", "trade", "trade")
    topic.evict(0, 4)  # offsets 2 and 3 gone before they landed
    K.load(ctx(2, accept=True), topic, lake)
    code, checks = audited(lake, 2)
    assert code == C.EXIT_OK and checks["accounting"] == (True, "1 staged + 0 skipped = 1 landed over 1 partitions")
    del lake.snaps[lake.refs_[LANDING]["main"]]["summary"][K.KAFKA_GAPS]
    assert audited(lake, 2)[1]["accounting"] == (
        False, f"{TOPIC}/0: the landing holds 1 rows, 1 offsets, at 4..4 of 2..4; planned 3; "
               f"{TOPIC}/0: 1 staged + 0 skipped, planned 3")


def test_planned_is_the_range_less_its_accepted_losses():
    assert K.planned(0, 3, []) == (3, 0, 2)
    assert K.planned(0, 10, [(3, 5)]) == (7, 0, 9)  # a loss inside the range
    assert K.planned(2, 5, [(2, 4)]) is None
    assert K.planned(0, 5, [(3, 9), (0, 0)]) == (2, 1, 2)
    assert K.planned(5, 8, [(0, 2)]) == (3, 5, 7)


def test_a_frame_that_does_not_parse_fails_naming_partition_and_offset_never_its_bytes():
    topic, lake = Topic(partitions=1), Lake()
    secret = b"SECRET-PAYLOAD"
    topic.produce(0, "trade", b"\x00\x00\x00\x00\x07" + secret, b"unframed " + secret, b"\x00\x00\x00\x00\x01" + secret)
    K.load(ctx(1), topic, lake)  # none of the three decodes, so the filter keeps each for this audit
    code, checks = audited(lake, 1)
    assert code == C.EXIT_FAILED and checks["parses"] == (False, (
        f"3 of 4 frames do not parse: {TOPIC}/0 offset 1: schema id 7 is not a registered {K.ENVELOPE}; "
        f"{TOPIC}/0 offset 2: not Confluent-framed; {TOPIC}/0 offset 3: its body does not read as {K.ENVELOPE}"))
    assert checks["accounting"][0] and checks["keys_unique"][0]
    assert not any("SECRET" in r["detail"] for r in lake.checks)
    assert K.unparsed_reason(1, True, True) == "the filter does not keep it"


def test_bronze_carries_the_decoded_envelope_by_name_and_never_the_frames_bytes():
    topic, lake = Topic(partitions=1), Lake()
    topic.produce(0, frame("trade", symbol="A/B"), frame("trade", sid=4, symbol="C/D", seq=9), frame("trade"), None)
    K.load(ctx(1), topic, lake)
    rows = lake.rows(BRONZE, "audit")
    assert all(list(r) == BRONZE_COLUMNS for r in rows)  # no record_key, no record_value
    assert [(r["schema_id"], r["stream"], r["symbol"]) for r in rows] == [
        (1, "trade", "A/B"), (4, "trade", "C/D"), (1, "trade", None), (None, None, None)]
    landed = lake.rows(LANDING)
    assert [(r["batch_id"], r["landed_at"]) for r in rows] == [(r["batch_id"], r["landed_at"]) for r in landed]
    passed, detail = audited(lake, 1)[1]["parses"]  # a writer schema with a field added reads; the unframed fails
    assert not passed and detail == f"1 of 4 frames do not parse: {TOPIC}/0 offset 3: not Confluent-framed"


def test_a_writer_schema_lacking_or_retyping_a_bronze_column_fails_parses_naming_it_never_a_silent_null():
    topic, lake = Topic(partitions=1), Lake()
    topic.produce(0, frame("trade", symbol="A/B"), frame("trade", sid=2), frame("trade", sid=3, symbol=7))
    K.load(ctx(1), topic, lake)
    assert [r["symbol"] for r in lake.rows(BRONZE, "audit")] == ["A/B", None, None]  # staged, nulled
    code, checks = audited(lake, 1)
    assert code == C.EXIT_FAILED and checks["parses"] == (False, (
        f"2 of 3 frames do not parse: {TOPIC}/0 offset 1: its writer schema 2 has no field symbol, which bronze's "
        f"column symbol takes; {TOPIC}/0 offset 2: its writer schema 3 has field symbol as bigint, which bronze's "
        "column symbol (string) does not take"))
    assert checks["accounting"][0] and checks["keys_unique"][0]


def test_a_frame_bronze_staged_null_that_decodes_now_fails_parses_never_a_silent_null(monkeypatch):
    """The registry answered 404 for id 1 at the stage (restored since): every envelope column
    staged null. The audit's own decode reads it, so only bronze's staged values can fail it."""
    topic, lake = Topic(partitions=1), Lake()
    topic.produce(0, frame("trade", symbol="A/B"), frame("trade", sid=4, symbol="C/D"))
    with monkeypatch.context() as m:
        m.delitem(WRITERS, 1)
        K.load(ctx(1), topic, lake)
    assert [(r["stream"], r["symbol"]) for r in lake.rows(BRONZE, "audit")] == [(None, None), ("trade", "C/D")]
    code, checks = audited(lake, 1)
    assert code == C.EXIT_FAILED and checks["parses"] == (
        False, f"1 of 2 frames do not parse: {TOPIC}/0 offset 0: bronze staged stream, symbol other than it decodes to")


def test_only_a_404_is_an_unresolvable_schema_and_any_other_registry_error_fails_the_task(monkeypatch):
    catalog = import_lake_module("catalog")
    raw = json.dumps({"type": "record", "name": K.ENVELOPE, "fields": []})

    def urlopen(url, timeout):
        sid = int(url.rsplit("/", 1)[1])
        if sid == 1:
            return io.BytesIO(json.dumps({"schema": raw}).encode())
        raise urllib.error.HTTPError(url, 404 if sid == 7 else 503, "synthetic", {}, None)

    monkeypatch.setattr(catalog.urllib.request, "urlopen", urlopen)
    with pytest.raises(catalog.UnresolvableSchema):
        catalog.fetch_schema(7, "http://registry")
    with pytest.raises(urllib.error.HTTPError, match="503"):
        catalog.fetch_schema(5, "http://registry")

    class Frames:  # what envelopes reads of a DataFrame: its distinct schema ids
        def __init__(self, ids):
            self.ids = ids

        def select(self, *_):
            return self

        where = distinct = select

        def collect(self):
            return [(i,) for i in self.ids]

    lake = K.SparkLanding(None, "http://registry")
    assert lake.envelopes(Frames([1, 7])) == {1: raw}  # 7 is no schema: its frames fail parses
    with pytest.raises(urllib.error.HTTPError):  # 5 is unknown: the task fails before the stage writes
        lake.envelopes(Frames([1, 5]))


def test_a_field_reads_as_its_column_when_equal_or_an_avro_promotion():
    assert K.problems({"a": "int", "b": "float", "c": "binary", "d": "string"},
                      {"a": "bigint", "b": "double", "c": "binary"}) == []
    assert K.problems({"a": "bigint", "c": "string"}, {"a": "int", "b": "string", "c": "binary"}) == [
        "has field a as bigint, which bronze's column a (int) does not take",
        "has no field b, which bronze's column b takes",
        "has field c as string, which bronze's column c (binary) does not take"]
    assert K.envelope_columns({n: "x" for n in BRONZE_COLUMNS}) == {"stream": "x", "symbol": "x"}


def test_parses_names_at_most_listed_frames():
    topic, lake = Topic(partitions=1), Lake()
    topic.produce(0, *[None] * (K.LISTED + 5))
    K.load(ctx(1), topic, lake)
    passed, detail = audited(lake, 1)[1]["parses"]
    assert not passed and detail.count(" offset ") == K.LISTED and detail.endswith("; 5 more")


def test_a_duplicate_offset_against_main_fails_keys_unique():
    topic, lake = Topic(partitions=1), Lake()
    topic.produce(0, "trade", "trade")
    K.load(ctx(1), topic, lake)
    lake.publish()
    main = lake.refs_[BRONZE]["main"]  # a stray row on main past its through-offset, 2
    stray = lake._commit(BRONZE, main, [{**lake.snaps[main]["rows"][0], "kafka_offset": 2}], {"operation": "append"})
    lake.refs_[BRONZE]["main"] = lake.refs_[BRONZE]["audit"] = stray
    topic.produce(0, "trade", "trade")
    K.load(ctx(2), topic, lake)
    code, checks = audited(lake, 2)
    assert code == C.EXIT_FAILED and checks["keys_unique"] == (
        False, "1 rows repeat a key of the batch; 1 rows of its range are on main already")


def test_a_key_twice_within_the_batch_fails_keys_unique():
    topic, lake = Topic(partitions=1), Lake()
    topic.produce(0, "trade", "trade")
    K.load(ctx(1), topic, lake)
    rows = bronze_head(lake)["rows"]
    rows.append({**rows[0]})
    assert audited(lake, 1)[1]["keys_unique"] == (
        False, "1 rows repeat a key of the batch; 0 rows of its range are on main already")


def test_a_detail_is_at_most_1000_characters():
    topic, lake = Topic(partitions=40), Lake()
    for p in range(40):
        topic.produce(p, "trade")
    K.load(ctx(1), topic, lake)
    bronze_head(lake)["rows"].clear()
    K.audit(ctx(1), None, lake)
    [row] = [r for r in lake.checks if r["check_name"] == "accounting"]
    assert not row["passed"] and len(row["detail"]) == K.DETAIL_MAX


def test_the_audit_refuses_a_batch_of_another_run_and_records_nothing():
    topic, lake = Topic(partitions=1), Lake()
    topic.produce(0, "trade")
    K.load(ctx(1), topic, lake)
    assert K.audit(ctx(2), None, lake)[0] == C.EXIT_REFUSED and lake.checks == []


def test_a_run_that_staged_nothing_passes_each_check_saying_so():
    topic, lake = Topic(partitions=1), Lake()
    topic.produce(0, "trade")
    K.load(ctx(1), topic, lake)
    lake.publish()
    K.load(ctx(2), topic, lake)  # nothing new
    code, checks = audited(lake, 2)
    assert code == C.EXIT_OK and set(checks.values()) == {(True, f"batch {run_id(2)} staged nothing unpublished on audit")}
    assert lake.checks[-1]["snapshot_id"] == lake.refs_[BRONZE]["main"]


def test_the_envelope_is_raw_messages_full_name():
    avro = Path(__file__).parent.parent / "schemas" / "avro"
    assert K.is_envelope((avro / "raw-message.avsc").read_text())
    assert not K.is_envelope((avro / "trade.avsc").read_text())
    assert K.is_envelope(json.dumps({"type": "record", "name": K.ENVELOPE, "fields": []}))
    assert not K.is_envelope('"bytes"')


# --- the SQL and the names -------------------------------------------------------------------


def test_the_filter_keeps_its_values_and_what_does_not_decode():
    keep = K.keep_sql({"field": "stream", "in": ["trade"]})
    assert duck_keep(keep, [{"stream": "trade"}, {"stream": "heartbeat"}, None, {"stream": None}]) == [
        True, False, True, False]
    assert duck_keep(K.keep_sql({"field": "symbol", "in": ["A/B", "C/D"]}),
                     [{"symbol": "C/D"}, {"symbol": "E/F"}]) == [True, False]
    assert K.keep_sql(None) == "true"
    with pytest.raises(ValueError):
        K.keep_sql({"field": "stream) OR (true", "in": ["trade"]})


def test_a_body_that_does_not_read_is_kept_for_parses_never_skipped():
    """Spark's PERMISSIVE from_avro gives a corrupt body a struct of nulls, not a null (kafka-path.sh
    claim 9): decoded_sql makes it null, so the filter keeps it and parses fails it."""
    con = duckdb.connect()
    con.execute("CREATE TABLE t (i INTEGER, envelope STRUCT(stream VARCHAR, symbol VARCHAR))")
    con.executemany("INSERT INTO t VALUES (?, ?)", [[0, {"stream": None, "symbol": None}],
                                                    [1, {"stream": None, "symbol": "A/B"}],
                                                    [2, {"stream": "trade", "symbol": "A/B"}]])
    decoded = K.decoded_sql(["stream", "symbol"]).replace("`", '"')
    keep = K.keep_sql({"field": "stream", "in": ["trade"]}).replace("`", '"')
    got = con.execute(f"SELECT envelope IS NULL, {keep} FROM (SELECT i, {decoded} AS envelope FROM t) ORDER BY i")
    assert got.fetchall() == [(True, True), (False, False), (False, True)]
    with pytest.raises(ValueError):
        K.decoded_sql(["stream) OR (true"])


def test_the_projection_casts_each_column_by_name_and_nulls_what_does_not_read():
    """project_sql in DuckDB (Spark's backticks as DuckDB's double quotes): a promoted field cast up,
    a missing or retyped one NULL of its column's type, and no reference to the struct at all for a
    frame that did not decode."""
    con = duckdb.connect()
    con.execute("CREATE TABLE t (envelope STRUCT(stream VARCHAR, seq INTEGER, payload VARCHAR))")
    con.execute("INSERT INTO t VALUES ({'stream': 'trade', 'seq': 7, 'payload': 'x'})")
    columns = {"stream": "string", "seq": "bigint", "payload": "binary", "symbol": "string"}
    sql = K.project_sql({"stream": "string", "seq": "int", "payload": "string"}, columns)
    got = con.execute(f"SELECT {', '.join(sql).replace('`', chr(34))} FROM t")
    assert got.fetchall() == [("trade", 7, None, None)]
    assert [d[1] for d in got.description] == ["VARCHAR", "BIGINT", "BLOB", "VARCHAR"]
    assert all("envelope" not in x for x in K.project_sql({}, columns))
    with pytest.raises(ValueError):
        K.project_sql({}, {"a) OR (true": "string"})


def test_the_range_predicate_selects_each_partitions_half_open_range():
    where, args = K.range_sql({0: (2, 4), 1: (0, 1)})
    con = duckdb.connect()
    con.execute("CREATE TABLE t AS SELECT p AS kafka_partition, o AS kafka_offset "
                "FROM range(3) a(p), range(6) b(o)")
    sql = f"SELECT kafka_partition, kafka_offset FROM t WHERE {where} ORDER BY 1, 2".replace(":", "$")
    assert con.execute(sql, args).fetchall() == [(0, 2), (0, 3), (1, 0)]


def test_the_landing_columns_are_k2gens():
    want = [c.name for c in model.PLATFORM_TABLES[model.KAFKA_LANDING].columns]
    assert [dst for dst, _ in K.LANDING_SOURCE] + list(K.LANDING_RUN) == want
    assert K.BRONZE_LEAD == (*want[:3], "schema_id")  # bronze's lead: the landing's offset key and timestamp
    assert [src for _, src in K.LANDING_SOURCE] == ["partition", "offset", "timestamp", "key", "value"]


def test_connector_dispatches_a_kafka_pipeline_to_kafka_py():
    assert C.task_of("load", "kafka") is K.load and C.task_of("publish", "kafka") is C.publish
    assert C.task_of("load", "https-file") is C.load
    argv = ["load", "--release", RELEASE, "--product", PIPELINE["product"], "--run-id", run_id(0)]
    task, run = C.parse_args([*argv, "--accept-data-loss"], lambda path: PIPELINE)
    assert task == "load" and run.accept_data_loss is True
    assert C.parse_args(argv, lambda path: PIPELINE)[1].accept_data_loss is False
    with pytest.raises(SystemExit):
        C.parse_args(["audit", *argv[1:], "--accept-data-loss"], lambda path: PIPELINE)
    file_pipeline = {**PIPELINE, "connector": {"kind": "https-file"}}
    with pytest.raises(SystemExit):
        C.parse_args([*argv, "--accept-data-loss"], lambda path: file_pipeline)


# --- the Avro branch, pinned (B1-J2) ---------------------------------------------------------
# Kraken's trades run this branch every five minutes on live. These pins were taken from
# kafka.py before the JSON branch was added and hold after it: the flows' results, what they
# print, every call they make to the Spark shell with its arguments, and the SQL Spark runs.


class Recording(Lake):
    """The fake lake, each stage and audit call to the Spark shell logged with its arguments."""

    def __init__(self):
        super().__init__()
        self.calls = []

    def landed(self, landing, snapshot, ranges, keep, bronze):
        self.calls.append(f"landed {landing} @{snapshot} {sorted(ranges.items())} {keep} {bronze}")
        return super().landed(landing, snapshot, ranges, keep, bronze)

    def unparsed(self, landing, src, table, snapshot, ranges, keep):
        self.calls.append(f"unparsed {landing} @{src} {table} @{snapshot} {sorted(ranges.items())} {keep}")
        return super().unparsed(landing, src, table, snapshot, ranges, keep)


def avro_transcript(capsys, monkeypatch):
    """Three Avro runs: a clean batch the filter thins, a batch whose frames fail parses four
    ways, and a load blocked behind it. One line per task, then its printed lines and its shell
    calls; each table's head and k2 summary after each run; bronze's rows and the audit rows at
    the end. The clock is fixed; run ids and the release are shortened."""
    from datetime import datetime, timezone  # here, so the Avro tests above stay as they were

    monkeypatch.setattr(C, "now", lambda: datetime(2026, 11, 28, 0, 30, tzinfo=timezone.utc))
    topic, lake, out = Topic(), Recording(), []

    def task(label, f, *args):
        code, result = f(*args)
        printed = capsys.readouterr()
        out.extend([f"{label}: exit {code} {json.dumps(result, sort_keys=True)}",
                    *(f"  out {x}" for x in printed.out.splitlines()), *(f"  err {x}" for x in printed.err.splitlines()),
                    *(f"  call {c}" for c in lake.calls)])
        lake.calls.clear()

    def tables():
        for table, ref in ((LANDING, "main"), (BRONZE, "main"), (BRONZE, "audit")):
            head = lake.refs_[table].get(ref)
            k2 = sorted((k, v) for k, v in (lake.snaps[head]["summary"] if head else {}).items() if k.startswith("k2."))
            out.append(f"  {table.rsplit('.', 1)[1]} {ref} @{head} {' '.join(f'{k}={v}' for k, v in k2)}")

    topic.produce(0, frame("trade", symbol="A/B"), "heartbeat", frame("trade", sid=4, symbol="C/D", seq=9))
    topic.produce(1, "subscriptions", frame("trade", symbol="E/F"))
    task("load 1", K.load, ctx(1), topic, lake)
    task("audit 1", K.audit, ctx(1), None, lake)
    tables()
    lake.publish()
    topic.produce(0, None, frame("trade", sid=2), b"\x00\x00\x00\x00\x07body", frame("trade", sid=3, symbol=7), "heartbeat")
    task("load 2", K.load, ctx(2), topic, lake)
    task("audit 2", K.audit, ctx(2), None, lake)
    tables()
    topic.produce(1, frame("trade", symbol="E/F"))
    task("load 3", K.load, ctx(3), topic, lake)
    tables()
    out.extend(f"  row {json.dumps([r[c] for c in BRONZE_COLUMNS], default=str)}" for r in lake.rows(BRONZE, "audit"))
    out.extend(f"  check {json.dumps([r[c] for c in C.CHECK_COLUMNS if c != 'detail'], default=str)}" for r in lake.checks)
    return [x.replace("sample_trades/scheduled__2026-11-28T", "R").replace(RELEASE, "REL") for x in out]


AVRO_PINNED = [  # avro_transcript() on kafka.py as it was before the JSON branch
    'load 1: exit 0 {"backlog": {"test.raw.sample": 0}, "ends": {"test.raw.sample": {"0": 3, "1": 2}}, "landed": 5, "landing": "lake.sample_trades.landing", "offsetGaps": [], "rows": 3, "skipped": 2, "snapshotAfter": 3, "snapshotBefore": null, "srcSnapshot": 2, "starts": {"test.raw.sample": {"0": 0, "1": 0}}, "table": "lake.sample_trades.bronze_trade"}',
    '  out load: landed 5 records in lake.sample_trades.landing',
    '  out load: 3 rows staged on audit of lake.sample_trades.bronze_trade from lake.sample_trades.landing snapshot 2, 2 skipped, snapshot 3',
    "  call landed lake.sample_trades.landing @2 [(0, (0, 3)), (1, (0, 2))] coalesce(`envelope` IS NULL OR `envelope`.`stream` IN ('trade'), false) lake.sample_trades.bronze_trade",
    'audit 1: exit 0 {"failed": [], "snapshot": 3, "table": "lake.sample_trades.bronze_trade"}',
    '  out   pass  accounting   3 staged + 2 skipped = 5 landed over 2 partitions',
    '  out   pass  parses       3 frames parse',
    '  out   pass  keys_unique  3 keys, each once, none on main',
    '  out audit: batch R00:01:00+00:00 at audit snapshot 3: passed',
    "  call unparsed lake.sample_trades.landing @2 lake.sample_trades.bronze_trade @3 [(0, (0, 3)), (1, (0, 2))] coalesce(`envelope` IS NULL OR `envelope`.`stream` IN ('trade'), false)",
    '  landing main @2 k2.batch-id=R00:01:00+00:00 k2.job=connector k2.kafka-offsets={"test.raw.sample":{"0":3,"1":2}} k2.kafka-starts={"test.raw.sample":{"0":0,"1":0}} k2.release=REL k2.run-id=R00:01:00+00:00',
    '  bronze_trade main @None ',
    '  bronze_trade audit @3 k2.batch-id=R00:01:00+00:00 k2.job=connector k2.kafka-offsets={"test.raw.sample":{"0":3,"1":2}} k2.kafka-skipped={"test.raw.sample":{"0":1,"1":1}} k2.release=REL k2.run-id=R00:01:00+00:00 k2.src-snapshot-id=2',
    'load 2: exit 0 {"backlog": {"test.raw.sample": 0}, "ends": {"test.raw.sample": {"0": 8, "1": 2}}, "landed": 5, "landing": "lake.sample_trades.landing", "offsetGaps": [], "rows": 4, "skipped": 1, "snapshotAfter": 5, "snapshotBefore": 3, "srcSnapshot": 4, "starts": {"test.raw.sample": {"0": 3, "1": 2}}, "table": "lake.sample_trades.bronze_trade"}',
    '  out load: landed 5 records in lake.sample_trades.landing',
    '  out load: 4 rows staged on audit of lake.sample_trades.bronze_trade from lake.sample_trades.landing snapshot 4, 1 skipped, snapshot 5',
    "  call landed lake.sample_trades.landing @4 [(0, (3, 8))] coalesce(`envelope` IS NULL OR `envelope`.`stream` IN ('trade'), false) lake.sample_trades.bronze_trade",
    'audit 2: exit 3 {"failed": ["parses"], "snapshot": 5, "table": "lake.sample_trades.bronze_trade"}',
    '  out   pass  accounting   4 staged + 1 skipped = 5 landed over 1 partitions',
    "  out   FAIL  parses       4 of 4 frames do not parse: test.raw.sample/0 offset 3: not Confluent-framed; test.raw.sample/0 offset 4: its writer schema 2 has no field symbol, which bronze's column symbol takes; test.raw.sample/0 offset 5: schema id 7 is not a registered com.k2.market.v3.RawMessage; test.raw.sample/0 offset 6: its writer schema 3 has field symbol as bigint, which bronze's column symbol (string) does not take",
    '  out   pass  keys_unique  4 keys, each once, none on main',
    '  out audit: batch R00:02:00+00:00 at audit snapshot 5: FAILED parses; main not moved',
    "  call unparsed lake.sample_trades.landing @4 lake.sample_trades.bronze_trade @5 [(0, (3, 8))] coalesce(`envelope` IS NULL OR `envelope`.`stream` IN ('trade'), false)",
    '  landing main @4 k2.batch-id=R00:02:00+00:00 k2.job=connector k2.kafka-offsets={"test.raw.sample":{"0":8,"1":2}} k2.kafka-starts={"test.raw.sample":{"0":3,"1":2}} k2.release=REL k2.run-id=R00:02:00+00:00',
    '  bronze_trade main @3 k2.batch-id=R00:01:00+00:00 k2.job=connector k2.kafka-offsets={"test.raw.sample":{"0":3,"1":2}} k2.kafka-skipped={"test.raw.sample":{"0":1,"1":1}} k2.release=REL k2.run-id=R00:01:00+00:00 k2.src-snapshot-id=2',
    '  bronze_trade audit @5 k2.batch-id=R00:02:00+00:00 k2.job=connector k2.kafka-offsets={"test.raw.sample":{"0":8,"1":2}} k2.kafka-skipped={"test.raw.sample":{"0":1}} k2.release=REL k2.run-id=R00:02:00+00:00 k2.src-snapshot-id=4',
    'load 3: exit 2 {"backlog": {"test.raw.sample": 0}, "ends": {"test.raw.sample": {"0": 8, "1": 3}}, "landed": 1, "landing": "lake.sample_trades.landing", "offsetGaps": [], "rows": 0, "snapshotBefore": 5, "starts": {"test.raw.sample": {"0": 8, "1": 2}}, "table": "lake.sample_trades.bronze_trade"}',
    '  out load: landed 1 records in lake.sample_trades.landing',
    "  err load refused: audit of lake.sample_trades.bronze_trade holds batch R00:02:00+00:00 at 5, unpublished: its newest audit, at 2026-11-28 00:30:00+00:00, failed ['parses'] and lacks nothing. This batch waits behind it (its records are landed); once the cause is fixed an operator clears it as the Spark key (docs/runbooks/file-source-audit-failed.md, step 5): ALTER TABLE lake.sample_trades.bronze_trade REPLACE BRANCH audit AS OF VERSION 3",
    '  landing main @6 k2.batch-id=R00:03:00+00:00 k2.job=connector k2.kafka-offsets={"test.raw.sample":{"0":8,"1":3}} k2.kafka-starts={"test.raw.sample":{"0":8,"1":2}} k2.release=REL k2.run-id=R00:03:00+00:00',
    '  bronze_trade main @3 k2.batch-id=R00:01:00+00:00 k2.job=connector k2.kafka-offsets={"test.raw.sample":{"0":3,"1":2}} k2.kafka-skipped={"test.raw.sample":{"0":1,"1":1}} k2.release=REL k2.run-id=R00:01:00+00:00 k2.src-snapshot-id=2',
    '  bronze_trade audit @5 k2.batch-id=R00:02:00+00:00 k2.job=connector k2.kafka-offsets={"test.raw.sample":{"0":8,"1":2}} k2.kafka-skipped={"test.raw.sample":{"0":1}} k2.release=REL k2.run-id=R00:02:00+00:00 k2.src-snapshot-id=4',
    '  row [0, 0, "2026-11-28T00:00:00+00:00", 1, "trade", "A/B", "R00:01:00+00:00", "2026-11-28 00:30:00+00:00", "R00:01:00+00:00", "REL"]',
    '  row [0, 2, "2026-11-28T00:00:02+00:00", 4, "trade", "C/D", "R00:01:00+00:00", "2026-11-28 00:30:00+00:00", "R00:01:00+00:00", "REL"]',
    '  row [1, 1, "2026-11-28T00:00:01+00:00", 1, "trade", "E/F", "R00:01:00+00:00", "2026-11-28 00:30:00+00:00", "R00:01:00+00:00", "REL"]',
    '  row [0, 3, "2026-11-28T00:00:03+00:00", null, null, null, "R00:02:00+00:00", "2026-11-28 00:30:00+00:00", "R00:02:00+00:00", "REL"]',
    '  row [0, 4, "2026-11-28T00:00:04+00:00", 2, "trade", null, "R00:02:00+00:00", "2026-11-28 00:30:00+00:00", "R00:02:00+00:00", "REL"]',
    '  row [0, 5, "2026-11-28T00:00:05+00:00", 7, null, null, "R00:02:00+00:00", "2026-11-28 00:30:00+00:00", "R00:02:00+00:00", "REL"]',
    '  row [0, 6, "2026-11-28T00:00:06+00:00", 3, "trade", null, "R00:02:00+00:00", "2026-11-28 00:30:00+00:00", "R00:02:00+00:00", "REL"]',
    '  check ["lake.sample_trades.bronze_trade", "R00:01:00+00:00", 3, "accounting", true, "2026-11-28 00:30:00+00:00", "R00:01:00+00:00", "REL"]',
    '  check ["lake.sample_trades.bronze_trade", "R00:01:00+00:00", 3, "parses", true, "2026-11-28 00:30:00+00:00", "R00:01:00+00:00", "REL"]',
    '  check ["lake.sample_trades.bronze_trade", "R00:01:00+00:00", 3, "keys_unique", true, "2026-11-28 00:30:00+00:00", "R00:01:00+00:00", "REL"]',
    '  check ["lake.sample_trades.bronze_trade", "R00:02:00+00:00", 5, "accounting", true, "2026-11-28 00:30:00+00:00", "R00:02:00+00:00", "REL"]',
    '  check ["lake.sample_trades.bronze_trade", "R00:02:00+00:00", 5, "parses", false, "2026-11-28 00:30:00+00:00", "R00:02:00+00:00", "REL"]',
    '  check ["lake.sample_trades.bronze_trade", "R00:02:00+00:00", 5, "keys_unique", true, "2026-11-28 00:30:00+00:00", "R00:02:00+00:00", "REL"]',
]


def test_the_avro_branch_is_pinned_byte_for_byte(capsys, monkeypatch):
    assert avro_transcript(capsys, monkeypatch) == AVRO_PINNED


def test_the_avro_branchs_spark_sql_is_pinned():
    assert K.keep_sql(PIPELINE["connector"]["filter"]) == (
        "coalesce(`envelope` IS NULL OR `envelope`.`stream` IN ('trade'), false)")
    assert K.decoded_sql(["stream", "symbol"]) == (
        "CASE WHEN `envelope`.`stream` IS NULL AND `envelope`.`symbol` IS NULL THEN NULL ELSE `envelope` END")
    assert K.project_sql({"stream": "string", "seq": "int"}, {"stream": "string", "seq": "bigint", "symbol": "string"}) == [
        "CAST(`envelope`.`stream` AS string) AS `stream`", "CAST(`envelope`.`seq` AS bigint) AS `seq`",
        "CAST(NULL AS string) AS `symbol`"]
    assert K.range_sql({1: (0, 4), 0: (2, 3)}) == (
        "(kafka_partition = :p0 AND kafka_offset >= :s0 AND kafka_offset < :e0) OR "
        "(kafka_partition = :p1 AND kafka_offset >= :s1 AND kafka_offset < :e1)", {"p0": 0, "s0": 2, "e0": 3, "p1": 1, "s1": 0, "e1": 4})
    assert K.CHECKS == ("accounting", "parses", "keys_unique") and K.BRONZE_LEAD[-1] == "schema_id"


# --- the JSON payload (I-3, B1-J2) -----------------------------------------------------------
# The landing, the plan, the accounting and keys_unique are the Avro tests' above, format-free;
# these hold what JSON changes: the stage's payload and parses.

JSON_PIPELINE = {**PIPELINE, "connector": {
    "kind": "kafka", "brokers": "redpanda:9092", "topic": TOPIC, "envelope": {"format": "json"}, "payload": "json",
    "startFrom": "earliest-retained", "maxOffsetsPerPartition": 100}}  # no registry, no filter, no contract
JSON_BRONZE = ["kafka_partition", "kafka_offset", "kafka_timestamp", "payload", *K.LANDING_RUN]  # I-3's, in order


def jctx(n=0):
    return ctx(n, pipeline=JSON_PIPELINE)


def jproduce(topic, partition, *values):
    """Each value's bytes as given; None is a null value."""
    for v in values:
        offset = topic.end(partition)
        topic.records[partition][offset] = ("json", f"k{offset}".encode(), v)


class JsonLake(Lake):
    """The fake lake of a JSON product, as SparkLanding.landed_json, malformed_rows and
    unparsed_json have it: the payload kafka.utf8 of the value, the checks kafka.malformed and
    kafka.json_audit. The Avro branch's two shell calls fail the test if reached: the registry, the
    filter and the decode are never touched."""

    def landed(self, *args):
        raise AssertionError("a JSON product's stage took the Avro branch")

    def unparsed(self, *args):
        raise AssertionError("a JSON product's audit took the Avro branch")

    def landed_json(self, landing, snapshot, ranges, aside=()):
        assert landing == LANDING
        return [{**r, K.PAYLOAD: K.utf8(r["record_value"]), K.KEPT: (r["kafka_partition"], r["kafka_offset"]) not in aside}
                for r in self._in(snapshot, ranges)]

    def malformed_rows(self, landing, snapshot, ranges):
        assert landing == LANDING
        return sorted((r["kafka_partition"], r["kafka_offset"], why) for r in self._in(snapshot, ranges)
                      if (why := K.malformed(r["record_value"])))

    def stage_rows(self, table, frames, props):
        rows = [{k: f[k] for k in JSON_BRONZE} for f in frames if f[K.KEPT]]  # by name, as Spark's select
        self.refs_[table]["audit"] = self._commit(table, self.refs_[table].get("audit"), rows,
                                                  {**props, "added-records": str(len(rows))})
        return len(rows)

    def unparsed_json(self, landing, src, table, snapshot, ranges, set_aside=False):
        """The left join with `set_aside`, the inner one without, as the shell's."""
        assert landing == LANDING and table == BRONZE
        staged = {(r["kafka_partition"], r["kafka_offset"]): r[K.PAYLOAD] for r in self._in(snapshot, ranges)}
        rows = [(r["kafka_partition"], r["kafka_offset"], r["record_value"], staged.get(key), key in staged)
                for r in self._in(src, ranges) if (key := (r["kafka_partition"], r["kafka_offset"])) in staged or set_aside]
        return K.json_audit(rows)


def jaudited(lake, n):
    code, _ = K.audit(jctx(n), None, lake)
    return code, {r["check_name"]: (r["passed"], r["detail"]) for r in lake.checks[-len(K.CHECKS):]}


GOOD = [b'{"queryId": "q-1", "n": 1}', '{"café": "ü☃\U0001f600"}'.encode(), b' {"a": [1, {"b": null}]}\n']


def test_a_json_product_stages_every_record_as_its_text_audits_and_publishes_once():
    topic, lake = Topic(), JsonLake()
    jproduce(topic, 0, GOOD[0], GOOD[1])
    jproduce(topic, 1, GOOD[2])
    code, result = K.load(jctx(1), topic, lake)
    assert code == C.EXIT_OK and (result["landed"], result["rows"], result["skipped"]) == (3, 3, 0)
    rows = lake.rows(BRONZE, "audit")
    assert all(list(r) == JSON_BRONZE for r in rows)  # no schema_id, no record_key, no record_value
    assert [(r["kafka_partition"], r["kafka_offset"], r["payload"]) for r in rows] == [
        (0, 0, GOOD[0].decode()), (0, 1, GOOD[1].decode()), (1, 0, GOOD[2].decode())]
    assert all(r["record_value"] == topic.records[r["kafka_partition"]][r["kafka_offset"]][2] for r in lake.rows(LANDING))
    props = newest_summary(lake, BRONZE, "audit")
    assert O.decode(props[K.KAFKA_SKIPPED]) == {TOPIC: {0: 0, 1: 0}}  # no filter: every record of the range
    assert O.decode(props["k2.kafka-offsets"]) == O.decode(newest_summary(lake, LANDING)["k2.kafka-offsets"])
    assert props["k2.src-snapshot-id"] == str(lake.refs_[LANDING]["main"])
    code, checks = jaudited(lake, 1)
    assert code == C.EXIT_OK and checks == {
        "accounting": (True, "3 staged + 0 skipped = 3 landed over 2 partitions"), "parses": (True, "3 frames parse"),
        "keys_unique": (True, "3 keys, each once, none on main")}
    lake.publish()
    jproduce(topic, 0, GOOD[2])
    assert K.load(jctx(2), topic, lake)[1]["rows"] == 1 and jaudited(lake, 2)[0] == C.EXIT_OK  # only what is new
    lake.publish()
    assert offsets_of(lake.rows(BRONZE)) == [(0, 0), (0, 1), (0, 2), (1, 0)]


def test_a_json_batch_landed_and_never_staged_is_staged_by_the_next_run_each_record_once():
    topic, lake = Topic(partitions=1), JsonLake()
    jproduce(topic, 0, *GOOD[:2])
    K.land(jctx(1), topic, lake)  # killed after its landing commit
    jproduce(topic, 0, GOOD[2])
    code, result = K.load(jctx(2), topic, lake)
    assert code == C.EXIT_OK and (result["landed"], result["rows"]) == (1, 3) and jaudited(lake, 2)[0] == C.EXIT_OK
    assert [r["payload"] for r in lake.rows(BRONZE, "audit")] == [g.decode() for g in GOOD]


BAD = {  # a value, why parses fails it, and what the stage writes to payload
    "not UTF-8": (b'\xff{"SECRET": 1}', "its value is not UTF-8", None),
    "overlong": (b'{"SECRET": "\xc0\xaf"}', "its value is not UTF-8", None),
    "a surrogate": (b'{"SECRET": "\xed\xa0\x80"}', "its value is not UTF-8", None),
    "an array": (b'[{"SECRET": 1}]', "its value is an array, not a JSON object", '[{"SECRET": 1}]'),
    "a string": (b'"SECRET"', "its value is a string, not a JSON object", '"SECRET"'),
    "a number": (b"42", "its value is a number, not a JSON object", "42"),
    "JSON null": (b"null", "its value is JSON null, not a JSON object", "null"),
    "a boolean": (b"true", "its value is a boolean, not a JSON object", "true"),
    "a null value": (None, "its value is null", None),
    "NaN": (b'{"SECRET": NaN}', "its value is not JSON", '{"SECRET": NaN}'),
    "trailing text": (b'{"SECRET": 1} SECRET', "its value is not JSON", '{"SECRET": 1} SECRET'),
    "single quotes": (b"{'SECRET': 1}", "its value is not JSON", "{'SECRET': 1}"),
    "a raw control character": (b'{"SECRET": "a\tb"}', "its value is not JSON", '{"SECRET": "a\tb"}'),
    "empty": (b"", "its value is not JSON", ""),
}


def test_a_non_utf8_value_an_array_a_scalar_and_a_null_fail_parses_naming_partition_and_offset_only():
    topic, lake = Topic(partitions=1), JsonLake()
    jproduce(topic, 0, GOOD[0], *(v for v, _, _ in BAD.values()))
    K.load(jctx(1), topic, lake)
    assert [r["payload"] for r in lake.rows(BRONZE, "audit")] == [GOOD[0].decode(), *(p for _, _, p in BAD.values())]
    code, checks = jaudited(lake, 1)
    named = "; ".join(f"{TOPIC}/0 offset {o}: {why}" for o, (_, why, _) in enumerate(list(BAD.values())[:K.LISTED], 1))
    assert code == C.EXIT_FAILED and checks["parses"] == (
        False, f"{len(BAD)} of {len(BAD) + 1} frames do not parse: {named}; {len(BAD) - K.LISTED} more")
    assert checks["accounting"][0] and checks["keys_unique"][0]  # every record staged: none is skipped unseen
    assert not any("SECRET" in r["detail"] for r in lake.checks)
    assert K.load(jctx(2), topic, lake)[0] == C.EXIT_REFUSED  # and it blocks bronze, as a failed Avro batch does


@pytest.mark.parametrize("staged", [None, '{"queryId": "q-2"}', '{"queryId": "q-1"} '])
def test_a_payload_bronze_holds_other_than_its_value_fails_parses(staged):
    """The stage's Spark SQL decoding a valid value to NULL, or to other text, never publishes."""
    topic, lake = Topic(partitions=1), JsonLake()
    jproduce(topic, 0, b'{"queryId": "q-1"}')
    K.load(jctx(1), topic, lake)
    lake.rows(BRONZE, "audit")[0]["payload"] = staged
    assert jaudited(lake, 1)[1]["parses"] == (
        False, f"1 of 1 frames do not parse: {TOPIC}/0 offset 0: bronze staged a payload other than its value")


def test_utf8_is_the_strict_decoder_and_json_failure_passes_only_one_json_object():
    assert K.utf8(b"\xe2\x98\x83") == "☃" and K.utf8(bytearray(b"{}")) == "{}"  # Spark hands a UDF bytearray
    assert K.utf8(None) is None and K.utf8(b"\xe2\x98") is None and K.utf8(b"\xf4\x90\x80\x80") is None  # past U+10FFFF
    assert K.json_failure(b'{"a": 1e400, "b": "\\ud800"}', '{"a": 1e400, "b": "\\ud800"}') is None  # RFC 8259's grammar
    assert K.json_failure(b"\xef\xbb\xbf{}", "﻿{}") == "its value is not JSON"  # a BOM: not RFC 8259's text
    assert K.json_failure(b'{"a": Infinity}', '{"a": Infinity}') == "its value is not JSON"
    deep = "[" * 100000 + "]" * 100000
    assert K.json_failure(deep.encode(), deep) == "its value is not JSON"  # RecursionError: fails, never raises


def test_the_payload_sql_and_the_branch():
    assert K.payload_sql() == (
        "CASE WHEN encode(decode(`record_value`, 'UTF-8'), 'UTF-8') = `record_value` THEN decode(`record_value`, 'UTF-8') END")
    with pytest.raises(ValueError):
        K.payload_sql("record_value) OR (true")
    assert K.is_json(JSON_PIPELINE) and not K.is_json(PIPELINE)
    assert not K.is_json({"connector": {"kind": "kafka"}})  # no envelope: the Avro branch, as before


def test_a_json_products_shells_never_need_a_registry():
    source, lake = C.shells(None, JSON_PIPELINE)  # connector.py's dispatch: a JSON connector has no registry
    assert isinstance(lake, K.SparkLanding) and lake.registry is None and source.brokers == "redpanda:9092"
    assert C.shells(None, PIPELINE)[1].registry == "http://redpanda:8081"


# --- set aside, not failed (B1-J4, I-3's note of 2026-11-30) ---------------------------------
# A json connector declaring onMalformed set-aside (the governance telemetry products alone, by
# k2gen) lands a malformed record, leaves it out of bronze as skipped, counts it and names it in
# the passed parses row; every other check, and every other product, as above.

ASIDE_PIPELINE = {**JSON_PIPELINE, "connector": {**JSON_PIPELINE["connector"], "onMalformed": "set-aside"}}


def actx(n=0, accept=False):
    return ctx(n, accept, ASIDE_PIPELINE)


def aaudited(lake, n):
    code, _ = K.audit(actx(n), None, lake)
    return code, {r["check_name"]: (r["passed"], r["detail"]) for r in lake.checks[-len(K.CHECKS):]}


@pytest.mark.parametrize("bad", BAD)
def test_a_malformed_record_between_two_good_ones_is_landed_counted_and_left_out_of_bronze(bad, capsys):
    value, why, _ = BAD[bad]
    topic, lake = Topic(partitions=1), JsonLake()
    jproduce(topic, 0, GOOD[0], value, GOOD[1])
    code, result = K.load(actx(1), topic, lake)
    assert code == C.EXIT_OK and (result["landed"], result["rows"], result["skipped"], result["setAside"]) == (3, 2, 1, 1)
    assert offsets_of(lake.rows(LANDING)) == [(0, 0), (0, 1), (0, 2)]  # the evidence: every record landed
    assert lake.rows(LANDING)[1]["record_value"] == value
    assert [(r["kafka_offset"], r["payload"]) for r in lake.rows(BRONZE, "audit")] == [(0, GOOD[0].decode()), (2, GOOD[1].decode())]
    props = newest_summary(lake, BRONZE, "audit")
    assert O.decode(props[K.KAFKA_SKIPPED]) == {TOPIC: {0: 1}} and O.decode(props["k2.kafka-offsets"]) == {TOPIC: {0: 3}}
    assert f"1 set aside, landed and not staged: {TOPIC}/0 offset 1: {why}" in capsys.readouterr().err
    code, checks = aaudited(lake, 1)
    assert code == C.EXIT_OK and checks == {
        "accounting": (True, "2 staged + 1 skipped = 3 landed over 1 partitions"),
        "parses": (True, f"2 frames parse; 1 set aside, landed and not staged: {TOPIC}/0 offset 1: {why}"),
        "keys_unique": (True, "2 keys, each once, none on main")}
    assert not any("SECRET" in r["detail"] for r in lake.checks)
    lake.publish()
    main, landing = lake.refs_[BRONZE]["main"], lake.refs_[LANDING]["main"]
    code, again = K.load(actx(2), topic, lake)  # a rerun: nothing new, nothing read again, nothing set aside again
    assert code == C.EXIT_OK and again["landed"] == 0 and "setAside" not in again
    assert (lake.refs_[BRONZE]["main"], lake.refs_[LANDING]["main"]) == (main, landing)
    assert offsets_of(lake.rows(BRONZE)) == [(0, 0), (0, 2)]


@pytest.mark.parametrize("kill", ["after", "before"])
def test_a_set_aside_batch_killed_before_or_after_its_landing_commit_resumes_exactly_once(kill):
    topic, lake = Topic(partitions=2), JsonLake()
    jproduce(topic, 0, GOOD[0], BAD["an array"][0], GOOD[1])
    jproduce(topic, 1, None, GOOD[2])
    if kill == "after":
        K.land(actx(1), topic, lake)  # its landing commit made, never staged
    jproduce(topic, 0, BAD["not UTF-8"][0], GOOD[2])  # killed before: nothing of run 1 landed at all
    code, result = K.load(actx(2), topic, lake)
    assert code == C.EXIT_OK and (result["rows"], result["setAside"]) == (4, 3)  # 7 records: 4 good, 3 not
    assert result["landed"] == (2 if kill == "after" else 7)
    assert offsets_of(lake.rows(LANDING)) == [(0, 0), (0, 1), (0, 2), (0, 3), (0, 4), (1, 0), (1, 1)]  # no hole, once each
    assert offsets_of(lake.rows(BRONZE, "audit")) == [(0, 0), (0, 2), (0, 4), (1, 1)]
    code, checks = aaudited(lake, 2)
    assert code == C.EXIT_OK and checks["accounting"] == (True, "4 staged + 3 skipped = 7 landed over 2 partitions")
    assert checks["parses"][1].startswith("4 frames parse; 3 set aside, landed and not staged: "
                                          f"{TOPIC}/0 offset 1: its value is an array, not a JSON object; "
                                          f"{TOPIC}/0 offset 3: its value is not UTF-8; {TOPIC}/1 offset 0: its value is null")
    lake.publish()
    assert O.decode(newest_summary(lake, BRONZE)["k2.kafka-offsets"]) == {TOPIC: {0: 5, 1: 2}}  # through every record
    assert K.load(actx(3), topic, lake)[1]["landed"] == 0 and offsets_of(lake.rows(BRONZE)) == [(0, 0), (0, 2), (0, 4), (1, 1)]


def test_a_well_formed_record_the_stage_left_out_fails_parses_though_the_counts_balance(monkeypatch):
    """The stage's own count says skipped, so accounting balances: only parses, reading each landing
    record against bronze, can tell a good record was left out. It fails the batch."""
    topic, lake = Topic(partitions=1), JsonLake()
    jproduce(topic, 0, GOOD[0], GOOD[1])
    monkeypatch.setattr(lake, "malformed_rows", lambda *a: [(0, 1, "a stage that is wrong")])
    K.load(actx(1), topic, lake)
    code, checks = aaudited(lake, 1)
    assert code == C.EXIT_FAILED and checks["accounting"][0] and checks["keys_unique"][0]
    assert checks["parses"] == (False, f"1 of 1 frames do not parse: {TOPIC}/0 offset 1: a well-formed record was not staged")


def test_a_malformed_record_the_stage_kept_still_fails_parses(monkeypatch):
    topic, lake = Topic(partitions=1), JsonLake()
    jproduce(topic, 0, GOOD[0], b"[1]")
    monkeypatch.setattr(lake, "malformed_rows", lambda *a: [])  # a stage that set nothing aside
    K.load(actx(1), topic, lake)
    assert aaudited(lake, 1)[1]["parses"] == (
        False, f"1 of 2 frames do not parse: {TOPIC}/0 offset 1: its value is an array, not a JSON object")


def test_a_hole_a_repeat_or_a_lost_row_is_never_set_aside():
    topic, lake = Topic(partitions=1), JsonLake()
    jproduce(topic, 0, GOOD[0], b"nope", GOOD[1])
    K.load(actx(1), topic, lake)
    landing = lake.snaps[lake.refs_[LANDING]["main"]]["rows"]
    landing[2] = {**landing[1]}  # offset 2 gone from the landing, offset 1 twice
    assert aaudited(lake, 1)[1]["accounting"][0] is False
    landing[2] = {**landing[1], "kafka_offset": 2, "record_value": GOOD[1]}  # restored
    rows = lake.snaps[lake.refs_[BRONZE]["audit"]]["rows"]
    rows.append({**rows[0]})  # a key twice in bronze
    code, checks = aaudited(lake, 1)
    assert code == C.EXIT_FAILED and checks["keys_unique"][0] is False
    rows.pop()
    rows.pop()  # a good row lost from bronze: one fewer staged than the commit says
    assert aaudited(lake, 1)[1]["accounting"][0] is False


def test_set_aside_is_json_and_declared_only_and_fail_mode_results_are_as_before():
    assert K.sets_aside(ASIDE_PIPELINE) and not K.sets_aside(JSON_PIPELINE)
    assert not K.sets_aside({**JSON_PIPELINE, "connector": {**JSON_PIPELINE["connector"], "onMalformed": "fail"}})
    assert not K.sets_aside({**PIPELINE, "connector": {**PIPELINE["connector"], "onMalformed": "set-aside"}})  # Avro: never
    topic, lake = Topic(partitions=1), JsonLake()
    jproduce(topic, 0, GOOD[0], b"[1]")
    code, result = K.load(jctx(1), topic, lake)  # fail, the default: staged, and parses fails it
    assert code == C.EXIT_OK and "setAside" not in result and result["rows"] == 2
    assert jaudited(lake, 1)[0] == C.EXIT_FAILED
    assert K.malformed(GOOD[0]) is None and K.malformed(None) == "its value is null"
    assert K.set_aside_note(TOPIC, 12, [(0, 1, "x")]) == f"12 set aside, landed and not staged: {TOPIC}/0 offset 1: x; 11 more"


def test_a_set_aside_batch_names_at_most_listed_records_and_counts_the_rest():
    topic, lake = Topic(partitions=1), JsonLake()
    jproduce(topic, 0, GOOD[0], *[b"[]"] * (K.LISTED + 2))
    assert K.load(actx(1), topic, lake)[1]["setAside"] == K.LISTED + 2
    passed, detail = aaudited(lake, 1)[1]["parses"]
    assert passed and detail.count(" offset ") == K.LISTED and detail.endswith("; 2 more") and len(detail) <= K.DETAIL_MAX
