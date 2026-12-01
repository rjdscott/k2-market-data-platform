# docker/lake

The lake's bootstrap and the Spark-side Python of the run path. Mounted into
`spark-iceberg` at `/home/iceberg/lake`, and read-only into the `lake-init` one-shot at
`/init`.

The old lake ingest pipeline that ran from here (the raw archive, per-venue bronze and
silver, gold, the audits, maintenance, rebuild, the lake DDL and its metrics exporter) is
retired ([ADR-056](../../docs/adr/ADR-056-unified-data-product-platform.md)) and archived
in [`legacy/v3-lake-ingest/`](../../legacy/v3-lake-ingest/). The sections that older
links to this file name are in the pipeline's own README, archived as
[`legacy/v3-lake-ingest/lake/README.md`](../../legacy/v3-lake-ingest/lake/README.md). Its
tables were dropped. What runs from here now is the run path: each product's Airflow DAG
(`docker/airflow/dags/factory.py`, which reads this directory from the pinned release as
`platform/docker/lake`) starts a Spark task per stage, and the stages are the files in the first
table. `kraken-trades` lands Kraken's raw topic through them every five minutes
([plan 004](../../docs/plans/2026-11-26-unified-product-platform/004-kraken-trades-instruments-security-master.md),
landed 2026-11-29).

## The run path

| File | What it is | Run by |
|------|------------|--------|
| `connector.py` | `load`, `audit` and `publish` for one fetched batch of a file or public-API product: land the bytes, check them, move `main` to the audited branch; a `kafka` pipeline is dispatched to `kafka.py` | the DAG's `load`, `audit` and `publish` tasks |
| `kafka.py` | the Kafka connector's load: plan the next offset range per partition, land it, stage bronze from the landing; the offsets are kept in the snapshot summary | `load` of a Kafka product (`kraken-trades`, the governance products) |
| `expire.py` | expire the snapshots a run rolled back, by id, from the dbt wrapper's list | the DAG's `expire` task |
| `maintain.py` | a product's daily snapshot expiry and old landings by `compiled/lake/retention.json`, and a Kafka product's compaction (`--compact`) | the DAG's `maintain` and `compact` tasks |
| `minio/policies/*.json` | the scoped MinIO policy of each engine key (`spark`, `trino`, `tools`, `maintenance`, `backup`, `restore`; `make engine-keys`) | `make engine-keys`, not a task |

## What else is here, and why

| File | What it is | Why it stays |
|------|------------|--------------|
| `init-lake.sh` | the `lake-init` one-shot: MinIO bucket, Lakekeeper bootstrap, warehouse `k2`, then every warehouse of the release's storage plan (`compiled/lake/storage-plan.json`, read through the trino pointer, or the release `make deploy` names in `K2_STORAGE_PLAN`; ADR-044). It creates no namespaces | the domain catalogs Trino reads need the warehouses |
| `spark_conf.py` | `lake_session()`, the one `lake` catalog config; `--smoke` round-trips one row in its own namespace and drops both | the session any Spark job on the lake opens |
| `offsets.py` | exactly-once offset bookkeeping, pure | `kafka.py` and `maintain.py` import it |
| `wire.py` | the Confluent framing, as a Python parser and as Spark SQL | `kafka.py` reads its framing half |
| `catalog.py` | snapshots on `main`'s lineage, the broker's offsets, the registry fetch by id | the Spark side of `offsets.py` and `wire.py`; `kafka.py` and `books.py` import it |
| `bars.py` | event bars as SQL in two dialects, with a pure Python reference | kept for reuse, as the plan says; the run path does not import it |
| `books.py`, `book.py`, `instruments.py` | the book replay, its pure core, the registry loader it uses | kept for reuse, as the plan says; the run path does not import them, and every table `books.py` names is retired |

Plan [000](../../docs/plans/2026-11-26-unified-product-platform/000-clear-the-ground.md),
Wave 3, step 5, names what stays. The tests are `tests/test_lake_*.py`, `tests/test_bars.py`
and `tests/test_wire_format.py` (`make test-python`).
