# 26. Metadata: usage, lineage, lifecycle and past days

> **You will learn** what the platform records about its own products and how a reader or an
> operator reaches it: who queried which product (usage), what each product is made from and what a
> run actually did (lineage), how a product is deprecated and retired, how long each table keeps its
> history (retention), how a reader reads a past day (`as_of`), and the REST, catalog site and key
> changes that go with them. Then the demo that shows the platform end to end, and what is known to
> be open.
> **Read this if** you operate the stack, own a product, or read the catalog or the REST API.
> **Before this** chapter 21 (releases), chapter 22 (access, the reader view, k2-api) and chapter 25
> (the joins whose lineage crosses domains).

The decisions are [ADR-064](../adr/ADR-064-query-usage-from-trinos-own-event-listener.md) (usage),
[ADR-065](../adr/ADR-065-lineage-events-from-the-run-path-posted-after-each-run.md) (lineage events),
[ADR-066](../adr/ADR-066-past-days-through-eight-daily-slots-each-its-own-view.md) (past days) and
[ADR-067](../adr/ADR-067-retention-declared-per-table-and-applied-per-product.md) (retention). The plans
are [006](../plans/2026-11-26-unified-product-platform/006-catalog-metadata-lineage-usage.md) and
[007](../plans/2026-11-26-unified-product-platform/007-rest-complete-and-demo-tag.md); the frozen
interfaces are [`phase-001-interfaces.md`](../development/phase-001-interfaces.md)'s sections I-1 to
I-10 of 2026-11-30.

## What runs

