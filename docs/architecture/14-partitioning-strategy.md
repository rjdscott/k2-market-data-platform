# 14. Partitioning Strategy

> **You will learn** partition specs, sort orders, file sizes and ClickHouse keys, with the arithmetic.
> **Read this if** anyone whose query is slow or whose table is growing.
> **Before this** chapter 09, 10.

**Retired, 2026-11-26.** The Iceberg tables whose layout this chapter sets out (raw, bronze, silver,
gold, audit, and the dbt marts) were dropped after a backup when the v3 lake ingest retired
([ADR-056](../adr/ADR-056-unified-data-product-platform.md); DDL and code archived in
[`legacy/v3-lake-ingest/`](../../legacy/v3-lake-ingest/)). Since phase 004 (2026-11-29) of the
[platform plan](../plans/2026-11-26-unified-product-platform/README.md) live Kraken data lands in the lake again
as products, each table's partitioning and sort in its contract ([chapter 23](23-crypto-as-products.md)). ClickHouse is paused
([ADR-057](../adr/ADR-057-clickhouse-hot-tier-paused-during-platform-build.md)). The Redpanda section
describes what runs; the Iceberg and ClickHouse sections are kept as the record of the layout and its
arithmetic, which today's products take their own layouts from
([chapter 23](23-crypto-as-products.md)).

