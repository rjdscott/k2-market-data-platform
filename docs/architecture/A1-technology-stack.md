# A1. Technology Stack

> **You will learn** every component, its pinned version, its job, and the ADR that chose it.
> **Read this if** reference; no reading order.
> **Before this** nothing.

Every component that runs, the version pinned, what it does here, and the decision record that chose it. The v3 lake ingest, its lake tables, its marts and its notebooks retired on 2026-11-26 ([ADR-056](../adr/ADR-056-unified-data-product-platform.md); archived in [`legacy/v3-lake-ingest/`](../../legacy/v3-lake-ingest/)): the components stay and their versions with them, they run the data products since ([chapter 23](23-crypto-as-products.md)), and the rows below say where a job they ran retired. Versions are read from [`docker-compose.yml`](../../docker-compose.yml), the Dockerfiles under `docker/` and `services/`, [`services/capture-rust/Cargo.toml`](../../services/capture-rust/Cargo.toml), [`services/k2-api/pyproject.toml`](../../services/k2-api/pyproject.toml) and [`dbt/pyproject.toml`](../../dbt/pyproject.toml).

## Infrastructure

| Component | Version | Role | ADR |
|---|---|---|---|
| Redpanda | v25.3.4 | Streaming backbone. Kafka API, single broker, `--smp 1 --memory 1500M`. Schema registry is built in, no separate registry process | [ADR-001](../adr/ADR-001-replace-kafka-with-redpanda.md) |
| Redpanda Console | v3.5.1 | Topic / consumer-group / schema browser on `:8080` | [ADR-001](../adr/ADR-001-replace-kafka-with-redpanda.md) |
| ClickHouse | 24.3-alpine (LTS) | Paused behind the compose profile `hot-gold` while the platform is built ([ADR-057](../adr/ADR-057-clickhouse-hot-tier-paused-during-platform-build.md)); the image tag stays, because `make test-clickhouse` runs the gold DDL on it in CI. Served `gold` only: `ReplacingMergeTree` fed by AvroConfluent Kafka engines, candles on read, history pulled from lake gold by `iceberg()` until lake gold retired, no TTL | [ADR-025](../adr/ADR-025-clickhouse-derived-hot-tier.md), [ADR-026](../adr/ADR-026-four-layer-lake-and-gold-served-from-clickhouse.md), [ADR-015](../adr/ADR-015-clickhouse-lts-downgrade.md) |
| Apache Spark | 3.5.9 (the official `spark:3.5.9-scala2.12-java17-python3-ubuntu`, built as `k2-spark-iceberg:3.5.9_1.8.1`) | Batch only. Runs the tasks that write the producer lake: each connector product's `load`, `audit` and `publish` (`kraken-trades` every five minutes, reading Redpanda by offset range), each product's `expire` (after build) and `maintain`, and a Kafka product's `compact`, each a `docker exec` from Airflow ([chapter 23](23-crypto-as-products.md)). Until 2026-11-26 it ran the v3 lake ingest. No streaming jobs, and nothing reads ClickHouse. The base is pinned by digest, and the image bakes the Iceberg runtime and AWS bundle and the five Kafka/Avro jars it needs, each pinned by sha256, so no job resolves from Maven at runtime; it runs as a non-root user, with only the History Server between jobs ([`docker/spark/Dockerfile`](../../docker/spark/Dockerfile)) | [ADR-006](../adr/ADR-006-spark-batch-only.md), [ADR-018](../adr/ADR-018-v3-lake-first-rust-capture.md) |
| Apache Iceberg | 1.8.1 | Lake table format. The retired v3 tables were Parquet + zstd, copy-on-write deletes on every table, `commit.retry.num-retries=10` ([`lake.sql`, archived](../../legacy/v3-lake-ingest/lake/ddl/lake.sql)) | [ADR-007](../adr/ADR-007-iceberg-cold-storage.md), [ADR-013](../adr/ADR-013-pragmatic-iceberg-version-strategy.md) |
| Lakekeeper | v0.13.9 (`quay.io/lakekeeper/catalog`) | The Iceberg REST catalog, on network `k2-catalog` only with no host port, because it has no authentication (`lakekeeper:8181` from the platform's own containers; the host port 18181 and its UI went on 2026-11-27); metadata in a `lakekeeper` PostgreSQL database. Sole catalog since Phase D, the v2 Hadoop-catalog bind mount is deleted | [ADR-018](../adr/ADR-018-v3-lake-first-rust-capture.md), [ADR-023](../adr/ADR-023-lakekeeper-rest-catalog.md), [ADR-059](../adr/ADR-059-access-rules-compiled-default-deny-over-two-catalogs-per-domain.md) part 7 |
| Trino | 484 (`trinodb/trino:484`) | SQL over the lake: one node on the Lakekeeper REST catalog with its own MinIO key (`K2_TRINO_S3_*`, written by `make engine-keys`; [ADR-054](../adr/ADR-054-a-storage-key-per-engine-with-catalog-signing-off.md)), HTTPS only on `127.0.0.1:8443` (`K2_TRINO_PORT`) under a local CA, password logins. Its whole etc is a release's, read through `/k2/releases/pointers/trino/compiled/trino/etc`: catalog `lake` (warehouse `k2`) and a reader catalog per domain are read-only at the connector, and each domain's `<domain>_build` catalog is the only one that writes ([chapter 21](21-releases-and-deploy.md), [chapter 22](22-access-and-identity.md)) | [ADR-035](../adr/ADR-035-trino-and-dbt-for-marts.md), [ADR-044](../adr/ADR-044-producer-lake-and-domain-mart-warehouses.md), [ADR-058](../adr/ADR-058-deploy-sealed-releases-by-pointer-swap.md), [ADR-060](../adr/ADR-060-trino-logins-by-password-over-tls-under-a-local-ca.md) |
| MinIO | RELEASE.2025-09-07T16-13-09Z, the project's own mirror `ghcr.io/rjdscott/minio` pinned by digest, because the vendor stopped serving the image (found 2026-11-27; [`NOTICE`](../../NOTICE)); amd64 only | S3-compatible object store. Holds two buckets: `k2-lake`, the lake's warehouse `k2` and one warehouse per domain, each under its own key prefix `warehouse/<name>`; and `k2-landing`, the file and API products' landed files, named by the release's storage plan ([chapter 19](19-lakehouse-and-domain-warehouses.md)). Each engine signs with its own key | [ADR-007](../adr/ADR-007-iceberg-cold-storage.md), [ADR-018](../adr/ADR-018-v3-lake-first-rust-capture.md) |
| PostgreSQL | 15.19-alpine, by digest | One server, container `k2-prefect-db`, with three databases: Airflow's metadata, Lakekeeper's catalog, and the default database `PREFECT_DB_NAME` names, where the retired scheduler kept its run state (the service and variable names are historical, kept by ADR-034). No pipeline bookkeeping of its own: the retired lake ingest kept its consumed offsets in the Iceberg snapshot summary | [ADR-022](../adr/ADR-022-exactly-once-via-snapshot-offsets.md), [ADR-023](../adr/ADR-023-lakekeeper-rest-catalog.md), [ADR-034](../adr/ADR-034-airflow-3-replaces-prefect.md) |
| Airflow | 3.3.2 (`apache/airflow:slim-3.3.2-python3.12`, built as `k2-airflow:3.3.2`) | The one scheduler: one DAG per product of the deployed release, built by [`factory.py`](../../docker/airflow/dags/factory.py) from the release's `compiled/airflow/dags.json`, read through the `airflow` pointer (15 in the live release). Its four v3 DAGs retired with the lake ingest and are archived: `lake_ingest` every 5 minutes, `lake_maintenance` nightly, `lake_rebuild` by hand, each a `docker exec` into the Spark container, and `dbt_marts` hourly, rendered from the dbt project by astronomer-cosmos 1.16.0 ([`docker/airflow/`](../../docker/airflow/Dockerfile)). Also installed: `apache-airflow-providers-openlineage==2.20.1` (the run path's lineage listener, ADR-065) and the `trino` client `0.339.0`, both held by Airflow's constraints file ([`docker/airflow/Dockerfile`](../../docker/airflow/Dockerfile)). | [ADR-034](../adr/ADR-034-airflow-3-replaces-prefect.md), [ADR-035](../adr/ADR-035-trino-and-dbt-for-marts.md) |
| Prometheus | v3.2.0 | Scrapes capture ×3, Redpanda, Grafana, cAdvisor, `airflow-statsd` and Alertmanager. 30-day retention; the alert rules are the files in `docker/prometheus/rules/` and the release's compiled `product-alerts.yml`, three per product DAG, both read through its release pointer; the lake's retired with the ingest. No scrape job for Trino, k2-api, Lakekeeper, MinIO or Spark ([chapter 11](11-observability.md)) | |
| Alertmanager | v0.35.1, by digest | Routes every firing alert to one Slack channel through an incoming webhook whose URL is a local secret ([`docker/alertmanager/`](../../docker/alertmanager/alertmanager.yml), [where-an-alert-goes.md](../runbooks/where-an-alert-goes.md)) | [ADR-010](../adr/ADR-010-resource-budget.md) |
| cAdvisor | v0.61.1 (`ghcr.io/google/cadvisor`) | Container CPU and memory metrics for Prometheus, behind a metric allowlist | [ADR-010](../adr/ADR-010-resource-budget.md) |
| statsd-exporter | v0.31.0 (`prom/statsd-exporter`) | Turns Airflow's statsd metrics into a Prometheus scrape target (`airflow-statsd`); the per-product alerts compiled by k2gen's `alerts` emitter depend on it | [ADR-034](../adr/ADR-034-airflow-3-replaces-prefect.md) |
| Trino Kafka event listener | built into Trino 484, configured by the release's `event-listener.properties` | Publishes each completed query to a Redpanda topic, which the `governance.query-usage` product lands | [ADR-064](../adr/ADR-064-query-usage-from-trinos-own-event-listener.md) |
| Redpanda HTTP proxy | built into Redpanda v25.3.4 (`--pandaproxy-addr`, `redpanda:8082` on `k2-net`) | The run path posts its OpenLineage events to `k2.governance.openlineage` through it ([`factory.py`](../../docker/airflow/dags/factory.py) `PROXY`) | [ADR-065](../adr/ADR-065-lineage-events-from-the-run-path-posted-after-each-run.md) |
| Grafana | 11.5.0 | The dashboards provisioned from `docker/grafana/dashboards/`; the lake's retired with the ingest | |
| Docker Compose | | The only deployment target. One file: the default profile's long-running services and one-shot init containers, ClickHouse behind `hot-gold`, explicit CPU/memory limits per service, and a bootstrap peak under a 25 CPU / 48 GiB ceiling; the counts and the peak are what `python3 scripts/check-budget.py` prints | [ADR-010](../adr/ADR-010-resource-budget.md), [ADR-045](../adr/ADR-045-ceiling-25-cpu-48-gib.md) |

