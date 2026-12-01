# Testing

The unit suites cover the pure logic that is easy to get wrong and cheap to test (fixed-point
conversion, book state, per-venue frame decoding, config loading, offset bookkeeping, the
Avro↔ClickHouse contract, the compiler, the access rules, the deploy and the gates); proofs on
throwaway containers and `make spine-e2e` cover what needs a lake or a Trino; manual failure-mode
testing covers what needs the live stack. Where that leaves gaps, they are listed below rather than
papered over.

```bash
make test             # every suite below but spine-e2e: python, rust, clickhouse, trino, dbt, notebooks, k2gen, airflow, connectors, api, platform, release alerts
make test-python      # contract, lake-offset, wire-format, bars, the connector's and the scripts' tests (needs uv)
make test-rust        # capture unit + replay integration tests (runs in rust:1.100.0-bookworm)
make test-trino       # a compiled release's rules on a throwaway Trino and Lakekeeper: default deny, exact names, writer fenced from writer
make test-dbt         # lint, parse, compile, the manifest check, then each compiled product built with its unit tests on a throwaway lake, then k2_as_of's unit tests there (Docker; about 8 min in CI run 46735138398)
make test-airflow     # inside the Airflow image: the DAG factory, the one-shot operator, every dbt package at the version dbt/ pins
make test-connectors  # the fetch container's address guard and run contract (docker/fetch/fetch.py), every lookup and socket faked
make test-api         # k2-api's tests and ruff from its own lock (services/k2-api/); a fake at its one Trino client
make test-platform    # the run-records client, the catalog site generator and the dbt wrapper: fakes only, no stack
make spine-e2e        # the release and rules spine end to end on throwaway containers: run at merge points, not per step
```

`make spine-e2e` is the project's merge-point practice and has [a page of its own](spine-e2e.md): its nine stages, how to read a failure, and why it is not in CI.

## Inventory

