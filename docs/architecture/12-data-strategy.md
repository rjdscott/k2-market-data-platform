# 12. Data strategy: layers, serving, retention

> **You will learn** why four lake layers, what ClickHouse keeps and for how long, retention against the disk.
> **Read this if** architects, anyone proposing a new table or tier.
> **Before this** chapter 09, 10.

Decided with the maintainer on 2026-08-27, after the first day of running Phase D. This page
is the *strategy*: which data lives where, why, and what each tier is for. The mechanics are
in [schema-design.md](13-schema-design.md) (contracts), [partitioning-strategy.md](14-partitioning-strategy.md)
(layout) and the ADRs it cites. Phase E implemented it on 2026-08-27, and the stack ran this
shape until 2026-11-26 ([ADR-026](../adr/ADR-026-four-layer-lake-and-gold-served-from-clickhouse.md)).

**Retired, 2026-11-26.** The four lake layers, the marts and the ClickHouse serving this chapter
decides were the v3 strategy. The ingest that built the layers is retired and its tables and marts
were dropped after a backup ([ADR-056](../adr/ADR-056-unified-data-product-platform.md); code archived
in [`legacy/v3-lake-ingest/`](../../legacy/v3-lake-ingest/)), ClickHouse is paused
([ADR-057](../adr/ADR-057-clickhouse-hot-tier-paused-during-platform-build.md)). Since phase 004 (2026-11-29)
of the [platform plan](../plans/2026-11-26-unified-product-platform/README.md) live Kraken data lands in the lake
again, in the target's layout, a namespace per product with only the layers that add a guarantee
([chapter 23](23-crypto-as-products.md), [chapter 20](20-target-data-product-platform.md)). The strategy below
is kept as the record of that decision.

**Frame.** This repository is a single-host, production-quality *demonstration* of the
design. Every mechanism is real and measured; the host is not. The same layers map onto a
cloud deployment with horizontal and vertical scaling per tier, that mapping is
[scale-out-path.md](17-scale-out-path.md), *designed, not exercised*. Numbers on this page are
from this host, with their commands.

## The layers

```mermaid
flowchart TB
  subgraph V3["v3 layers, retired 2026-11-26"]
    R["RAW · what arrived<br/>the raw table; raw.pcap designed, not built"]
    B["BRONZE · vendor schema, columnar<br/>one table per venue × message"]
    S["SILVER · typed + annotated<br/>per venue, every delivery kept"]
    G["GOLD · canonical, cross-venue<br/>trades, book_top20, dims, ohlcv, bars, bbo"]
    M["MARTS · dbt on Trino, hourly<br/>one warehouse per domain"]
  end
  CH["ClickHouse gold · indefinite<br/>backtesting + dashboards · paused"]
  R --> B --> S --> G --> CH
  G --> M
```

| Layer | Contract | Lives in | Retention | Who reads it |
|---|---|---|---|---|
| **Raw** | the frame as received: bytes verbatim, `recv_ts_ns`, `conn_id`/`conn_msg_seq`, Kafka lineage; `raw.pcap` beside it is designed, not built | Iceberg (`raw.*`) | forever | replay, regulatory "what did you receive", forensics |
| **Bronze** | the venue's own schema, columnar: one table per venue × message type, field names and types as sent, no renaming | Iceberg (`bronze.*`) | forever | anyone who needs the venue's semantics untouched |
| **Silver** | bronze, typed and annotated: fixed-point, UTC, canonical symbol *added* beside the native one, flags `checksum_ok` / `venue_replay` / `seq_gap` / `precision_loss`, lineage to the bronze row; every delivery kept | Iceberg (`silver.*`) | forever | investigations, per-venue research, gold's source |
| **Gold** | canonical model: one schema, one row per logical trade, cross-venue in one query; reference dims; materialised products `ohlcv_{1m,5m,1h,1d}`, `bars` (tick/volume/dollar at one canonical threshold per symbol), `bbo_1s` | Iceberg (`gold.*`) **and** ClickHouse (`gold.*`) | forever in both | backtesting, dashboards, notebooks, the dbt marts |

Rules that keep it explainable:

- **Each layer is derived only from the one above it.** A bug anywhere is fixed by rebuilding
  from raw. Lineage columns point exactly one layer up.
- **The lake builds bronze → gold from raw, in Spark.** The Rust capture also publishes typed
  `Trade` / `BookSnapshotL2` Avro to the bus, that is the *transport* contract for the hot
  path, not a lake layer. The lake never depends on the capture's parser being right.
- **Dedup happens in gold, not silver.** Silver is evidence (Coinbase re-sends trades, measured
  5,034 times in a day, [ADR-024 amendment](../adr/ADR-024-unified-bronze-tables-in-the-lake.md));
  gold is truth. `venue_replay` stays a number the audit reports.
- **Audits per layer**: raw, offset continuity nightly and every ingest batch's offsets as it
  commits ([ADR-047](../adr/ADR-047-ingest-batch-audit-after-publish.md)); bronze and silver,
  row parity with raw per venue and message type; gold, one-row-per-trade and parity with
  silver. Every result, with the marts' dbt tests, read in one view, the governance
  `dq_results`, until both retired ([ADR-046](../adr/ADR-046-governance-domain-and-quality-results.md)).