## Capture tier (Rust)

[`services/capture-rust/`](../../services/capture-rust/README.md), one `k2-capture` binary, run once per exchange. Toolchain pinned to **1.98.0** in `rust-toolchain.toml`, edition 2024, so the container build, CI and a local `cargo` all agree.

| Crate | Version | Role |
|---|---|---|
| tokio | 1.48 | `current_thread` runtime, one connection per process, and a single-threaded scheduler makes frame order under a cgroup quota the same order a replay sees |
| tokio-tungstenite | 0.30 | WebSocket client, `rustls-tls-webpki-roots` |
| rdkafka | 0.39 | Producer. Features `cmake-build`, `libz-static`, `zstd`, `tokio`, not the defaults: distroless/cc has no `libz.so.1` and `zstd` is not in librdkafka's default set |
| schema_registry_converter | 6.0 | Confluent framing (magic byte + schema id) against Redpanda's registry; `rustls_tls` so the image carries one TLS stack, not two |
| apache-avro | 0.22 | Record encoding for `trade`, `book-snapshot-l2`, `raw-message` |
| serde / serde_json / serde_yaml | 1 / 1 / 0.9 | Frame parsing and the [`config/instruments.yaml`](../../config/instruments.yaml) loader |
| crc32fast | 1.5 | Kraken's book checksum, computed over decimal digit strings, never `f64` |
| metrics / metrics-exporter-prometheus | 0.24 / 0.18 | `k2_capture_*` exposition on `:8082` |
| clap | 4 | Subcommands `run`, `record`, `replay`, `healthcheck` |
| anyhow | 1 | The only error type: every error is either propagated with context or counted and dropped, so a `thiserror` enum would be a type nobody reads |