The data-path part of both phases (usage, lineage events, the day slots, the paged connector) is live
from release `v3.0.0-alpha.8-rc.2-904066994831`, deployed 2026-11-30 at 09:47 UTC; the serving part
(the REST completion, the catalog site's additions, the demo) from `v3.0.0-alpha.8-rc.3-bc4b050ec46c`,
deployed at 11:47 UTC after `make soak-diff` printed `soak-diff: data path SAME` and `soak-diff:
serving CHANGED`. `make demo` on the live stack printed `demo: PASS 4 of 4 moments in 314 s`.

```mermaid
flowchart LR
  T["Trino<br/>Kafka event listener"]
  AF["Airflow provider<br/>and the dbt wrapper"]
  REC["record task<br/>posts the spool"]
  RP[("Redpanda<br/>two governance topics, 48 h")]
  QU["governance.query-usage<br/>query_usage, 90 days"]
  LE["governance.lineage-events<br/>run_event, 90 days"]
  REL["release<br/>catalog documents:<br/>ports, model reads, dbt manifest"]
  SITE["catalog site<br/>counts, lineage, search"]
  API["k2-api<br/>/v1/lineage, state headers"]
  DEP["deploy preflight<br/>retirement rule"]
  T -->|"completed events"| RP
  AF -->|"events to files"| REC -->|"HTTP proxy"| RP
  RP --> QU
  RP --> LE
  QU -->|"svc.catalog"| SITE
  QU -->|"svc.platform"| DEP
  LE -->|"svc.catalog: run facts"| SITE
  REL --> SITE
  REL --> API
  SITE -->|"run-facts.json"| API
```

*Reading guide.* Two sources feed two topics, each landed by its own product in the `governance`
domain; the release's compiled lineage needs no run at all. Only `svc.catalog` and `svc.platform`
read the governance products; what leaves them for readers is counts and run facts.

## Usage

Trino 484's Kafka event listener ([ADR-064](../adr/ADR-064-query-usage-from-trinos-own-event-listener.md))
sends one **completed event** per query, finished or failed, to `k2.governance.query-usage`. k2gen
compiles its configuration into each release (`compiled/trino/etc/event-listener.properties`), so a
change restarts Trino. What leaves Trino: the query id and state, the session user (the caller, for a
k2-api read), the authenticated principal (`svc.api`, for a k2-api read), the client's `source`
string, the error code, three times, and each input's catalog, schema, table and columns. What never
leaves it: 28 named fields, among them the query text, the client's address and user agent, the plan,
statistics and every field that can carry a literal or a view's text.

`governance.query-usage` lands the topic hourly at minute 13 with the Kafka connector's `json` payload
kind (UTF-8 text, no framing, no schema registry). Silver, `governance.query_usage.query_usage`, is
rebuilt each run over the 90 days before the build: one row per query and input table, each input's
`product` derived from its schema name, so a read of a reader view, a slot view or a base names its
product. A **query of a product** is a distinct query id with a row naming it, by a principal that is
not the platform's own (builders, publishers, services, the release canary).

**Privacy note.** Principals are pseudonymous ids (`contracts/access/principals.yaml`); nothing maps
them to a person on the platform. What is recorded about a person: which tables and columns their
queries read, when, with what result, and through which client. Who reads it: `svc.catalog`, which
writes counts only (per product and per table over 30 days, never a principal, source or time) into
the catalog site; and `svc.platform`, which reads it in deploy's preflight for a release that retires a
product. Every other principal is denied the view, its base, bronze and the landing, and no grant
exists. How long it is kept: 48 hours on the topic; the landing and bronze keep every record, as every
Kafka landing does until the 3.0 release gate; silver holds 90 days. Redpanda has no access control
lists, so any container on the internal network `k2-net` can read the topic for its 48 hours.

The listener does not hold Trino up: Trino starts with no broker and a query never waits on one, at
the price that a listener which could not reach the broker when Trino started stays off until Trino's
next start. Silver's test `usage_events_recent` fails a build when no event of the last 2 hours
landed, so `ProductRunFailed_query_usage` fires.

## Lineage

Two kinds, from two places.

**Compiled, per release.** Each product's catalog document (`compiled/catalog/products/<id>.json`)
carries a `lineage` block: its closure `up` (every edge into its tables, transitively) and `down`,
over the release's whole graph. Edges have a kind: `declared` (an output port's input contract),
`read` (a table a model's SQL reads through `k2_input`) and `model` (an edge of dbt's manifest between
two contract tables). `make release` runs `dbt parse` in the tag's `dbt-runner` image with no network
and keeps the manifest's edges alone, so a tag still compiles to one release; a release compiled
without the manifest (CI, the spine's `release` stage) says `modelEdges: notCompiled`.

**Emitted, per run** ([ADR-065](../adr/ADR-065-lineage-events-from-the-run-path-posted-after-each-run.md)).
The Airflow OpenLineage provider writes each task's and DAG run's events to files in a spool; the dbt
wrapper's forked child turns a build's artifacts into events and hands them back in its result line.
Each run's `record` task posts them through Redpanda's HTTP proxy to `k2.governance.openlineage`, and
`governance.lineage-events` lands them hourly at minute 43 into `run_event`, one row per event
identity. Each run record row carries `openlineage_run_id`, its task's run. `record` fails as a task,
after the rows, when an event was not delivered; the run's state is unchanged.

**Where a reader sees it.** `GET /v1/lineage/{product}?direction=up|down` answers the document's
closure, plus `facts`: the run-facts file the catalog site writes beside its pages (each product's
newest run, the input snapshots its newest build read, the newest OpenLineage jobs of that run), with
the release and time it was generated. Each catalog page draws both closures as inline SVG, nodes
layered by distance and linked to their pages, `declared` solid, `read` dashed, `model` dotted.
Plan 006's line, with the domains of the closure's nodes printed:

```bash
curl -s '127.0.0.1:8095/v1/lineage/candles-eur?direction=up' |
  python3 -c 'import json,sys; print(sorted({n["domain"] for n in json.load(sys.stdin)["nodes"]}))'
```

`make demo`'s moment (d) requires `fx-reference`, `market-analytics` and `reference-data` among them,
and passed on the live stack on 2026-11-30.

## Lifecycle and retirement

A product's `status` is `active`, `paused`, `deprecated` or `retired`, and `k2gen release` checks each
move against the previous release (chapter 21, the `versions` checks). Retiring is the one
transition into `retired`, from `deprecated` in the previous release, and it needs four things:

| Rule | Checked by | Code |
|---|---|---|
| deprecated first, in the previous release | `k2gen check`, `k2gen release` | `versions.transition-not-allowed` |
| the sunset it announced has passed | the same | `versions.retired-before-sunset` |
| no declared reader: its `grants.yaml` grants nothing | the same | `versions.retired-with-readers` |
| no query by a counted principal in the 30 days before | deploy's preflight, from usage read as `svc.platform` | `versions.retired-while-queried`; `versions.usage-history-short` fails closed while usage is younger than 30 days |

k2gen's checks stay pure functions of documents: the usage enters as a file deploy writes in its own
temporary directory, never in a release. CI compiles with no previous release, so it evaluates no
transition and prints `retirement rules not evaluated`. Usage capture began with rc.2 on 2026-11-30,
so no product can retire before 2026-12-30.

**State on the wire.** Every answer of the product, contract, data and lineage routes carries
`K2-Product-State`; a deprecated product's carries `Deprecation` (RFC 9745, `@<epoch seconds>`) and,
when its `lifecycleChange` names one, `Sunset` (an RFC 8594 HTTP date). A retired product answers 410
`retired` on those four routes while its documents are in the release, and 404 once they leave.

## Retention

Each table's snapshot history is kept for its contract's `retention` days, else the 7-day floor, the
least a table another product reads may keep ([ADR-067](../adr/ADR-067-retention-declared-per-table-and-applied-per-product.md)).
k2gen compiles every table's days into `compiled/lake/retention.json`; each product's daily `maintain`
expires its own tables by it, never a snapshot a tag names (`audited`, the day slots), never one
younger than an hour, and never a Kafka product's resume point. The run records and holds keep 0 days
and are expired hourly. Retention deletes history, never a row: a file product's landed files go
after 14 days once published, and a Kafka product's landing keeps every record until the 3.0 gate.
`scripts/verify/retention.sh` proves it on a fixture table at 1 day: `retention: 4 PASS, 0 FAIL` in
`make spine-e2e` on the serving branch.

## Past days

A reader reaches built data only through a view over its tested tag (chapter 22), and Trino refuses
time travel on a view, so a past day has a view of its own
([ADR-066](../adr/ADR-066-past-days-through-eight-daily-slots-each-its-own-view.md)). Each publish
moves, in the same compare-and-set commit as `audited`, the day's **slot** `asof_<i>` (`i` the UTC
epoch day mod 8) and its **marker** `asof_<i>_<yyyymmdd>`. Each output has eight slot views,
`<table>__asof_<i>`, the reader view's SQL over the slot's tag, each under the same rules.

