<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/banner-dark.svg">
    <img alt="K2 Market Data Platform: Rust capture, Redpanda, Iceberg lakehouse, Trino SQL" src="docs/assets/banner-light.svg" width="100%">
  </picture>
</p>

# K2 Market Data Platform

A data product platform at `v3.0.0-beta.4`, with crypto market data as its first tenant: sixteen
products in six domains, fifteen of them running today and one paused. Three crypto exchanges are captured verbatim over public WebSocket feeds into Redpanda. An Iceberg lakehouse
(Lakekeeper, MinIO, Spark, Airflow, dbt, with Trino for SQL and k2-api for read-only REST) is filled by
data products, each defined once in its contract, landed, audited, built and listed in a searchable
catalog site with its lineage. Live today: release `v3.0.0-beta.4` ([CHANGELOG](./CHANGELOG.md)), with
these products by domain:

- `market-capture`: `kraken-trades` (from Redpanda every five minutes), `kraken-instruments`
- `reference-data`: `security-master`, `currency-master` (ISO 4217), `calendars` (TARGET)
- `market-analytics`: `canonical-trades`, `candles`, euro-valued `candles-eur`; `hot-gold`, the
  ClickHouse hot tier, paused ([ADR-057](./docs/adr/ADR-057-clickhouse-hot-tier-paused-during-platform-build.md))