Build is a multi-stage Dockerfile: `cargo-chef` caches the dependency layer, the runtime stage is `gcr.io/distroless/cc-debian12:nonroot` at ~43 MB. `[profile.release]` sets `lto="thin"`, `codegen-units=1`, `panic="abort"`, `strip=true`. The build context is the **repository root**, not the crate, `src/record.rs` compiles the wire contract in with `include_str!("../../../schemas/avro/trade.avsc")`. See [development/testing.md](../development/testing.md) for how tests are run.

> The v2 JVM feed handlers (Kotlin 2.3.10, Ktor 3.1.0, `kafka-clients` 4.1.0, Micrometer) that occupied this section retired on 2026-08-26 ([ADR-019](../adr/ADR-019-rust-capture-tier.md)). Their dependency set is in [`legacy/v2-kotlin/build.gradle.kts`](../../legacy/v2-kotlin/build.gradle.kts).

## Batch / lake (Python)

| Library | Version | Role |
|---|---|---|
| PySpark | 3.5.9 (from base image) | Driver for the products' Spark tasks in [`docker/lake/`](../../docker/lake/): `connector.py` (land, audit, publish; `kafka.py` for a Kafka product), `maintain.py` and `expire.py`. Until 2026-11-26, the two v3 lake jobs, `ingest.py` and `maintenance.py`, archived in `legacy/v3-lake-ingest/lake/` |
| spark-sql-kafka-0-10 / spark-avro | 3.5.9 | The Redpanda read and the Avro decode. Baked into the Spark image with kafka-clients 3.4.1 and commons-pool2 2.11.1, the versions `spark-parent_2.12:3.5.9` declares |
| prometheus-client | 0.26.0 | The lake exporter `metrics.py` and its `lake-metrics` service, in an image of its own on `python:3.15.1-slim-trixie`, retired with the ingest ([the Dockerfile, archived](../../legacy/v3-lake-ingest/lake-metrics/Dockerfile)) |

