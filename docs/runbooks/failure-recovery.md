# Runbook: Failure Recovery

Six failure modes, each deliberately induced and recovered on 2026-02-19. All six passed;
the worst observed MTTR was 32 seconds. Recovery is automatic in every case, this runbook
exists to tell you what "normal recovery" looks like so you can spot when it isn't.

> **Mode 3 was measured against the Kotlin feed handlers, which have since retired**
> ([ADR-019](../adr/ADR-019-rust-capture-tier.md)). Its procedure and its measured
> 30 s MTTR are archived verbatim at
> [`legacy/v2-kotlin/runbooks/feed-handler-crash.md`](../../legacy/v2-kotlin/runbooks/feed-handler-crash.md);
> the live equivalent for the Rust capture tier is [capture-down.md](./capture-down.md),
> whose MTTR is measured: 3 s to recover, 2026-08-26.
>
> **§4 and §5 no longer describe what was measured in February either.** The batch job they
> were induced against was the v2 ClickHouse→Iceberg offload, which is deleted. Its v3
> replacement, the lake ingest, retired in turn with the v3 lake ingest pipeline on 2026-11-26
> ([`legacy/v3-lake-ingest/`](../../legacy/v3-lake-ingest/),
> [ADR-056](../adr/ADR-056-unified-data-product-platform.md)), so §4 is retired and §5 covers a
> MinIO that now holds the live lake. The remaining three infrastructure failures are
> unchanged and still measured.
>
> **The ClickHouse tables the February measurements read were dropped on 2026-08-27** at
> the Phase E cutover (`k2.silver_trades` and the rest of the `k2` database , 
> [`legacy/v2-clickhouse/`](../../legacy/v2-clickhouse/README.md)). The verification
> queries below are written against the served `gold` tier that replaced them
> ([`docker/clickhouse/README.md`](../../docker/clickhouse/README.md)); the "Measured"
> rows are the dated v2 observations, kept as written.
>
> **ClickHouse is paused** behind the compose profile `hot-gold`
> ([ADR-057](../adr/ADR-057-clickhouse-hot-tier-paused-during-platform-build.md)): its container is stopped and removed, its volume kept. §2, §7, the
> ClickHouse case of §6, the hot-tier half of §8 and the ClickHouse checks in §1 and §5 apply
> only while that profile runs ([pause-and-resume-a-serving-product.md](./pause-and-resume-a-serving-product.md)). The six
> ClickHouse alerts named here are removed with the pause, so none of them fires.

**Run every command from the repo root with `set -a && . ./.env && set +a` loaded.**

| # | Failure | MTTR target | Measured |
|---|---------|-------------|----------|
| 1 | Redpanda restart | <2 min | ~10 s |
| 2 | ClickHouse restart (only with `hot-gold` running) | <3 min | ~32 s |
| 3 | Capture container crash | <1 min | ~30 s (Kotlin, 2026-02-19); 3 s on Rust (2026-08-26, [capture-down.md](./capture-down.md) row 1) |
| 4 | Spark batch-job failure (the lake ingest) | retired with the v3 lake ingest | |
| 5 | MinIO unavailable | <5 min | ~5 s (v2) |
| 6 | Network partition | <5 min | ~20–30 s |
| 9 | Lakekeeper killed at its memory limit (not induced) | seconds, by its restart policy | not measured; 8 restarts in 2 h 43 min on 2026-11-29 |

---

## 1. Redpanda restart

**Symptom**, capture logs show produce failures; the records Redpanda acknowledges drop to zero.

**Detection**, `CaptureProduceErrors`, `CaptureProduceStalled`.

**Expected behaviour**, capture reconnects on its own; in-flight messages sit in the
librdkafka queue; while `hot-gold` runs, the ClickHouse `gold.q_trades` / `gold.q_book`
consumers resume from their last committed offset.

**Recovery**

