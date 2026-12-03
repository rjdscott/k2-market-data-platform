# 11. Observability

> **You will learn** what is measured, which rules watch it, and how each failure mode was proven.
> **Read this if** operators, anyone adding an alert.
> **Before this** chapter 04.

Prometheus scrapes capture, Redpanda, Airflow (through its statsd exporter), cAdvisor, Grafana and
Alertmanager; it does not scrape Trino, k2-api, Lakekeeper, MinIO or Spark, which show only through
their containers (cAdvisor) and through the product runs that use them. The 18 static rules in
`docker/prometheus/rules/` carry runbooks and 12 of them carry `promtool` cases; each release adds three
compiled alerts per product DAG beside them. The Grafana dashboards in `docker/grafana/dashboards/` ship from
the repo, and the failure modes those rules watch are induced on purpose with timed recovery.
Alertmanager routes every firing alert to one Slack channel, so each runbook can follow its alert
to where it arrives ([where-an-alert-goes.md](../runbooks/where-an-alert-goes.md)). Operator detail:
[operations/observability.md](../operations/observability.md); FMEA:
[failure-modes.md](16-failure-modes.md).

**Retired, 2026-11-26.** The lake's signals retired with the v3 lake ingest
([ADR-056](../adr/ADR-056-unified-data-product-platform.md); code archived in
[`legacy/v3-lake-ingest/`](../../legacy/v3-lake-ingest/)): the `lake-metrics` exporter, the lake rules
and their tests, the Airflow rules that watched the old DAGs, the lake dashboard and the four lake chaos
scripts. The ClickHouse signals went with its pause
([ADR-057](../adr/ADR-057-clickhouse-hot-tier-paused-during-platform-build.md)). What remains watches
capture, Redpanda, Airflow and the containers, and since phase 004 each product through its DAG
(**Products**, below). Where this chapter describes a lake or ClickHouse signal, it is the record of what ran.

## Problem

"Is the platform healthy" is four questions, and a capture-to-lake pipeline fails each alone.

- **Staleness.** Did a venue stop sending? A stream quiet at 03:00 UTC on a thin pair looks
  exactly like a dead socket, until you ask *when* the last message arrived.
