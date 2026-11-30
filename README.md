<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/banner-dark.svg">
    <img alt="K2 Market Data Platform: Rust capture, Redpanda, Iceberg lakehouse, Trino SQL" src="docs/assets/banner-light.svg" width="100%">
  </picture>
</p>

# K2 Market Data Platform

A market data platform for quantitative research. Three crypto exchanges are captured
verbatim over public WebSocket feeds into Redpanda. The Iceberg lakehouse (Lakekeeper, MinIO,
Spark, Airflow, with Trino for SQL over it) is filled by products, live as the release candidate
`v3.0.0-alpha.8-rc.3` of the plan below: Kraken's trades land from Redpanda every five minutes into
`kraken-trades`, beside Kraken's instrument list, a security master, and `canonical-trades`, `candles`
and euro-valued `candles-eur` derived from them; Binance and Coinbase reach Redpanda only. ISO 4217
currencies, TARGET calendars, the ECB's daily euro reference rates and their `fx-crosses` run beside
them, and the platform records its own use: who queried which product, and what each run read and
wrote. Each product is landed, audited, built by dbt, listed in a searchable catalog site with its
lineage and served through SQL and a read-only REST API to the principals granted it (none yet on
Kraken's: their grants are empty until the venue's terms are recorded). The ClickHouse hot tier is paused while the
platform is built ([ADR-057](./docs/adr/ADR-057-clickhouse-hot-tier-paused-during-platform-build.md)).
One host, inside a 25 CPU / 48 GiB ceiling. Not a trading path.