```bash
docker compose restart redpanda
docker exec k2-redpanda rpk cluster health          # wait for healthy
docker exec k2-redpanda rpk topic list              # topics intact?

# Confirm capture delivers again: records each venue had acknowledged in the last 2 minutes
curl -s --get localhost:9090/api/v1/query \
  --data-urlencode 'query=sum by (exchange) (increase(k2_capture_records_delivered_total[2m]))' | \
  jq -r '.data.result[] | "\(.metric.exchange) \(.value[1])"'
```

**Measured**, 10 s, 2026-02-19, on the v2 tier: 12 new rows ingested post-restart; all three
ClickHouse consumers resumed. No trade loss. If capture does not reconnect within a minute,
restart it (see §3).

---

## 2. ClickHouse restart

Applies only while the compose profile `hot-gold` runs (ClickHouse is paused, [ADR-057](../adr/ADR-057-clickhouse-hot-tier-paused-during-platform-build.md)).

**Symptom**, queries fail; Grafana ClickHouse panels go blank.

**Detection**, manual: the alert that watched this, `ClickHouseDown`, was removed with the pause
(ADR-057) and returns with the tier. The `SELECT 1` in the recovery below is the check.

**Expected behaviour**, Redpanda retains messages for its retention window, so capture
keeps producing normally. The `gold.q_*` consumers resume on restart and the MVs replay
from the retained offsets; `ReplacingMergeTree` makes any overlap one row under `FINAL` , 
no data loss, no duplicates.

**Recovery**

```bash
docker compose restart clickhouse
docker exec k2-clickhouse clickhouse-client --password "$CLICKHOUSE_PASSWORD" -q "SELECT 1"

# Consumers reattached, no exceptions?
docker exec k2-clickhouse clickhouse-client --password "$CLICKHOUSE_PASSWORD" -q \
  "SELECT table, num_messages_read, exceptions.text FROM system.kafka_consumers WHERE database='gold' FORMAT Vertical"

```

Prometheus no longer scrapes ClickHouse: its scrape job was removed with the pause (ADR-057).

**Measured**, 32 s, the slowest of the six (2026-02-19, v2: `k2.silver_trades` resumed
cleanly and the Prometheus listener on 9363 came back with it). Check for row-count continuity across the
outage window rather than assuming it.

---

## 3. Capture container crash

**Symptom**, one exchange stops appearing in the v3 topics; the other two are fine.

**Detection**, `CaptureDown` for that exchange (scrape target down), or the container
healthcheck flipping to unhealthy.

**Expected behaviour**, full cross-exchange isolation. The Redpanda topics stay alive,
the other two containers are untouched, and the crashed one resubscribes on start with a
fresh book snapshot.

**Recovery**, [capture-down.md](./capture-down.md) is the procedure; it carries the
`k2-capture` specifics (book resync, `conn_id` rotation, what a restart costs the book).

```bash
docker compose ps capture-binance
docker logs --tail 100 k2-capture-binance
docker compose start capture-binance
```

**Measured**, 30 s from `docker compose start`, on 2026-02-19, **against the Kotlin
feed handler this replaced**, see the archived
[feed-handler-crash.md](../../legacy/v2-kotlin/runbooks/feed-handler-crash.md). The Rust
tier's own number is **3 s** to scrapeable after the start, measured by `scripts/chaos/capture-kill.sh` on 2026-08-26
([capture-down.md](./capture-down.md) section 1, Measured; `scripts/chaos/results/2026-08-26.tsv`).

---

## 4. Spark batch-job failure (the lake ingest)

**Retired** with the v3 lake ingest pipeline on 2026-11-26. The unified platform's product runs
([phase 002](../plans/2026-11-26-unified-product-platform/002-run-spine-through-ecb-fx.md) on) are
Spark tasks of their own DAGs, and [connector-failure.md](./connector-failure.md) covers a failed run. The section
as it stood is in git history, and the lake recovery it pointed to is archived at
[`legacy/v3-lake-ingest/docs/runbooks/lake-recovery.md`](../../legacy/v3-lake-ingest/docs/runbooks/lake-recovery.md).

