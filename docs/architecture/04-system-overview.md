# 04. System overview

> **You will learn** the whole system on one diagram, its three invariants, and the data path end to end.
> **Read this if** you need the shape before the detail.
> **Before this** chapter 01.

The target the platform is being rebuilt toward is in [chapter 20](20-target-data-product-platform.md); this chapter describes what runs today.

**What runs.** The live release is `v3.0.0-beta.4`: 15 data products in six domains, one Airflow DAG each,
compiled from their contracts into a sealed release ([chapter 21](21-releases-and-deploy.md)). Since phase 004
(2026-11-29) Kraken's trades land from Redpanda every five minutes and build into a security master, canonical
trades and candles ([chapter 23](23-crypto-as-products.md)); readers query by SQL through Trino and by REST through
k2-api, and find products on the catalog site ([chapter 22](22-access-and-identity.md)). ClickHouse is paused
([ADR-057](../adr/ADR-057-clickhouse-hot-tier-paused-during-platform-build.md)). The diagram and the data path below
are that system. History: the v3 lake ingest, one Spark job that read every topic into a raw, bronze, silver and
gold lake, retired on 2026-11-26 with its DAGs, tables, marts and notebooks
([ADR-056](../adr/ADR-056-unified-data-product-platform.md)); its code and chapters 08 and 09 are archived in
[`legacy/v3-lake-ingest/`](../../legacy/v3-lake-ingest/).

## Problem

A research platform for crypto market data has to do four things end to end, on one host, inside a
fixed budget (16 CPU / 40 GB when v3 was designed; 25 CPU / 48 GiB at the bootstrap peak since
[ADR-045](../adr/ADR-045-ceiling-25-cpu-48-gib.md)): receive every frame three public venues send and know when it did not; keep an
archive still trustworthy after the code that wrote it has been rewritten twice; derive research
products from it and recompute them on demand; and serve queries fast. The hard part is that the fast
tier and the durable tier want opposite things, and whichever is the record silently caps the other.

v1 was a complete Python lakehouse, Kafka and five always-on Spark Structured Streaming jobs into
Iceberg, and it worked at 35 to 40 CPU and 45 to 50 GB across 18 to 20 containers, more than 2x over
the mandate on both axes ([MIGRATION-JOURNEY.md](../MIGRATION-JOURNEY.md)). v2 was rebuilt greenfield
around Redpanda and a ClickHouse medallion, hit the budget, and made the serving database the record:
its Iceberg tier was a JDBC copy of ClickHouse and inherited that database's TTL, normalisation and
dropped columns. v3 inverts the ownership ([ADR-018](../adr/ADR-018-v3-lake-first-rust-capture.md)):
capture is Rust, the lake is the record, ClickHouse is derived and disposable.

Versions are the image tags in [`docker-compose.yml`](../../docker-compose.yml); decisions live in
[`../adr/`](../adr/README.md), numbers in [`../benchmarks/`](../benchmarks/README.md).

## System

```mermaid
flowchart TB
    VEN["Binance · Kraken · Coinbase<br/>public WebSocket"]
    PUB["Publishers over HTTPS<br/>ECB · Kraken AssetPairs · World Bank · SIX"]
    CAP["Capture · Rust k2-capture<br/>one container per venue"]
    RP[("Redpanda v25.3.4 + schema registry<br/>11 topics: 9 market, 2 governance")]
    subgraph RUN["Airflow 3 · one DAG per product · 15 in v3.0.0-beta.4"]
        CON["Connectors: kafka · public-api · https-file<br/>fetch one-shot on k2-egress, Spark load"]
        BR["Spark 3.5.9: landing, then bronze<br/>audited, then published"]
        DBT["dbt-runner one-shot: silver, gold<br/>tested, rolled back on failure"]
    end
    ICE[("Iceberg 1.8.1 · Lakekeeper v0.13.9 + MinIO<br/>warehouse k2 + one per domain")]
    TR["Trino 484 · HTTPS, password logins<br/>reader views over the tested tag"]
    API["k2-api · REST, catalog site, dbt docs<br/>127.0.0.1:8095"]
    RD["Readers"]
    CH["ClickHouse 24.3 LTS · gold<br/>paused behind profile hot-gold · ADR-057"]
    subgraph OBS["Observability"]
        PR["Prometheus v3.2<br/>static rules + per-product rules"]
        GR["Grafana 11.5 · dashboards"]
    end

    VEN --> CAP -->|"raw · trades"| RP
    CAP -.->|"book, paused · ADR-050"| RP
    TR -->|"completed-query events"| RP
    RUN -->|"OpenLineage via HTTP proxy"| RP
    RP -->|"raw.kraken, governance topics"| CON
    PUB --> CON --> BR -->|"landing, bronze"| ICE
    DBT -->|"SQL as the product's builder"| TR
    TR <-->|"reads tested tags, writes build catalogs"| ICE
    TR -->|"SQL as the caller"| API
    TR -->|"SQL"| RD
    API -->|"REST, catalog pages"| RD
    RP -.->|"paused"| CH
    CAP & RUN -.-> PR --> GR

    classDef ex fill:#e5e7eb,stroke:#4b5563,color:#1f2937
    classDef rs fill:#c7d2fe,stroke:#4338ca,color:#1f2937
    classDef rp fill:#fde68a,stroke:#b45309,color:#1f2937
    classDef ch fill:#f4f4f4,stroke:#777777,stroke-dasharray: 5 5,color:#1f2937
    classDef sp fill:#fed7aa,stroke:#c2410c,color:#1f2937
    classDef lk fill:#bae6fd,stroke:#0369a1,color:#1f2937
    classDef ob fill:#e9d5ff,stroke:#7e22ce,color:#1f2937
    class VEN,PUB,RD ex
    class CAP rs
    class RP rp
    class CH ch
    class CON,BR,DBT sp
    class ICE,TR,API lk
    class PR,GR ob
```