- **Vendor fields are never dropped.** They are bronze columns; silver keeps them; gold carries
  what is common and links back.

## Marts: beside the lake, owned per domain

A mart is a table or view built for consumers from lake tables. Marts are not a fifth layer:
they hold nothing the lake cannot rebuild, and nothing in the lake reads them
([ADR-035](../adr/ADR-035-trino-and-dbt-for-marts.md),
[ADR-044](../adr/ADR-044-producer-lake-and-domain-mart-warehouses.md)).

| | Lake layers | Marts |
|---|---|---|
| Built by | Spark, every 5 minutes | dbt on Trino, every hour at minute 10 (the hourly Airflow dbt DAG, retired) |
| Lives in | warehouse `k2` | the owning domain's warehouse, one schema per product |
| Rows | kept forever | rebuilt whole on every run |
| Snapshots | expired nightly past seven days, ten kept | expired daily past seven days by the domain's own writer (the one Trino user, `dbt_<domain>`, allowed to change that domain's tables; [chapter 19](19-lakehouse-and-domain-warehouses.md)) |
| If lost | the raw table could not be rebuilt; every layer above it could | the next run built it again from the lake |

One table in a domain warehouse was history, not a mart: `dq.dbt_test_results`, where each
domain's writer appended its dbt test results on every run. It was never rebuilt and no row was
deleted ([ADR-046](../adr/ADR-046-governance-domain-and-quality-results.md)) until the retirement
dropped it with the marts, after the backup. Which products exist, and who owns each: each product's ODPS document under
`contracts/`, compiled into the catalog files of a release
([chapter 21](21-releases-and-deploy.md)); the generated product pages under `docs/products/`
left git on 2026-11-27.

## Serving: ClickHouse holds gold, indefinitely

SQL over the lake and the marts is Trino's, for any client with a Trino driver; it reads the
lake through a catalog that cannot commit, so it trailed the market as the lake did, by up to
one ingest cycle ([chapter 19](19-lakehouse-and-domain-warehouses.md)). ClickHouse was the
hot tier, gold within seconds of the bus, until its pause. The rest of this section is the
decision about that tier as it stood.

Decided as a hybrid, and the reasons are the trade-offs, not a preference:

| | ClickHouse gold, no TTL *(chosen)* | + silver in ClickHouse *(rejected)* | Lake + DuckDB only *(rejected as the serving tier)* |
|---|---|---|---|
| Backtesting | `ASOF JOIN` (join each trade to the latest quote at or before it), sparse index on `(exchange, symbol, ts)`, vectorised; gold is already one row per trade so **no `FINAL`** on the hot path | silver keeps replays → dedup on read (`FINAL`) on every wide range | DuckDB has `ASOF` too; one process per notebook, no server; fine for one analyst |
| Concurrency | analysts on one server, `quant` readonly profile with memory/thread quotas | as left | none shared, and no shared cache either |
| Storage/day at measured rates¹ | ≈ 0.5 GB/day (~180 GB/yr) | ≈ 1–1.4 GB/day (~450 GB/yr) | 0 extra, the lake is the record anyway |
| Rebuild | gold only, from the lake: hours | gold + silver: days | n/a |
| Venue-level questions | from the lake (or `iceberg()` from ClickHouse on demand) | in ClickHouse | in the lake |

¹ The trade and book row counts of 2026-08-26 (`make lake-verify`'s `raw == trades` and `raw == book`
lines, recorded in [plan 003](../plans/2026-08-26-v3-quant-research-platform/003-phase-d-lake-tier.md)), ClickHouse compression assumed ~10:1 for trades and ~7:1 for the
80-float book rows. ClickHouse gold size is not yet in a benchmark file; measure it with
`system.parts` and record it before quoting a ratio.

What decides it: **gold is the backtest surface by definition** (canonical symbol, one row per
trade, BBO at 1 s, cross-venue). Silver's job is provenance and venue nuance, it is read when
a result looks wrong, not in every backtest. Keeping it lake-only halves the ClickHouse
footprint and the rebuild time. If a backtest needs a silver-level field routinely, that is the
signal to promote the field into gold, not to copy silver into ClickHouse.

Serving-load isolation on this host: backtests run under a `quant` profile (readonly,
`max_memory_usage` ≈ 3 GiB, `max_threads` 2) so a six-month scan cannot evict the ingest.
One heavy backtest at a time is the honest capacity of a 4 CPU / 8 GiB ClickHouse; what
changes on a bigger box is in [scale-out-path.md](17-scale-out-path.md).

## Retention and the disk

