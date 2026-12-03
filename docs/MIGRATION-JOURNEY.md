# Migration Journey: v1 to v2 to v3

This is the honest version: what was predicted, what shipped, what was quietly abandoned, and what the numbers actually came out as. The as-built system is described in [architecture/README.md](architecture/README.md); the reasoning behind each move is in [decisions/](adr/).

---

## Why v2 existed

v1 worked. It was a complete Python lakehouse, Binance and Kraken WebSocket clients → Kafka + Confluent Schema Registry → five always-on Spark Structured Streaming jobs → Iceberg on MinIO → DuckDB → FastAPI, orchestrated by Prefect. It is still in the repo under [`legacy/v1/`](../legacy/v1/README.md).

It also consumed **35–40 CPU and 45–50 GB across 18–20 containers**, against a mandate of **16 cores / 40 GB on one host**. More than 2x over on both axes.

The cost was concentrated. Spark alone, master, two workers, five streaming jobs, was ~14 CPU / 20 GB, and those jobs were doing stateless per-record transforms at roughly 138 msg/s. A distributed computation framework was being paid for, in full, to not distribute anything.

The pre-work included an explicit check on whether tuning could close the gap:

| v1 tuning option | CPU saved | Enough? |
|---|---|---|
| Drop one Spark worker | ~3.5 | No, still ~32 |
| Cut Spark executor memory | 0 (RAM only) | No |
| Remove Kafka UI | 0.5 | Negligible |
| Remove one streaming job | ~3 | No, still ~29 |
| **Best case, 1–2 weeks of tuning** | **~7.5** | **No, still ~28** |

Conclusion at the time, and it held: *the 16-core constraint requires architectural change, not configuration tuning.* v2 was built greenfield rather than migrated incrementally.

---

## Phases

```mermaid
timeline
    title v2 build, Feb 2026
    Feb 09 : P1 Infrastructure baseline : P2 Redpanda migration
    Feb 10 : P3 ClickHouse foundation : P6 Kotlin feed handlers
    Feb 11 : P4 Streaming pipeline via MVs
    Feb 12-18 : P5 Cold tier, Prefect 3, maintenance
    Feb 19+ : P7 Integration hardening
    Not started : P8 Query API
```

| # | Phase | Shipped | Outcome | ADRs |
|---|---|---|---|---|
| 1 | Infrastructure baseline | Compose skeleton, Redpanda + Console, Prometheus, Grafana, health checks | ✅ Done in 1 day against a 1-week estimate. 1.09 GB idle vs a 12.75 GB budget | [001](adr/ADR-001-replace-kafka-with-redpanda.md), [010](adr/ADR-010-resource-budget.md) |
| 2 | Redpanda migration | Single-broker Redpanda v25.3.4, built-in schema registry, explicit topic init | ✅ Kafka + Confluent Schema Registry both deleted; startup 15–30 s → 2–5 s | [001](adr/ADR-001-replace-kafka-with-redpanda.md) |
| 3 | ClickHouse foundation | Kafka-engine queues, bronze/silver/gold DDL, Kraken added as second exchange | ✅ live trades through all layers, 0 errors over 90 min | [003](adr/ADR-003-clickhouse-warm-storage.md), [009](adr/ADR-009-medallion-in-clickhouse.md), [011](adr/ADR-011-multi-exchange-bronze-architecture.md) |
| 4 | Streaming pipeline | Bronze → Silver → Gold entirely as materialized views | ✅ **The planned Kotlin Silver Processor was never built**, MVs made it unnecessary, saving a service | [004](adr/ADR-004-eliminate-spark-streaming.md), [009](adr/ADR-009-medallion-in-clickhouse.md) |
| 5 | Cold tier / Iceberg | 10 Iceberg tables, Spark offload with PostgreSQL watermarks, Prefect 3 deployments, daily compaction + audit | ✅ an offload run in 16 s at 236k rows/s <!-- counts-ok: platform throughput, not market data --> ([v2 baseline](benchmarks/2026-02-19-v2-baseline.md)), 12:1 zstd compression, 99.9%+ warm/cold consistency | [006](adr/ADR-006-spark-batch-only.md), [007](adr/ADR-007-iceberg-cold-storage.md), [013](adr/ADR-013-pragmatic-iceberg-version-strategy.md), [014](adr/ADR-014-spark-based-iceberg-offload.md), [017](adr/ADR-017-iceberg-maintenance-pipeline.md) |
| 6 | Kotlin feed handlers | Ktor WebSocket clients, dual raw+Avro producers, shared instrument registry | ✅ Built early, during Phase 3, to unblock end-to-end validation. 0.034 CPU / 134 MiB measured for Binance | [002](adr/ADR-002-kotlin-feed-handlers.md) |
| 7 | Integration hardening | Latency benchmark ✅, resource burn-in 🟡, failure-mode testing ✅, monitoring ✅, runbooks ✅ (8: failure-recovery, iceberg-offload-{failure,lag,performance,monitoring,watermark-recovery}, iceberg-scheduler-recovery, redpanda) | 🟡 4 of 5 steps complete; remaining: 24 h burn-in, 5×/10× load test, Alertmanager routing | [015](adr/ADR-015-clickhouse-lts-downgrade.md), [016](adr/ADR-016-add-coinbase-exchange.md) |
| 8 | Query API |, | ⬜ Not started | [005](adr/ADR-005-kotlin-spring-boot-api.md) |