The v3 lake jobs deliberately depended on nothing else: `metrics.py` read table metadata over the
catalog's REST API with `urllib` rather than PyIceberg, whose `PyArrowFileIO` costs 122 MB of
RSS on import alone against a 128 MB container limit.

## Marts (dbt on Trino)

[`dbt/`](../../dbt/) is its own uv project; the dbt-runner image and the Airflow image each install it
into a virtualenv of their own from `dbt/uv.lock`, so dbt's pins never meet Airflow's. Every product's
silver and gold are built by `k2-dbt`, the wrapper in the dbt-runner one-shot, on the release's compiled
dbt tree ([ADR-062](../adr/ADR-062-dbt-builds-silver-and-gold-per-product-through-one-wrapper.md)). The marts
it built for the v3 lake retired with the ingest.

| Library | Version | Role |
|---|---|---|
| dbt-core | 1.12.7 | Builds each product's models, with their tests, as the product's builder `dbt_<fence>`; until the retirement, each mart as the domain's writer `dbt_<domain>` |
| dbt-trino | 1.12.0 | The adapter: every model runs as SQL on Trino 484 |
| openlineage-dbt | 1.55.0 (`dbt/pyproject.toml`, `dbt/uv.lock`) | Emits OpenLineage events for each dbt run; the dbt-runner wrapper (`docker/dbt-runner/k2_dbt.py`) imports it ([ADR-065](../adr/ADR-065-lineage-events-from-the-run-path-posted-after-each-run.md)) |
| astronomer-cosmos | 1.16.0 | Rendered the dbt project into the Airflow DAG `dbt_marts`, one task per node, until the DAG retired. It is still installed in the Airflow image and used by no DAG; it holds Airflow at 3.3 rather than 3.4 (`docker/airflow/Dockerfile`). Revisit when the next release whose Dockerfile for the Airflow image changes is cut: remove it in that release and test Airflow 3.4 then |
| dbt_expectations, dbt_date | 0.10.10, 0.21.0 (`dbt/packages.yml`) | Generic data tests, such as the generated uniqueness test on a source's identifier; installed into the Airflow image at build, never at task time. The dbt-runner image holds no dbt package: the compiled tree names none |
| sqlfluff | 4.5.0 (dev) | Lints the models in `make test-dbt` and CI |