[![CI](https://github.com/rjdscott/k2-market-data-platform/actions/workflows/ci.yml/badge.svg)](https://github.com/rjdscott/k2-market-data-platform/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](./LICENSE)
[![Rust](https://img.shields.io/badge/rust-1.98-orange.svg)](https://www.rust-lang.org/)
[![ClickHouse](https://img.shields.io/badge/clickhouse-24.3_LTS-yellow.svg)](https://clickhouse.com/)

## What this is, and data terms

K2 is a platform you run on your own machine for research and quant workflows. It is a
reference implementation, not a hosted service. It is not a market data distribution
service and not for production trading, and it is not affiliated with or endorsed by
Binance, Kraken, Coinbase, any other venue, or the European Central Bank.

The repository ships code and contracts; every venue-format fixture in it is synthetic
([`NOTICE`](./NOTICE)). Market data is fetched by your own stack from public endpoints,
stays on your machine, and is subject to each provider's terms:
[Binance](https://www.binance.com/en/terms), [Kraken](https://www.kraken.com/legal),
[Coinbase](https://www.coinbase.com/legal/user_agreement). Complying with them is your
responsibility.

The one named exception is pictures. Images under `docs/images/` are screenshots of a live
run (`make screenshots` takes the current set): they show venue-derived figures as they stood
at the moment of capture, are for illustration only, and are not a data set
([`NOTICE`](./NOTICE), "Screenshots").

## Where this is going

K2 is being rebuilt from one crypto pipeline into a **domain-agnostic data product platform**:
any dataset is defined once in a contract, brought in by its own connector, stored in layers,
listed in one catalog, and served through one SQL endpoint and a REST API under the same
permissions. Market data is the first tenant; the value is in joining products across domains.

| Read | For |
|---|---|
| [Chapter 20, the target platform](docs/architecture/20-target-data-product-platform.md) | The design, its ethos and twelve diagrams |
| [ADR-056](docs/adr/ADR-056-unified-data-product-platform.md) | The decision, its alternatives and its costs |
| [The plan to the demo tag](docs/plans/2026-11-26-unified-product-platform/README.md) and [to release](docs/plans/2026-11-26-unified-product-platform-to-release/README.md) | The phases, each with an exit a command proves |
| [The research note](docs/research/2026-11-26-unified-platform-architecture.md) | How the design was chosen: three competing designs, a judge, adversarial reviews, spikes |

Everything below this section, and chapters 04 to 19 of the architecture book, describe **what
runs today**. Each phase of the plan updates them in the pull request that makes a change real.

## Overview

| Property | How |
|---|---|
| Complete | One Rust process per venue holds a single socket carrying trades and L2 book, stamps `recv_ts_ns` before parsing, verifies Kraken's CRC32 on every update, tracks each venue's sequence numbers, and publishes every frame verbatim. The L2 book is paused on every venue while the platform is built, by a per-venue switch ([ADR-050](./docs/adr/ADR-050-order-book-capture-paused-during-platform-build.md)). |
| Retained | Redpanda keeps the raw topics for 48 hours or 2 GiB per partition, and trades and book for 7 days. `kraken-trades` lands every record of Kraken's raw topic into a landing that is never expired ([ADR-063](./docs/adr/ADR-063-kafka-product-landing-per-product-bronze-staged-by-offset.md)); its first run started at the log start, and nothing older is recovered. Binance's and Coinbase's frames are kept by Redpanda alone. The old lake ingest, its four layers and its dbt marts are archived in [`legacy/v3-lake-ingest/`](./legacy/v3-lake-ingest/), and their tables were dropped after a verified copy (`make drop`). |
| Disposable serving | ClickHouse `gold` is paused behind the compose profile `hot-gold` while the platform is built, its DDL still tested by `make test-clickhouse` ([ADR-057](./docs/adr/ADR-057-clickhouse-hot-tier-paused-during-platform-build.md)). Dedup is a `ReplacingMergeTree` key; candles are computed on read, so a replay cannot corrupt one. |
| Products | Each product is defined once in its contract under [`contracts/`](./contracts/) and compiled into a sealed release. One Airflow DAG runs each product; a file product's fetch runs in a one-shot that holds no key and downloads only from its listed hosts, then runs the product's parser, which can reach the internet but no network of the stack ([SECURITY.md](./SECURITY.md)); Spark lands the bytes unchanged, audits the batch and only then publishes bronze, a failed batch holding back the next; a Kafka product lands every record of its offset range in one commit, with the offsets inside the snapshot, then stages bronze from that landing by offset ([ADR-063](./docs/adr/ADR-063-kafka-product-landing-per-product-bronze-staged-by-offset.md)); dbt builds silver and gold with tests that roll a failed build back, and readers see only tested rows, through Trino or k2-api. Today: `market-capture.kraken-trades`, `market-capture.kraken-instruments`, `reference-data.security-master`, `market-analytics.canonical-trades`, `market-analytics.candles` (1m, 5m, 1h, 1d), `reference-data.currency-master`, `reference-data.calendars`, `fx-reference.ecb-fx-rates`, `fx-reference.fx-crosses`, `market-analytics.candles-eur`, `governance.quality-results`, and since phase 006 `governance.query-usage` (Trino's completed queries, from its event listener, [ADR-064](./docs/adr/ADR-064-query-usage-from-trinos-own-event-listener.md)) and `governance.lineage-events` (the run path's OpenLineage events, [ADR-065](./docs/adr/ADR-065-lineage-events-from-the-run-path-posted-after-each-run.md)). Each table's snapshot history is kept for the days its contract declares ([ADR-067](./docs/adr/ADR-067-retention-declared-per-table-and-applied-per-product.md)). |
| Proven | 16 alert rules as code, and three per product DAG compiled into each release, routed by Alertmanager to Slack; chaos scripts with measured recovery, the Kafka products' own on throwaway lakes; `make product-verify`, which accounts for every offset of a Kafka product from its landing to bronze; a fresh-clone release check before every tag. Every gate that read the old lake tables prints a `SKIP` line. |

[![K2 Pipeline Overview on a live run: every scrape target up, trade records per venue, Redpanda throughput, and the pipeline's CPU and memory](docs/images/dashboards/01-pipeline-overview.png)](docs/operations/dashboards.md)

The pipeline overview on a live run; its figures are venue-derived and for illustration only.
Every other screen, in the order the data moves through them, with what to read from each and
the runbook it leads to: [dashboards and consoles](docs/operations/dashboards.md).

## Architecture

```mermaid
flowchart TB
  E["Exchanges · Binance · Kraken · Coinbase<br/>public WebSocket · 34 instruments"]:::ex
  F["k2-capture ×3 · Rust<br/>trades + L2 book on one socket<br/>L2 paused: ADR-050"]:::rs
  R[("Redpanda 25.3 · Avro + schema registry<br/>raw · trades · book per venue<br/>raw kept 48 h")]:::rp
  C["ClickHouse 24.3 · gold<br/>paused behind profile hot-gold<br/>ADR-057"]:::ch
  P["Published files and APIs · ECB, ISO 4217<br/>Kraken AssetPairs · fetch one-shot on k2-egress"]:::ex
  subgraph L["Iceberg lakehouse · Lakekeeper + MinIO · Kraken trades since phase 004"]
    direction TB
    S["Airflow 3 · Spark 3.5 · dbt<br/>one DAG per product"]:::sp
    T["Trino 484 · SQL over the lake, read-only<br/>one warehouse per domain"]:::nb
  end
  A["k2-api · read-only REST<br/>catalog site · dbt docs"]:::nb
  O["Prometheus · 16 rules<br/>Alertmanager to Slack<br/>Grafana · 4 dashboards"]:::ob

  E --> F --> R
  R -.->|Kafka engine, paused| C
  R -->|raw.kraken, every 5 min| S
  P --> S --> T --> A
  F -.-> O

  classDef ex fill:#e5e7eb,stroke:#374151,color:#111827
  classDef rs fill:#c7d2fe,stroke:#4338ca,color:#111827
  classDef rp fill:#fecaca,stroke:#b91c1c,color:#111827
  classDef sp fill:#fed7aa,stroke:#c2410c,color:#111827
  classDef ch fill:#fde68a,stroke:#b45309,color:#111827
  classDef nb fill:#ddd6fe,stroke:#6d28d9,color:#111827
  classDef ob fill:#f3f4f6,stroke:#6b7280,color:#111827
```

19 long-running services and 4 one-shot init containers, 15.80 CPU / 28.000 GiB of declared
limits at steady state and 17.30 CPU / 29.625 GiB at the bootstrap peak, under a 25 CPU / 48 GiB
ceiling (`python3 scripts/check-budget.py`; the run path's fetch, dbt and tools one-shots sit
behind profiles, and its `bootstrap build` line, both dbt slots beside that peak, is 18.30 /
31.125; [ADR-045](./docs/adr/ADR-045-ceiling-25-cpu-48-gib.md); [how the numbers are produced](./docs/operations/docker-resources.md#how-these-numbers-are-produced)).
The scheduler Airflow replaced is archived in [`legacy/prefect/`](./legacy/prefect/README.md), with no rollback path in the compose file.

**Read the book.** [`docs/architecture/`](./docs/architecture/README.md) is written as numbered
chapters: what the platform is and is not, the market data and data engineering concepts it
rests on, then one chapter per component with the problem, the options, the decision, how it
works, and the practices that enforce it.

## Key decisions

| ADR | Decision | Why |
|---|---|---|
| [018](./docs/adr/ADR-018-v3-lake-first-rust-capture.md) | The lake is the system of record; everything else is derived | v2's lake was a JDBC copy of the serving database and inherited its TTL and dropped columns |
| [019](./docs/adr/ADR-019-rust-capture-tier.md) | One Rust process per venue replaces three JVM handlers | Trades and book on one connection, `recv_ts` before parse, retired on a measured parity gate |
| [020](./docs/adr/ADR-020-avro-fixed-point-contracts.md) | Avro with registry, `int64` at 1e-8, `BACKWARD_TRANSITIVE` | v2 stored prices as strings and never read its own Avro topic |
| [022](./docs/adr/ADR-022-exactly-once-via-snapshot-offsets.md) | Kafka offsets committed inside the Iceberg snapshot | One atomic commit replaces a watermark table and its failure modes |
| [026](./docs/adr/ADR-026-four-layer-lake-and-gold-served-from-clickhouse.md) | Four lake layers; ClickHouse serves gold with no TTL | Venue fields survive to silver; candles on read fix v2's per-block open/close bug |
| [027](./docs/adr/ADR-027-book-snapshot-and-sequencing.md) | Top-20 snapshots at 1 Hz; per-venue sequencing and resync | Raw keeps the deltas; the product is what research joins against |
| [008](./docs/adr/ADR-008-eliminate-prefect-orchestration.md) | Remove the orchestrator: reversed | A wrong call kept on the record with its outcome |

Every ADR: [`docs/adr/`](./docs/adr/README.md).

## Measured

From [`docs/benchmarks/2026-08-27.md`](./docs/benchmarks/2026-08-27.md), a 6.5 h capture
window; every row there carries the command that produced it. Counts of captured data stay
in that dated snapshot and are not repeated here (NOTICE).

| | Binance | Kraken | Coinbase |
|---|---:|---:|---:|
| Exchange to receive, p50 / p99 (ms) | 42 / 207 | 177 / 459 | 184 / see note |
| Sequence gaps | 0 | 0 | 0 |
| Checksum failures | n/a | 0, every book frame verified | n/a |
| Produce errors | 0 | 0 | 0 |

Coinbase's p99 was the venue's on-subscribe trade snapshot, not transit; the capture now
excludes it from the histogram.

| Operation | Result |
|---|---|
| Lake bronze rebuild from raw | the whole archive, 3,326,927,766 B of raw frames into six tables, in 520 s |
| Per-venue bronze vs raw archive | 0.59× |
| Lake growth | about 9.8 GB/day |
| ClickHouse pull of gold trades from the lake | the whole lake table in 4.4 s |
| Chaos: lake ingest killed / MinIO stopped / Lakekeeper stopped | 42 s / 38 s / 37 s |
| Chaos: ClickHouse stopped 150 s | alert at 160 s, healthy 7 s after restart |
| Chaos: corrupt feed record | isolated in 4 s |

The lake and ClickHouse rows measured tiers that are now retired or paused; they stay as
measured on that date. Detail per failure: [failure modes](./docs/architecture/16-failure-modes.md).

## Quick start

Requires a Docker engine with at least 30 GiB of memory so every declared limit is honoured,
the 29.625 GiB bootstrap peak included ([setup](./docs/development/setup.md)); measured usage is
far lower. On Docker Desktop the VM grows to its whole memory setting, so the host needs more
RAM than that setting plus everything else it runs
([sizing](./docs/runbooks/docker-vm-oom-kill.md#2-size-the-vm-so-the-host-keeps-enough-memory)).

Two lines of `.env` are host-specific:
`K2_CAPTURE_CPUSET` and `K2_HEAVY_CPUSET` ship empty (no CPU pinning, starts anywhere) —
uncomment the 15-core layout in `.env.example` only on a host that has those cores, or five
containers (six with `hot-gold`) fail at start with `invalid argument`. `K2_AIRFLOW_PORT` (default 8090, loopback
only) is Airflow's host port, and it moves the UI's own base URL with it; `K2_DOCKER_GID` is
the group that owns the Docker socket, 0 on Docker Desktop.

```bash
git clone https://github.com/rjdscott/k2-market-data-platform.git && cd k2-market-data-platform
cp .env.example .env            # set every change-me value: openssl rand -hex 24 each;
                                # LAKEKEEPER_ENCRYPTION_KEY: openssl rand -base64 32
```

A bare `docker compose up` (or `make up`) no longer brings the stack up: Trino reads its etc
and rules only from a deployed release ([ADR-058](./docs/adr/ADR-058-deploy-sealed-releases-by-pointer-swap.md)).
The first start needs `.env` with `K2_HOME` and `K2_COMPOSE_PROJECT`, then `make engine-keys`
(each engine's own MinIO key, written into `.env`), `make tls`, each service's password
(`make password PRINCIPAL=<id> TO_FILE=1`),
`make release TAG=<annotated tag>` and `make deploy RELEASE=<id>`, in the order
[first cutover to releases](./docs/runbooks/first-cutover-to-releases.md) and
[deploy a release](./docs/runbooks/deploy-a-release.md) give.
<!-- VERIFY: that order brings a fresh clone up from nothing (run so far only as a cutover on the rehearsal) -->
Then `make health` checks every service and a message on every venue in the last 2 minutes,
and `docker exec k2-redpanda rpk topic consume market.crypto.v3.trades.binance --num 1` reads one.

Step by step, with a command that fills every secret: the
[operator guide](./docs/operations/README.md), which also covers health, the consoles,
stopping, restarting one service and rolling out a change. The measured timeline of a fresh
install: [fresh install](./docs/runbooks/fresh-install.md).

The old data catalog, notebooks and labs are archived in
[`legacy/v3-lake-ingest/`](./legacy/v3-lake-ingest/); the new catalog is k2-api's catalog site. The
new labs are the [dbt labs](./docs/development/dbt-labs/README.md): on the ECB products a source and
a model, an incremental merge with a unit test, a failing test that rolls back; on Kraken's,
`UNNEST WITH ORDINALITY` with window flags, and type-2 history from listings; and point-in-time
joins across three domains, on `candles-eur`.

Grafana is on http://localhost:3000, Airflow on http://localhost:8090 and Trino on
https://localhost:8443, by password only ([ADR-060](./docs/adr/ADR-060-trino-logins-by-password-over-tls-under-a-local-ca.md)).
k2-api is on http://127.0.0.1:8095: the catalog site at `/catalog/` (its search page at
`/catalog/search.html`), the dbt docs at `/dbt-docs/`, a product's lineage at `/v1/lineage/<product>`,
and a product's rows at `/v1/data/...` with an API key, paged by a cursor and, for the last seven days,
`as_of=<day>` ([chapter 26](./docs/architecture/26-metadata-usage-and-lineage.md)). `make demo` runs the
four demo moments on the live release ([runbook](./docs/runbooks/run-the-demo-and-reset-it.md)). Every console, its
URL, what it is for and which `.env` variable holds its login is one table:
[consoles and endpoints](./docs/operations/README.md#4-consoles-and-endpoints).
Every port listens on `127.0.0.1` only, which keeps other machines out but not other users
of the host; reach a console from elsewhere through an SSH tunnel, never an open port.
[SECURITY.md](./SECURITY.md) says what is and is not protected.

## Tests and CI

Counted 2026-11-24, the Rust row again on 2026-11-26, by the command in each row's footnote, not
by hand (on 2026-09-03 a hand-kept version of this table read 60 / 229 / 9 against a reality
of 68 / 287 / 10). A gate that read the old lake tables prints `SKIP` and the phase that restores it.

| Suite | Run |
|---|---|
| Rust capture: 79 tests [^rust], 63 unit, 4 on the book switch and 12 replay over synthetic sessions; `make record-fixtures` replays real ones locally | `make test-rust` |
| Python: tests [^py] over contracts, wire format, offsets, decoders, the gates themselves | `make test-python` |
| ClickHouse schema: 10 assertions [^ch], including the v2 OHLCV regression | `make test-clickhouse` |
| Trino access rules: a compiled release's own etc and rules on a throwaway lake, every login by password over HTTPS; each role sees exactly its policy's rows and masks, and a widened rule must fail ([ADR-059](./docs/adr/ADR-059-access-rules-compiled-default-deny-over-two-catalogs-per-domain.md), [ADR-061](./docs/adr/ADR-061-readers-see-dbt-outputs-through-a-view-over-the-tested-tag.md)); no stack | `make test-trino` |
| k2gen: its checks, its emitters against their goldens, each check made to fail; no stack | `make test-k2gen` |
| The release and rules spine end to end from a scratch clone, nine stages: a release, `make access-verify`, `make test-access`, the rules suite, the run path, `make api-verify`, key rotation, retention, the deploy rehearsal; run at merge points | `make spine-e2e` |
| dbt: lint, parse and compile, then every product built with its unit tests on a throwaway lake | `make test-dbt` |
| The fetch container's guard and run contract, every lookup and socket faked | `make test-connectors` |
| k2-api against a fake Trino that enforces a compiled release's rules | `make test-api` |
| The run records client, the catalog site generator and the dbt wrapper, fakes only | `make test-platform` |
| Prometheus rule unit tests (10 of 16 alerts) and 11 documentation gates | `bash scripts/check-docs.sh` |
| Live stack: chaos against the captures and Redpanda. The Kafka products' six chaos scripts run apart, each on a throwaway lake ([`scripts/chaos/`](./scripts/chaos/README.md)). `make lake-verify` and `make parity-bars` print `SKIP` | `make chaos` |

[^rust]: `grep -rc '#\[test\]' services/capture-rust/src services/capture-rust/tests --include='*.rs' | awk -F: '{s+=$2} END {print s}'`
[^py]: the last line `make test-python` prints
[^ch]: the count `scripts/clickhouse-schema-test.sh` itself asserts (`[ "$n" -eq 10 ]`)

CI ([`ci.yml`](./.github/workflows/ci.yml)) runs rust (fmt, clippy `-D warnings`, test),
python (Ruff, pytest, the platform code and the parsers), k2-api (`make test-api`), contracts (k2gen drift, tests, Ruff, mypy), clickhouse-schema, trino
(`make test-trino`), dbt (`make test-dbt`), a docker build matrix, compose validation with the resource-budget and
pin checks, the documentation gates and Trivy on every pull request.

## Repository layout

```
services/capture-rust/     k2-capture: one binary, three exchanges
docker/airflow/            the Airflow image and the DAG factory: one DAG per product of the release
docker/fetch/              the fetch one-shot: one guarded HTTPS download, then the product's parser
docker/dbt-runner/         the dbt wrapper: tests before readers see a row, rollback, run records
docker/lake/               the Spark connectors (file and Kafka), maintenance, offsets, wire framing, bars, books
docker/clickhouse/ddl/     gold contract (CI-tested) and Kafka feeds; the tier is paused (ADR-057)
docker/trino/              notes on Trino; its etc and rules are compiled into each release by k2gen
docker/prometheus/rules/   16 alert rules, 10 with unit tests
docker/alertmanager/       routing to Slack; the webhook URL is a local secret, never in git
schemas/avro/              raw-message, trade, book-snapshot-l2
config/instruments.yaml    instrument registry, the single source of truth
contracts/                 the domains file, principals and roles, the products, and the schemas k2gen checks them against
domains/                   each domain's registered parsers and their tests, over synthetic fixtures
platform/k2gen/            k2gen, the compiler: a tag's documents into a sealed release
platform/                  also the run records client and the catalog site generator, shipped in each release
services/k2-api/           read-only REST over the release's products, the catalog site and the dbt docs
dbt/                       dbt on Trino: its macros and pins; each product's models live in its contract and are compiled into each release
scripts/chaos/             failure injection, timed
docs/                      the architecture book, ADRs, runbooks, benchmarks, plans
legacy/                    v1, v2 Kotlin handlers, v2 ClickHouse DDL, v2 offload, the scheduler Airflow replaced, the v3 lake ingest: archived (v1 has had dependency pins bumped since; see legacy/v1/README.md)
```

## Not built

No query API: k2-api reads one table at a time and takes no SQL. No replication or failover: one broker, one host. No
paging: alerts go to one Slack channel. No load test above 1×. The security master and the products
derived from trades cover one venue, Kraken. A pcap sidecar is designed
([ADR-026](./docs/adr/ADR-026-four-layer-lake-and-gold-served-from-clickhouse.md),
[data strategy](./docs/architecture/12-data-strategy.md)) and not started.

## Documentation

- [`docs/`](./docs/README.md): the map — which surface answers which kind of question
- [`docs/operations/`](./docs/operations/README.md): the operator guide, start to roll-out, then inspecting and recovering the stack
- [`docs/architecture/`](./docs/architecture/README.md): the book, start at chapter 00
- [`docs/adr/`](./docs/adr/README.md): why, one decision per file, never edited once accepted
- [`docs/runbooks/`](./docs/runbooks/README.md): how, one per alert family, with measured recovery
- [`docs/benchmarks/`](./docs/benchmarks/README.md): every published number and its command
- [`docs/MIGRATION-JOURNEY.md`](./docs/MIGRATION-JOURNEY.md): v1 to v2 to v3, with what each phase measured

## License

MIT, see [`LICENSE`](./LICENSE). © Rob Scott.