---

## Measured outcomes

### Resources

| | v1 | v2 as-built | Change |
|---|---|---|---|
| CPU limits | 35–40 cores | **15.1** | −57 to −62% |
| RAM limits | 45–50 GB | **21.875 GB** | −51 to −56% |
| Long-lived services | 18–20 | **14** (+2 one-shot) | −22 to −30% |
| Always-on Spark | 14 CPU / 20 GB | 0 (batch only) | −100% |
| Python processes | 4 | 0 in the data path | Prefect remains, control plane only |
| Trade → queryable | 5–15 min | **<200 ms p99** | >1000x |

Fits the mandate on both axes, with 0.9 CPU and 18.125 GB of headroom. (v3's capture tier runs alongside the
Kotlin handlers it replaces on `feat/v3-lake-tier`, and the v3 lake tier stands where the v2
offload was, for 16.10 CPU / 23.125 GiB across 18 long-running services (+4 one-shot) as
deployed on that branch; see [architecture/README.md](architecture/README.md) and the
postscript at the end of this file.)

### Latency

Exchange timestamp → `silver_trades.ingestion_timestamp`, 1-hour window, 2026-02-19:

| Exchange | p50 | p95 | p99 | Max | n |
|---|---|---|---|---|---|
| Binance | 91 ms | 183 ms | **191 ms** | 193 ms | 12 |
| Coinbase | 87 ms | 188 ms | **197 ms** | 199 ms | 13 |
| Kraken | 71 ms | 162 ms | **170 ms** | 172 ms | 12 |

**Read these with the caveat attached.** The stack was cold-started and each sample is 12–13 trades. They are directionally right, the ~80 ms network RTT to the exchanges dominates, and bronze → silver is below measurement resolution, but they are not statistically load-bearing. The 24-hour burn-in that would fix that is still unfinished, and the 5x / 10x replay scenarios were never run.

### Failure modes

All six scenarios tested 2026-02-19; all passed, all inside target MTTR.

| Failure | Injected by | MTTR | Result |
|---|---|---|---|
| Redpanda restart | `compose restart redpanda` | ~10 s | All 3 ClickHouse consumers resumed, offsets intact |
| ClickHouse restart | `compose restart clickhouse` | ~32 s | Silver resumed; no gaps |
| Feed handler crash | `compose stop feed-handler-binance` | ~30 s | Kraken and Coinbase unaffected, isolation confirmed |
| Offload killed mid-run | kill Spark container | next 15-min cycle | Watermark held; no duplicates |
| MinIO down | `compose stop minio` | ~5 s | Hot tier kept ingesting; cold tier deferred cleanly |
| Network partition | `docker network disconnect` | ~20–30 s | Consumers resumed from last committed offset, no corruption |

Worth noting what this does *not* prove: every recovery is "restart the container and the offsets are fine." There is no replication anywhere in the stack. The system is resilient to process failure, not to host or disk failure.

---

## Predictions vs reality

