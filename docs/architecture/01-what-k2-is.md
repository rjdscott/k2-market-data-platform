# 01. What K2 is, and what it is not

> **You will learn** what the platform is for, what it deliberately is not, and the six rules the design is held to.
> **Read this if** you read nothing else; everyone, first.
> **Before this** nothing.

**What runs.** The live release is `v3.0.0-beta.4`, the demo point of the
[platform plan](../plans/2026-11-26-unified-product-platform/README.md) ([ADR-056](../adr/ADR-056-unified-data-product-platform.md)):
15 data products in six domains, one Airflow DAG each. Since phase 004 (2026-11-29) live crypto data reaches the
lake again as products: Kraken's trades land from Redpanda every five minutes, its listing from the venue's public
API, and a security master, canonical trades and candles build from them ([chapter 23](23-crypto-as-products.md)).
Readers query by SQL through Trino and by REST through k2-api, and find products on the catalog site
([chapter 22](22-access-and-identity.md)). ClickHouse is paused
([ADR-057](../adr/ADR-057-clickhouse-hot-tier-paused-during-platform-build.md)). [Chapter 20](20-target-data-product-platform.md)
is the target. History: the v3 lake ingest, which built a raw, bronze, silver and gold lake for every venue in one
job, retired on 2026-11-26 and is archived in [`legacy/v3-lake-ingest/`](../../legacy/v3-lake-ingest/); where this
chapter says what that pipeline held, it says so.

## What it is

K2 is a market data platform for quantitative research, being rebuilt into a data product
platform. It takes live trades from three crypto exchanges over public WebSocket feeds and
publishes every frame, verbatim and decoded, to Redpanda. Products land from there and from
public files and APIs into an Iceberg lake, are built into silver and gold by dbt through
Trino, and are read by SQL and REST; Airflow 3 schedules them. Kraken is the only venue in the
lake so far. Until the retirement above, a Spark batch ingest archived every frame of every
venue to the lake and derived typed and canonical layers from that archive, and ClickHouse
served the canonical layer for dashboards and fast queries. It runs on one host inside a declared ceiling of
25 CPU / 48 GiB at the bootstrap peak ([ADR-045](../adr/ADR-045-ceiling-25-cpu-48-gib.md));
the services and their limits are what `scripts/check-budget.py` prints, per service in
[docker-resources.md](../operations/docker-resources.md). While the platform is built, the
order books are paused on every venue and K2 captures trades only
([ADR-050](../adr/ADR-050-order-book-capture-paused-during-platform-build.md)).

Three properties define it, and the rest of the book is their consequences:

1. **The lake is the record.** In the retired ingest the raw table held every byte
   received and was never expired; bronze, silver, gold and ClickHouse were functions of it
   and could be rebuilt ([09](09-lake-layers.md), [ADR-018](../adr/ADR-018-v3-lake-first-rust-capture.md)).
   The products keep the rule: a Kafka product's landing holds every record it read, byte for
   byte, and is never expired, and `make rebuild` builds the product again from it ([23](23-crypto-as-products.md)).
2. **Correctness is proven, not asserted.** Sequence and checksum checks at capture, an audit
   of every bronze batch before it publishes, dbt tests that roll a failed build back,
   `make product-verify` and `make parity-ohlcv` on the live products, and chaos scripts with
   measured recovery run today; the nightly per-layer audits retired with the ingest, and
   `make lake-verify` prints a SKIP that points to `make product-verify` ([11](11-observability.md), [16](16-failure-modes.md)).
3. **Every number has a provenance.** Anything quoted in these pages cites the benchmark
   file and the command that produced it ([benchmarks](../benchmarks/README.md)).

## What it is not

The four below are the ones that change how you read the rest of the book. The full list —
twelve non-goals, each with its cost, a revisit trigger and the nearest thing K2 does offer —
is [ADR-028](../adr/ADR-028-non-goals-and-honest-limits.md).