## Platform services and one-shots (Python)

Each is built from the repository at the release's tag by `make release` and pinned in its manifest, on
`python:3.12.16-slim-bookworm` by digest.

| Component | Pins | Role |
|---|---|---|
| k2-api ([`services/k2-api/`](../../services/k2-api/)) | FastAPI 0.162.5, uvicorn 0.54.0, trino 0.340.0 | Read-only REST on `127.0.0.1:8095`: the release, products, contracts, data with a keyset cursor and `as_of`, lineage; serves the catalog site and the dbt docs. Every data request runs on Trino as its caller ([chapter 22](22-access-and-identity.md), [chapter 26](26-metadata-usage-and-lineage.md)) |
| dbt-runner ([`docker/dbt-runner/`](../../docker/dbt-runner/Dockerfile)) | dbt-core and dbt-trino from `dbt/uv.lock` | The one-shot each product's `build` task starts: the wrapper `k2_dbt.py` builds, tests, publishes or rolls back, and writes run records |
| fetch ([`docker/fetch/`](../../docker/fetch/Dockerfile)) | standard library only | The one-shot each file or API product's `fetch` task starts, on network `k2-egress` alone, with no secret and no storage key ([ADR-036](../adr/ADR-036-connectors-land-verbatim-then-publish-bronze-after-audit.md)) |
| tools ([`docker/tools/`](../../docker/tools/Dockerfile)) | k2gen from `platform/k2gen/uv.lock`, trino 0.340.0, DuckDB 1.4.4 with its `httpfs`, `avro` and `iceberg` extensions | The one-shot deploy runs to compile releases and move pointers; also runs the catalog site generator, `make product-verify` and the parity checks ([ADR-058](../adr/ADR-058-deploy-sealed-releases-by-pointer-swap.md)) |

## Choices worth defending

**Redpanda over Kafka.** Kafka plus a Confluent Schema Registry was 2.0 CPU / 2.77 GB before a single message moved, and its JVM GC pauses showed up in p99. Redpanda is a single C++ binary with the registry built in, Kafka-wire-compatible so the standard `kafka-clients` producer is unchanged. Cost: one broker, no replication, and a smaller operational-knowledge pool.

**ClickHouse served, the lake computed.** v2 ran the medallion inside ClickHouse ([ADR-009](../adr/ADR-009-medallion-in-clickhouse.md)), which made the serving DB the record and put per-block `argMin` candles in the archive; v3 kept ClickHouse for sub-second dashboards and `ASOF JOIN` backtests over gold, and computed every product once in the lake ([ADR-026](../adr/ADR-026-four-layer-lake-and-gold-served-from-clickhouse.md)), until ClickHouse was paused and the lake ingest retired.

