# ADR-064: Record who queried what from Trino's own event listener

**Status:** Accepted
**Date:** 2026-11-30
**Author:** Platform
**Category:** Governance / Observability
**Decided by:** the owner, decision D5 of the
[phases 006 and 007 build breakdown](../research/2026-11-29-phases-006-007-build-breakdown.md)
(2026-11-29 and 2026-11-30), with R1 of 2026-11-30 (one topic per product). Plan 006 names this ADR.
**Evidence:** `scripts/verify/usage-listener.sh` on a release of the B1 branch, whose run amended the
frozen interface on 2026-11-30 ([`phase-001-interfaces.md`](../development/phase-001-interfaces.md),
"Usage", the amendment); `scripts/verify/run-path.sh` claim 23 inside `make spine-e2e` on the serving
branch, `run-path: 24 PASS, 0 FAIL`; live from release `v3.0.0-alpha.8-rc.2-904066994831`, deployed
2026-11-30 at 09:47 UTC.

---

## In plain words

**Trino reports each finished query to a topic, with the query's text and the caller's address
removed before the report leaves Trino, and the platform lands that topic as an ordinary product.**
The platform needs to know which products are read, to show counts in its catalog and to refuse
retiring a product someone still queries. Trino already has a plug-in that sends one message per
finished query to Kafka; the platform's own Kafka connector lands it like any other topic. The
people in it are pseudonymous ids, the rows are readable by two platform services alone, and the
catalog shows counts, never names. The cost: Trino's start now depends on a broker it did not need,
and a query finished while the broker was unreachable at Trino's start is never recorded. Nothing to
decide; the owner decided it.

---

## Context

### Terms, for a reader new to them

- **Trino and its event listener.** Trino is the SQL engine every reader and every dbt build goes
  through ([ADR-035](ADR-035-trino-and-dbt-for-marts.md)). An **event listener** is a plug-in Trino
  calls when a query is created and when it completes. Trino 484 ships one that writes each event as a
  JSON message to a Kafka topic, the **Kafka event listener**, configured by
  `event-listener.properties` in Trino's configuration directory, read once at start.
- **Completed event.** The listener's message for a finished or failed query: its id and state, the
  session user (who the query ran as), the authenticated principal (who logged in), the client's
  `source` string, error code, times, and each input table with the columns read. It can also carry
  the query's text, the client's address and user agent, the plan and statistics.