- **Not a trading path.** Feeds are public and cross the internet; measured venue-to-receive
  latency is 42 ms p50 / 207 ms p99 on Binance and higher elsewhere
  ([benchmarks](../benchmarks/2026-08-27.md#latency--exchange-timestamp--k2-receive)).
  Nothing here is sub-millisecond, colocated, or deterministic enough to trade on.
- **Not highly available.** One broker, one Spark, one host. Recovery is a
  container restart, measured in tens of seconds by chaos scripts
  ([16](16-failure-modes.md)); nothing survives a dead disk.
- **Not full depth, not L3, not multi-asset.** Trades, and top-20 L2 at 1 Hz when book
  capture resumes, crypto only; no equities or futures path is designed.
- **Not a query service.** Reads are SQL through Trino and REST through k2-api, both read-only
  over each product's tested snapshot, each request run on Trino as its caller
  ([22](22-access-and-identity.md)). There is no load test above 1x.

## Where it sits

| Tier | Owns | Freshness | Rebuildable from |
|---|---|---|---|
| Capture (Rust, one process per venue) | receiving, stamping, publishing | live | the venue only |
| Redpanda | 48 h raw buffer, 7 d derived | live | the venue only |
| Iceberg lake | 15 products: each connector's landing and bronze, dbt's silver and gold ([23](23-crypto-as-products.md)) | Kraken trades and candles every 5 min; listings and security master hourly; governance hourly (the access canary every 10 min); file and API products daily or weekly | a Kafka product's bronze from its landing, every dbt output from its inputs (`make rebuild`); a landing from its source only |
| Trino and k2-api | SQL and REST over each output's tested snapshot ([22](22-access-and-identity.md)) | the newest tested build | n/a, they hold no data |
| ClickHouse `gold` | paused ([ADR-057](../adr/ADR-057-clickhouse-hot-tier-paused-during-platform-build.md)) | n/a | n/a while paused |
| Notebooks (DuckDB) | archived in `legacy/v3-lake-ingest/notebooks/` | n/a | n/a |

Until the retirement, two consumers read every topic: ClickHouse for the head, the lake
for the record, and the lake won any disagreement ([10](10-clickhouse-gold.md)). Today one
product reads one market topic: `kraken-trades` reads `market.crypto.v3.raw.kraken`, and the
other eight market topics have no reader until the plan widens crypto. No reader holds a
grant on a Kraken-derived product until Kraken's terms of reuse are recorded ([23](23-crypto-as-products.md)).

## Fits and does not fit

**Fits**, today for Kraken's trades and candles, and for every venue and the 1 Hz top-20 book
as the plan widens crypto. Intraday and historical research over every trade and a 1 Hz top-20 book,
cross-venue comparison on one `canonical_symbol`, live dashboards on candles computed on
read, and learning a lakehouse end to end: exactly-once ingest, medallion layers, table
maintenance, audits, all small enough to read.

**Does not fit.** Order execution or market making; real-time risk; anything needing
replication or failover; venues or asset classes beyond the three configured.

## Principles

Each rule names where it is enforced; a rule with no enforcement is a slogan.

1. **The budget is a constraint, not a goal.** Every service declares CPU and memory
   limits; CI fails if one is missing. Enforced by `.github/workflows/ci.yml` (compose job)
   and [ADR-010](../adr/ADR-010-resource-budget.md).
2. **Idempotency over coordination.** Retries, replays and reloads must be free. Enforced by
   offsets committed inside the Iceberg snapshot: since phase 004 a Kafka product's landing
   commits its end offsets with its records ([23](23-crypto-as-products.md)), as the retired
   ingest did ([08](08-lake-ingest.md)); and by `ReplacingMergeTree` keys in ClickHouse
   ([10](10-clickhouse-gold.md), paused).
3. **Raw survives normalisation.** Nothing decodes before it is archived. Enforced by
   `RawMessage` produced first for every frame ([05](05-capture.md)) and, since phase 004, by a
   Kafka product's landing, every record byte for byte and never expired ([23](23-crypto-as-products.md));
   the lake's raw table, with no expiry, retired with the ingest ([09](09-lake-layers.md)).
4. **Isolate at the blast radius.** One capture process per venue; a venue outage takes one
   container. Enforced by the compose topology and `scripts/chaos/capture-kill.sh`
   (`CaptureDown` fired at 119 s under a 150 s kill, `scripts/chaos/results/2026-08-26.tsv`).
5. **Use what is running before adding something.** ClickHouse consumed the topics itself until its pause;
   Spark is batch only; Airflow is the one scheduler. Enforced by
   [ADR-004](../adr/ADR-004-eliminate-spark-streaming.md) and
   [ADR-008](../adr/ADR-008-eliminate-prefect-orchestration.md), whose `## Outcome`
   records the reversal on the record.
6. **Instrument it, then say what is not instrumented.** Alert rules as code in
   `docker/prometheus/rules/` and three alerts per product DAG compiled into each release,
   chaos results as files, and a stated list of gaps: alerts
   reach one Slack channel and page nobody, every rule carries a runbook annotation (gate (d2) of `scripts/check-docs.sh`),
   and not every rule has a unit test ([11](11-observability.md)).

**Applied to a new component.** Declare its limits; make its writes idempotent; keep its
input verbatim somewhere rebuildable; give it its own container; ask whether something
already running can do the job; export a staleness timestamp and write the alert and its
runbook in the same PR.

## Key points

- A research platform on public feeds: complete, provable, reproducible; not fast enough
  to trade on and not built to stay up through hardware loss.
- The lake is the record; ClickHouse, the products' derived tables and the notebooks are
  disposable. While the platform is rebuilt the lake holds Kraken alone of the three venues,
  ClickHouse is paused and the notebooks are archived.
- 25 CPU and 48 GiB at the bootstrap peak are a stated constraint, and CI enforces the
  declaration.
- Every principle names the file, test or alert that holds it; every number names its
  benchmark.