**Rust for the capture tier, and not for speed.** K2 reads public WebSocket feeds over the open internet; transit dominates everything the process does by two orders of magnitude, and at ~150 msg/s capture is not the bottleneck. What Rust buys is three properties of the frame path that the JVM tier could not be extended into: `recv_ts_ns` before the parser, exact fixed-point arithmetic without a decimal library on the hot path, and bit-for-bit replay determinism (no `HashMap` iteration on emit paths, no `f64` on the record path, no wall-clock read outside the receipt stamp). It also replaced three JVMs with three ~43 MB containers. The full argument, including why Go and Python lose on the same two properties, is [ADR-019](../adr/ADR-019-rust-capture-tier.md); the Kotlin decision it supersedes is [ADR-002](../adr/ADR-002-kotlin-feed-handlers.md).

**Spark kept, batch only.** Spark was the thing being deleted, and it survived, for one path. Redpanda → Iceberg needs a bounded Kafka reader, an Avro decoder and a battle-tested Iceberg writer, and Spark has all three in one session. Writing a Kotlin service against the Iceberg Java SDK would have been 500+ lines and another JVM to keep alive; the Spark container idled at near-zero and woke every five minutes until the v3 ingest retired, and wakes every five minutes again for `kraken-trades` since phase 004.

**Iceberg REST, on the second attempt.** v2 ran a file-based Hadoop catalog because REST cost a day of version fights and bought nothing on one node ([ADR-013](../adr/ADR-013-pragmatic-iceberg-version-strategy.md)). It did not survive the lake becoming the system of record: a file catalog has no atomic commit, no multi-writer, and ClickHouse cannot read it. Lakekeeper replaced it ([ADR-023](../adr/ADR-023-lakekeeper-rest-catalog.md)), and the bind-mounted warehouse went with the v2 offload.

**An orchestrator kept, repurposed, then replaced.** [ADR-008](../adr/ADR-008-eliminate-prefect-orchestration.md) argued for deleting the orchestrator, and was right about the workload it described, five cron-triggered OHLCV jobs that materialized views absorbed entirely. What replaced that workload is a batch ingest that needs retries, run history, concurrency control and a place to see failures. See [MIGRATION-JOURNEY.md](../MIGRATION-JOURNEY.md).
That job then moved to Airflow 3, the orchestrator the platform plan chose, with the same
dispatch ([ADR-034](../adr/ADR-034-airflow-3-replaces-prefect.md)); the orchestrator before
it is archived in [`legacy/prefect/`](../../legacy/prefect/README.md).

**Trino beside Spark, not instead of it.** [ADR-006](../adr/ADR-006-spark-batch-only.md)
rejected Trino as a replacement for Spark's ETL, and that still holds: every job that needs
Kafka offsets, the writer lock or code per record stays in Spark. Trino does two other jobs:
it serves SQL over the lake to every client, through a catalog that cannot commit, and it is
the engine dbt builds the consumer marts on, outside the ingest's container
([ADR-035](../adr/ADR-035-trino-and-dbt-for-marts.md),
[ADR-044](../adr/ADR-044-producer-lake-and-domain-mart-warehouses.md)).

## Not in the stack

No query engine beyond ClickHouse, Spark SQL, Trino and the in-process DuckDB of the `tools` image's parity checks (the research notebooks' DuckDB was archived with them, [`k2lake.py`](../../legacy/v3-lake-ingest/notebooks/k2lake.py)), no Kubernetes, no service mesh, no distributed tracing. The v1 stack's Kafka, Confluent Schema Registry, Spark Structured Streaming and Kafka UI are all gone, as are v1's DuckDB query layer and its FastAPI service; that codebase is archived at [`legacy/v1/`](../../legacy/v1/README.md). FastAPI is back since phase 003 as k2-api, a read-only REST door with no state of its own, every data read a Trino query run as the caller.