"Indefinite" is a policy; the disk is a fact. This host has 961 GB, **79 % used on
2026-08-26** (`df -h /`). At 13.6 GB/day predicted
([capacity model § 4c](15-capacity-model.md#4c-per-lake-table-per-day)) and 9.8 GB/day
measured ([B4](../benchmarks/2026-08-27.md#b4)), the reusable space is about 60 days
([benchmarks § Disk](../benchmarks/2026-08-27.md#disk): 630 GB, most of it locked inside an
unshrinkable `Docker.raw`). Decided 2026-08-27: no second volume, this host is a
demonstration. Still open: a ClickHouse `system.parts` bytes gauge, not built. The lake side
had `k2_lake_disk_used_ratio`, blind on Docker Desktop, which retired with the `lake-metrics`
exporter ([capacity-model.md](15-capacity-model.md)).

**Revisit when** either gauge crosses 80 %, or the measured ClickHouse gold growth exceeds
1 GB/day for a week, then either the box grows or the hot window gets a TTL again, and the
ADR records which. Neither gauge runs: ClickHouse is paused, and the lake gauge retired with the
`lake-metrics` exporter and did not return with the products in phase 004, so the products' bytes on disk
are not exported. The disk the Docker volumes share is watched by `DockerDiskUsageHigh`, read from
Redpanda's own disk gauges ([failure-modes.md](16-failure-modes.md)).

## Raw pcap: the phase after E

For the regulatory/replay claim to hold *at the wire*, not only at the WebSocket frame: a
`dumpcap` sidecar per capture container writing pcapng with kernel timestamps, hourly ring
rotated into `raw.pcap`; the Rust capture exports its TLS key log behind an env flag, keys
encrypted at rest; and one script that decrypts a window, extracts the WS frames and diffs
them against the verbatim archive (the lake's raw table until it retired; in the target, the
product's landing). The demonstration is two numbers per frame, kernel receive time
and user-space receive time, and a zero-length diff. Designed in
[ADR-026](../adr/ADR-026-four-layer-lake-and-gold-served-from-clickhouse.md), built after it.

## What this is not

Not a trading path: public WebSocket feeds over the internet, one host, no HA. The layers
above are about **fidelity and reproducibility**, which is what quant research and
regulatory replay need; latency is measured and reported, never optimised for
([positioning.md](01-what-k2-is.md)).

## The security master

> **Retired, 2026-11-26.** The two dimensions below were dropped with the lake ingest; phase 004
> of the plan built the security master again as the `reference-data/security-master` product
> (2026-11-29, [chapter 23](23-crypto-as-products.md)).
>
> **Two of the four rows below landed on 2026-08-29 — [ADR-030](../adr/ADR-030-scd2-security-master.md).**
> The lake's `dim_instrument` and `dim_venue` (since retired) were Kimball type-2 dimensions: a stable
> deterministic `instrument_id` over `(exchange, canonical_symbol)`, one row per validity
> interval (`valid_from` / `valid_to` / `is_current`, open rows at the `9999-12-31` sentinel),
> `recorded_at` as an as-known-at stamp, `attr_hash` as the change predicate, and the
> venue-published attributes (`tick_size`, `qty_increment`, `price_precision`,
> `qty_precision`, `venue_status`) populated from the Kraken instrument bronze table for Kraken and
> left NULL for Binance and Coinbase, which publish them over REST that K2 does not capture.
> The trigger for the surrogate row fired retroactively: the Kraken `XBT`→`BTC` rename had
> already happened, in the file, on 2026-08-26. The asset dimension
> landed with the security-master product in phase 004 (`security_master.asset`, one row per canonical asset
> code with its kind); exposure families are still deferred on their original triggers. The reasoning is
> [`docs/research/2026-08-29-scd2-security-master.md`](../research/2026-08-29-scd2-security-master.md);
> the table below is left as written on 2026-08-27.

Decided 2026-08-27 with the maintainer. `config/instruments.yaml`, `(exchange, native)
→ canonical BASE/QUOTE`, materialised as `dim_instrument` / `dim_venue` until they retired, was
the security master v3 had, and `canonical_symbol` was the only cross-venue key silver and
gold carried. `BTC/USDT` and `BTC/USD` stay different instruments on purpose. What a full
security master adds, and the trigger that makes each worth building:

| Piece | Adds | Build when |
|---|---|---|
| stable surrogate `instrument_id` | identity that survives a venue rename (Kraken XBT→BTC), a delisting, symbol reuse | the first rename or delisting in the registry, or a fourth venue |
| `dim_asset` | asset codes with venue aliases and decimals | two venues disagree on an asset code the yaml cannot express |
| attributes with validity (SCD2, a dimension row per validity interval with valid-from/valid-to: tick, lot, precision, status, listed/delisted) | as-of joins for queue-position and fee features; the Kraken instrument bronze table held Kraken's until it retired | a gold product needs tick or lot size, or derivatives arrive (symbol ≠ instrument) |
| exposure families | "BTC spot against a USD-like quote" across venues, with the stablecoin basis explicit | the first cross-venue research notebook that wants it |

Rule kept from the start so none of this forces a rewrite: silver stays thin, the
native symbol and `canonical_symbol` (later `instrument_id`), nothing else joined in.
Attributes are dimensions joined at query time; an attribute change never rewrites a
10 M-row table.