---

## 5. MinIO unavailable

**Symptom**, `make health` step (1) lists `minio` unhealthy; Trino and Lakekeeper calls that touch
storage fail, and so do `make backup` and `make drop`. Capture and Redpanda are unaffected. Since
phase 002 a product DAG's task that touches storage while MinIO is down fails, and its run with it
([airflow-scheduling.md](./airflow-scheduling.md) section 2); the landed files and bronze `main` it had
not yet moved are as before, so nothing published is lost. A Kafka product's run (`kraken_trades`,
since phase 004) commits its landing in one step or not at all, so its records wait in Redpanda and
the next run lands them from the last committed offsets, as long as the topic still holds them
(`scripts/verify/kafka-path.sh` claim a5 proves the same for a load killed before its landing commit;
past the topic's retention it is [accept-data-loss.md](./accept-data-loss.md)).

**Detection**, manual: `make health` step (1). There is no MinIO exporter, and the lake alerts
that would have followed retired with the v3 lake.

**Expected behaviour**, `restart: unless-stopped` brings a crashed MinIO back; a stopped one stays
down until started.

**Recovery**

```bash
docker compose start minio
# MinIO publishes no host port since phase 002, so ask it from inside its own container
docker exec k2-minio curl -fsS localhost:9000/minio/health/live && echo OK
```

**Measured**, ~5 s to restore, against the v2 offload. The hot tier gained 2 rows during a
30-second outage, confirming ingest was never in the blast radius; that isolation is a
property of the topology. The lake-side recovery time with MinIO stopped is not measured on this
stack. What phase 004 measured is the restore of a lake whose objects are gone, on a throwaway lake
first (`make restore-drill` restored it in 32.0 s on 2026-11-28), then on the live stack: `restore: OK in 60.3 s` on
`v3.0.0-alpha.6-rc.4`, 2026-11-28
([lake-backup-and-restore.md](./lake-backup-and-restore.md) section 3b, row 5).

---

## 6. Network partition

**Symptom**, one container's consumers stall while everything else keeps running.

**Detection**, `CaptureDown` for a capture; for any other container, `make health` step (1)
once its healthcheck fails (the ClickHouse alerts were removed with the pause).

**Expected behaviour**, the isolated container reconnects when the partition heals and
consumers resume from their last committed offset. No corruption.

**Recovery**

```bash
docker network connect "${K2_COMPOSE_PROJECT:-$(basename "$PWD")}_k2-net" k2-capture-binance   # or whichever container was cut off
docker exec k2-capture-binance /k2-capture healthcheck
# With the hot-gold profile running, for ClickHouse: the consumer check of §2.
```

**Measured**, 20–30 s from reconnect (2026-02-19, v2). All three Kafka Engine consumers
recovered from their last committed offset with no data corruption.

---

## 7. ClickHouse resource pressure

Applies only while the compose profile `hot-gold` runs (ClickHouse is paused, [ADR-057](../adr/ADR-057-clickhouse-hot-tier-paused-during-platform-build.md)); the three alerts below are removed with the pause.

**Not one of the six.** This section was written on 2026-09-03 to give
`ClickHouseHighMemoryUsage`, `ClickHouseQueryFailureRateHigh` and
`ClickHouseMergeQueueLarge` somewhere to point: all three had fired-and-nowhere-to-go
status, with no `runbook:` annotation, while `docs/architecture/11-observability.md`
claimed every alert carried one. **No MTTR here is measured** — none of these three has
been induced. The commands below were run against the live 24.3 stack on 2026-09-03 and
their output is what the healthy state looks like.

**Symptom**, queries get slower or start failing; `gold` reads time out.

**Detection**, manual while the pause lasts: the commands below. Until it, three alerts,
`ClickHouseHighMemoryUsage` (RSS > 85% of `OSMemoryTotal`, 5m; on Docker
Desktop that is the VM's memory, not the host's),
`ClickHouseQueryFailureRateHigh` (> 0.1 failed queries/s, 3m),
`ClickHouseMergeQueueLarge` (> 10 background merge tasks, 5m).

**Expected behaviour**, none of the three loses data while Redpanda still holds it: the
Kafka-engine consumers resume from their committed offsets. ClickHouse `gold` was derived from
the lake too (ADR-026), but the v3 lake's gold retired, so a lost row older than the topics' 7
days stays lost ([pause-and-resume-a-serving-product.md](./pause-and-resume-a-serving-product.md)
section 3).

**Diagnose** — load `set -a && . ./.env && set +a`, then:

```bash
ch() { docker exec -i k2-clickhouse clickhouse-client --password "$CLICKHOUSE_PASSWORD" "$@"; }

# Memory: what the alert's two series actually are
ch -q "SELECT metric, formatReadableSize(value) FROM system.asynchronous_metrics
       WHERE metric IN ('MemoryResident','OSMemoryTotal') ORDER BY metric"
# 2026-09-03: MemoryResident 1.46 GiB / OSMemoryTotal 39.16 GiB — 3.7%, nowhere near 85%

# Memory: who is holding it right now
ch -q "SELECT query_id, formatReadableSize(memory_usage) AS mem, elapsed
       FROM system.processes ORDER BY memory_usage DESC LIMIT 5"

# Query failures: the split, then the distinct exceptions behind it
ch -q "SELECT type, count() FROM system.query_log
       WHERE event_time > now() - INTERVAL 1 HOUR GROUP BY type ORDER BY type"
ch -q "SELECT any(exception), count() FROM system.query_log
       WHERE event_time > now() - INTERVAL 1 HOUR AND type = 'ExceptionWhileProcessing'
       GROUP BY substring(exception, 1, 60) ORDER BY 2 DESC LIMIT 3"

# Merge queue: what is merging, and which partition is fragmenting
ch -q "SELECT database, table, elapsed, progress, formatReadableSize(memory_usage)
       FROM system.merges ORDER BY elapsed DESC LIMIT 5"
ch -q "SELECT table, partition, count() AS parts FROM system.parts
       WHERE active AND database='gold' GROUP BY table, partition ORDER BY parts DESC LIMIT 5"
# 2026-09-03: no merges in flight, worst partition 7 active parts. Healthy.
```

**Recovery**

- **Memory.** Kill the query, not the server: `ch -q "KILL QUERY WHERE query_id = '<id>'"`.
  The `quant` role is already capped at 3 GiB (`max_memory_usage`, asserted by
  `make test-clickhouse`), so a runaway `default` query is the usual cause. A restart
  (`docker compose restart clickhouse`, §2) is the last resort and costs ~32 s.
- **Query failures.** Read the exception before acting. A `TIMEOUT_EXCEEDED` on a
  300 s read is a query problem; `MEMORY_LIMIT_EXCEEDED` is the row above;
  a Kafka decode error is a row in `gold.feed_errors`, not this section.
- **Merge queue.** Merges are throttled, not lost — a queue that is draining needs
  nothing. A queue that is flat while inserts continue means the insert rate has
  outrun merge throughput: the fix is fewer, bigger inserts
  (`kafka_max_block_size` in [`20-gold-kafka.sql`](../../docker/clickhouse/ddl/20-gold-kafka.sql)),
  not more merge threads on a 16-CPU host.

**Measured**, not measured. Inducing memory pressure on the served tier is the obvious
next chaos script; until it exists, treat the numbers above as the healthy baseline and
nothing more.

---

## 8. Host or Docker VM killed: what the outage cost

**Not one of the six**, and not induced: written after the host's out-of-memory killer
killed the Docker VM at 22:33:43 UTC on 2026-11-25 (stack back at 22:39:26 UTC).

**Symptom**, every container restarted at once, or the whole stack was down and came back.

**Detection**, after the fact only: the host-memory alerts warn beforehand, and nothing reports the kill itself ([docker-vm-oom-kill.md](./docker-vm-oom-kill.md)).

**Expected behaviour**, the captures reconnect and Redpanda keeps what it acknowledged and wrote
to disk; what the venues sent while the VM was down is gone for good. On 2026-11-25 this section
went on to compare the hot tier with the v3 lake minute by minute and to file the outage as a row
of the lake's audit table. Both stores are stood down now (ClickHouse paused, ADR-057; the v3 lake
retired and archived in [`legacy/v3-lake-ingest/`](../../legacy/v3-lake-ingest/)), so there is
no second store to compare; that comparison and its 2026-11-25 result are in git history, and
the audit row survives only in the host copies under `~/k2-backup/` (the nightly copy's `lake/`
and the copy `make drop` took of the dropped namespaces).