The v2 investment analysis and ADRs were written on 2026-02-09, before any code. Scoring them afterwards is the most useful thing in this document.

| Predicted | Reality | Verdict |
|---|---|---|
| E2E latency <200 ms | p99 191 / 197 / 170 ms | ✅ Hit, with a small-sample caveat |
| Query latency 2–5 ms (from 200–500 ms) | Never measured | ❓ Unverifiable, no API was built, no query benchmark exists |
| 5,000+ <!-- counts-ok: the v1 design's own target, not measured --> msg/s per feed handler (36x) | Handlers run at 100–200 trades/s because that is what the exchanges send; headroom untested | ❓ Unverified |
| Feed handler p99 2 ms, broker p99 5 ms | Only end-to-end was instrumented | ❓ Unverified per-segment |
| Cold tier freshness 24 h → ~1 h | 15-minute offload cadence | ✅ Beaten by 4x |
| Prefect eliminated ([ADR-008](adr/ADR-008-eliminate-prefect-orchestration.md)) | **Retained**, 3 containers, 2.5 CPU / 2.5 GB. It stopped scheduling OHLCV (MVs took that) and started scheduling the Iceberg offload, a job that genuinely needs retries, run history and a work pool | ❌ Reversed, correctly |
| Kotlin Silver Processor (1.0 CPU / 512 MB) | Never built. A materialized view did the same transform in-database, sub-millisecond | ❌ Deleted from the plan mid-Phase-4 |
| A Kotlin JVM API replaces the v1 FastAPI service ([ADR-005](adr/ADR-005-kotlin-spring-boot-api.md)) | Never built. The analysis itself ranked it 3/10 ROI and noted it *costs* +0.5 CPU | ❌ Correctly skipped |
| Four-layer medallion: Raw → Bronze → Silver → Gold | Three layers. The Kafka-engine queue holds raw in flight but nothing persists it | ❌ Scoped down |
| Iceberg REST catalog + PostgreSQL metadata | Hadoop file catalog on a bind mount. REST cost a day of version fights and bought nothing on one node ([ADR-013](adr/ADR-013-pragmatic-iceberg-version-strategy.md)) | ❌ Simplified |
| One feed-handler service | Three containers, one per exchange, from a single image | ❌ Changed, cross-exchange blast-radius isolation was worth 2 extra containers, and the failure test proved it |
| 15.5 CPU / 19.5 GB across 11 services | 15.1 CPU / 21.875 GB across 14 services (+2 one-shot) | ~ CPU came in under; RAM over by 2.375 GB, mostly Prometheus and the third exchange |
| Two exchanges (Binance, Kraken) | Three, Coinbase added in Phase 7 ([ADR-016](adr/ADR-016-add-coinbase-exchange.md)) | ✅ Scope grew, budget held |
| ClickHouse 26.1 (latest) | 24.3 LTS, 26.1 broke Spark JDBC ([ADR-015](adr/ADR-015-clickhouse-lts-downgrade.md)) | ❌ Newest lost to compatible |

Pattern in the misses: **every prediction that was wrong was wrong in the direction of over-building.** Nothing that got cut turned out to be needed. Two of the three services that were planned and never written (Silver Processor, JVM query API) were replaced by features already present in components that were already running.

---

## What was left at the end of v2 (as of 2026-08)

This section is the state when v2 shipped, kept as written in spirit and not the state today; the v3 section at the end says what became of each item.

**Phase 7, hardening (in progress then)**
- 24-hour resource burn-in: sampling loop ran, results never collected. Without it the latency figures stay caveated and the resource numbers stay limits-on-paper rather than observed steady state.
- Alert fire test: 17 rules were loaded and none had been triggered on purpose.
- 5 operational runbooks and doc finalisation.

**Phase 8, query API (not started then)**
No read interface existed beyond `clickhouse-client`, the HTTP interface on `:8123`, and Spark SQL over Iceberg. This was the largest honest gap: the "2-5 ms query latency" claim could not be tested until something served queries.

**Structural, unscheduled**
Single broker, single ClickHouse node, single host, no replication. Iceberg on a bind mount rather than MinIO. Both were correct for a single-host demonstrator and both were the first thing to change if this ever needed to survive a disk.

---

## Lessons

