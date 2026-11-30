# ADR-067: Each table's retention is declared in its contract and applied by its product

**Status:** Accepted
**Date:** 2026-11-30
**Author:** Platform
**Category:** Storage / Governance
**Decided by:** the owner, with plan 006's line "retention as code" (the plan accepted with
[ADR-056](ADR-056-unified-data-product-platform.md) on 2026-11-26) and the landing decision O6 of
2026-11-26 ([decisions addendum](../research/2026-11-26-decisions-addendum.md)). The mechanism was
built in phase 001 and phase 002 (`retention.json` by step S15, applied by `maintain` since
2026-11-27) and is recorded here, as plan 006 asks, with what phases 005 and 006 added.
**Lifts in part:** [ADR-028](ADR-028-non-goals-and-honest-limits.md) section 12, "No retention
policy"; ADR-028 carries an Outcome pointing here.
**Evidence:** `scripts/verify/retention.sh` inside `make spine-e2e` on the serving branch, `retention:
4 PASS, 0 FAIL`; `scripts/verify/runrecord-expiry.sh`, `rr-expiry: 4 PASS, 0 FAIL` (2026-11-29); the
hourly expiry of the run records on the live stack from 2026-11-29 (`CHANGELOG.md`, 3.0.0-alpha.7).

---

## In plain words

**Each table says in its contract how many days of its own history to keep, the release compiles
every table's number into one file, and each product's daily maintenance task deletes older history
by that file.** A table's history is its snapshots, one per commit; kept forever they fill the disk
and slow the catalog, which on 2026-11-29 was killed by its memory limit loading one table's
thousands of snapshots. Expiry never deletes a row the table still holds, never a snapshot a tag
names, and never takes a table another product reads below 7 days. The costs: a table with no entry
is never expired, and history older than its retention cannot be read. Nothing to decide; this
records a mechanism the owner's plan asked for.

---

## Context

### Terms, for a reader new to them