ECB's gold, read by `p.analyst-a` as `fx_reference.ecb_fx_rates.gold_eur_rates_daily`, has eight such
views beside it, `fx_reference.ecb_fx_rates.gold_eur_rates_daily__asof_0` to `__asof_7`, which a reader
holding the role queries by SQL as it queries the main view. REST does the arithmetic: `as_of=<YYYY-MM-DD>`, a UTC day from seven days ago to yesterday, reads the
slot whose marker is the newest at or before that day, as the caller, and the page says which day it
read, `"asOf": {"requested": ..., "published": ...}`. A day with no slot, an output whose tested ref is
`main`, or a marker older than eight days is 422 `as_of_unavailable`. `maintain` drops a slot older than
eight days, view first; a base rebuilt from nothing has no slots, which fail closed at their guard until
each day publishes again.

## The REST API, complete

Plan 007 finished the routes frozen in phase 001 (`services/k2-api/openapi.yaml`). Beside chapter 22's:

| Addition | What it does |
|---|---|
| `GET /v1/lineage/{product}?direction=up\|down` | the compiled closure and the run facts; 400 `bad_direction`, 404, 410 |
| `next` and `cursor` | on an output whose declared key is all required and filterable: `next` is an opaque token (base64url JSON: snapshot, slot, day, the last row's key), `null` on the last page; the next page adds an expanded key predicate, every value bound. A tag moved since the first page is 422 `snapshot_moved`: walk again. An output without such a key keeps 422 `result_too_large` over `limit` |
| `as_of` | above; 400 `bad_as_of` for a day that is not one |
| State headers, 410 | above |

`make api-verify` checks it end to end: every route of the served document, REST equal to SQL for
every `via: rest` row, a planted retired product's 410, a cursor walk, and `as_of` with a planted
failing build never read. On a throwaway lake (`RELEASE=`, default the live release) it plants what it
needs; `LIVE=1` asks the running k2-api and plants nothing. In `make spine-e2e` on the serving branch:
`api-verify: 22 PASS, 0 FAIL, 0 SKIP`.

## The catalog site's additions

- **Search**, `search.html`: every product, table, column (with its type and description) and join
  key, each linked, usable with script off. Its one script, `search.js`, is written from a string in
  `platform/catalog-site/search.py` (a release ships only that directory's `.py` files), filters the
  list as you type, and makes no network call. `/catalog/`'s content security policy gains
  `script-src 'self'`; no other page loads a script.
- **Lineage**, the two closures as SVG (above).
- **Quality**, the newest build's tests by name with status and failures (never a test's message,
  which can hold rows), and the last five builds' outcomes.
- **Usage**, queries over the 30 days before generation, in total and per table: counts only.
- **The snapshots the newest build read**, each input's snapshot, state and lag, in the status section.

`scripts/verify/catalog-site.sh` checks every product and column in the search page, each page's
lineage, quality and readers sections, and exactly one script in the tree.

## Keys: rotate, revoke, record

`make api-key PRINCIPAL=<id> ROTATE=1` replaces a key; `make api-key-revoke PRINCIPAL=<id>` removes a
principal's key alone, its password untouched. k2-api checks `keys.json` on every authenticated
request and rereads it on any change, so the bound is the file share's lag: `key-rotation.sh` holds it
to 10 s from the command's exit to the old key's 401 and the new key's 200, and printed `key-rotation:
5 PASS, 0 FAIL` in `make spine-e2e` on the serving branch. Every issue, rotation, revocation and removal
of a key or a password appends one line to `<releases root>/key-log.jsonl` (time, principal, kind,
action, operator, whether a file was written or removed), never a key, a password or a hash; if the line
cannot be written, the secret change is undone and the command exits 1. The procedure:
[create-or-rotate-a-principal.md](../runbooks/create-or-rotate-a-principal.md) section 6.

## The demo

`make demo` runs plan 007's four moments on whatever release is live, one `PASS` or `FAIL` line each,
changing nothing live: (a) each product the live release holds beyond the recorded baseline, its newest
audited run under the live release and its catalog page; (b) the access canary's page, and its rows by
SQL and by REST as `p.canary-full`, equal; (c) the live access suite's canary rows; (d) the corrupt-file
and failing-test chaos scripts on throwaway lakes of the live release, and `candles-eur`'s lineage
naming three domains. It prints no row of any product but the canary. `make demo-baseline` records the
release `make demo-reset` returns to; the reset removes what the live release holds beyond it (drops,
then a deploy of the baseline, then the DAG, spool and principals) and verifies. The procedure:
[run-the-demo-and-reset-it.md](../runbooks/run-the-demo-and-reset-it.md).

## Known limits

- **Deploy does not create Kafka topics.** `redpanda-init` creates them from the checkout; a release
  that adds one needs it run first ([deploy-a-release.md](../runbooks/deploy-a-release.md) section 9). On
  2026-11-30 the first live deploy of this batch ran before `k2.governance.openlineage` existed, and
  `lineage_events.load` and the `record` task of two products failed once.
- **Redpanda has no ACLs.** Any container on `k2-net` can read both governance topics for their 48 hours
  or post a false event; a row in either product proves a record was written, not who wrote it.
- **`make api-verify LIVE=1` fails on live**: every data row skips there, as in the live access suite,
  so its last check, every served path asked, fails on the data route. `make demo`'s moment (b) is the
  live proof of the data route.
- **A new product's stale alert fires until its first success**: `ProductStale_<dag>` for a DAG a
  release adds, created paused, until it is unpaused and its first run succeeds
  ([airflow-scheduling.md](../runbooks/airflow-scheduling.md) section 3).
- **The listener stays off after a start without its broker**, until Trino's next start; the usage
  test catches it within hours, not seconds.
- **Day granularity only**, and seven days; a base rebuilt from nothing loses its slots.
- **Usage counts Trino only**: Spark's reads of the producer lake are not recorded.
- **No retirement before 2026-12-30**: the 30-day rule fails closed until usage is 30 days old.

## Key points

- Usage and lineage events are products of the `governance` domain, landed from two topics with the
  same Kafka connector as Kraken's trades, read by two platform services alone.
- The release compiles each product's lineage closure; runs add what they actually did.
- Retiring a product needs a deprecation, a passed sunset, no grant and no query in 30 days.
- Each table's retention is in its contract; tags keep what must outlive it.
- A past day is a view of its own over a tag of its own, under the same rules as today.