- **Loss.** Gaps, checksum failures and a full produce queue are all
  [backpressure and loss](03-data-engineering-concepts.md#backpressure-and-loss): a bounded
  buffer filling faster than it drains, so it must drop or block, surfacing away from source.
- **Lag.** [Latency](02-market-data-concepts.md#latency-and-what-it-means) here is exchange
  timestamp to our receipt, then receipt to committed lake snapshot, per tier.
- **Correctness.** [Completeness](02-market-data-concepts.md#completeness), every message
  present exactly once and in order, is checked by
  [audits as tests](03-data-engineering-concepts.md#audits-as-tests), not by a dashboard.

The trap is rate-based alerting. `rate(messages_total[5m]) == 0` reads as "nothing is arriving",
but a counter that stops incrementing yields zero for five minutes and then a series that never
changes, and if the process exits the series vanishes and the expression matches nothing:
loudest while the thing dies, silent once dead. `time() - gauge` on a timestamp inverts that,
growing without bound whether the exporter is up, frozen, or gone.

## Options

| Option | Why it lost | Reference |
|---|---|---|
| Alert on rates going to zero | Silent exactly when the fault is total: a stopped process takes its series with it, and `absent()` per stream per venue is more rules than gauges | [`rules/capture-alerts.yml`](../../docker/prometheus/rules/capture-alerts.yml) |
| Hosted APM / SaaS | Per-series billing against a three-venue book feed, egress off a single host, and a demo that expires with the trial; the budget (16 CPU / 40 GB then, 25 CPU / 48 GiB since ADR-045) is a stated constraint | [ADR-010](../adr/ADR-010-resource-budget.md) |
| Alertmanager routing with nobody on the other end | Routing config that nobody receives is untested config, so until phase 001 there was none. It came with a destination, one Slack channel the owner reads, and a test of the whole path to a stand-in for it (`make alert-test-standin`) | [`alertmanager.yml`](../../docker/alertmanager/alertmanager.yml) |
| **Alert rules as code, each with a runbook and a unit test, proven by chaos** (chosen) | Every rule is reviewable in a diff, its threshold is asserted by `promtool`, and the fault it names has been injected and timed | [`rules/`](../../docker/prometheus/rules/), [`scripts/chaos/`](../../scripts/chaos/), [failure-modes.md](16-failure-modes.md) |

## Decision

**We treat alert rules as code with a runbook and a unit test, and prove them by injecting
the fault, because an alert nobody has seen fire is a guess.** Thresholds are asserted by
`promtool test rules` in CI, so a threshold change that breaks the semantics fails the build
rather than the next incident, and every "age" is a timestamp aged in PromQL so a dead exporter
reads as a growing age, not a missing series. The claim is narrow: these faults were injected
and measured on the dates in `scripts/chaos/results/`, not nightly.

## How it works

```mermaid
flowchart TB
  C["capture ×3 · :8082<br/>k2_capture_*"]
  R["Redpanda · :9644"]
  S["airflow-statsd · :9102<br/>scheduler and task metrics"]
  A["cAdvisor · :8080<br/>CPU, memory, cgroup limits per container"]
  P["Prometheus v3.2<br/>rules/*.yml + the release's product-alerts.yml"]
  G["Grafana 11.5<br/>dashboards from the repo"]
  M["Alertmanager v0.35<br/>to one Slack channel"]
  X["scripts/chaos/*.sh<br/>induce · time · record"]
  C & R & S & A --> P --> G
  P -->|"firing alerts"| M
  X -.->|"proves"| P
```

- **Capture** exports counters per venue and stream (`messages`, `bytes`, `gaps`,
  `checksum_failures`, `resyncs`, `reconnects{reason}`, `produce_errors{reason}`,
  `precision_loss`), the `exchange_to_recv_seconds` histogram with buckets to 30 s, and
  `last_message_ts_seconds` per stream so staleness is `time() − gauge`, not a rate.
- **Lake** metrics, retired with the ingest, came from Iceberg snapshot summaries, read over
  the catalog's REST API with `urllib` (`metrics.py`, archived; PyIceberg's `PyArrowFileIO` costs
  122 MB of RSS on import alone, against a 128 MB container limit): last commit timestamp,
  `max_kafka_ts`, backlog offsets, last compaction, rows / files / bytes per table. If the catalog
  was down the gauge froze and the age grew: the alert you want. Findings were counts stored on
  the commits to the lake's audit table. The ingest's were aged out after 15 minutes:
  `k2_lake_offset_gaps_total`, `k2_lake_unresolvable_schema_ids_total` and
  `k2_lake_batch_audit_failures_total`, the last from the check stage 1 ran on every batch it
  committed ([ADR-047](../adr/ADR-047-ingest-batch-audit-after-publish.md)). The newest
  maintenance run's failures were `k2_lake_audit_failures_total`.
- **ClickHouse** shipped its own `/metrics`, and two gold-feed rules watched
  `ClickHouseProfileEvents_KafkaMessagesFailed` and topic movement versus table growth, until
  the pause removed the scrape job, the rules and the dashboard (ADR-057).
- **Products** are watched through their DAGs, from the Airflow metrics the statsd exporter serves.
  `k2gen` compiles three rules per product DAG into each release's `compiled/prometheus/product-alerts.yml`,
  which Prometheus reads through its release pointer: `ProductRunFailed_<dag>` (a run ended failed in
  the last 15 minutes), `ProductStale_<dag>` (no successful run within a window the release derives from
  the schedule, 15 minutes for `kraken_trades`, and no `maintain` or `compact` running), both critical for
  a product with a gold or mart table and warning for one that only feeds others, and
  `ProductRunSlow_<dag>` (warning, a successful run over 80 % of the DAG's timeout). The last two read
  the run-duration summary's quantile series, not its `_sum` and `_count`, which an exporter restart
  starts again from the next run.
  Each names [airflow-scheduling.md](../runbooks/airflow-scheduling.md) as its runbook; v3.0.0-beta.4
  compiles 45 for its 15 DAGs. They are golden-tested in `make test-k2gen`, and
  `platform/k2gen/tests/promtool/product-alerts_test.yml` is their `promtool` case, run by hand with the
  command in its header. A product's state (`complete`, `partial`, `degraded`) is on its catalog page
  only; no series carries it ([chapter 23](23-crypto-as-products.md)).
- **Rules** are one file per running tier, capture and Airflow, plus `platform-alerts.yml` for the
  disk the Docker volumes share (Redpanda's own disk gauges) and `alertmanager-alerts.yml` for the
  path to Slack itself, each rule with a severity and, bar `AirflowTaskFailed`,
  `AlertmanagerNotificationsFailing` and `ContainerRestarted`, a `for`; the lake and ClickHouse files went with their tiers. Every
  rule carries a `runbook` annotation that gate (d) of `check-docs.sh` resolves to a file and
  gate (d2) requires; unit tests sit in `docker/prometheus/tests/*.test.yml` and
  `rules/tests/*_test.yml`, both run by gate (c2).
  Prometheus loads rules at start or `SIGHUP`, so the docs say so.
- **Containers**: cAdvisor reports each container's CPU and memory, and the limits compose gave
  its cgroup, so the K2 Resources dashboard plots use against limit with no limit typed twice.
- **Dashboards** are JSON in `docker/grafana/dashboards/`: pipeline overview, capture, Airflow,
  resources; the lake and ClickHouse dashboards went with their tiers. All query Prometheus; no
  ClickHouse datasource is provisioned. The archived notebooks and the retired three-way
  `make parity-ohlcv` used ClickHouse's read-only `quant` user.
- **Chaos** scripts in `scripts/chaos/` stop or corrupt one thing, watch the alert that should
  fire, time recovery, and append a row to `scripts/chaos/results/`; on the live stack they cover
  capture and Redpanda. Since phases 002 and 004 the product faults (a corrupt file, a failing test,
  Trino stopped mid-build, a killed Kafka load, a topic trimmed past the resume point, an unknown
  symbol, a paused input) run on throwaway lakes of a compiled release, each printing one PASS or FAIL
  line per claim, and a deploy mid-run on the live stack ([`scripts/chaos/README.md`](../../scripts/chaos/README.md),
  [chapter 16](16-failure-modes.md#product-tier-since-phase-004)). The lake scripts, archived with the ingest, measured lake ingest killed 42 s, MinIO
  stopped 38 s, Lakekeeper stopped 37 s
  ([benchmarks § MTTR](../benchmarks/2026-08-27.md#mttr)); the ClickHouse scripts, removed with
  the pause, measured ClickHouse stopped for 150 s, `ClickHouseDown` at 160 s and healthy 7 s
  after restart, and a corrupt feed record isolated in
  4 s ([`scripts/chaos/results/2026-08-27.tsv`](../../scripts/chaos/results/2026-08-27.tsv)).

## Practices

| Practice | Where it is enforced |
|---|---|
| Alerts carry their runbook | Every rule, as a `runbook` annotation. Two gates, because one was not enough: `check-docs.sh` (d) checks the paths present resolve, (d2) checks every `- alert:` has one at all. Until 2026-09-03 only (d) existed and the 6 ClickHouse rules carried no annotation, passing a gate by having nothing to check, while this row claimed 22 of 28 were covered |
| Alert thresholds unit-tested | the alert names asserted in `tests/*.test.yml` and `rules/tests/*_test.yml`, run by `promtool` in `check-docs.sh` and CI `docs`, 12 of the 18 static rules; the compiled product rules against their goldens in `make test-k2gen`, their `promtool` case by hand |
| Staleness as timestamp, not rate | `k2_capture_last_message_ts_seconds`; `CaptureFeedStale` (the lake's `LakeCommitAgeHigh` on `k2_lake_last_commit_ts_seconds` retired with the ingest) |
| Counters carry the reason | `reconnects_total{reason}`, `produce_errors_total{reason}` |
| Build provenance exported | `k2_capture_build_info{git_sha}` |
| Alerts proven against the fault they name | `make chaos`; each `16-failure-modes.md` row cites the script and the measured time |
| Dashboards versioned | provisioned from JSON in the repo, not hand-edited in the UI |
| Least-privilege reads | the archived notebooks and the retired three-way `make parity-ohlcv` used ClickHouse's `quant` readonly profile; today's parity checks read the lake with the tools key alone ([`mk/parity.mk`](../../mk/parity.mk)); Trino's lake catalog is read-only at the connector ([19](19-lakehouse-and-domain-warehouses.md)) |

## Trade-offs

- **One channel, no paging.** Every alert goes to one Slack channel, with no rotation or escalation:
  deliberate for one operator. While Alertmanager or the host is down nothing is routed, and no
  watcher outside the host notices; `AlertmanagerDown` shows only in Prometheus and Grafana.
- **No SLOs.** Thresholds are per-alert `for` windows sized from measurement, not error
  budgets. Per-product objectives with burn-rate alerts, each target citing a benchmark window of
  at least 24 hours, are phase 002 of the
  [plan to release](../plans/2026-11-26-unified-product-platform-to-release/002-controls-alerts-release-engineering.md),
  not built yet.
- **Scrape gaps during chaos** are part of the record: a stopped broker shows as `up == 0`
  and the FMEA rows state what was lost versus delayed.
- **Coverage is not uniform.** Not every alert is named by a `promtool` case. Every one
  carries a `runbook` annotation, required since gate (d2) was added on 2026-09-03, when the
  six ClickHouse rules gained theirs.

## Key points

- Health is four questions, not one: staleness, loss, lag, correctness.
- Export timestamps and age them in PromQL. A rate to zero is quietest when the fault is worst.
- A rule with a runbook and a `promtool` case is reviewable; one without is never noticed.
- Chaos turns the FMEA recovery column into dated measurements; paging stays a stated omission.
