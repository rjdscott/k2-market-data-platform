# Architecture: the book

Numbered chapters, in reading order. Start at [00](00-start-here.md). Chapters 21 to 23, 25 and 26 describe
what runs today, product by product; 00 says how the rest relate to it. Number 24 is held for the
chapter the [plan to release](../plans/2026-11-26-unified-product-platform-to-release/001-widen-crypto.md)
names, today beside the target.

| # | Chapter | Read it for |
|---|---|---|
| 00 | [Start here](00-start-here.md) | how the book is organised, four reading paths |
| 01 | [What K2 is](01-what-k2-is.md) | purpose, non-goals, principles, what it is deliberately wrong for |
| 02 | [Market data concepts](02-market-data-concepts.md) | books, sequences, checksums, clocks, fixed point, symbols, candles, BBO, completeness |
| 03 | [Data engineering concepts](03-data-engineering-concepts.md) | exactly-once, idempotency, snapshots, layers, lineage, evolution, partitioning, compaction, audits |
| 04 | [System overview](04-system-overview.md) | the diagram, three invariants, the data path end to end |
| 05 | [Capture](05-capture.md) | one Rust process per venue: frame loop, sink, image |
| 06 | [Capture, venues](06-capture-venues.md) | Binance, Kraken, Coinbase dialects; sequencing, checksum, resync |
| 07 | [Wire contracts](07-wire-contracts.md) | topics, Avro records, keying, retention, registry |
| 08 | [Lake ingest](08-lake-ingest.md) | retired 2026-11-26: a stub pointing at the archived chapter in `legacy/v3-lake-ingest/` |
| 09 | [Lake layers](09-lake-layers.md) | retired 2026-11-26: a stub pointing at the archived chapter in `legacy/v3-lake-ingest/` |
| 10 | [ClickHouse gold](10-clickhouse-gold.md) | paused: dedup contract, candles on read, reload from the lake |
| 11 | [Observability](11-observability.md) | metrics, rules as code with runbooks and promtool tests, chaos with timed recovery |
| 12 | [Data strategy](12-data-strategy.md) | the v3 strategy, retired: why four layers; what ClickHouse keeps; retention vs disk |
| 13 | [Schema design](13-schema-design.md) | the retired lake layers' columns (record); the wire contracts (live) |
| 14 | [Partitioning strategy](14-partitioning-strategy.md) | Redpanda partitions (live); the retired lake and paused ClickHouse layouts (record) |
| 15 | [Capacity model](15-capacity-model.md) | predicted vs measured bytes/day, CPU, disk runway |
| 16 | [Failure modes](16-failure-modes.md) | FMEA with detection, blast radius, recovery, proof |
| 17 | [Scale-out path](17-scale-out-path.md) | HA, DR and cost on AWS at TB/PB, designed, not exercised |
| 18 | [Data mesh](18-data-mesh.md) | six domains, the 15 products of the live release and their contracts, what `k2gen` checks and writes |
| 19 | [Lakehouse and domain warehouses](19-lakehouse-and-domain-warehouses.md) | tables, catalog, warehouses; the producer lake, a mart warehouse per domain, who may write what |
| 20 | [The target: a data product platform](20-target-data-product-platform.md) | the TARGET decided on 2026-11-26, not what runs: ethos, twelve diagrams, worked examples, distance from today |
| 21 | [Releases and deploy](21-releases-and-deploy.md) | how documents become a running system: the tag's document set, checks, emitters, the sealed release and its run code, the pointers each service reads, the drain, verification, rollback, and the ECB product's path from file to reader |
| 22 | [Access and identity](22-access-and-identity.md) | who can see what and why it holds: passwords over TLS, default-deny rules, named policies, the reader view over the tested tag, the catalog fence, storage keys per engine, the REST API k2-api, the catalog site, known limits |
| 23 | [What runs, and crypto as products](23-crypto-as-products.md) | The five Kraken and derived products and how they chain, where each engine and key acts, what each reader role sees, `complete`, `partial` and `degraded`, holds |
| 25 | [Joins across domains](25-joins-across-domains.md) | `candles-eur` and `fx-crosses`, the two times a join to history is as of (`k2_as_of`), what a contract declares and k2gen checks, inheritance of access policy, what a reader sees, an absent input |
| 26 | [Metadata: usage, lineage, lifecycle and past days](26-metadata-usage-and-lineage.md) | who queried what (Trino's event listener, `governance.query-usage`) and the privacy note, lineage compiled per release and emitted per run (OpenLineage, `/v1/lineage`), retirement and state headers, retention as code, `as_of` by day slots, the REST cursor, the catalog site's search, key revocation, `make demo`, known limits |
| A1 | [Technology stack](A1-technology-stack.md) | versions and the ADR behind each |

Decisions live in [`../adr/`](../adr/README.md), and the labels and terms they use
are explained in the [ADR glossary](../adr/glossary.md); numbers in
[`../benchmarks/`](../benchmarks/README.md), procedures in
[`../runbooks/`](../runbooks/README.md).