- **Impersonation.** k2-api logs in as `svc.api` and runs each read as the caller
  ([glossary](glossary.md#impersonation)), so the session user is the caller and the principal is
  `svc.api`; both are needed to know who read through REST.
- **A Kafka product.** A product whose connector lands a topic into its own landing table, then stages
  bronze from it by offset ([ADR-063](ADR-063-kafka-product-landing-per-product-bronze-staged-by-offset.md)).
  A topic is read by exactly one product (`connectors.topic-claimed-twice`).
- **Pseudonymous principal.** People appear in `contracts/access/principals.yaml` as ids such as
  `p.analyst-a`, never names; the mapping to a person is kept off the platform.

### What forced the decision

Plan 006 asks for two things that need a record of reads: a catalog page that says how much each
product is queried, and a retirement rule, "no query in 30 days", where declared readers had been
the only signal. Three facts shaped how:

1. **Trino is the one door for SQL and REST.** Every reader query, every REST read (impersonated),
   every dbt build and every catalog read passes through it, so a record taken there misses no reader.
2. **A query can carry what must not be kept.** Query text holds literals; a view's text and its row
   filters appear among the event's table details; the client address and user agent identify a
   machine. The owner ruled that the query text, client address and user agent are dropped at source.
3. **Redpanda has no access control lists.** Anything on the internal network `k2-net` can read or
   write any topic for as long as it keeps it, so what reaches the topic is exposed for its retention.

---

## Decision

**We will take query usage from Trino 484's Kafka event listener, completed events only, with every
field that can carry query text, literal values or a client's identity dropped at the listener, sent
to topic `k2.governance.query-usage` and landed by the product `governance.query-usage`, whose rows
only `svc.catalog` and `svc.platform` read, because Trino sees every read and the platform already
lands Kafka topics exactly once.** Scope: usage of Trino; Spark's own reads inside the producer lake
are not recorded.

1. **The listener**, compiled per release by k2gen into `compiled/trino/etc/event-listener.properties`
   (so a change restarts Trino): `publish-completed-event=true`, `publish-created-event=false`, the
   topic above, broker `redpanda:9092`, and `excluded-fields` naming 28 properties: the query text
   (`query`, `preparedQuery`), the client's address and agent (`remoteClientAddress`, `userAgent`), and
   every property that can carry query text, a value, view or filter text, a client string or a host
   address (`plan`, `jsonPlan`, `payload`, `tables`, `statistics`, `failureMessage` and the rest; the
   list is in `platform/k2gen/k2gen/emit/trino_etc.py`). The listener drops a property by its simple
   name at every depth and omits it rather than writing a null. Three of the 28 (`originalRoles`,
   `timezone`, `fatal`) were added after the first run on Trino 484 showed them, not before.
2. **Trino never waits on the broker.** `terminate-on-initialization-failure=false`, so Trino starts
   with no broker (every throwaway lake but the run stage's has none); the Kafka client's
   `max.block.ms` is 1000 and the listener's `request-timeout` 2 s, so a query does not block on a down
   broker. The price: a listener that cannot reach the broker at Trino's start stays off until Trino's
   next start. Compose starts Trino after `redpanda-init` has created the topic, and the silver model's
   test `usage_events_recent` fails a build when no event of the last 2 hours landed, so
   `ProductRunFailed_query_usage` fires when the listener is off.
3. **The topic**: one partition, 48 hours, 1 GiB per partition, created by `docker/redpanda/init.sh`
   and listed under the `governance` domain in `contracts/domains.yaml`. A second topic for lineage
   ([ADR-065](ADR-065-lineage-events-from-the-run-path-posted-after-each-run.md)) keeps one product per
   topic.
4. **The product** `governance.query-usage`: the Kafka connector with a new payload kind, `json`
   (UTF-8 text, no framing, no schema registry), hourly at minute 13; the landing and bronze kept whole,
   as every Kafka landing is; a record that is not one JSON object is set aside, counted and alerted,
   never a blocked batch (`onMalformed: set-aside`, allowed in domain `governance` alone). Silver,
   `query_usage`, is a dbt table rebuilt each run over the 90 days before the build: one row per query
   and input table, the input's `product` derived from its schema name.
5. **Who reads it.** No grant. `svc.catalog` (counts on the catalog site) and `svc.platform` (deploy's
   retirement check) may `SELECT` the reader view, by a rule of their own; everyone else is denied the
   view, its base, bronze and the landing. The platform's own principals (builders, publishers,
   service principals, the release canary) stay in silver but are left out of every count.

---

## Rationale

- **The listener is Trino's own.** It ships in the pinned image, needs no code of ours in Trino's
  path, and sees every read, REST included, with both identities.
- **Dropping at source keeps the topic clean.** The topic is readable from `k2-net` for 48 hours, so
  anything the listener sends is exposed that long. Dropped at Trino, the query text never reaches
  Redpanda, the landing or a backup.
- **Landing it as a product reuses the exactly-once path.** The connector's offsets in the snapshot
  summary, its audit and its run records already exist for Kraken's topic; usage needed only a JSON
  payload kind beside Avro.
- **Counts, not identities, leave the platform team.** The catalog shows how much a product is used;
  who used it stays with the two services that need it.

---

## Alternatives Considered

| Option | Why not |
|--------|---------|
| Drop the sensitive fields at the landing instead, keeping only the named fields in `kafka.py` (contingent question C1 of the breakdown) | The query text would sit in Redpanda for the topic's 48 hours, readable from `k2-net`; the owner ruled "dropped at the listener", and the listener can drop nested fields, so C1 was not needed |
| One governance topic for usage and lineage events (plan 006's text) | A topic is read by one product (`connectors.topic-claimed-twice`); two topics, two products (R1) |
| Fail Trino's start when the broker is down (the listener's default) | Every throwaway lake but one has no broker, and a broker outage would stop every read and build; a test on silver catches an idle listener instead |
| A broker in every throwaway lake and a start dependency everywhere (the breakdown's fallback) | More containers on every test for a property the failure settings already give |
| Show identities on the catalog site | The owner ruled counts only (D5); usage of pseudonymous people stays with the platform team |

---

## Consequences

**Easier:** the catalog site shows each product's queries over 30 days, in total and per table; a
retirement of a product queried in 30 days is refused by deploy's preflight
([ADR-056](ADR-056-unified-data-product-platform.md)'s lifecycle, interface I-7); a REST read shows
both the caller and `svc.api`.

**Harder:** Trino's start depends on the topic existing: a deploy does not create topics, so a release
that adds one needs `redpanda-init` run first ([deploy-a-release.md](../runbooks/deploy-a-release.md)
section 9). The listener runs inside every query's completion, so a listener fault is a Trino fault.

**Committed to:** the 28 excluded names and the silver columns, frozen in "Usage" of the interfaces;
a new field Trino sends is dropped by adding its name, never silently kept.

**Risks:** Redpanda has no ACLs, so any container on `k2-net` can read the topic's 48 hours (no query
text, but identities and table names) or write false events; a row proves a record was written, not
who wrote it. A Trino upgrade can add fields to the event; the listener's list must follow.

**What is not yet verified:** the usage landing's growth over a month against contingent question C3's
2 GiB line (the soak's `soak-measure.sh` reads it daily); the retirement refusal on the live stack,
which needs 30 days of usage history first, so no product can retire before about 2026-12-30.

**Revisit when:** a Trino upgrade changes the event's fields (`usage-listener.sh` claim 3 fails); the
usage landing grows past 2 GiB a month; Redpanda gains ACLs (then the topic is restricted to Trino and
the connector); or a reader outside the platform team needs usage rows.

---

## References

- Plan [`006-catalog-metadata-lineage-usage.md`](../plans/2026-11-26-unified-product-platform/006-catalog-metadata-lineage-usage.md),
  "Usage"; the [build breakdown](../research/2026-11-29-phases-006-007-build-breakdown.md), D5, R1, C1,
  the defaults' "Usage".
- Frozen interfaces: [`phase-001-interfaces.md`](../development/phase-001-interfaces.md), "Usage",
  "The Kafka JSON payload" (with its note on set-aside records) and "The retirement input".
- Code: `platform/k2gen/k2gen/emit/trino_etc.py`, `contracts/governance/query-usage/`,
  `docker/redpanda/init.sh`, `docker/lake/kafka.py`, `scripts/verify/usage-listener.sh`,
  `scripts/verify/usage-tick.sh`.
- Chapter [26](../architecture/26-metadata-usage-and-lineage.md), "Usage".