Counted on 2026-12-02 from the last lines of main's CI run 46735138398 (commit `24939f3`), each
suite's own test runner: the Python counts per file are what `pytest --collect-only -q tests`
prints (1841 in all, the same as that run's `1841 passed`), the Rust counts are that run's
`test result` lines (81 in all).

| Suite | Count | Location | What it covers |
|-------|------:|----------|----------------|
| Rust, capture lib unit | 55 | [`services/capture-rust/src/`](../../services/capture-rust/src/) | `decimal`, `record`, `config`, `ws`, `book`, `resync`, `sink`, `metrics`, `exchanges/{binance,kraken,coinbase}`, fixed-point conversion, book state, per-exchange framing |
| Rust, capture binary unit | 10 | [`services/capture-rust/src/main.rs`](../../services/capture-rust/src/main.rs) | The healthcheck's staleness parsing and per-stream bounds, the "green while the primary feed is dead" bug and its opposite; the book switch's streams and series, Binance's ping and pong watchdog, the scheduled reconnect |
| Rust, book switch integration | 4 | [`services/capture-rust/tests/book_switch.rs`](../../services/capture-rust/tests/book_switch.rs) | The `book_capture` switch through the public API ([ADR-050](../adr/ADR-050-order-book-capture-paused-during-platform-build.md)): each venue's subscriptions with it off and on, and every synthetic fixture replaying to its golden hash either way |
| Rust, capture replay integration | 12 | [`services/capture-rust/tests/`](../../services/capture-rust/tests/) | `replay.rs` (2), `replay_binance.rs` (2), `replay_coinbase.rs` (2), `replay_failures.rs` (3), `replay_cli.rs` (3), synthetic golden-fixture replay through the same `handle_frame()` path live capture runs; `make record-fixtures` runs the first three over real sessions recorded locally |
| Python, v3 data contracts | 41 | [`tests/test_contracts.py`](../../tests/test_contracts.py) | Structural checks on `schemas/avro/*.avsc` and `config/instruments.yaml`, sibling `logicalType`, fixed-point prices, nullable defaults, duplicate/malformed canonical symbols |
| Python, lake offsets | 69 | [`tests/test_lake_offsets.py`](../../tests/test_lake_offsets.py) | `docker/lake/offsets.py`: the exactly-once bookkeeping written into the Iceberg snapshot summary, encode/decode round-trips, next-offset arithmetic, gap detection (ADR-022) |
| Python, wire format | 20 | [`tests/test_wire_format.py`](../../tests/test_wire_format.py) | `docker/lake/wire.py`'s framing, and the contract between `schemas/avro/*.avsc` and the ClickHouse DDL, CLAUDE.md's schema-change rule, executable |
| Python, the fetch container | 160 | [`tests/test_fetch.py`](../../tests/test_fetch.py), also `make test-connectors` | `docker/fetch/fetch.py`: the address guard (https on 443, `allowHosts`, public unicast only, at most five redirects followed by hand, the 64 MiB cap, the deadline) and the run contract's exits 0, 10, 20, 30 and 1, with every lookup and socket faked |
| Python, everything else | 1551 | [`tests/`](../../tests/) | bars, the lake's book, instruments and empty batch, the connectors as pure flows, `scripts/deploy.py`, the gate scripts (`check-budget`, `check-docs`, `check-env`, `health`, `drop`, `backup-lake`), and `test_synthetic_fixtures.py` (the committed fixtures are what the generator writes) |
| k2gen | 1655, 4 skipped | [`platform/k2gen/`](../../platform/k2gen/), `make test-k2gen` | the compiler's checks, its emitters against their goldens, each check made to fail |
| Airflow image | 115 | [`docker/airflow/tests/`](../../docker/airflow/tests/), `make test-airflow` | the DAG factory and the one-shot operator; every package in the dbt virtualenv at the version `dbt/uv.lock` pins, and the dbt packages installed from `dbt/package-lock.yml` |
| k2-api | 269 | [`services/k2-api/tests/`](../../services/k2-api/tests/), `make test-api` | the routes, keys and status codes against a fake at the one Trino client that enforces the compiled rules of a release |
| Run records and catalog site | 77 | [`platform/runs/`](../../platform/runs/), [`platform/catalog-site/`](../../platform/catalog-site/), `make test-platform` | the one client every writer of the run records uses; the catalog site's pages, escaping and atomic publish |
| The dbt wrapper | 199 | [`docker/dbt-runner/`](../../docker/dbt-runner/), `make test-platform` | `k2_dbt.py`'s order (orphans, reconcile, resolve, build, restore, publish) and exit codes 0 to 4 against fakes |
| Parsers | 122 | `domains/<domain>/parsers/`, `make test-platform` | each product's registered parser and its audits, over synthetic fixtures |
| dbt | not counted | [`dbt/`](../../dbt/) | Each product's models and unit tests live in its contract, `contracts/<domain>/<product>/models/` and `unit_tests.yml`; `make test-dbt` builds every product with them on a throwaway lake. The v3 marts and their tests are archived in [`legacy/v3-lake-ingest/`](../../legacy/v3-lake-ingest/) |
| Archived v2 Kotlin | 20 | [`legacy/v2-kotlin/`](../../legacy/v2-kotlin/README.md) | `TradeNormalizerTest` (7), `InstrumentsLoaderTest` (13). `make test-legacy-kotlin` runs them; deliberately **not** part of `make test` and not run in CI |
| Legacy v1 | 180 | [`legacy/v1/tests/unit/`](../../legacy/v1/tests/unit/) | Archived. Kept for reference; not run in CI |

## Proofs on throwaway containers

Each is a script under [`scripts/verify/`](../../scripts/verify/) that proves one part of the run
path on containers of its own, never the stack, and prints one `PASS` or `FAIL` line per claim
and a total; exit 0 only when none failed. They need Docker and are not in `make test` or CI: run
the one whose part a change touches.

| Script | What it proves |
|--------|----------------|
| `storage-keys.sh` | on a lake made by the real `docker/lake/init-lake.sh`: one MinIO user per engine with only its own policy, every warehouse unsigned, a rerun changes nothing, Spark writes warehouse `k2` on its key, the maintenance key expires and cannot write, every storage-key row of the access suite, Trino on its scoped key |
| `oneshot-slots.sh` | the one-shot operator on a throwaway Airflow: four LocalExecutor slots and the pools `lake_spark` 1, `fetch` 1, `dbt` 2 hold; a killed task leaves no container; fetch sees its own DAG's spool directory alone and runs on `k2-egress`, where the project's database does not resolve |
| `dbt-wrapper.sh` | the dbt wrapper in its own image, as the operator runs it, on a throwaway lake: a pass moves the tested tag, a failed test rolls back while a reader polling every 50 ms never sees a failed row, a killed run is reconciled, a changed or retyped column |
| `catalog-site.sh` | offline: a trial release's catalog site, a page per product, no outside link, no secret-looking text, and a planted secret fails the check; since phase 006 every product and column in `search.html`, each page's lineage, quality and readers sections, exactly one script in the tree (`search.js`, byte for byte `search.py`'s), and `run-facts.json` of its shape with no principal, base name or query text; with a release and a site directory, checks that site |
| `api-schema.sh` | every catalog document k2-api serves validates against the frozen schema, and `/v1/openapi.json` declares OpenAPI 3.1.0; `--release <dir>` checks a release with no k2-api |
| `kafka-path.sh <release dir> a\|b\|c\|d` | phase 004's Kafka connector, each task the release's own `connector.py`, on a throwaway lake with a Redpanda and the synthetic fixture product `market-capture.kafka-fixture` (frames from `services/capture-rust/tests/fixtures/synthetic-kraken-20s.jsonl`). Group a: one load lands every frame and stages the trades, staged plus skipped equal to landed; kills before and after the landing commit and a retry add nothing twice and leave no hole; Spark's own key; a corrupt frame fails `parses`; bronze carries the decoded envelope; an unaudited batch healed by the next run (a11) and a failed one never reset (a12). Group b: below the log start refused naming each partition; `--accept-data-loss` lands from the log start with the gap in `k2.kafka-gaps`, still there after a further run; a topic trimmed before the first run (b6). Group c: compaction skipped while `audit` holds a batch, then a `replace` per table; expiry keeps the newest connector snapshot; the next run resumes from it. Group d (`make rebuild`, on the phase 004 chain's own products on Kraken's raw topic, `scripts/rebuild.py`'s own code with Airflow and the scheduler's one-shot launcher as stand-ins): canonical-trades rebuilt by `--full-refresh` with `load_seq` after the old maximum, and candles' next build rewriting every window to the same values; a failing full refresh rolled back over an operator's hold; an open lock refused and `UNLOCK=1`; kraken-trades' bronze replaced from its release DDL and restaged from the landing as one batch, silver rebuilt to the same rows. On 2026-11-28: a `10 PASS, 0 FAIL`, b `5 PASS, 0 FAIL`, c `6 PASS, 0 FAIL`, before a11, a12 and b6 were added; no PASS line of their run is recorded; d `8 PASS, 0 FAIL`. Limit: a fixture product (groups a to c) and the connector run directly, not through Airflow |
| `restore-path.sh <release dir>` | `make restore-drill` (`scripts/restore.py`) on a throwaway lake with a Redpanda, the run path and the Kafka chain filled by their own steps, backed up by the backup's own code, then: refusals that leave the lake as it was (an older run, a damaged copy, the drill without `CONFIRM`, after a commit since the run, a backup set naming a table the run lacks, a restore with no product held, Postgres stopped); the drill's damage and restore, every restore table back at the backup's metadata with its rows, every landing object back, kraken-trades' bronze and the access canary's own dbt output recreated and their products and every product downstream held for rebuild in order; the drift check clean but for the canary output's two lines awaiting its rebuild; a second restore a no-op that takes those lines as awaiting; `make rebuild` in the printed order back to every trade; a rebuild table missing a data file recreated; a restore table replaced by another refused; then the canary (claims 20 to 23): no snapshot and no tag after the drill, a `make rebuild` whose key test fails (a seed row written twice) exiting 1 with its reader view dropped by the publisher and no tag, the next one passing, its tag its newest audited run record, the view the release's generated SQL, a grantee reading the seed's rows, the drift check clean. On 2026-11-28, before claims 20 to 23: `19 PASS, 0 FAIL in 661 s`, the drill's restore 32.0 s, 53.9 s with checks and damage (claim 10). On 2026-11-29, with claims 20 to 23: `restore-path: 23 PASS, 0 FAIL in 739 s`, the drill's restore 30.3 s, 52.3 s with checks and damage (claim 10). Limit: no Airflow (`--no-airflow`) and the holds written in-network, not from the host |
| `duckdb-landing.sh <release dir>` | DuckDB in the `tools` image built from the tree: its extensions load with no network; it reads the Kafka landing at a pinned snapshot with the `tools` key alone, writes nothing, on a network with no way out; `make parity-silver`'s and `make parity-ohlcv`'s scripts pass on tables the chain built with position deletes, and each fails on exactly the planted class (a column one too high and a trade left out; a volume off by one). On 2026-11-28: `7 PASS, 0 FAIL in 546 s`, the tools run's largest `memory.peak` 105 MiB of 2 GiB on synthetic frames |
| `dbt-patterns.sh <release dir>` | three dbt patterns through the real wrapper on a throwaway lake, the fixture product `reference-data.pattern-lab`: (a) type-2 history from a listing as a `table` model, the first version at `1970-01-01`, the open row at `9999-12-31 23:59:59`, a rebuild equal; (b) a held table whose rows move into silver exactly once when they resolve; (c) a `warn` test that publishes and reports `degraded`; claim 12, compaction after the tests to zero delete files and an INSERT after the optimize refused. Its last recorded run printed `10 PASS, 1 FAIL`; the failing claim was fixed and two claims added after it, and no run since is recorded, so those three claims are unproven. Limit: fixture products, not phase 004's own |
| `runrecord-expiry.sh <release dir>` | the run records' expiry ([failure-recovery.md](../runbooks/failure-recovery.md) section 9) on a throwaway lake, the release's own code in the shape the DAG factory gives each task: 60 run-record rows as `svc.runs` and 4 holds rows as `svc.operator`, one INSERT and so one snapshot each; `maintain.py` run as the factory runs it for `governance.quality-results` exits 0 with both tables in its pass and expires none, each snapshot younger than `maintain.IN_FLIGHT`; the expiry two hours on leaves each table its newest snapshot, `main` where it was and every row there, read through Spark and Trino; a following row records and reads back. On 2026-11-29: `rr-expiry: 4 PASS, 0 FAIL in 113 s`. Limit: no Airflow, and the two hours are a later time handed to `maintain.expire_snapshots`, not waited |
| `usage-listener.sh <release>` | phase 006's usage (W0-1, [ADR-064](../adr/ADR-064-query-usage-from-trinos-own-event-listener.md)) on a scratch release's Trino: the plugin is in the image; Trino starts and serves with no broker; a query never waits on a down broker; only the fields the interface keeps leave Trino; a k2-api read records the caller and `svc.api`; a broker down mid-run fails or slows no query, and delivery resumes once it is back. Its first run amended the excluded fields (three more names) |
| `usage-tick.sh [--live]` | a test principal's query appears in `query_usage` after one run of `governance.query-usage`, the query's text never landed; it is `run-path.sh` claim 23, and `--live` runs it on the stack |
| `openlineage-path.sh` | phase 006's OpenLineage path on a throwaway Airflow and Redpanda (W0-3a, [ADR-065](../adr/ADR-065-lineage-events-from-the-run-path-posted-after-each-run.md)): every task and the DAG run write valid events; a raising facet leaves the run green; `record` posts each event once and fills `openlineage_run_id`; with Redpanda frozen `record` fails after its rows and the run stays green, a later `record` posting what waited; a repost gives one silver row; the cost per task |
| `dbt-ol-path.sh <release>` | the dbt side (W0-3b), the wrapper as the one-shot operator runs it, on the access canary: a build with `--openlineage-parent` exits and publishes as one without it, its events valid against the vendored schema; a failing build exits as before, with its events; with the openlineage package hidden, the build's exit and publish are unchanged |
| `as-of-slots.sh <release>` | the day slots end to end (W0-6, [ADR-066](../adr/ADR-066-past-days-through-eight-daily-slots-each-its-own-view.md)) on the access canary: one commit moves `audited`, the slot and its marker; each reader reads a slot view under its own policy and `FOR VERSION AS OF` on one is an error; the drift check clean; `maintain` at a 1-day retention keeps every slot ref; deploy's views steps across a column change; a slot moved by an unrecorded commit is drift; a deploy to a release before the slots and back, and the rollback of a failed one; a slot past its life dropped by the canary's own `maintain`, view first |
| `key-rotation.sh <release>\|--live` | a key's rotation and revocation reach k2-api within 10 s and the key record holds both, never a secret; a `make spine-e2e` stage. On 2026-11-30, on the serving branch: `key-rotation: 5 PASS, 0 FAIL` |
| `retention.sh <release>` | retention as code ([ADR-067](../adr/ADR-067-retention-declared-per-table-and-applied-per-product.md)): the release's `maintain` on a fixture table at one day, two days on, its old snapshots expired, the newest kept, the run record naming them; a `make spine-e2e` stage. On 2026-11-30, on the serving branch: `retention: 4 PASS, 0 FAIL` |

## Running them

### Rust

```bash
make test-rust      # cargo test --locked in rust:1.100.0-bookworm, 81 tests
```

No local toolchain needed. For a tight loop use the pre-built builder image and the named
cargo/target volumes described in
[`services/capture-rust/README.md`](../../services/capture-rust/README.md), that is also
where `cargo fmt --check` and `cargo clippy --all-targets -- -D warnings` are run the way
CI runs them.

### Python

```bash
uv run --no-project --with pytest==9.2.0 --with pyyaml==6.0.4 --with fastavro==1.12.2 --with duckdb==1.4.4 pytest tests -q
```

`--no-project` keeps the run isolated from the repo's own virtualenv, so the only
dependencies are pytest, PyYAML, fastavro and DuckDB, every test is pure Python over
files, with no Spark, no catalog and no network. DuckDB (1.4.4) runs the bar SQL
`docker/lake/bars.py` builds, in `tests/test_bars.py`. [`tests/conftest.py`](../../tests/conftest.py) injects
`docker/lake` onto `sys.path`, the `docker.` package name is already claimed by the Docker
SDK, so `offsets.py` and `wire.py` are imported by module name instead.

Lint the same code the way CI does:

```bash
uv run --no-project --with ruff==0.17.6 ruff check docker/lake tests
```

## CI

[`.github/workflows/ci.yml`](../../.github/workflows/ci.yml) runs eleven jobs on every PR and
on pushes to `main`: **rust**, **python**, **contracts**, **api**, **clickhouse**, **trino**, **dbt**,
**docker** (a matrix), **compose**, **docs**, **security**. The **kotlin** job was deleted with the handlers, nothing in CI builds or
tests `legacy/v2-kotlin/`.

| Job | What it does |
|-----|--------------|
| **Rust (capture)** | `cargo fmt --check`, `cargo clippy --locked --all-targets -- -D warnings`, `cargo test --locked` on a pinned 1.98.0 toolchain, runs the 81 tests |
| **Python (lake + tests)** | `make lint`, `pytest tests -q` under `uv`, then `make test-platform` and the parsers' `pytest domains -q` |
| **k2-api (tests)** | `make test-api`: its pytest and ruff from `services/k2-api/uv.lock`, no network and no Trino |
| **Docker build** | matrix: Airflow, lake-metrics, Spark, capture, fetch, dbt-runner, tools, k2-api, with GHA layer caching; each image then runs one check of itself (the DAG tests in Airflow's, the fetch command, dbt and the wrapper's command, k2gen in tools', k2-api's `/healthz`). Every leg builds from the repo root. The Airflow leg then runs `make test-airflow`'s tests in the image it built, with `dbt/` mounted; the lake-metrics leg builds the retired exporter's Dockerfile at its archived path in `legacy/v3-lake-ingest/`, so the archive stays buildable and the leg's required name keeps reporting |
| **Trino (access rules)** | `bash scripts/trino-rules-test.sh` (`make test-trino`): k2gen compiles the good fixture set plus a same-domain twin product into a release, and `scripts/lib/throwaway-lake.sh` starts Trino 484 from that release's own `etc`, `rules.json` and `groups.txt` over a throwaway Lakekeeper, Postgres and MinIO on a network of their own, every principal logging in with a per-run password over HTTPS. The suite (`scripts/trino_rules_test.py`) is a table of named rows: each role reads exactly its policy's rows and masks and never the untested row; every base path, both catalogs, refused to every reader and stranger; views, listings, builders and publishers; every session property; `system.runtime` and query history the operator's; impersonation; the release canary; the set's own expectation rows; spike (e)'s 40 statements, writer against writer. A negative control widens one rule in place and the suite must fail; a mask or filter on a column the view lacks fails closed ([ADR-059](../adr/ADR-059-access-rules-compiled-default-deny-over-two-catalogs-per-domain.md)) |
| **dbt (marts)** | `bash scripts/dbt-test.sh` (`make test-dbt`): `sqlfluff lint`; `dbt deps`, `parse` and `compile --target trino` and the manifest check; `k2_input`'s render cases; then the real contracts compiled into a trial release and every product built by one `dbt build` with its unit tests on a throwaway lake, as its builder over HTTPS, in the order its input ports give, and the results hook's table read back against `run_results.json`; then `k2_as_of`'s boundary unit tests (`dbt/tests/k2_as_of/`) on the same lake, every one declared passing. The name is kept because branch protection requires it |
| **Compose (config validation)** | `docker compose --env-file .env.example config -q`, then `python3 scripts/check-budget.py`: prints the steady default, the bootstrap default and, for each profile a service names (`hot-gold` today), the default plus that profile: limit sums, each service's limits times its `deploy.replicas` (compose sets it from `scale` too), and fails when the bootstrap default is over 25 CPU / 48 GiB ([ADR-045](../adr/ADR-045-ceiling-25-cpu-48-gib.md)); fails any service under any profile (`--profile '*'`) without a CPU and memory limit (it would escape the budget and nothing else would notice), any image not pinned to a release (a digest, or a tag whose first number has a minor version: `rust:1-bookworm`, `postgres:15-alpine` and `nonroot` fail) in compose, a Dockerfile `FROM` or `COPY --from`, or a `docker run` in the Makefile or a script, any `pip install` or `uv run --with` without `==`, any GitHub Action not pinned by full commit SHA with its version in a comment, and any published port in any profile not bound to `127.0.0.1` |
| **Docs** | `bash scripts/check-docs.sh`, eleven failing gates: links, forbidden words (held as salted hashes in `scripts/check_docs.py`), promtool check and test, runbook annotation paths and presence, capacity-model gate, no plan checkboxes, no em-dash on lines added since `origin/main` (so the job checks out with full history; a push to main diffs from the commit before the push), every data file generated at its hash in `tests/fixtures/SHA256SUMS` or listed in `NOTICE` and no notebook with outputs, no count of captured data in an editable Markdown file. Mermaid width only warns |
| **Security (Trivy)** | Filesystem scan of the lockfiles for CRITICAL/HIGH findings, SARIF uploaded to GitHub code scanning; then the gate: a CRITICAL with a fix available fails the job unless `.trivyignore.yaml` lists it with a reason and an expiry date (`tests/test_ci_security.py`). `legacy/` is skipped; the third-party compose images are not scanned |

No job starts the stack, so nothing in CI exercises a real Redpanda, ClickHouse or
WebSocket connection. `make test-access` and the deploy rehearsal are not in CI either: they run in
[`make spine-e2e`](spine-e2e.md), at merge points.

`make test-dbt SELECTOR=<name>` builds one product and the products its input ports name, transitively,
in their order (`scripts/dbt_order.py`, `tests/test_dbt_order.py`), on the same throwaway lake as the
whole `make test-dbt`. `SELECTOR=candles` built six products with every test passing on 2026-11-28, on
empty bronze: it proves the models compile, build in order and pass their unit tests, not that a
frame's rows reach the candles. `scripts/verify/delete-files.sh` is not a throwaway proof: it reads the
live release's dbt outputs as `svc.platform` and fails any over 24 delete files, the soak's baseline and
its end check, and has not run yet.

## What is not covered

Stated plainly, because the gaps are structural rather than accidental:

- **The live socket**, `ws.rs` covers the backoff schedule and the `recv_ts_ns` unit, but
  nothing exercises a real connect, subscribe or mid-frame disconnect. Frame *decoding* is
  well covered, because `handle_frame` is pure and the replay fixtures drive it; the I/O
  around it is validated only by running against the live venue.
- **The produce path**, `sink.rs` has one test, that `warm_up()` fetches every subject a
  record can need. Avro encoding against a real registry and librdkafka delivery reports
  are not covered; that needs an embedded broker or a registry stub.
- **Every alert**, the 10 capture rules are evaluated against live series. The capture chaos
  scripts ran once, on 2026-08-26 ([`scripts/chaos/results/2026-08-26.tsv`](../../scripts/chaos/results/2026-08-26.tsv)):
  `CaptureDown` and `CaptureProduceErrors` fired on the faults they name, with their recovery
  measured; the other eight capture rules have never been shown to fire on their fault, and
  `capture-corrupt-frame.sh` is a SKIP by design. Plan 004's six Kafka product chaos scripts ran on
  throwaway lakes on 2026-11-28, each `0 FAIL`
  ([`scripts/chaos/README.md`](../../scripts/chaos/README.md#the-kafka-product-scripts-plan-004)), but a
  throwaway has no Prometheus or Airflow, so none of the per-product alerts (`ProductRunFailed_<dag>`,
  `ProductStale_<dag>`, `ProductRunSlow_<dag>`) has been shown to fire on a fault, and none of those
  scripts has run against the live stack. Four capture rules carry `promtool` unit tests
  (`make check-alerts`), and the three `kraken_trades` product rules one more
  (`make check-release-alerts`); they pin the expression, not the recovery.
- **The ClickHouse feeds**, `make test-clickhouse` applies the `gold` DDL to a throwaway
  server and asserts on it, but the Kafka-engine feeds never read a real broker in a test.
  The hot tier is paused (ADR-057).
- **The lake's writes**, the file connector's load, audit and publish (`docker/lake/connector.py`)
  are covered as pure flows over a fake store and lake (`tests/test_lake_connector.py`), and a real
  Spark write by `storage-keys.sh`; no automated test runs a product's whole DAG on a lake (fetch
  to gold). The kept helpers (`offsets.py`, `wire.py`, `bars.py`, `books.py`) are covered as pure
  code. The Kafka connector (`docker/lake/kafka.py`) is covered as pure code by
  `tests/test_lake_kafka.py`, and against Spark, Iceberg and a Redpanda on throwaway lakes by
  `kafka-path.sh` and `run-path.sh` claims 10 to 18, each task run directly, not by Airflow. The v3 ingest's jobs and
  their tests are archived in [`legacy/v3-lake-ingest/`](../../legacy/v3-lake-ingest/).
- **End-to-end**, no automated test asserts that a trade leaving an exchange arrives in
  a product: `run-path.sh` claims 12 to 14 carry synthetic trade frames from a Redpanda topic to
  `silver_trade`, `canonical-trades` and `candles` on a throwaway lake, but nothing joins the
  capture's socket to that path in a test
  ([../operations/latency-budgets.md](../operations/latency-budgets.md)).

## Manual failure-mode suite

Six infrastructure failure modes were induced and recovered on 2026-02-19 **against the v2
stack**, broker restart, database restart, feed-handler crash, offload failure,
object-store outage and network partition. All six passed, worst MTTR 32 seconds. Those
numbers belong to the Kotlin tier and have not been re-measured since it retired, and two
of them were induced against the v2 offload, which is deleted; of those, the batch-job failure
retired with the v3 lake too, and MinIO's lake-side recovery is unmeasured; phase 004's restore
drill measured a restore of a lake whose objects are gone, on a throwaway lake only.
The capture-tier
equivalent is `make chaos`; the Kafka products' six faults are plan 004's chaos scripts, each on a
throwaway lake of its own, with their recorded results in
[`scripts/chaos/README.md`](../../scripts/chaos/README.md#the-kafka-product-scripts-plan-004). The procedures are written up as a runbook so they double as
incident response:

**[../runbooks/failure-recovery.md](../runbooks/failure-recovery.md)**

Re-run them after any change to the compose topology, healthchecks or consumer
configuration. Each mode is one command to induce and one to recover.

## Adding tests

- Rust tests live in a `#[cfg(test)] mod tests` at the foot of the module they cover;
  anything that replays a session goes in `tests/` with its synthetic fixture.
- Python tests use plain pytest with `unittest.mock`, no fixtures framework, no plugins,
  and nothing that imports pyspark. Test the pure helper next to the Spark job rather than
  the job.
- Adding an exchange means at minimum a synthetic fixture and a replay test for it, see
  [../operations/adding-new-exchanges.md](../operations/adding-new-exchanges.md).
- Tests are part of the change ([`CLAUDE.md`](../../CLAUDE.md)): non-trivial logic lands with a
  test that would fail if the logic broke, and no placeholder or tautological test.

## Related

- [setup.md](./setup.md), getting a stack running before you test against it