- **Snapshot, expiry.** Each Iceberg commit makes a [snapshot](glossary.md#snapshot); **expiry**
  deletes snapshots older than a time and the files only they reference, never a row the current
  snapshot holds ([glossary](glossary.md#snapshot-expiry-and-the-retention-floor)). A
  [tag](glossary.md#tag) keeps its snapshot from expiry.
- **Pinned reads.** A dbt product reads each input at that input's tested snapshot, named by its
  `audited` tag ([ADR-061](ADR-061-readers-see-dbt-outputs-through-a-view-over-the-tested-tag.md)); a
  Kafka product resumes from the newest snapshot that carries its offsets
  ([ADR-063](ADR-063-kafka-product-landing-per-product-bronze-staged-by-offset.md)).
- **`maintain`.** A Spark task of each product's DAG, after `expire` and before `record`, due daily at a
  minute between 02:00 and 05:59 UTC set per product by a hash of its id; `governance.quality-results`' runs hourly, since its pass
  also covers the platform's run records and holds.
- **A landing.** A file product's downloaded files under its prefix in bucket `k2-landing`; a Kafka
  product's landing table of every record read.

### What forced the decision

1. **ADR-028 section 12 had no policy**: the raw archive was kept forever and the disk was the only
   limit. ADR-032 then gave each contract a `retention` in days for snapshot expiry, while section 12
   stood for rows.
2. **One shared maintenance job is gone.** The retired lake's nightly job expired every table at 7
   days, keeping 10; the platform gives each product its own DAG, so expiry has to be each product's.
3. **History that nothing reads still costs.** On 2026-11-29 the run-record table, one commit per run
   and about 300 an hour, held thousands of snapshots; Lakekeeper loaded the list on every load and
   commit and was killed at its memory limit 8 times between 00:37 and 03:20 UTC.
4. **Some history must not go.** A table another product reads at a pinned snapshot, a Kafka
   product's resume point, and each tested or day-slot tag
   ([ADR-066](ADR-066-past-days-through-eight-daily-slots-each-its-own-view.md)).

---

## Decision

**We will declare each lake table's snapshot retention in days in its contract, default the 7-day
floor, compile every table's days into one `compiled/lake/retention.json` per release, and have each
product's `maintain` expire its own tables by it, never a tagged snapshot and never in-flight work,
because the contract is the one place a table's owner states what it keeps, and the product that
writes a table is the one that should clean it.** Scope: snapshot history of lake tables. Rows are
never deleted by retention.

1. **Declared.** A contract's `retention` property (whole days, at least 1). Absent, the table takes
   `RETENTION_FLOOR_DAYS`, 7. `k2gen check` refuses a value under 7 on a table another product reads
   (`docs.retention-below-floor`). A product's platform tables (a fetch kind's `landing_files`, a Kafka
   landing, `audit_checks`) take the floor; the run record and holds take 0 days.
2. **Compiled.** k2gen writes `{"<warehouse>.<namespace>.<table>": <days>}` for every table and seed
   of the release; it is the only retention source, and no pipeline carries a days field of its own.
3. **Applied.** `maintain` runs `CALL <catalog>.system.expire_snapshots(table => ..., older_than =>
   <now minus days>, retain_last => <n>)` per table of its product, `n` 1, or for a Kafka product's
   landing and bronze the depth of the newest connector snapshot, so the resume point and the chain to
   it stay. Never younger than one hour (`IN_FLIGHT`), so a read, a backup or a commit in flight keeps
   its snapshot. The table's refs are read before and after; one that vanished fails the task, and a
   table with no entry fails it too (exit 1). Before expiry it drops stale day slots (ADR-066), so their
   snapshots then expire by the same rule. The result, every table and how many snapshots it expired,
   goes into the run record's detail.
4. **Landings.** A file product's landing objects older than 14 days are deleted by the day in their
   key, never one whose batch was not published (O6, [ADR-036](ADR-036-connectors-land-verbatim-then-publish-bronze-after-audit.md)'s
   Outcome). A Kafka product's landing rows are never expired (ADR-063).
5. **Who may lower Trino's floor.** The two session properties that lower Trino's own minimum
   retention for expiry and orphan removal are denied to every principal but `svc.platform`.

---

## Rationale

- **The owner of the table declares it.** Retention sits beside the columns and policies a reader
  relies on, reviewed in the same pull request.
- **One file per release.** Deploy, maintain and the soak's measurement read the same numbers, and a
  release is still a pure function of its tag.
- **Tags carry what must survive.** The floor protects pinned reads between publishes; tags protect
  tested and past-day versions whatever the days; the connector's depth protects the resume point.
  Retention never has to guess which snapshot matters.

---

## Alternatives Considered

| Option | Why not |
|--------|---------|
| Keep ADR-028 section 12: no policy | On 2026-11-29 an unexpired platform table took the catalog down; disk is not the only limit |
| One nightly maintenance job over every table (the retired lake's) | One job in front of every product; ADR-056 gives each product its own run, failure and hold |
| Expiry by each writer through Trino (the retired marts' macro) | Spark writes the producer lake and the maintenance key is the one that deletes; one path for all tables |
| A days field in each product's pipeline | A second source of the same number; the frozen pipeline schema has none |
| Row retention, a TTL on data (considered in ADR-028 section 12) | Rejected there and still: the replay window would become the TTL; usage and lineage silver keep 90 days by their models, not by retention |

---

## Consequences

**Easier:** a table's history has a stated bound, checked by k2gen and applied without an operator;
the soak's `soak-measure.sh` flags a table whose snapshot count passes the longest retention plus a
day, at one commit per five minutes.

**Harder:** history older than a table's retention cannot be read by time travel or restored from the
catalog; a contract that sets 1 day (the access canary) keeps almost nothing. A table no contract or
platform rule lists is never expired: each dbt product's own test-results table,
`<domain>_build.<fence>__base.dq_test_results`, is in that state (`CHANGELOG.md`, Known and open).

**Committed to:** `retention.json`'s key form; `maintain` failing on a missing entry or a vanished ref;
the 7-day floor for read tables.

**Risks:** a paused or held product runs no `maintain`, so its tables are not expired until it runs
again (its day slots are aged by the run records' hourly maintain). Kafka landings grow without bound
until the 3.0 release gate sets their retention.

**What is not yet verified:** no live product's `maintain` result has been read against its table's
declared days for this record; `retention.sh` proves expiry by days on a fixture table at 1 day, run
two days on, on a throwaway lake, and the run records' hourly expiry was measured live on 2026-11-29.

**Revisit when:** `soak-measure.sh` prints an ACTION on a table's snapshot count; a test-results table
passes 2304 snapshots, the same line; the 3.0 gate sets the Kafka landing's retention; or a reader
needs history past a table's days (raise it in the contract).

---

## References

- Plan [`006-catalog-metadata-lineage-usage.md`](../plans/2026-11-26-unified-product-platform/006-catalog-metadata-lineage-usage.md),
  "Lifecycle and retention".
- Frozen interfaces: [`phase-001-interfaces.md`](../development/phase-001-interfaces.md), "Run-time
  contracts" (daily maintenance by `retention.json`), "A Kafka product's pipeline" (Retention) and "The
  day slots" (A slot's life).
- Code: `platform/k2gen/k2gen/emit/lake.py` (`RETENTION`), `platform/k2gen/k2gen/checks/docs.py`
  (`RETENTION_FLOOR_DAYS`), `platform/k2gen/k2gen/emit/pipeline.py` (`maintain_cron`),
  `docker/lake/maintain.py`, `scripts/verify/retention.sh`.
- Chapter [26](../architecture/26-metadata-usage-and-lineage.md), "Retention".