**Recovery**

```bash
# 1. When was the VM killed? The kernel log of the current boot (after a host reboot, add -b -1).
journalctl -k --utc -o short-iso --since '2026-11-25 22:00 UTC' --until '2026-11-25 23:00 UTC' \
  -g 'Out of memory' --no-pager
# 2026-11-25: one line at 22:33:43, "Out of memory: Killed process <pid> (qemu-system-x86)".
```

2. **When was capture back?** The first fresh `k2_capture_last_message_ts_seconds` per venue
   after the restart, from Prometheus; the window is the kill to that time.
3. **Record the outage**: the venue (`stack` when all of them), the window to the second in UTC
   and the cause. The lake's audit table that held these records retired with the v3 lake, and
   an operator's record of lost data returns with the "accept data loss" runbook in
   [phase 004](../plans/2026-11-26-unified-product-platform/004-kraken-trades-instruments-security-master.md);
   until then, write it in the incident's issue.

**Measured**, no MTTR: this is investigation, not repair. Step 1 was run read-only on
2026-11-26 against the host's journal.

**Last verified:** 2026-11-26, step 1.

---

## 9. Lakekeeper killed at its memory limit

**Not one of the six**, and not induced: written after `k2-lakekeeper`, then limited to 256M,
was killed at its limit and restarted by its restart policy 8 times between 00:37 and 03:20 UTC
on 2026-11-29, four of them in the last 14 minutes.