- `fx-reference`: `ecb-fx-rates` (the ECB's daily euro reference rates), `fx-crosses`
- `macro-economy`: `world-gdp` (the World Bank's GDP indicator)
- `governance`: `query-usage` and `lineage-events` (who queried what, what each run read and wrote),
  `quality-results`, `access-canary` (synthetic rows that prove access control on every release)

Kraken is the only venue in the lake; Binance and Coinbase reach Redpanda only, and no reader holds a
grant on a Kraken-derived product until the venue's terms are recorded. To see it work, `make demo`
runs four demo moments on the live release ([runbook](./docs/runbooks/run-the-demo-and-reset-it.md)).
The [walkthrough](./docs/operations/demo.md) tours every part, each stop with the command it rests on and what it printed.
One host, inside a 25 CPU / 48 GiB ceiling. Not a trading path. What is proven: the [fresh install](./docs/runbooks/fresh-install.md)
ran as documented in 19 minutes on a warm image cache, `make demo` passes its four moments, and CI gates every pull request (see Overview, Proven).

[![CI](https://github.com/rjdscott/k2-market-data-platform/actions/workflows/ci.yml/badge.svg)](https://github.com/rjdscott/k2-market-data-platform/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](./LICENSE)
[![Rust](https://img.shields.io/badge/rust-1.98-orange.svg)](https://www.rust-lang.org/)
[![Trino](https://img.shields.io/badge/trino-484-blue.svg)](https://trino.io/)
[![Iceberg](https://img.shields.io/badge/iceberg-1.8.1-lightblue.svg)](https://iceberg.apache.org/)
[![Airflow](https://img.shields.io/badge/airflow-3.3.2-green.svg)](https://airflow.apache.org/)

## What this is, and data terms

K2 is a platform you run on your own machine for research and quant workflows. It is a
reference implementation, not a hosted service. It is not a market data distribution
service and not for production trading, and it is not affiliated with or endorsed by
Binance, Kraken, Coinbase, any other venue, the European Central Bank or the World Bank.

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

K2 was rebuilt from one crypto pipeline into a **domain-agnostic data product platform**, and the layers below run today. What remains, in the order of [chapter 20, section 6](docs/architecture/20-target-data-product-platform.md#6-how-far-today-is-from-the-target): the SFTP, FTP over TLS and S3 connector kinds, Binance and Coinbase as products, objective alerts and the controls catalogue, infrastructure as code, hardening, and the release gate. The design:
any dataset is defined once in a contract, brought in by its own connector, stored in layers,
listed in one catalog, and served through one SQL endpoint and a REST API under the same
permissions. Market data is the first tenant; the value is in joining products across domains.

| Read | For |
|---|---|
| [Chapter 20, the target platform](docs/architecture/20-target-data-product-platform.md) | The design, its ethos and twelve diagrams |
| [ADR-056](docs/adr/ADR-056-unified-data-product-platform.md) | The decision, its alternatives and its costs |
| [The plan to the demo tag](docs/plans/2026-11-26-unified-product-platform/README.md) and [to release](docs/plans/2026-11-26-unified-product-platform-to-release/README.md) | The phases, each with an exit a command proves |
| [The research note](docs/research/2026-11-26-unified-platform-architecture.md) | How the design was chosen: three competing designs, a judge, adversarial reviews, spikes |

Everything below this section, and chapters 21 to 23, 25 and 26 of the architecture book, describe **what
runs today**; chapters 04 to 19 describe the platform underneath. Each phase of the plan updates them in the pull request that makes a change real.

## Overview

| Property | How |
|---|---|
| Complete | One Rust process per venue holds a single socket carrying trades and L2 book, stamps `recv_ts_ns` before parsing, verifies Kraken's CRC32 on every update, tracks each venue's sequence numbers, and publishes every frame verbatim. The L2 book is paused on every venue while the platform is built, by a per-venue switch ([ADR-050](./docs/adr/ADR-050-order-book-capture-paused-during-platform-build.md)). |
| Retained | Redpanda keeps the raw topics for 48 hours or 2 GiB per partition, and trades and book for 7 days. `kraken-trades` lands every record of Kraken's raw topic into a landing that is never expired ([ADR-063](./docs/adr/ADR-063-kafka-product-landing-per-product-bronze-staged-by-offset.md)); its first run started at the log start, and nothing older is recovered. Binance's and Coinbase's frames are kept by Redpanda alone. The old lake ingest, its four layers and its dbt marts are archived in [`legacy/v3-lake-ingest/`](./legacy/v3-lake-ingest/), and their tables were dropped after a verified copy (`make drop`). |
| Disposable serving | ClickHouse `gold` is paused behind the compose profile `hot-gold` while the platform is built, its DDL still tested by `make test-clickhouse` ([ADR-057](./docs/adr/ADR-057-clickhouse-hot-tier-paused-during-platform-build.md)). The candles that run today are the dbt product `market-analytics.candles`: `ohlcv_1m`, `5m`, `1h` and `1d` tables merged in on each build, so a rebuild from the same inputs gives the same rows. |
| Products | Each product is defined once in its contract under [`contracts/`](./contracts/) and compiled into a sealed release. One Airflow DAG runs each product; a file product's fetch runs in a one-shot that holds no key and downloads only from its listed hosts, then runs the product's parser, which can reach the internet but no network of the stack ([SECURITY.md](./SECURITY.md)); Spark lands the bytes unchanged, audits the batch and only then publishes bronze, a failed batch holding back the next; a Kafka product lands every record of its offset range in one commit, with the offsets inside the snapshot, then stages bronze from that landing by offset ([ADR-063](./docs/adr/ADR-063-kafka-product-landing-per-product-bronze-staged-by-offset.md)); dbt builds silver and gold with tests that roll a failed build back, and readers see only tested rows, through Trino or k2-api. Today: the sixteen products listed at the top, fifteen active and `hot-gold` paused; `candles` in 1m, 5m, 1h and 1d; `governance.query-usage` from Trino's own event listener ([ADR-064](./docs/adr/ADR-064-query-usage-from-trinos-own-event-listener.md)) and `governance.lineage-events` from the run path's OpenLineage events ([ADR-065](./docs/adr/ADR-065-lineage-events-from-the-run-path-posted-after-each-run.md)). Each table's snapshot history is kept for the days its contract declares ([ADR-067](./docs/adr/ADR-067-retention-declared-per-table-and-applied-per-product.md)). |
| Proven | 18 alert rules as code, and three per product DAG compiled into each release, routed by Alertmanager to Slack; chaos scripts with measured recovery, the Kafka products' own on throwaway lakes; `make product-verify`, which accounts for every offset of a Kafka product from its landing to bronze; `make spine-e2e` before a tag, the release and rules spine from a scratch clone on throwaway containers ([what it covers](./docs/development/spine-e2e.md)). Bring-up from an empty host, proven as documented: the [fresh install](./docs/runbooks/fresh-install.md) ran as written at `v3.0.0-beta.4` on 2026-12-02 with zero workarounds, `git clone` to `health: PASS` in 19 min on a warm image cache; cold pulls and builds not measured. Every gate that read the old lake tables prints a `SKIP` line. |

[![K2 Pipeline Overview on a live run: every scrape target up, trade records per venue, Redpanda throughput, and the pipeline's CPU and memory](docs/images/dashboards/01-pipeline-overview.png)](docs/operations/dashboards.md)

The pipeline overview on a live run; its figures are venue-derived and for illustration only.
Every other screen, in the order the data moves through them, with what to read from each and
the runbook it leads to: [dashboards and consoles](docs/operations/dashboards.md).

## Architecture

```mermaid
flowchart TB
  E["Exchanges · Binance · Kraken · Coinbase<br/>public WebSocket · 34 instruments"]:::ex
  F["k2-capture ×3 · Rust<br/>trades + L2 book on one socket<br/>L2 paused: ADR-050"]:::rs
  R[("Redpanda 25.3 · Avro + schema registry<br/>raw · trades · book per venue<br/>k2.governance.query-usage and .openlineage")]:::rp
  C["ClickHouse 24.3 · gold<br/>paused behind profile hot-gold<br/>ADR-057"]:::ch
  P["Published files and APIs · ECB, ISO 4217<br/>Kraken AssetPairs, World Bank<br/>fetch one-shot on k2-egress"]:::ex
  subgraph L["Iceberg lakehouse · 15 active products"]
    direction TB
    S["Airflow 3 · Spark 3.5<br/>one DAG per product"]:::sp
    D["dbt<br/>silver and gold, tested"]:::sp
    K[("Lakekeeper + MinIO<br/>catalog and objects")]:::nb
    PG[("Postgres prefect-db<br/>Lakekeeper catalog, Airflow metadata")]:::nb
    T["Trino 484 · HTTPS<br/>lake catalog read-only<br/>one build catalog per domain"]:::nb
  end
  A["k2-api · read-only REST<br/>catalog site · dbt docs"]:::nb
  O["Prometheus · 18 rules + 3 per product<br/>Alertmanager to Slack<br/>Grafana · 4 dashboards"]:::ob

  E --> F --> R
  R -.->|Kafka engine, paused| C
  R -->|"raw.kraken, query-usage, openlineage"| S
  P --> S
  S -->|"land, audit, publish"| K
  S --> D -->|"builds through"| T
  T -->|"reads and writes"| K
  K --- PG
  S -.-> PG
  T -->|"completed queries"| R
  S -->|"OpenLineage events"| R
  A -->|"as the caller"| T
  F -.-> O
  R -.-> O
  S -.->|"statsd"| O

  classDef ex fill:#e5e7eb,stroke:#374151,color:#111827
  classDef rs fill:#c7d2fe,stroke:#4338ca,color:#111827
  classDef rp fill:#fecaca,stroke:#b91c1c,color:#111827
  classDef sp fill:#fed7aa,stroke:#c2410c,color:#111827
  classDef ch fill:#fde68a,stroke:#b45309,color:#111827
  classDef nb fill:#ddd6fe,stroke:#6d28d9,color:#111827
  classDef ob fill:#f3f4f6,stroke:#6b7280,color:#111827
```

19 long-running services and 4 one-shot init containers, 15.80 CPU / 30.000 GiB of declared
limits at steady state and 17.30 CPU / 31.625 GiB at the bootstrap peak, under a 25 CPU / 48 GiB
ceiling (`python3 scripts/check-budget.py`, 2026-12-02; the run path's fetch, dbt and tools one-shots sit
behind profiles, and its `bootstrap build` line, both dbt slots beside that peak, is 18.30 /
33.125; [ADR-045](./docs/adr/ADR-045-ceiling-25-cpu-48-gib.md); [how the numbers are produced](./docs/operations/docker-resources.md#how-these-numbers-are-produced)).
The scheduler Airflow replaced is archived in [`legacy/prefect/`](./legacy/prefect/README.md), with no rollback path in the compose file.

**Read the book.** [`docs/architecture/`](./docs/architecture/README.md) is written as numbered
chapters: what the platform is and is not, the market data and data engineering concepts it
rests on, then one chapter per component with the problem, the options, the decision, how it
works, and the practices that enforce it.

## Key decisions

| ADR | Decision | Why |
|---|---|---|
| [056](./docs/adr/ADR-056-unified-data-product-platform.md) | One data product platform: each dataset defined once in its contract, with its own connector, stored in layers, in one catalog, served through one enforcement point | The single pipeline turned one product's fault into a failure of all and had no place for a second domain |
| [058](./docs/adr/ADR-058-deploy-sealed-releases-by-pointer-swap.md) | Deploy only sealed releases, by moving a pointer; recreate only what changed; roll everything back on a failure | The only arrangement measured to take effect on this host, and its rollback is the same operation in reverse |
| [059](./docs/adr/ADR-059-access-rules-compiled-default-deny-over-two-catalogs-per-domain.md) | Trino's rules compiled per release, default deny, exact names, a reader and a build catalog per domain; Lakekeeper on its own network | Only exact per-product privileges kept one writer off another's tables in the spike, and Trino cannot fence a client that talks to the catalog directly |
| [061](./docs/adr/ADR-061-readers-see-dbt-outputs-through-a-view-over-the-tested-tag.md) | Readers see a dbt output only through a view over its tested tag | The only design measured to keep untested rows from every reader while policies stay Trino rules |
| [063](./docs/adr/ADR-063-kafka-product-landing-per-product-bronze-staged-by-offset.md) | A Kafka product lands every record of its offset range, the offsets in the same commit; bronze is staged from that landing by offset | Only an unbroken landing lets the offset checks prove exactly-once |
| [019](./docs/adr/ADR-019-rust-capture-tier.md) | One Rust process per venue replaces three JVM handlers | Trades and book on one connection, `recv_ts` before parse, retired on a measured parity gate |
| [008](./docs/adr/ADR-008-eliminate-prefect-orchestration.md) | Remove the orchestrator: reversed | A wrong call kept on the record with its outcome |

All but 008 are Accepted and describe the running platform. Every ADR: [`docs/adr/`](./docs/adr/README.md).

## Measured

What the product platform has measured, each row with its command in the linked file:

| Measure | Result | Source |
|---|---|---|
| One product run's Spark cost (small table) | 6.51 s median, n = 5 | [2026-11-26](./docs/benchmarks/2026-11-26-product-run-cost.md) |
| `dbt build`, one small incremental model and two tests | 3.50 s median, n = 6 | [2026-11-26](./docs/benchmarks/2026-11-26-product-run-cost.md) |
| ECB product run, unchanged file, end to end | 32.25 s median (min 31.2, max 34.8), n = 20 | [2026-11-27](./docs/benchmarks/2026-11-27-ecb-fx-run-times.md) |

History: a 6.5 h capture window of [2026-08-27](./docs/benchmarks/2026-08-27.md), taken before the
tiers below were retired or paused. It is not a steady-state claim (the benchmark says so itself).
Counts of captured data stay in that dated snapshot and are not repeated here (NOTICE).

| | Binance | Kraken | Coinbase |
|---|---:|---:|---:|
| Exchange to receive, p50 / p99 (ms) | 42.2 / 206.8 | 176.8 / 459.1 | 184.1 / top bucket |
| Sequence gaps | 0 | 0 | 0 |
| Checksum failures | n/a | 0, every book frame verified | n/a |

Coinbase's p99 was the venue's on-subscribe trade snapshot, not transit; the capture now
excludes it from the histogram. The retired lake ingest rebuilt its bronze from raw in 520 s (3,326,927,766 B
of raw frames), kept per-venue bronze at 0.593 of the raw archive, grew about 9.8 GB/day, and recovered from a
killed ingest, a stopped MinIO and a stopped Lakekeeper in 42 s, 38 s and 37 s (all in that file). The ClickHouse
chaos rows are in [`scripts/chaos/results/2026-08-27.tsv`](./scripts/chaos/results/2026-08-27.tsv) and the
[ClickHouse chapter](./docs/architecture/10-clickhouse-gold.md); that tier is paused. Detail per failure:
[failure modes](./docs/architecture/16-failure-modes.md).

## Quick start

Prerequisites are listed once, in the [fresh install](./docs/runbooks/fresh-install.md#prerequisites):
host tools, a webhook URL for Alertmanager, and a host with no K2 state. Memory: 32 GiB is the
declared-limit arithmetic for the 31.625 GiB bootstrap peak; the runs of 2026-12-02 were on a 39.2 GiB
Docker Desktop VM ([setup](./docs/development/setup.md)); measured usage is far lower. On Docker Desktop the VM grows to its whole memory setting, so the host needs more
RAM than that setting plus everything else it runs
([sizing](./docs/runbooks/docker-vm-oom-kill.md#2-size-the-vm-so-the-host-keeps-enough-memory)).

Four `.env` values are host-specific:
`K2_CAPTURE_CPUSET` and `K2_HEAVY_CPUSET` ship empty (no CPU pinning, starts anywhere) —
uncomment the 15-core layout in `.env.example` only on a host that has those cores, or five
containers (six with `hot-gold`) fail at start with `invalid argument`. `K2_AIRFLOW_PORT` (default 8090, loopback
only) is Airflow's host port, and it moves the UI's own base URL with it; `K2_DOCKER_GID` is
the group that owns the Docker socket, 0 on Docker Desktop.

A bare `docker compose up` (or `make up`) does not bring the stack up: Trino reads its etc
and rules only from a deployed release ([ADR-058](./docs/adr/ADR-058-deploy-sealed-releases-by-pointer-swap.md)),
and a first deploy starts neither the stateful services nor the captures. The bring-up from a
fresh clone is one sequence, in one place: [fresh install](./docs/runbooks/fresh-install.md).
It is proven as documented: on 2026-12-02 it ran as written at `v3.0.0-beta.4`, with zero workarounds,
from `git clone` to `health: PASS` in 19 minutes with every image already on the host; that page gives
each step's time and what was not proven (a cold image cache among it). A deployed stack whose containers are gone
comes back with `make start`, on the images its release pins.

Running it day to day (health, the consoles, stopping, restarting one service, rolling out a
change): the [operator guide](./docs/operations/README.md).

The old data catalog, notebooks and labs are archived in
[`legacy/v3-lake-ingest/`](./legacy/v3-lake-ingest/); the new catalog is k2-api's catalog site. The
new labs are the [dbt labs](./docs/development/dbt-labs/README.md): on the ECB products a source and
a model, an incremental merge with a unit test, a failing test that rolls back; on Kraken's,
`UNNEST WITH ORDINALITY` with window flags, and type-2 history from listings; and point-in-time
joins across three domains, on `candles-eur`.

Grafana is on http://localhost:3000, Airflow on http://localhost:8090 and Trino on
https://localhost:8443, by password only ([ADR-060](./docs/adr/ADR-060-trino-logins-by-password-over-tls-under-a-local-ca.md)).
k2-api is on http://127.0.0.1:8095: the catalog site at `/catalog/` (its search page at
`/catalog/search.html`), the dbt docs at `/dbt-docs/`, a product's lineage at
`/v1/lineage/<product>?direction=up` (or `down`, for example `/v1/lineage/candles-eur?direction=up`),
and a product's rows at `/v1/data/...` with an API key, paged by a cursor and, for the last seven days,
`as_of=<day>` ([chapter 26](./docs/architecture/26-metadata-usage-and-lineage.md)). `make demo` runs the
four demo moments on the live release ([runbook](./docs/runbooks/run-the-demo-and-reset-it.md)). Every console, its
URL, what it is for and which `.env` variable holds its login is one table:
[consoles and endpoints](./docs/operations/README.md#4-consoles-and-endpoints).
Every port listens on `127.0.0.1` only, which keeps other machines out but not other users
of the host; reach a console from elsewhere through an SSH tunnel, never an open port.
[SECURITY.md](./SECURITY.md) says what is and is not protected.

## Tests and CI

Counted 2026-11-24, the Rust row again on 2026-12-02, by the command in each row's footnote, not
by hand (on 2026-09-03 a hand-kept version of this table read 60 / 229 / 9 against a reality
of 68 / 287 / 10). A gate that read the old lake tables prints `SKIP` and what checks today's lake instead, or the plan
that restores it.

| Suite | Run |
|---|---|
| Rust capture: 81 tests [^rust], 65 unit, 4 on the book switch and 12 replay over synthetic sessions; `make record-fixtures` replays real ones locally | `make test-rust` |
| Python: tests [^py] over contracts, wire format, offsets, decoders, the gates themselves | `make test-python` |
| ClickHouse schema: 10 assertions [^ch], including the v2 OHLCV regression | `make test-clickhouse` |
| Trino access rules: a compiled release's own etc and rules on a throwaway lake, every login by password over HTTPS; each role sees exactly its policy's rows and masks, and a widened rule must fail ([ADR-059](./docs/adr/ADR-059-access-rules-compiled-default-deny-over-two-catalogs-per-domain.md), [ADR-061](./docs/adr/ADR-061-readers-see-dbt-outputs-through-a-view-over-the-tested-tag.md)); no stack | `make test-trino` |
| k2gen: its checks, its emitters against their goldens, each check made to fail; no stack | `make test-k2gen` |
| The release and rules spine end to end from a scratch clone, nine stages: a release, `make access-verify`, `make test-access`, the rules suite, the run path, `make api-verify`, key rotation, retention, the deploy rehearsal; run at merge points | `make spine-e2e` |
| dbt: lint, parse and compile, then every product built with its unit tests on a throwaway lake | `make test-dbt` |
| The fetch container's guard and run contract, every lookup and socket faked | `make test-connectors` |
| k2-api against a fake Trino that enforces a compiled release's rules | `make test-api` |
| The run records client, the catalog site generator, the dbt wrapper and the products' parsers, no stack | `make test-platform` |
| Prometheus rule unit tests (12 of 18 alerts) and 11 documentation gates | `bash scripts/check-docs.sh` |
| Live stack: chaos against the captures and Redpanda. The Kafka products' six chaos scripts run apart, each on a throwaway lake ([`scripts/chaos/`](./scripts/chaos/README.md)). `make lake-verify` and `make parity-bars` print `SKIP` | `make chaos` |

[^rust]: `grep -rcE '#\[(tokio::)?test' services/capture-rust/src services/capture-rust/tests --include='*.rs' | awk -F: '{s+=$2} END {print s}'`; CI run 46735138398 printed the same 81 as `test result` lines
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
docker/prometheus/rules/   18 alert rules, 12 with unit tests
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
mk/                        the targets the Makefile includes, one file per area: release and deploy, run, demo, access, rebuild, restore, verify
tests/                     Python unit tests, access expectations, synthetic fixtures
docs/                      the architecture book, ADRs, runbooks, benchmarks, plans
legacy/                    v1, v2 Kotlin handlers, v2 ClickHouse DDL, v2 offload, the scheduler Airflow replaced, the v3 lake ingest: archived (v1 has had dependency pins bumped since; see legacy/v1/README.md)
```

## Not built

No query API: k2-api reads one table at a time and takes no SQL. No replication or failover: one broker, one host. No
paging: alerts go to one Slack channel. No load test above 1×. The security master and the products
derived from trades cover one venue, Kraken. Backups stay on this host until the release gate, and
infrastructure is compose files and hand-run setup, not code ([chapter 20, section 6.1](./docs/architecture/20-target-data-product-platform.md)).
The SFTP, FTP over TLS and S3 connector kinds are not built. Not yet proven: a cold image cache, `make site-install`,
the second-machine probe and a fresh install on a host with no K2 state ([CHANGELOG](./CHANGELOG.md)). The MinIO root
credential is not yet rotated ([SECURITY.md](./SECURITY.md)). A pcap sidecar is designed
([ADR-026](./docs/adr/ADR-026-four-layer-lake-and-gold-served-from-clickhouse.md),
[data strategy](./docs/architecture/12-data-strategy.md)) and not started.

## Documentation

- [`docs/`](./docs/README.md): the map — which surface answers which kind of question
- [`docs/operations/`](./docs/operations/README.md): the operator guide, start to roll-out, then inspecting and recovering the stack
- [`docs/architecture/`](./docs/architecture/README.md): the book, start at chapter 00
- [`docs/adr/`](./docs/adr/README.md): why, one decision per file, never edited once accepted
- [`docs/runbooks/`](./docs/runbooks/README.md): how, one per alert family, with measured recovery
- [`docs/benchmarks/`](./docs/benchmarks/README.md): every published number and its command
- [`docs/MIGRATION-JOURNEY.md`](./docs/MIGRATION-JOURNEY.md): v1 to v2 with what each phase measured, and a map of the v3 rebuild

## License

MIT, see [`LICENSE`](./LICENSE). © Rob Scott.