1. **Check whether the framework is doing framework work.** Five Spark Streaming jobs cost 14 CPU / 20 GB to run stateless per-record transforms at 138 msg/s. Nothing was being shuffled, joined, or windowed across a cluster. That single observation funded the entire migration.

2. **A database that already consumes Kafka does not need a service in front of it.** ClickHouse Kafka-engine tables plus materialized views replaced five Spark jobs *and* the Kotlin Silver Processor that was supposed to replace two of them. The best service is the one you notice you don't have to write.

3. **Constraints beat intentions.** "Reduce resource usage" produces tuning. "16 cores, 40 GB, one host" produces architecture. The budget in [ADR-010](adr/ADR-010-resource-budget.md) was checked at every phase boundary, which is why the answer at the end was 15.1 and not 22.

4. **Deleting a tool and repurposing it are different decisions.** [ADR-008](adr/ADR-008-eliminate-prefect-orchestration.md) argued Prefect was two services and a UI for what amounted to five cron jobs. That was true, of the OHLCV workload. Once MVs absorbed that, the offload job appeared, and it wanted retries, run history, watermark safety and a work pool. Prefect stayed for a better reason than it was originally there for. The ADR is kept as written, unamended.

5. **Latest is not a version strategy.** ClickHouse 26.1 broke the Spark JDBC driver and cost a downgrade to 24.3 LTS; the Iceberg REST catalog cost a day before the file-based Hadoop catalog worked in ten minutes. Both are recorded ([ADR-015](adr/ADR-015-clickhouse-lts-downgrade.md), [ADR-013](adr/ADR-013-pragmatic-iceberg-version-strategy.md)) rather than quietly fixed.

6. **Idempotency is cheaper than exactly-once.** Watermarks in PostgreSQL, advanced only after a successful Iceberg append, made "kill Spark mid-run" a non-event. No transactions, no two-phase commit, no coordination, just a number that moves last.

7. **Isolate at the blast-radius boundary, not the deployment boundary.** One feed-handler image, three containers. It costs two container slots and buys the property that a Binance parser bug cannot stop Kraken, which the failure test then confirmed rather than assumed.

8. **Measure before claiming.** Three of the headline v2 predictions are still marked ❓ in the table above because nothing measured them. That is a worse outcome than a missed target, and it is why the burn-in and the fire test are the top of the remaining list rather than the bottom.

---

## Postscript: the cold tier is deleted (2026-08-27)

Everything above is the v1 → v2 record and stays as written. One line of it is no longer
true of the running stack: the Phase 5 cold tier, 10 `cold.*` Iceberg tables, the Spark
offload reading ClickHouse over JDBC, the PostgreSQL `offload_watermarks` table, the
nightly compact/expire/audit flow, the Hadoop catalog on a bind-mounted warehouse, was
deleted in v3 Phase D. So were the nine alert rules, the Grafana dashboard, the
`iceberg-metrics` and `iceberg-init` containers, and the 28 unit tests that covered the
maintenance flow. The six operational runbooks are archived unmodified in
[`legacy/v2-offload/`](../legacy/v2-offload/README.md).

Lesson 6 above, "idempotency is cheaper than exactly-once", is the one this reverses,
and it is worth saying precisely how. The watermark was not wrong; it made "kill Spark
mid-run" a non-event exactly as claimed. It was two facts in two systems, and the crash
window between writing the data and advancing the number could only be chosen, never
closed. Writing the consumed Kafka offsets *into the same Iceberg commit that writes the
rows* ([ADR-022](adr/ADR-022-exactly-once-via-snapshot-offsets.md)) removes the second
system rather than making the window smaller, and costs less code than the watermark
module it replaces. The cheaper thing turned out to be the stronger one.