**Symptom**, product runs fail at `build` or `record` with `ICEBERG_CATALOG_ERROR: Failed to load
table 'run_record'`, `ICEBERG_COMMIT_ERROR`, or no HTTP response from `lakekeeper`, and the next
run of the same DAG passes. On 2026-11-29 three `kraken_trades` runs, one `canonical_trades` and
one `access_canary` failed so. `docker ps` shows `k2-lakekeeper` with a short uptime and
healthy, and the PromQL `max_over_time(container_memory_working_set_bytes{name="k2-lakekeeper"}[6h])`
equals its limit.

**Detection**, `ContainerRestarted` (warning,
[`platform-alerts.yml`](../../docker/prometheus/rules/platform-alerts.yml)) from the release that
carries it, on any restart in place of a `k2-*` container; before it nothing fired.

**Expected behaviour**, the restart takes seconds and Lakekeeper keeps nothing in memory that is
not in its database, so nothing is lost: the statement in flight fails, its task fails, and the
DAG's next run starts from what was committed. The cause on 2026-11-29 was the run records'
snapshot list: `governance_build.run_records.run_record` held 5,812 snapshots, nothing expired them, <!-- counts-ok: catalog snapshots, a platform figure -->
and the catalog loads and rewrites the whole list on each load and commit of the table. Since the
fix, `governance.quality-results`' `maintain` task expires the run records and the holds every
hour down to their last hour ([`docker/lake/maintain.py`](../../docker/lake/maintain.py)); its log
line `maintain: governance_build.run_records.run_record: <n> snapshots expired` shows each pass.