A product with a connector lands its source verbatim, a Kafka product's as a table in warehouse `k2`
and a file or API product's as objects in bucket `k2-landing`, and stages bronze in `k2` from that
landing, audited before it publishes; dbt builds its silver and gold through Trino in its data
domain's own Lakekeeper warehouse, generated from `contracts/domains.yaml`
([ADR-044](../adr/ADR-044-producer-lake-and-domain-mart-warehouses.md),
[chapter 19](19-lakehouse-and-domain-warehouses.md)). Trino ([ADR-035](../adr/ADR-035-trino-and-dbt-for-marts.md))
reads `k2` through a catalog that is read-only at the connector and writes only through each domain's
build catalog; readers see a dbt output only through a view over its tested tag
([ADR-061](../adr/ADR-061-readers-see-dbt-outputs-through-a-view-over-the-tested-tag.md)). Airflow 3 is the
one scheduler ([ADR-034](../adr/ADR-034-airflow-3-replaces-prefect.md)), one DAG per product of the deployed
release ([`docker/airflow/dags/factory.py`](../../docker/airflow/dags/factory.py)); the DAGs of the retired
ingest are archived with it, and the scheduler Airflow replaced is archived in [`legacy/prefect/`](../../legacy/prefect/README.md).

Three invariants hold the shape together:

1. **The lake is the record; everything else is derived.** A product with a connector lands its source
   verbatim first; a Kafka product's bronze is restaged from that landing, never expired, and every dbt
   output is built again from its inputs (`make rebuild`, [rebuild-a-product.md](../runbooks/rebuild-a-product.md);
   a file product's bronze not yet). Until the retirement the lake's raw table held that role for every
   venue ([ADR-018](../adr/ADR-018-v3-lake-first-rust-capture.md)).
2. **One wire format.** Avro with the registry, `int64` at 1e-8, `recv_ts_ns` in the body
   ([ADR-020](../adr/ADR-020-avro-fixed-point-contracts.md)). Downstream of capture, a venue's JSON is
   parsed only from a frame already landed verbatim, by the product that landed it (`kraken-trades`'
   silver, [chapter 23](23-crypto-as-products.md)).
3. **Correctness is measured, not asserted.** Sequence and checksum counters at capture, an audit of every
   bronze batch before it publishes, dbt tests that roll a failed build back, `make product-verify` and
   `make parity-ohlcv` on the live products, and chaos scripts with timed recovery run today
   ([chapter 16](16-failure-modes.md)). The nightly per-layer audits of the retired lake went with it, and
   `make lake-verify` prints a SKIP that points to `make product-verify`.

## The data path

One Kraken trade, from the venue's socket to a candle a reader can query. Until 2026-11-26 one Spark job
did steps 4 to 6 for every venue at once, raw to gold, and an hourly dbt DAG built the marts; that path is
archived in [`legacy/v3-lake-ingest/`](../../legacy/v3-lake-ingest/).

1. **The frame arrives.** `k2-capture` holds one WebSocket per venue carrying trades and L2 book
   together, and stamps `recv_ts_ns` as the first statement after the frame leaves the socket, before
   anything is parsed ([capture.md](05-capture.md)). The L2 book is paused on every venue while the
   platform is built, so today the socket carries trades only ([ADR-050](../adr/ADR-050-order-book-capture-paused-during-platform-build.md)).
2. **Continuity is checked in the venue's own terms.** Binance's `lastUpdateId`,
   Kraken's CRC32, Coinbase's connection-wide `sequence_num`; a broken signal drops that book and
   resubscribes rather than publishing a stale one ([capture-venues.md](06-capture-venues.md)). With the
   books paused, Binance's and Kraken's checks do not run; Coinbase's `sequence_num` still spans its
   trade and heartbeat frames, and a gap reconnects.
3. **Two records leave capture today,** Avro against the registry: the frame verbatim to `raw.<venue>`,
   keyed by the venue's native symbol, and the trade to `trades.<venue>` as fixed-point `int64` at 1e-8,
   keyed by canonical symbol. The third, the symbol's top-20 book at the next 1 Hz tick to `book.<venue>`,
   is paused ([wire-contracts.md](07-wire-contracts.md)).
4. **Every 5 minutes `kraken-trades` lands it.** Its `load`, in the Spark container, plans the next offset
   range per partition of `market.crypto.v3.raw.kraken` from its landing's newest connector snapshot and
   commits every record of it, byte for byte, with the end offsets in the same commit, made `main` only if
   `main` is unmoved, so a killed run resumes rather than duplicates
   ([ADR-063](../adr/ADR-063-kafka-product-landing-per-product-bronze-staged-by-offset.md)).
5. **Bronze is staged and audited before anyone reads it.** The same task stages bronze from the landing
   by offset and keeps the trade frames; `audit` checks accounting, parses and unique keys on an `audit`
   branch, and `publish` moves `main`. A batch that fails blocks bronze while the landing keeps committing
   ([kafka-batch-blocked.md](../runbooks/kafka-batch-blocked.md)).
6. **dbt makes it a trade, then a candle,** each product in its own DAG, through the wrapper in a
   dbt-runner one-shot as that product's builder
   ([ADR-062](../adr/ADR-062-dbt-builds-silver-and-gold-per-product-through-one-wrapper.md)): silver types
   each frame's trades, one row per trade and delivery, and resolves the symbol through the security master's
   `venue_symbol` valid at the trade's time; `canonical-trades` unions the venue ports, Kraken the only one;
   `candles` recomputes each touched bucket at 1m, 5m, 1h and 1d. Each build reads its input's tested
   snapshot, and a build whose tests fail is rolled back.
7. **ClickHouse is paused** ([ADR-057](../adr/ADR-057-clickhouse-hot-tier-paused-during-platform-build.md)).
   Until the pause its Kafka engines read the trade and book topics into its own `gold.trades` within
   seconds, earliest delivery winning, with candles computed on read ([clickhouse-gold.md](10-clickhouse-gold.md));
   nothing feeds it today.
8. **A reader gets the tested snapshot.** Trino serves each output through a view over its `audited` tag,
   by SQL and through k2-api's REST, each request run as its caller under the release's compiled
   default-deny rules ([chapter 22](22-access-and-identity.md)). No reader holds a grant on a
   Kraken-derived product until Kraken's terms of reuse are recorded ([chapter 23](23-crypto-as-products.md)).
9. **What runs is measured.** Capture and Airflow metrics feed the rules as code in
   `docker/prometheus/rules/` and the three alerts per product DAG each release compiles
   (`ProductRunFailed`, `ProductStale`, `ProductRunSlow`), every one carrying a runbook annotation; the chaos
   scripts in `scripts/chaos/` induce the capture faults on the live stack and the product faults, bar a deploy
   mid-run, on throwaway lakes ([observability.md](11-observability.md), [failure-modes.md](16-failure-modes.md)).

Research read the lake, not the database: the `notebooks/` uv project, where DuckDB queried the
Parquet under MinIO directly over gold for research and silver for forensics, is archived in
`legacy/v3-lake-ingest/notebooks/`, and its gate prints that no notebook ships today.

## Decisions that shaped it

| ADR | Decision | Why |
|---|---|---|
| [018](../adr/ADR-018-v3-lake-first-rust-capture.md) | Lake is the system of record; everything else derived | v2's lake was a JDBC copy of the serving DB, it inherited its TTL, normalisation and dropped columns |
| [019](../adr/ADR-019-rust-capture-tier.md) | Rust capture replaces three JVM handlers | One connection per venue carrying trades *and* book; `recv_ts` before parse; retired on a measured parity gate |
| [020](../adr/ADR-020-avro-fixed-point-contracts.md) | Avro + registry, `int64` @1e-8, `BACKWARD_TRANSITIVE` | v2 stored prices as strings and its registry proved nothing |
| [022](../adr/ADR-022-exactly-once-via-snapshot-offsets.md) | Kafka offsets committed inside the Iceberg snapshot | One atomic commit replaces a watermark table and its failure modes |
| [026](../adr/ADR-026-four-layer-lake-and-gold-served-from-clickhouse.md) | raw / bronze-per-venue / silver-per-venue / gold-canonical; ClickHouse serves gold with no TTL | Typed venue fields survive; OHLCV on read fixes v2's `SummingMergeTree` candles resolving open/close arbitrarily |
| [027](../adr/ADR-027-book-snapshot-and-sequencing.md) | Top-20 snapshots at 1 Hz; per-venue sequencing and resync policy | Raw holds the deltas; the product is what research joins against |
| [008](../adr/ADR-008-eliminate-prefect-orchestration.md) | Remove the orchestrator, **reversed**, then replaced by Airflow ([034](../adr/ADR-034-airflow-3-replaces-prefect.md)) | Wrong call, kept on the record with its Outcome |
| [034](../adr/ADR-034-airflow-3-replaces-prefect.md) | Airflow 3 becomes the scheduler | One scheduler for the Spark jobs and the dbt marts; the one before it archived in [`legacy/prefect/`](../../legacy/prefect/README.md) |
| [035](../adr/ADR-035-trino-and-dbt-for-marts.md) | Trino serves SQL; dbt on Trino builds the marts; Spark keeps every job that writes the lake | Consumer marts need a shared engine outside the ingest's container |
| [044](../adr/ADR-044-producer-lake-and-domain-mart-warehouses.md) | One producer lake, read-only to Trino; one mart warehouse and writer per domain | The lake can lose data for good, a mart can always be rebuilt, and every product has an owner |
| [056](../adr/ADR-056-unified-data-product-platform.md) | One data product platform: a product defined once in its contracts, one DAG, connector, landing and namespace each | The v3 ingest ran every venue and layer in one job, so one fault stopped them all and a new source meant new pipeline code |
| [063](../adr/ADR-063-kafka-product-landing-per-product-bronze-staged-by-offset.md) | A Kafka product lands its topic verbatim with its offsets, then stages bronze by offset, audited before publish | ADR-022's exactly-once per product, with bronze rebuildable from the landing |

## Resource footprint

The long-running services, the one-shot init containers and their limits are what
`python3 scripts/check-budget.py` prints; the per-service table and the command that produces it are in
[operations/docker-resources.md](../operations/docker-resources.md). Budget and reasoning per limit:
[ADR-010](../adr/ADR-010-resource-budget.md).

## Not built

No replication or failover; no paging, alerts go to one Slack channel; no load test above 1×. One venue in
the lake: Binance and Coinbase are captured to Redpanda and read by no product. No reader grant on a
Kraken-derived product until Kraken's terms of reuse are recorded ([chapter 23](23-crypto-as-products.md)).
Designed and deferred: pcap sidecar with kernel timestamps
([ADR-026](../adr/ADR-026-four-layer-lake-and-gold-served-from-clickhouse.md), `raw.pcap`,
deferred); the other venues in the security master and `canonical-trades`, every timeframe and the event
bars ([plan to release, widen crypto](../plans/2026-11-26-unified-product-platform-to-release/001-widen-crypto.md)).
The cloud mapping in [scale-out-path.md](17-scale-out-path.md) is designed, not exercised.

## Key points

- One ownership decision sets the shape: the lake holds the record, every other tier is a cache that
  can be dropped and recomputed, and none can quietly become authoritative.
- A trade is written verbatim before it is understood, then understood in steps, each layer derived
  only from the one above it and rebuildable on demand: the retired ingest did it for every venue in
  one job, and since phase 004 each product does it for itself.
- Position and data commit in one snapshot, so exactly-once is a property of the storage format, not
  of a checkpoint store somebody has to operate. ClickHouse buys freshness, not truth.

## Further reading

| Page | What it holds |
|---|---|
| [21-releases-and-deploy.md](21-releases-and-deploy.md) | how contracts become a sealed release, deployed by pointer and rolled back |
| [22-access-and-identity.md](22-access-and-identity.md) | logins, default-deny rules, reader views, storage keys, k2-api and the catalog site |
| [23-crypto-as-products.md](23-crypto-as-products.md) | the Kraken chain as products: tables, schedules, engines and keys, states, holds |
| [12-data-strategy.md](12-data-strategy.md) | why four layers, what ClickHouse holds and for how long, retention vs disk |
| [13-schema-design.md](13-schema-design.md) | every column in every layer and the wire contracts |
| [14-partitioning-strategy.md](14-partitioning-strategy.md) | partition specs, sort orders, file sizes, ClickHouse keys |
| [15-capacity-model.md](15-capacity-model.md) | predicted vs measured bytes/day, CPU, disk runway |
| [16-failure-modes.md](16-failure-modes.md) | FMEA: detection, blast radius, recovery, proof per failure |
| [17-scale-out-path.md](17-scale-out-path.md) | the AWS mapping at TB/PB scale, designed, not exercised |
| [A1-technology-stack.md](A1-technology-stack.md) | every version and the ADR behind each |