The larger reversal is not about mechanism at all. Phase 5 asked how to copy ClickHouse
into Iceberg and answered it well, 236k rows/s <!-- counts-ok: platform throughput, not market data -->, 12:1 compression, 99.9% consistency, all
still true. It did not ask whether the archive should be a copy of a serving database. It
should not: the lake inherited ClickHouse's normalisation, its 7-day TTL and the two
`Array`/`Map` columns the JDBC driver could not read, so nothing in it was reproducible
from source. v3 inverts the hierarchy, Redpanda frames land in `raw.messages` verbatim
and every other tier is derived from that ([ADR-021](adr/ADR-021-raw-first-archive-and-lineage.md),
[ADR-018](adr/ADR-018-v3-lake-first-rust-capture.md)). The Outcome sections of
[ADR-014](adr/ADR-014-spark-based-iceberg-offload.md) and
[ADR-017](adr/ADR-017-iceberg-maintenance-pipeline.md) carry the full reasoning, including
why the planned 2-hour parallel run before deletion was dropped rather than run: the two
paths write different tables, from different sources, into different catalogs, so no
row-count comparison between them could have said anything either way.

Budget: steady state drops from 16.20 to **16.10 CPU / 23.125 GiB across 18 long-running
services**, one-shots from 5 to 4, bootstrap peak from 18.20 to **17.60 CPU / 24.625 GiB**
(`DOCKER_CONTEXT=default docker compose --env-file .env.example config`, limits summed,
2026-08-27).

---

## Postscript: what the first day of v3 taught (2026-08-27)

Phases C and D shipped on 2026-08-26 ([`v3-phase-c`](plans/2026-08-26-v3-quant-research-platform/002-phase-c-rust-capture.md),
[`v3-phase-d`](plans/2026-08-26-v3-quant-research-platform/003-phase-d-lake-tier.md)) and the
first 24 hours of running them found seven things the three review passes had not. Each is
recorded where the contract puts it, the ADR outcome, the runbook, the FMEA row, the
capacity-model note, and this section only tells the story in order. Every number below is
from that page's command.

1. **A per-partition byte cap under keyed partitioning is a cap on the busiest key.**
   `raw.kraken` partition 0 held 558 MB while partitions 2/5/8/11 held ~600 kB; the 512 MiB
   cap evicted the hot partition after 7 h while the topic sat at 2.9 GB of a 6 GiB allowance.
   The 48 h prediction divided by twelve and the traffic does not. It cost the records it evicted
   (counted in [ADR-021](adr/ADR-021-raw-first-archive-and-lineage.md)'s Outcome), once, before the ingest bound was raised above the arrival rate and the loss was filed as
   an `offset_gap` row the continuity audit nets out
   ([capacity-model.md](architecture/15-capacity-model.md), [lake-ingest-lag.md §3](../legacy/v3-lake-ingest/docs/runbooks/lake-ingest-lag.md)).

2. **Row size breaks JVMs, not row count.** Coinbase `level2` snapshots are ~5 MB each. They
   OOM'd the ingest on a cold start (payloads cached) and compaction twice (five file groups
   at once, then one) at a 768m heap, while 53× the batch size moved the ingest's peak RSS
   by *less than nothing*. Maintenance now runs at 2g and holds the ingest lock so the two
   drivers never share the container ([docker/lake/README.md](../legacy/v3-lake-ingest/lake/README.md),
   [ADR-010 Outcome](adr/ADR-010-resource-budget.md)).

3. **The venue disproved the schema twice.** `bronze.trades` was declared unique on
   `(exchange, symbol, trade_id)`; a 30-minute sample showed Coinbase replaying trades after a
   reconnect, so `conn_id` was added. The first full day showed trades re-sent *inside
   one connection* (counted in [ADR-024](adr/ADR-024-unified-bronze-tables-in-the-lake.md)), 15 s apart, in two distinct frames. The only uniqueness an archive of
   frames can promise is lineage, which record produced this row, so that is the identifier
   now, and venue replay is a count the audit reports rather than a constraint it enforces
   ([ADR-024](adr/ADR-024-unified-bronze-tables-in-the-lake.md), [lake-audit-failed.md §2](../legacy/v3-lake-ingest/docs/runbooks/lake-audit-failed.md)).

4. **An audit that cannot be reconciled is an alarm people learn to ignore.** The first real
   loss would have latched `LakeAuditFailed` forever, hiding every later one behind it.
   Recorded loss nets out; anything unrecorded still fails.