**Recovery**, the limit by hand until a release carries it (this is what ran on the live stack on
2026-11-29; the compose file has 512M since, and deploy recreates `lakekeeper` only with
`ALLOW_STATEFUL=lakekeeper`, [deploy-a-release.md](./deploy-a-release.md)):

```bash
docker update --memory 512m --memory-swap 1g k2-lakekeeper
```

If restarts go on at 512M, find which table's metadata grew: the newest `quality_results` run's
`maintain` log, and each product's daily `maintain` log, name every table and the snapshots each
pass expired ([airflow-scheduling.md](./airflow-scheduling.md) section 2).

**Last verified:** 2026-11-29, the facts above as measured on the live stack. The expiry on a
throwaway lake, `bash scripts/verify/runrecord-expiry.sh <release dir>`: `rr-expiry: 4 PASS, 0 FAIL
in 113 s` (the run record 61 snapshots to 1 and the holds 5 to 1, `main` and every row in place).
The alert in its promtool test only (`make check-alerts`).

---

## 10. A container's memory is near its limit

**Not one of the six**, and not induced: the alert was added after section 9, to warn before the
kernel kills a container at its limit instead of after.

**Symptom**, `ContainerMemoryNearLimit` (warning,
[`platform-alerts.yml`](../../docker/prometheus/rules/platform-alerts.yml)): one `k2-*` container's
resident memory (RSS, `container_memory_rss`) has been over 90 % of its own limit for 5 minutes.
RSS and not the working set, because the working set counts page cache the kernel can drop and sits
above 90 % for MinIO without risk. A container with no limit and the `k2-rehearsal-*` throwaways are
not read. At 100 % the kernel kills the container and its restart policy brings it back, which
fails whatever it was doing (section 9 is the worked case).

**See it**, which container, and how close it is, from Prometheus (`http://localhost:9090`):

```promql
max by (name) (container_memory_rss{job="cadvisor", name=~"k2-.+"} / (container_spec_memory_limit_bytes{job="cadvisor"} > 0))
```

or the K2 Resources dashboard ([observability.md](../operations/observability.md)).
`docker stats --no-stream <container>` shows its use against its limit, and
`docker inspect -f '{{.State.OOMKilled}}' <container>` is `true` after a kill at the limit.

**Stopgap**, raise the limit on the running container, with no restart (the same command as
section 9; use a limit that fits inside the VM and the ceiling,
[docker-resources.md](../operations/docker-resources.md)). `--memory-swap` must be at least
`--memory`:

```bash
docker update --memory <new limit> --memory-swap <twice the new limit> <container>
```

It lasts until compose recreates the container, which sets the compose file's limit again.

**The real fix**, in a pull request: raise `deploy.resources.limits.memory` of the service in
`docker-compose.yml`, update the summary comment at the top of that file, add an Outcome to
[ADR-010](../adr/ADR-010-resource-budget.md) saying what grew and why, and keep the total under the
ceiling (`python3 scripts/check-budget.py`). If the memory grows without bound, the limit is not the
fix: find what grows, as section 9 did.

**Last verified:** 2026-12-02, the rule in its promtool test only (`make check-alerts`); no
container has been at 90 % since it was added.

---

## Re-running these tests

Each mode is induced with a single command, `docker compose restart <svc>`,
`docker compose stop <svc>`, or `docker network disconnect "${K2_COMPOSE_PROJECT:-$(basename "$PWD")}_k2-net" <container>` (compose prefixes the network with the project name). Check that
capture delivers before and after (§1's query), and confirm continuity across the outage window
rather than just "it came back up". `make chaos` scripts the capture inductions; the lake
inductions retired with the v3 lake.

## Related

- [../operations/observability.md](../operations/observability.md), the alerts referenced above
- [../operations/latency-budgets.md](../operations/latency-budgets.md), why lag rather than loss is the failure mode
- [README.md](./README.md), full runbook index