Two tiers partition data in v3, and they solve different problems. **Redpanda partitions
buy producer and consumer parallelism, and decide what stays ordered.** **Iceberg
partitions control file count and prune scans; they evicted nothing, because nothing in the
v3 lake was ever evicted** ([ADR-021](../adr/ADR-021-raw-first-archive-and-lineage.md)) until
the whole lake was retired. The third tier, ClickHouse, served the lake's gold layer until its
pause; see [ClickHouse](#clickhouse) below.

What follows is what the topic bootstrap configures,
[`docker/redpanda/init.sh`](../../docker/redpanda/init.sh), and what the lake DDL configured
until it retired, [`lake.sql`, archived](../../legacy/v3-lake-ingest/lake/ddl/lake.sql).

```mermaid
flowchart TB
  CAP["k2-capture ×3<br/>trades, book: canonical symbol<br/>raw: native symbol"]
  RP[("Redpanda · 9 market topics<br/>12 partitions each")]
  subgraph V3["v3 lake, retired 2026-11-26"]
    RAW[("raw messages<br/>days(kafka_ts), topic")]
    BR[("bronze, one per venue × message<br/>days(recv_ts) · sorted by symbol")]
    SV[("silver trades and books per venue<br/>days(exchange_ts) · days(recv_ts)")]
    GD[("gold trades · ohlcv_* · book_top20 · bbo_1s<br/>exchange + days/months")]
  end
  Q["DuckDB · Trino · ClickHouse<br/>prune: partition then sort order"]
  CAP --> RP --> RAW --> BR --> SV --> GD --> Q
```

---

## Redpanda

Nine v3 topics, **12 partitions each**, `market.crypto.v3.{raw,trades,book}.<exchange>`
for Binance, Kraken and Coinbase. Verified on the running stack, 2026-08-26:

```console
$ docker exec k2-redpanda rpk topic list
NAME                               PARTITIONS  REPLICAS
market.crypto.v3.book.binance      12          1
market.crypto.v3.raw.binance       12          1
market.crypto.v3.trades.binance    12          1
…
```

The six v2 topics (`market.crypto.trades.<ex>{,.raw}`, 40/20/20 partitions) were deleted at
the Phase E cutover on 2026-08-27; the cluster now carries the nine market topics (108
partitions) and the two governance topics at 1 partition each, 110 in all. Until then the count was `9 × 12 = 108` for v3 plus `2 × (40 + 20 + 20)` for v2.

### The key is the symbol, not the exchange

Trades and book snapshots are keyed on the **canonical symbol** (`BTC/USD`); raw frames
are keyed on the **venue-native symbol** (`BTCUSDT`, `BTC/USD`, `BTC-USD`), because the
raw archive must not carry a normalisation decision, `raw-message.avsc`'s `symbol` field
says so explicitly, and its value is read out of the payload. Frames that belong to no
single instrument, heartbeats, subscription acknowledgements, error envelopes, carry no
key at all and spread round-robin, which is correct: they have no ordering relationship
to anything (`services/capture-rust/src/record.rs:163`).

Keying on the symbol means every record for one instrument lands on one partition and
stays in the order the venue sent it. Ordering *across* instruments is not preserved and
is not needed: every downstream aggregation groups by symbol, and cross-instrument
ordering would in any case be a claim about three separate WebSocket connections that no
single clock can back.

**Why not key by exchange, because v2 did, and it cost two thirds of the fan-out.** The
v2 raw producer passes the exchange name as the key:

```kotlin
// legacy/v2-kotlin/src/main/kotlin/com/k2/feedhandler/KafkaProducerService.kt:155
val record = ProducerRecord(topic, exchange, json)
```

One key value per topic hashes to one partition, so `market.crypto.trades.kraken.raw` and
`market.crypto.trades.coinbase.raw` have 20 partitions each and use **one**. The
partition count reads like headroom and is not, the topic is single-threaded end to end,
and no consumer group can ever parallelise past one member. This is on
[ADR-018](../adr/ADR-018-v3-lake-first-rust-capture.md)'s list of eight things v2 got
wrong, and it is the cheapest of them to fix: change the key.

**Why not one partition per symbol** (34 instruments → 34 partitions). It buys nothing
that 12 does not: ordering is already per-symbol, because the hash puts each symbol on
exactly one partition. What it costs is real, partition count is the one Kafka-family
setting that cannot be reduced without recreating the topic, every partition is a set of
files and an entry in every metadata exchange, and each additional consumer-group member
is a rebalance participant. 12 is chosen as headroom over the six-ish concurrent readers
this stack will plausibly want, at a metadata cost a single broker with `--smp 1` does not
notice.

**Skew is real and is accepted here.** BTC-quoted majors dominate volume, so the
partitions holding them are hotter than the tail. At the predicted ~700 frames/s in
([capacity model §2c](15-capacity-model.md#2c-raw-frames-in-and-records-out)) against a
broker sized for ~100 K msg/s ([ADR-010](../adr/ADR-010-resource-budget.md)'s "2 cores
handles 100K msg/s", the figure rank 6 of [capacity model
§7](15-capacity-model.md#7-bottleneck-prediction) uses to put broker CPU at ~113× today's
rate), per-partition skew is not near anything that binds. The fix if it ever binds, more
partitions, is available only at topic-recreation cost, so it is a decision to make once
with headroom rather than to tune.

### Retention is not partitioning, but it interacts

`raw.*` topics carry 48 h *and* a 2 GiB-per-partition byte cap (`12 × 3 × 2 GiB =
72 GiB` ceiling; raised from 512 MiB on 2026-11-25); `trades.*` and `book.*` carry 7 d and no byte cap. The
arithmetic and the reasoning are in `docker/redpanda/init.sh`. **The byte cap binds
first**: measured 7.0 h on `raw.kraken/0` on 2026-08-26, at the old 512 MiB cap
([capacity model §4d](15-capacity-model.md#4d-retention--disk)), not 48 h, because keyed
partitions are not evenly loaded. It matters to partitioning because the byte cap is
**per partition**: raising the partition count raises the disk floor proportionally.

---

## Iceberg: the v3 tables, retired 2026-11-26

Twenty-six tables across five namespaces, `raw`, `bronze`, `silver`, `gold`, `audit`, applied by
`apply_ddl.py` from [`lake.sql`](../../legacy/v3-lake-ingest/lake/ddl/lake.sql) (both archived), and dropped after a
backup when the v3 ingest retired. This section is the record of that layout and the reasoning
behind it.

| Table | `PARTITIONED BY` | Local sort order | Target file size | Metrics on |
|---|---|---|---|---|
| raw `messages` (retired) | `days(kafka_ts), topic` | `topic, partition, offset` | 256 MB | `offset`, `kafka_ts`, `partition` |
| `bronze.<venue>_<msg>` ×7 (retired) | `days(recv_ts)` | `symbol, recv_ts_ns` | 128 MB | `symbol`, `recv_ts`, `src_offset` |
| `silver.trades_<venue>` ×3 (retired) | `days(exchange_ts)` | `canonical_symbol, exchange_ts` | 128 MB | `canonical_symbol`, `exchange_ts`, `recv_ts`, `trade_seq`, `src_offset` |
| `silver.book_<venue>` ×3 (retired) | `days(recv_ts)` | `canonical_symbol, recv_ts_ns` | 128 MB | `canonical_symbol`, `recv_ts`, `src_offset` |
| `gold.trades` (retired) | `exchange, days(exchange_ts)` | `canonical_symbol, exchange_ts` | 128 MB | `canonical_symbol`, `exchange_ts`, `trade_seq`, `src_offset` |
| `gold.ohlcv_{1m,5m,1h}` (retired) | `exchange, months(window_start)` | none | 128 MB | `canonical_symbol`, `window_start` |
| `gold.ohlcv_1d` (retired) | `exchange` | none | 128 MB | `canonical_symbol`, `window_start` |
| `gold.bars` (retired) | `exchange, months(open_time)` | none | 128 MB | `canonical_symbol`, `open_time` |
| `gold.book_top20` (retired) | `exchange, days(second)` | `canonical_symbol, second` | 128 MB | `canonical_symbol`, `second` |
| `gold.bbo_1s` (retired) | `exchange, days(second)` | none | 128 MB | `canonical_symbol`, `second` |
| `gold.dim_instrument` (retired) | `exchange` | `canonical_symbol, valid_from` | 128 MB | `canonical_symbol`, `valid_from`, `is_current` |
| `gold.dim_venue` (retired) | `exchange` | none | 128 MB | `valid_from`, `is_current` |
| `gold.book_state` (retired) | `exchange` | none | 128 MB | none |
| audit `checks` (retired) | `days(run_ts)` | none | 128 MB | default |

The lake's bars table partitioned on `months(open_time)` rather than on its `day` column because
DuckDB 1.4.4's Iceberg reader returned zero rows for any predicate on a `DATE` partition
source (`day = DATE '2026-08-26'` → 0 of 4,463 on 2026-08-28) while the same predicate on a
`TIMESTAMP` source prunes correctly; `day` stayed a plain column and filters on it worked.

The seven bronze tables were `binance_trade`, `binance_depth20`, `kraken_trade`,
`kraken_book`, `kraken_instrument`, `coinbase_market_trades`, `coinbase_level2`.
The daily candles table dropped the time field from its spec because a whole year of daily candles
for 34 instruments is one small file per venue; a monthly transform on it would produce
twelve.

Every table was Parquet + zstd, `format-version = 2`, `write.distribution-mode = hash`,
copy-on-write for delete/update/merge. Every table but the audit table also set
`write.metadata.metrics.default = none` and re-enabled metrics per column, as the last
table column above records. The audit table was the exception: its DDL set no metrics
property at all, so it kept Iceberg's `truncate(16)` default on every column, a table
of a few rows a night whose columns are all short strings pays nothing for it, and there
was no `payload`-shaped column to make the default expensive. Every `gold` table also set
`write.metadata.compression-codec = none`, because ClickHouse 24.3's `iceberg()` cannot
read the gzip-compressed `metadata.json` Lakekeeper writes by default, and `gold` was the
layer ClickHouse pulled.

### The dimensions: partitioned by venue, sorted by validity

The lake's `dim_instrument` and `dim_venue` were SCD2 as of
[ADR-030](../adr/ADR-030-scd2-security-master.md), one row per validity interval rather
than one row per instrument, and they kept the `exchange` partitioning they had as
snapshots. Nothing else was worth doing: 34 instruments over any plausible number of
attribute changes is a single small file per venue, so a time transform on `valid_from`
would produce one file per month holding a handful of rows, which is the small-file
problem the maintenance job exists to remove.

What did change is the sort order and the metrics. `dim_instrument` was locally ordered by
`(canonical_symbol, valid_from)`, which is the as-of join's key order, and metrics are on
for `canonical_symbol`, `valid_from` and `is_current`. `is_current` earns its place because
the overwhelmingly common query is the current slice — "what do we trade now" — and a
boolean with metrics on prunes to the file holding the open versions. Partitioning on it
instead would be worse: the value flips on every version close, so an `exchange`-plus-
`is_current` partition would rewrite two partitions per change on a table that fits in one
file.

### The raw table: time first, topic second

`days(kafka_ts)` led because every access pattern the archive had was time-bounded, a
backfill, a replay window, a completeness audit for a day, an incremental read between two
snapshots. `topic` follows because a per-venue or per-stream read then prunes to a third
or a ninth of the files without touching the time bound.

The **sort order carries the offset range**. Files are locally sorted by `(topic,
partition, offset)`, so per-file min/max bounds on `offset` are tight, and the offset
continuity audit, which asks whether consecutive ingest snapshots' ranges abut per
`(topic, partition)`, including across the day seam
([ADR-022](../adr/ADR-022-exactly-once-via-snapshot-offsets.md)), opens a handful of
files instead of scanning a day. The DDL writes `WRITE DISTRIBUTED BY PARTITION LOCALLY
ORDERED BY …` rather than a bare `WRITE ORDERED BY`, because the bare form silently
switches `write.distribution-mode` to `range` and buys a sampling job on every write.

**Metrics are off by default and on for three columns.** Iceberg's default is
`truncate(16)` on every column, which for `payload` means per-file bounds over frames up
to 5.2 MB (Coinbase's `level2` subscribe snapshot, spike S5) that no query will ever
filter on. Turning metrics on only for `offset`, `kafka_ts` and `partition` is a
statement about what prunes: the archive prunes on coordinates, never on anything inside
the frame. That is a direct consequence of `payload` being opaque bytes
([ADR-021](../adr/ADR-021-raw-first-archive-and-lineage.md)).

### `bronze.*` and `silver.*`: no exchange field, and which clock the day comes from

Bronze is one table per venue × message, so `exchange` is the table name and the partition
is `days(recv_ts)`, the one clock every frame carries: Binance's depth stream has no venue
timestamp at all ([ADR-027](../adr/ADR-027-book-snapshot-and-sequencing.md)), and a
nullable column cannot carry a partition. Silver trades partition on `days(exchange_ts)`
because every venue stamps a trade, and that is the axis research reads on; silver books
keep `days(recv_ts)` for the same reason bronze does. `gold` is the first layer where
`exchange` becomes a partition field, because gold is the first layer that is
cross-venue: one table, three values, an exact two-thirds file skip for 3× the partition
count.

The cost is stated where it lands: an as-of join from book snapshots to trades crosses
two different clocks, and any query doing it must say which.

### Why symbol is a sort key and not a partition field

This is the load-bearing partitioning decision in the lake, so the argument is worth
having in full.

**Partitioning by symbol would produce skew by construction.** The registry holds **34
(exchange, symbol) pairs**, binance 12, kraken 11, coinbase 11, 23 distinct canonical
symbols across them ([`config/instruments.yaml`](../../config/instruments.yaml)), and the
tables are already one per venue, so adding `symbol` splits a venue-day into 11 or 12
partitions. The three silver trades tables wrote **0.25 GB/day between them**
and the three silver book tables **2.1 GB/day**
([capacity model §4c](15-capacity-model.md#4c-per-lake-table-per-day)). Split evenly that
is `0.25 ÷ 3 ÷ 11 ≈ 7.6 MB` per symbol per day on trades and `2.1 ÷ 3 ÷ 11 ≈ 64 MB` on
books, both under the 128 MB target and trades an order of magnitude under it. And it
would not split evenly: BTC-quoted majors would hold most of it;
the tail would hold partitions of a few hundred rows each. Those are files too small to
be worth opening, a metadata tree larger than the data it indexes,
and a compaction job that can never reach its 128 MB target because there is not 128 MB
in the partition to reach it with.

**The sort order does the same job at no file-count cost.** Files are locally sorted by
`(symbol, …)`, so each file's `symbol` min/max bounds cover a narrow, contiguous slice of
the alphabet. A single-instrument scan skips every file whose bounds exclude it, and
Parquet's row-group statistics narrow it again inside the files it does open. Metrics are
explicitly enabled on `symbol` (bronze) and `canonical_symbol` (silver, gold) for exactly
this reason.

**The honest difference: partition pruning is exact, sort-order pruning is statistical.**
A partition filter is evaluated on metadata and is guaranteed; a sort-order skip depends
on how tightly the writer clustered the data, and it degrades if compaction falls behind
long enough for unsorted small files to accumulate. That failure shows up as *slow
queries*, not as an error, which is why the retired daily maintenance job sort-rewrote the last
two days of `bronze.*` rather than only binpacking them.

**And it is reversible.** Iceberg supports partition evolution: `ALTER TABLE …
ADD PARTITION FIELD symbol` applies to new data without rewriting old data. If
single-symbol queries open most of a day partition, that is the answer, and it costs a DDL
statement rather than a migration.

### Why not `hours()`

Considered for the raw table, which was the only table with the volume to argue for it.
At the predicted 6.5 GB/day across 9 topics, `hours(kafka_ts), topic` is ~216 partitions
a day, ~79,000 a year, on a single host holding the catalog metadata for all of it. What
it would buy is a tighter time prune, and the day partition plus the `(topic, partition,
offset)` sort order already narrows an intraday read to a handful of files. Hourly is
metadata for a pruning gain that is already paid for. The arithmetic is redone in
[`17-scale-out-path.md`](17-scale-out-path.md) §5.3, where it comes out differently: an hourly
partition reaches one 256 MB target file at **8.5×** today's rate, and at the **200×** PB
case it is the right spec.

### File size: 256 MB for raw, 128 MB everywhere else

The raw table targeted 256 MB because it was the high-volume table, 6.47 GB/day predicted
of the 13.6 GB/day all lake tables write between them
([capacity model §4c](15-capacity-model.md#4c-per-lake-table-per-day)), so **raw is 48 %
of predicted lake growth, 62 % measured** (3.77 GB of 6.09 GB on 2026-08-27,
[B4](../benchmarks/2026-08-27.md#b4)). Larger files mean fewer manifest entries per
snapshot and fewer object-store round trips per scan. Every other table targets 128 MB
because at a few hundred MB/day per table a 256 MB target would never be reached and
compaction would produce one undersized file per partition either way, with no benefit.

Both are targets, not guarantees. The retired ingest ran every 5 minutes, so each cycle wrote
small files into the current day's partition, ~288 commits per day per table before
maintenance. Nightly compaction was what converged them
([ADR-017](../adr/ADR-017-iceberg-maintenance-pipeline.md)'s compact → expire → audit
ordering, carried into `maintenance.py`, archived). Without it, small files accumulate
and both partition pruning and sort-order pruning get slower without getting wrong.

### What is not partitioned by, anywhere

- **Not by symbol.** Skew, above.
- **Not by hour.** File and manifest count, above.
- **Not by `conn_id`.** It is high-cardinality and unbounded, a new value on every
  reconnect, and it is a join key, not a filter.
- **Not by `schema_id`.** It changes only when a contract evolves, which is rare by
  design ([ADR-020](../adr/ADR-020-avro-fixed-point-contracts.md)); as a partition field
  it would be a near-constant that occasionally splits a day in two.

### Marts: partitioned like their source, or not at all

The marts, retired with the lake, lived in the domain warehouses, not in the table above, and
each dbt model declared its own layout in its `config` ([the dbt README, archived](../../legacy/v3-lake-ingest/dbt/README.md)).
The candles mart's `ohlcv_1m` was partitioned by `exchange, month(window_start)`,
Trino's spelling of the lake's `exchange, months(window_start)`, so a read of one venue's
month pruned the same way in both. The venue scorecard, one row per venue and day, was not
partitioned: every hourly run rebuilt it whole, as one small table. The two views stored no
files. Each domain's `dq.dbt_test_results` was not partitioned either, until a domain's table
passed 1,000,000 rows ([ADR-046](../adr/ADR-046-governance-domain-and-quality-results.md), <!-- counts-ok: a revisit trigger on test-result rows, not venue data -->
Revisit when).

Partitioning also bounded one generated test. The uniqueness test `k2gen` wrote for a source a
mart read covered only the newest 6 hours, filtered on the table's time partition column,
because over the whole of the lake's gold trades it exceeded Trino's per-node query memory
([ADR-035](../adr/ADR-035-trino-and-dbt-for-marts.md), Outcome). The whole table stayed the
nightly Spark audit's, `duplicate_identifiers`.

---

## ClickHouse

**Rewritten at the Phase E cutover, 2026-08-27.** The v2 hot tier (`k2.*`, 7-day TTL,
`SummingMergeTree` candles) is gone, [legacy/v2-clickhouse/](../../legacy/v2-clickhouse/README.md)
keeps its DDL, and `git log -p --follow -- docs/architecture/14-partitioning-strategy.md` this page's
earlier description. What served until the pause ([ADR-057](../adr/ADR-057-clickhouse-hot-tier-paused-during-platform-build.md)) is the `gold` database of
[ADR-026](../adr/ADR-026-four-layer-lake-and-gold-served-from-clickhouse.md):
[`docker/clickhouse/ddl/10-gold-tables.sql`](../../docker/clickhouse/ddl/10-gold-tables.sql).
No table has a TTL.

| Table | Engine | `PARTITION BY` | `ORDER BY` | Why |
|---|---|---|---|---|
| `gold.trades` | `ReplacingMergeTree(first_seen)` | `toYYYYMM(exchange_ts)` | `(exchange, canonical_symbol, exchange_ts, trade_id)` | the logical trade is the key; a venue replay or a feed/reload overlap collapses under `FINAL` to the **earliest delivery** (`first_seen` = inverted receive time). Monthly partitions keep `FINAL` a per-partition merge (the `quant` profile sets `do_not_merge_across_partitions_select_final`) and keep part counts flat as the days accrue |
| `gold.book_top20` | `ReplacingMergeTree(ver)` | `toYYYYMM(second)` | `(exchange, canonical_symbol, second)` | one row per venue-symbol-second; the later sample in a second wins, and a lake reload (state at the end of the second, `ver` = last nanosecond) out-ranks the feed's mid-second sample |
| `gold.ohlcv_{1m,5m,1h,1d}` | `ReplacingMergeTree(computed_at)` | `toYYYYMM(window_start)` | `(exchange, canonical_symbol, window_start)` | loaded from the lake, never computed here; a re-pull of a recomputed bucket replaces the row. The version is the lake run's wall clock, not `src_snapshot_id`: an Iceberg snapshot id is random, so keying the merge on it keeps an arbitrary row |
| `gold.bbo_1s` | `ReplacingMergeTree(src_snapshot_id)` | `toYYYYMM(second)` | `(exchange, canonical_symbol, second)` | loaded from the lake; the one table still versioned on the snapshot id, because the lake's `bbo_1s` carried no `computed_at` to use |
| `gold.bars` | `ReplacingMergeTree(computed_at)` | `toYYYYMM(day)` | `(exchange, canonical_symbol, bar_kind, day, bar_seq)` | loaded from the lake; a touched day arrives whole with a newer `computed_at` and replaces its rows. Raising a threshold makes the day's rows fewer, which a pull cannot express: `TRUNCATE` + re-pull (runbook §3) |
| `gold.feed_errors` | `MergeTree` | | `(topic, partition, offset)` | every record AvroConfluent could not decode, with its bytes |

**Why not partition by exchange, as the lake does.** ClickHouse's partition is a merge
boundary and a `FINAL` boundary, not a pruning device the way an Iceberg partition is;
`exchange` leads the `ORDER BY` instead, so a per-venue scan is a primary-key range and the
sparse index prunes it. Three venues in one monthly partition merge as one set of parts;
three per-venue partitions would triple the part count for the same rows.

**Why the sort key carries `exchange_ts` before `trade_id`.** A backtest reads a symbol's
trades in time order; the key makes that a sequential read of one primary-key range, and
`ohlcv_live(bucket)` groups on `toStartOfInterval(exchange_ts, …)` over the same order. The
trade id is last because it only has to make the key unique, and the venues number trades
sequentially per symbol so ties in `exchange_ts` resolve in venue order.

**OHLCV on read.** `gold.ohlcv_live(bucket = <seconds>)` is a parameterised view over
`gold.trades FINAL`; the materialised candles were the lake's and were loaded until lake gold retired. The v2 tier
materialised candles into a `SummingMergeTree` whose open/close were resolved per insert
block, which is the wrong number when a minute spans two blocks; `make test-clickhouse`
asserts the view gets that minute right on every PR.

---

## Verifying

```bash
# Redpanda: partition counts, and whether the fan-out is actually being used.
docker exec k2-redpanda rpk topic list
docker exec k2-redpanda rpk topic describe -p market.crypto.v3.raw.binance
```

The Iceberg checks this section held read the retired tables' file metadata (`<table>.files`
in Spark, `"<table>$files"` in Trino): files, sizes and rows per partition, and per-file
symbol bounds to see whether sort-order pruning worked. The products of phase 004 have tables to
read again, with the layouts their contracts declare, but the checks have not been re-run on them;
the queries are in this page's history
(`git log -p -- docs/architecture/14-partitioning-strategy.md`).

Rules of thumb used here, and what each one means if it trips:

| Signal | Threshold | What it says |
|---|---|---|
| Average file size in a settled partition | < 10 MB | compaction is behind, or the partition spec is too fine |
| Files per day partition of the highest-volume table, after maintenance | > ~50 | the 256 MB target is not being reached, check the compaction job ran |
| Manifest count per snapshot | > ~100 | planning time is growing; rewrite manifests |
| Single-symbol scan opening > 10 % of a day partition's files | | sort-order pruning is not working; `ADD PARTITION FIELD symbol` becomes the answer ([ADR-024](../adr/ADR-024-unified-bronze-tables-in-the-lake.md)) |

Scored once, 2026-08-27 ([B4](../benchmarks/2026-08-27.md#b4)), on the since-retired tables: the
raw table **278 files for 3.77 GB**; per-venue bronze **2 to 12 files each**. The thresholds themselves are still
design expectations.

---

## Related

- [ADR-021](../adr/ADR-021-raw-first-archive-and-lineage.md), why the raw table was never evicted, and why it pruned on coordinates only
- [ADR-022](../adr/ADR-022-exactly-once-via-snapshot-offsets.md), the offset continuity the raw sort order exists to serve
- [ADR-024](../adr/ADR-024-unified-bronze-tables-in-the-lake.md), the unified bronze decision and the symbol-in-sort-order trade-off
- [ADR-026](../adr/ADR-026-four-layer-lake-and-gold-served-from-clickhouse.md), the ClickHouse tier serves gold, indefinitely, from the lake
- [ADR-027](../adr/ADR-027-book-snapshot-and-sequencing.md), why the book table's time axis is the sampler clock
- [capacity-model.md](15-capacity-model.md), the bytes/day predictions every file-size argument above rests on
- [scale-out-path.md](17-scale-out-path.md), the same partition arithmetic redone at PB scale
- [`lake.sql`, archived](../../legacy/v3-lake-ingest/lake/ddl/lake.sql), the DDL the Iceberg section describes, with per-column commentary