5. **A limit is fiction until the host is checked.** The stack declared 21.6 GiB of limits on a
   Docker Desktop VM of 7.6 GiB, and `docker stats` had been printing the denominator
   (`/ 7.648GiB` against ClickHouse's 8G) for the whole project. Resized to 39 GiB;
   [setup.md](development/setup.md) now states the requirement with the command.

6. **Your own deploy is a chaos test.** Both "kill mid-run" proofs came from `docker compose
   up` landing on a live ingest, before the script written for it ever ran. When the four lake
   chaos scripts did run, all four passed on the second or third attempt, every failure was
   the *script* (a log read from the wrong side of a bind mount, a `printf` without `\x`
   escapes, a cron run holding the lock) and each is written into the script
   ([failure-modes.md](architecture/16-failure-modes.md), [`scripts/chaos/results/`](../scripts/chaos/results/)).

7. **Going public is an event, not a toggle.** Code Scanning switched on with the visibility
   flag, Dependabot opened fifteen PRs, and merging four crate bumps with `--auto` on a repo
   with no branch protection put a nonexistent Rust toolchain and a breaking `sha2` minor on
   `main` inside an hour. The policy that came out of it is in
   [`.github/dependabot.yml`](../.github/dependabot.yml)'s comments: archives get alerts but
   no PRs, version-pinning action tags are never auto-bumped, and nothing merges before CI.

The pattern across all seven: the review passes checked the code against the design; running
the stack checked the design against the world. Review found none of these. Running found
all of them in a day, for a fraction of the cost.

Budget after the day: **14.60 CPU / 25.625 GiB across 15 long-running services**, bootstrap
peak 16.10 CPU / 27.125 GiB across 19 (`docker compose config`, limits summed, 2026-08-27).

---

## v3: from a pipeline to a product platform (2026-08 onward)

v3 replaced v2's shape rather than tuning it. This section is a map to where each part is recorded, and carries no measurements of its own: the numbers live in [docs/benchmarks/](benchmarks/README.md) and the [CHANGELOG](../CHANGELOG.md), per release.

- **Capture and the lake.** The Kotlin feed handlers retired for a Rust capture tier ([ADR-019](adr/ADR-019-rust-capture-tier.md)); the Iceberg lake moved from a bind mount to MinIO, catalogued by Lakekeeper, which closes the "Iceberg on a bind mount" item above ([chapter 19](architecture/19-lakehouse-and-domain-warehouses.md)). The ClickHouse medallion of v2 is gone and its gold hot tier is paused ([ADR-057](adr/ADR-057-clickhouse-hot-tier-paused-during-platform-build.md)).
- **Orchestration.** Airflow 3 replaced Prefect ([ADR-034](adr/ADR-034-airflow-3-replaces-prefect.md)); there is one DAG per product, generated from its contract.
- **The read interface.** The v2 gap of "no read interface" is closed by Trino over the lake ([ADR-035](adr/ADR-035-trino-and-dbt-for-marts.md)) and `k2-api`, both services in `docker-compose.yml`; access is default-deny rules over password logins on TLS ([ADR-059](adr/ADR-059-access-rules-compiled-default-deny-over-two-catalogs-per-domain.md), [ADR-060](adr/ADR-060-trino-logins-by-password-over-tls-under-a-local-ca.md)).
- **Products and releases.** A product is defined once in its contract and crosses one ingestion, storage, catalog and service layer ([ADR-056](adr/ADR-056-unified-data-product-platform.md), [chapter 20](architecture/20-target-data-product-platform.md)); the platform runs only sealed releases swapped in by pointer ([ADR-058](adr/ADR-058-deploy-sealed-releases-by-pointer-swap.md), [chapter 21](architecture/21-releases-and-deploy.md)). Live crypto data returns to the lake as products ([chapter 23](architecture/23-crypto-as-products.md)).
- **Versions.** `3.0.0-alpha.1` (2026-11-26) is the first numbered version and `3.0.0-beta.1` (2026-12-01) the first beta; the live release is `v3.0.0-beta.4`. Each entry of the [CHANGELOG](../CHANGELOG.md) says what changed and what stays open.

What v2 listed as unfinished and v3 has not closed: the stack is still one host with no replication ([chapter 17](architecture/17-scale-out-path.md)), and `3.0.0` is reserved for the release gate that ends the [plan to release](plans/2026-11-26-unified-product-platform-to-release/README.md).
