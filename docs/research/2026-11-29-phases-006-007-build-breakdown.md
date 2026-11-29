# Phases 006 and 007: the build breakdown

**Question:** what exactly is built in phase 006 (catalog, metadata, lineage and usage) and phase 007 (REST
complete, demo readiness and the tag), in what order, in steps of 15 to 30 minutes, each with its files, its
profile (unit or one container slot), its one proving command and whether it touches the data path the 48-hour
soak covers; which decisions are the owner's before anything is built; and when can `v3.0.0-beta.1` be tagged?
**Status:** analysis before the work, not a decision. Nothing here is built. Where it differs from an earlier
document, these win, later over earlier: the plan files
[`006-catalog-metadata-lineage-usage.md`](../plans/2026-11-26-unified-product-platform/006-catalog-metadata-lineage-usage.md)
and [`007-rest-complete-and-demo-tag.md`](../plans/2026-11-26-unified-product-platform/007-rest-complete-and-demo-tag.md)
(their full text is in scope, nothing deferred: the owner's ruling of 2026-11-29);
[`DECISIONS-FINAL.md`](./2026-11-26-unified-platform-architecture/DECISIONS-FINAL.md) and the
[decisions addendum](./2026-11-26-decisions-addendum.md); the owner's rulings of 2026-11-29 on the soak (below);
ADR-056, 058, 059, 060, 061, 062 and 063 with their Outcomes; the frozen interfaces
[`phase-001-interfaces.md`](../development/phase-001-interfaces.md) and the schemas under `contracts/schema/`;
`CHANGELOG.md` to the 3.0.0-alpha.7 release candidates. Its shape is the
[phases 004 and 005 breakdown](./2026-11-28-phases-004-005-build-breakdown.md); its step ids (`D-n`, `I-n`, `W0-n`
to `W4-n`) are this document's own. Checked against the tree at `3aba578` (branch `phase/005-enriched-product`,
live as `v3.0.0-alpha.7-rc.2`; `v3.0.0-alpha.7` not yet tagged).

## Terms used once and then assumed

- **Data path:** what the soak covers: capture, connectors, landing, bronze, dbt builds, maintain, the table catalog
  (Lakekeeper, "the catalog service" of the owner's ruling) and storage. Its exact file list is the section
  "Data path" below. A step marked **DP** changes it; a deploy that carries a DP change restarts the soak's clock.
- **Soak:** one 48-hour run of the live data path with no DP change, starting once `v3.0.0-alpha.7` is live with
  maintain and expiry clean, then 12 hours on the final beta build for REST and the catalog (owner, 2026-11-29).
- **The batch (B1):** every DP change of both phases, merged and deployed together, once.
- **Pinned release:** a release whose data-path images (Spark, fetch, dbt-runner, Airflow) are the soaked
  release's, compiled by `make release-pinned` (W1-14); `make soak-diff` (W1-13) says whether a release changes
  the data path.
- **Container slot, unit-only, `$PYTEST`, `$DOCGATES`:** as in the phases 004 and 005 breakdown. `$PYTEST` is
  `uv run --no-project --with pytest==9.2.0 --with pyyaml==6.0.4 --with fastavro==1.12.2 --with duckdb==1.4.4 pytest`;
  `$DOCGATES` is `python3 scripts/check_docs.py words <files>`, `counts` and `data`, and section (a) of
  `scripts/check-docs.sh`; `make check-docs` starts promtool, so it is a slot.
- **The onboarding product:** plan 007's third product, from a new domain, on a branch until the walkthrough.

## Method

- **Two pull requests on one branch, `phase/006-007-catalog-rest-demo`:** 006 merges to `main` and is tagged
  `v3.0.0-alpha.8`; 007 merges and is tagged `v3.0.0-beta.1`. Each step is a short-lived branch merged into the
  phase branch; `v3.0.0-alpha.8-rc.N` and `v3.0.0-beta.1-rc.N` tags are what the maintainer deploys between merges.
- **Owner decisions first** (D-n), then **interfaces** (I-n) where several steps share a surface, then the
  **riskiest unknowns** (W0), each proven on a throwaway before anything builds on it.
- **The data path changes once.** Every DP step of both phases is in wave 1 (B1), reviewed before its deploy, and
  deployed as one release candidate. Every later deploy is a pinned release that `make soak-diff` reports SAME.
- **Steps of 15 to 30 minutes on disjoint files.** A shared file is edited in the order of the shared-file table.
- **One container job at a time.** Every step is `unit` or `slot`; slot steps form one queue; unit steps run beside
  it, any number at once. A throwaway beside the live stack during the soak is logged as an overlap with its start
  and end.
- **`make spine-e2e` at each merge point** (M1 to M4 below; a merge point merges a group of steps, as 004 and 005
  did), `FULL=1` before each tag, plus a scratch `make release` against real images.
- **One adversarial review round per pull request and a phase audit at PR open**; critical and high fixed, medium
  and low logged, a medium that silently produces wrong data counted as high. B1 has its own review before its
  deploy, so a fix to it does not restart the clock a second time. Documents once, at the end of each phase.
- **No real venue data or market-derived numbers are committed.** The usage, lineage and onboarding fixtures are
  synthetic, written by hand in the publisher's or Trino's format.

## What exists today, line by line against the plans

### Plan 006

| Plan line | Exists (where) | Missing |
|---|---|---|
| Every grant and expectation for every product; the coverage rule refuses a policy without one | the coverage rule (`platform/k2gen/k2gen/checks/access.py:104-110`: a read row per holder, a row naming each unheld reader view); grants per product (`contracts/*/*/grants.yaml`; the Kraken-derived ones empty by the owner's ruling, their comments say why); the hand-written rows of `tests/access/expectations.yaml` | rows for the two new governance products and the onboarding product; REST rows a platform-held principal can run live (only `p.analyst-a`'s are `via: [sql, rest]`, `tests/access/expectations.yaml:143,150`, and live runs skip a person's rows, `scripts/access_verify.py:40-50`); the reading of "every grant" under the no-grant ruling (D11) |
| The catalog site: search over products, columns and join keys | nothing: the site is static HTML with no script (`platform/catalog-site/k2site.py:9-11`; `services/k2-api/k2api/app.py:46-47`, CSP `default-src 'none'`), and `scripts/verify/catalog-site.sh:8-9` asserts no script | the search page and index (D6) |
| Per product a lineage diagram | product-level nodes and edges from the output ports' `inputContracts`, direct edges only (`platform/k2gen/k2gen/emit/catalog.py:146-151`); not drawn | the transitive graph, the diagram |
| Quality from the governance tables | the newest dbt invocation's test counts per product (`k2site.py:156-165`), quality rules by name (`k2site.py:514-515`) | each test's status by name, the last builds' outcomes |
| Who can read (principal and role) | `readers` from grants (`emit/catalog.py:142`), drawn per role (`k2site.py:466-477`) | nothing |
| Example queries, join keys, links to the dbt docs | `_sec_examples`, `_sec_joinable`, `_sec_dbt` (`k2site.py:539-563`) | nothing |
| It reruns after each deploy and on a schedule, served at `/catalog/` | after each deploy and rollback (`scripts/deploy.py:1603-1643`); daily by `make site-install` (`mk/run.mk:49-56`, not installed: the owner's action); served by k2-api (`app.py:108`) | the timer's install (owner) |
| Usage: Trino's Kafka event listener to a governance topic, landed by the platform's own Kafka connector as `governance.query-usage` | nothing: Trino's etc has no event listener (`platform/k2gen/k2gen/emit/trino_etc.py:194-206`); Redpanda has nine market topics and no governance one (`docker/redpanda/init.sh:186-196`, `contracts/domains.yaml:12-21`); the Kafka connector decodes only Confluent-framed Avro of `RawMessage` (`docker/lake/kafka.py:90`, `:711-720`), and Trino's listener writes JSON | the listener, the topics, a JSON payload kind in the Kafka connector, the product |
| A privacy note on usage records of pseudonymous people | the principals are pseudonymous ids (`contracts/access/principals.yaml`, `kind: person`) | the note (D5) |
| Product-level lineage from ports and model level from the dbt manifest, in the release | ports: as above; each model's reads are parsed by k2gen for the access checks (`platform/k2gen/k2gen/checks/sql.py:276`, `model_reads`); the dbt manifest is made only at deploy, by `k2-dbt docs` into the site volume (`docker/dbt-runner/k2_dbt.py:1078-1086`, `scripts/deploy.py:1620-1626`), not in the release | model-level edges in the release (departure below) |
| The reference snapshot each enriched run read, from run records | every build's `started` rows carry each input's snapshot, state and lag (`k2_dbt.py:833-837`) | shown nowhere |
| OpenLineage events from the Airflow provider and from `dbt-ol`, into the governance topic, landed the same way | a reserved, null `openlineage_run_id` column (`platform/runs/run_record.sql:33`, `contracts/schema/run-record.schema.json:61`); the factory turns OpenLineage parent injection off (`docker/airflow/dags/factory.py:230`) | the provider (not in `docker/airflow/Dockerfile:28`), `dbt-ol` (not in `dbt/pyproject.toml`), the transport, the landed product (D4) |
| `GET /v1/lineage/{product}?direction=up\|down` | nothing: the frozen OpenAPI has no such route (`services/k2-api/openapi.yaml:30-177`) | the route, added to the frozen document (I-4) |
| A retirement needs deprecation first, the sunset passed, no declared reader, and no query in 30 days | deprecation first and the sunset (`platform/k2gen/k2gen/checks/versions.py:41-47`, `:118-134`); no live input port on a retired table (`:167-173`); no new reader of a deprecated product (`:174-179`, `access.py` `grant-new-on-deprecated`) | no declared reader (a grant on a retiring product), no query in 30 days (usage as an input: I-7) |
| Retention as code: each table's `retention` compiles into the release and per-product maintenance applies it, never below the floor | compiled into `compiled/lake/retention.json` (`platform/k2gen/k2gen/emit/lake.py:224-319`); applied by `maintain` (`docker/lake/maintain.py:199-274`); its result lists what it expired (`maintain.py:327-329`), which `record` writes into the run record's detail (`factory.py:378-399`); the 7-day floor for a table another product reads (`checks/docs.py:119`, `:450-451`) | the floor for a table a reader role reads only if `as_of` is offered (D1); `scripts/verify/retention.sh`; the ADR, and ADR-028's Outcome for its section 12 (`docs/adr/ADR-028-non-goals-and-honest-limits.md:235`, no Outcome yet; phase 004 took no ADR for the landing rule) |
| Runbook: verify access end to end; chapter 26 | `docs/runbooks/verify-access-after-a-release.md` | its end-to-end widening; chapter 26 |

### Plan 007

| Plan line | Exists (where) | Missing |
|---|---|---|
| Keyset cursor, `next` null on the last page | the key order a page is sorted by (`services/k2-api/k2api/app.py:216-221`); a cursor is refused (`:332-333`), a page over `limit` is 422 `result_too_large` (`:435-436`) | the cursor (I-5) |
| `as_of` only to audited snapshots in the 7-day window | refused, 422 `as_of_unavailable` (`app.py:330-331`, `openapi.yaml:18-23`); readers cannot time travel through a view, a tested property (`tests/access/expectations.yaml:80-82`, gate h1.09; `scripts/access_verify.py:20-21`) | a read path, if offered (D1) |
| State headers, 410 for a retired product | declared, never sent (`openapi.yaml:95-97`, `:200-209`, `:286-290`); state and sunset in the release's catalog document (`emit/catalog.py:154-155`); no lifecycle table exists | the headers and 410 (I-5) |
| Key rotation and revocation; `make api-key ROTATE=1` | rotation (`scripts/principal-secret.py:368-391`, `mk/principals.mk:15-17`), effective at once with no restart or deploy (`services/k2-api/k2api/keys.py:5-8`, `:27-49`); removal of a whole principal (`mk/principals.mk:20-21`) | a key's revocation alone; `scripts/verify/key-rotation.sh` |
| `make api-verify` | REST equal to SQL per row, in the access suite's REST leg (`scripts/access_verify.py:30-35`) | the target and its script |
| The onboarding product on the public-API connector, checks posting a `k2gen diff` | the connector kind (`docker/fetch/fetch.py`, `docs/runbooks/onboard-a-public-api-product.md`); CI writes the `k2gen diff` to the run's summary (`scripts/verify/ci-validate.sh:40-44`, `.github/workflows/ci.yml:97-98`) | the product (D2) |
| `make demo`, its reset, the walkthrough | `make restore` restores the newest complete backup run only (`scripts/restore.py:145-160`) | all three (D3) |
| Screenshots through `make screenshots`, a recorded run | `make screenshots` captures dashboards and consoles (`Makefile:184-192`, `scripts/screenshots/shots.py`), checked by `scripts/screenshots/check.py` | the catalog and REST shots; the recording |

## Contradictions found

Between the plans and the code, and between documents. Each is resolved by a default below or an owner decision.

| # | Says | Reality | Resolution |
|---|---|---|---|
| 1 | Plan 006: usage and OpenLineage events "into the same governance topic" | a topic is read by one product (`connectors.topic-claimed-twice`, `phase-001-interfaces.md:662-672`) | two topics, one per product (default) |
| 2 | Plan 006: `GET /v1/lineage/{product}` | the OpenAPI froze "every /v1 route" (`openapi.yaml:2-3`) and addresses products by `{domain}/{product}` | `/v1/lineage/{domain}/{product}`, added through I-4 (default) |
| 3 | Plan 006: "model level from the dbt manifest, in the release" | the release is compiled in `tools` with no dbt and no network (`scripts/deploy.py:2053-2057`); the manifest exists only in the site volume after deploy | model-level edges from k2gen's own `model_reads`, compiled into the catalog document; the dbt docs keep the manifest's graph (default) |
| 4 | Plan 006: usage "landed the same way" by the Kafka connector | the connector decodes only Confluent-framed Avro (`kafka.py:90`, `:711-720`) | a JSON payload kind (I-3, W1-3, W1-4) |
| 5 | Plan 006: "every grant" | the owner rules no grant on a Kraken-derived product (2026-11-29, "leave as is"); `grants.yaml` comments | D11 |
| 6 | Plan 006: the privacy note says "how long it is kept" | every Kafka landing is never expired (owner, 2026-11-28; `phase-001-interfaces.md:429-434`) | D5 |
| 7 | Plan 006: "retiring a product queried within 30 days fails" in `make test-k2gen` | the checks are pure functions of a document set (ADR-056 part 1) and `make release` compiles with no network | usage enters as an input file (I-7) |
| 8 | Plan 007: `as_of` resolves to audited snapshots | Trino 484 refuses a version on a view, and readers have no base (ADR-061); the access suite holds that refusal as a security property (`expectations.yaml:80-82`) | D1 |
| 9 | Plan 007: a rotation "replaces the stored hash in a pull request; the old key stops at the deploy that carries it" | no credential hash is ever committed (the addendum; `phase-001-interfaces.md:73-106`), and `keys.json` is reread on change (`keys.py:5-8`) | rotation is immediate; `key-rotation.sh` proves it with no deploy (default) |
| 10 | Plan 007: "state headers from the lifecycle table" | no lifecycle table exists; the state is the release's catalog document (`emit/catalog.py:154-155`) | headers from the document (default) |
| 11 | Plan 007: `make demo` restores "a recorded baseline with `make restore` from a named backup set" | `restore.py` refuses a run older than the newest (`scripts/restore.py:150-152`); a restore rewinds Kraken's landing past the topic's 48 hours (`docker/redpanda/init.sh:82`) and is a data-path event | D3 |
| 12 | Plan 007: `make demo` restores a baseline, then prints "(a) the onboarded product's first audited run record" | the baseline does not hold the onboarded product | D3 |
| 13 | Plan 007: the reset is "a revert of the onboarding merge through a pull request, a redeploy" | a release compiled from the revert against the onboarded release fails `versions.transition-not-allowed`: an active product may not leave the set (`versions.py:41-47`, `:137-142`) | the reset deploys the recorded baseline release by id, then the revert merges on `main` (D3) |
| 14 | Plan 007: `docker exec k2-trino trino --execute "SHOW CATALOGS"` | names no user, password or HTTPS (as the replaced lines of 004 and 005) | the reset's own check over TLS (W4-8) |
| 15 | Plan 007: `gh pr checks <pr>  # k2gen diff in the summary` | `gh pr checks` prints statuses; the diff is in the run's summary page | `gh pr checks <n>` for green, the summary page for the diff |
| 16 | Plan 006: `make access-verify` "every expectation of every product" | without `RELEASE=` or `LIVE=1` it is a usage error (`mk/access.mk:37`); live runs only platform-held rows by design | `RELEASE=<scratch release>` for every row; `LIVE=1` for the held ones |
| 17 | Plan 006: "the plugin is in `trinodb/trino:484`" | unproven in this repository | W0-1 |
| 18 | This step's brief: k2-api in `platform/api/` | it is `services/k2-api/` | noted |
| 19 | (code, not a document) the dbt-runner image copies all of `platform/k2gen/k2gen`, `contracts/schema` and `scripts/verify/catalog_drift.py` (`docker/dbt-runner/Dockerfile`), and releases build images reproducibly from the tag's tree (`scripts/deploy.py:1985-2033`) | every k2gen change, catalog work included, gives dbt builds a new image | pinned releases (W1-14) |

## Owner decisions

**Needed before building**, in the order they block work. Each states the options, a recommendation and the step
it blocks.

| # | Decision | Options and each one's consequence | Recommendation | Blocks |
|---|---|---|---|---|
| D1 | REST `as_of` | (a) Not offered at beta: 422 `as_of_unavailable` stays and the documents say so; plan 007's `as_of` line and `api-verify`'s "an `as_of` before a rollback" become stated replacements; the 7-day window still serves rollback and `k2_input`. (b) Offered at day granularity: a rolling set of daily tags kept 7 days and one guarded reader view per slot, `as_of` resolved to the newest audited snapshot at or before it; the wrapper or maintain moves the tags (data path, in B1, about four more steps and one slot proof, W0-6), seven more views and rules per output, and a reader time travel the access suite now refuses (gate h1.09). (c) Readers granted the base at a version: refused, it breaks ADR-061 | (a): Trino 484 refuses a version on a view, so any `as_of` is a new read path through the one enforcement point, and no demo moment needs it | I-5, W3-3; (b) also W0-6 and B1 |
| D2 | The third product, its publisher and terms | (a) The ECB Data Portal's euro-area HICP inflation, monthly, unpaginated JSON from one host: the publisher whose terms the owner recorded for `ecb-fx-rates` (redistribution allowed, attribution "Source: European Central Bank", `contracts/fx-reference/ecb-fx-rates/product.odps.yaml:98-103`), to be confirmed for the Data Portal's host. (b) The World Bank Indicators API, paginated `page=<n>` from 1 (the connector's page mode, `docker/fetch/fetch.py:305`), under the licence its terms page states. (c) Another public series of the owner's choice. Each: a new domain (name the owner's, e.g. `macro-economy`), its terms quoted once from the publisher's page (W0-5) before any non-owner grant, and whether `p.analyst-a` is granted `full_reader` | (a), domain `macro-economy`, a grant to `p.analyst-a` once the terms are recorded | W0-5, W4-1 to W4-5 |
| D3 | What `make demo` resets, and how the onboarding moment is undone | (a) As plan 007 writes it: `make restore` from a named baseline backup, then the baseline release: `restore.py` must accept a run older than the newest (a safety rule it holds today), every Kraken record landed since is lost or relanded, beyond 48 hours a below-log-start failure and an accept-data-loss run, the five rebuilds after a restore (unmeasured at live size), and a destructive operation on live data each rehearsal. (b) Reset only what the demo changes: `make demo-reset` redeploys the recorded baseline release, pauses and deletes the onboarded DAG, drops the product's namespaces (the empty warehouse stays), checks the domain's catalogs are gone and runs `make release-verify`; the operator then merges a revert of the onboarding pull request on `main`; `make demo` verifies the baseline (or the baseline plus the onboarded product) and prints each moment's evidence; live data untouched. (c) Onboard once for real at the tag; later audiences see the recording | (b), with `make backup` before each rehearsal; (c) only if W0-5's CI time makes a live pull request impractical | I-8, W4-7, W4-8 |
| D4 | OpenLineage: source, transport, where events land | (a) As written: Airflow's OpenLineage provider and `dbt-ol`, Kafka transport to a governance topic: the Airflow and dbt-runner images change, the wrapper calls `dbt-ol`, the dbt-runner joins Redpanda's network (it is on `k2-catalog` alone today, `docker-compose.yml` service `dbt-runner`), and the factory's own operators need lineage facets, since the provider knows nothing of them: about five more DP steps and three more slot jobs, inside the one batch, and both emitters then run inside every soaked task. (b) Events built by the platform from its run records and the release (each step's inputs at their snapshots, outputs, run and job ids), OpenLineage 2-0-2, produced with each `make site` run (after every deploy, and daily once the owner installs the timer) through Redpanda's HTTP proxy with the standard library, landed as `governance.lineage-events`: no change to the run path, events minutes to a day late. (c) No events: ports, model reads and run records only, the plan's lighter form. Where they land, for (a) and (b): a topic of their own, landed by the Kafka connector | (b): the same facts as (a), from the records that already hold them, with nothing added to the soaked path; the event format stays the open standard | I-4, W0-3, B1's contents |
| D5 | Usage records: fields, readers, retention | (i) Fields: keep the query id, the session user (the caller, also for k2-api's impersonated reads), the authenticated identity, source, state, error code, times, tables and columns; drop the query text, client address and user agent at the listener, so they never leave Trino. (ii) Readers: platform-team rows only; the retirement rule reads them as `svc.platform`; the catalog page shows per product a count of queries and of distinct principals over 30 days, never an id. (iii) Retention: (a) as every Kafka landing, never expired, stated in the privacy note; (b) N days everywhere (landing, bronze, silver): a row-expiry pass with the Spark key and offset continuity that knows an expired prefix, three more DP steps and a slot proof (W1-7a to W1-7c); (c) the silver readers query bounded to 90 days by its own model, the raw landing kept as every Kafka landing, platform-only, reviewed at the release gate | (i) and (ii) as stated, (iii)(c): the retirement rule needs 30 days, (c) bounds what any reader sees with no new data-path code | I-2, W1-5, W1-6, W2-6, the privacy note in W2-15 |
| D6 | Search on a static site | (a) No script: a generated search page listing every product, table, column and join key with links, found with the browser's find; the CSP unchanged. (b) (a) plus one same-origin script that filters it as you type; the page works unchanged with script off; the catalog's CSP gains `script-src 'self'`, and `catalog-site.sh`'s no-script rule allows exactly that file. (c) A k2-api search route the script calls: a new route in the frozen API and a second reader of the catalog beside the site (plan 006 trap 8: one rendering) | (b) | I-6, W2-4, W2-7 |
| D7 | Moment (c): which table shows two roles | The standing ruling allows no grant on Kraken-derived data. (a) The access canary's `events` (`contracts/governance/access-canary/events.odcs.yaml`): `full_reader`; `delayed_reader` with `event_ts` delayed 20 minutes and `note` masked; `public_reader` by region; its rows already run live in `make access-verify LIVE=1`. (b) ECB gold with a new delayed role: a delay on daily fixings shows nothing, and it needs a new principal and grant. (c) Kraken's `silver_trade` (delay and two masked columns), after the owner rules on Kraken's terms | (a) | W4-6 |
| D8 | Moment (d): bad data stopped, live or on a throwaway | (a) On throwaway lakes from the live release, the existing `scripts/chaos/fx-bad-file.sh` and `scripts/chaos/dbt-failing-test.sh` (recorded at 126 s and 160 s, `scripts/chaos/README.md:140,142`), nothing injected into the live lake, shown beside the live lineage and run records of `candles-eur`. (b) On the live lake: a new operator command that lands a given file into a live product (none exists), and ECB's bronze `audit` left blocked until the operator's clearing statement, one more reset item | (a) | W0-7, W4-6 |
| D9 | Kraken-derived data in front of the audience, in screenshots and the recording | Kraken's terms (read 2026-11-28) allow use "only for your own benefit", and the audience includes potential users. (a) Kraken-derived products shown by metadata only (page, lineage, state); rows only from ECB and the canary; screenshots and the recording committed only when they hold no Kraken-derived row, kept off the repository otherwise. (b) Rows shown live, nothing with rows recorded. (c) Ask Kraken | (a) | W4-9, W4-13, W4-14 |
| D10 | The soak clock and the demo's live deploys | (i) B1 must deploy after `v3.0.0-alpha.7`, so the clock restarts once, a few hours in; or the clock starts at B1's deploy (the same end time). (ii) A new domain's deploy runs lake-init and restarts Trino, and `make demo-reset` redeploys: (a) every live rehearsal after the 48 hours and the 12 on the final build, the mechanics proven meanwhile on the rehearsal project (W0-4); (b) rehearse during the soak and restart it each time | (i) start the clock at B1's deploy; (ii)(a) | W1-18, W4-13 |
| D11 | Plan 006's "every grant" under the no-grant ruling | Read as: every product has the grants the owner allows and an expectation row for each reader view; the five Kraken-derived products and `candles-eur` keep none (their denial rows stand); the two governance products are platform-team only; `fx-crosses` (the ECB's terms apply, its `grants.yaml` comment) takes `p.analyst-a` as `full_reader` only if the owner says so | that reading; `fx-crosses` granted, since the ECB allows redistribution with attribution | W2-12 |

**Defaults taken** (engineering choices, not the owner's; each changeable at review):

- The lineage route is `/v1/lineage/{domain}/{product}?direction=up|down`, the release's graph only; the snapshots
  a run read are on the catalog page, read as `svc.catalog`, so `svc.api` (which may read `t$refs` and nothing
  else, `model.REFS_READERS`, `platform/k2gen/k2gen/model.py:295`) is not widened.
- The transitive graph (up and down, across products) is computed once, by the catalog emitter, into each
  product's catalog document; the route and the page read it. Model-level edges come from k2gen's `model_reads`.
- Two governance topics, `k2.governance.query-usage` and `k2.governance.openlineage`, one partition and seven days
  each, created by `docker/redpanda/init.sh` and listed by the governance domain.
- A JSON payload kind for the Kafka connector: the landing unchanged; bronze holds the value as UTF-8 text in one
  `payload` column with the landing's lineage columns, audited as a JSON object; silver parses it in dbt.
- `query-usage` and `lineage-events` run hourly (minutes 25 and 35), off the five-minute chain's Spark slot.
- The retirement rule lives in `checks/versions.py`, its usage read from a file (`k2gen check --usage`); deploy's
  preflight writes that file from live usage as `svc.platform`; CI, which has no stack, prints that the rule was
  not evaluated.
- The cursor is opaque base64url JSON (the snapshot id and the last key), compared by an expanded lexicographic
  predicate; a moved tag refuses the next page with 422 `snapshot_moved`; a table with no key keeps
  `result_too_large`.
- `K2-Product-State` on every product, contract and data answer; `Deprecation` as an RFC 9745 date (`@<epoch>`),
  `Sunset` as an RFC 8594 HTTP date, both from `lifecycleChange`; 410 `retired` on the product, contract, data and
  lineage routes while a retired product is in the release, 404 once it leaves.
- A key's revocation alone is `make api-key-revoke PRINCIPAL=` (a new mk file); rotation stays immediate.
- The lineage diagram is inline SVG drawn in Python: no script, CSP unchanged for it.
- OpenLineage's 2-0-2 JSON schema is vendored under `contracts/schema/` beside ODPS and ODCS; the event `producer`
  is `https://k2.invalid/k2lineage`, the domain the repository's schema ids use; a run id is uuid5 of
  `<dag_id>/<run_id>/<task>`, so a rerun emits the same id and silver deduplicates. The run record's
  `openlineage_run_id` stays null under D4 (b): the step emitted nothing; the id is derivable (I-4).
- The data-path images of every non-DP release are pinned to the soaked release's (`make release-pinned`), and
  every deploy is reported against `make soak-diff`.
- `make demo` uses only principals whose secrets the platform holds (the canary's, `access_verify.platform_held`);
  the presenter repeats moment (b) on ECB gold as `p.analyst-a` by hand.
- The recording is util-linux `script --log-timing`, already on the host; the onboarding tags are
  `v3.0.0-beta.1-rc.<n>`; the onboarding pull request is opened at the walkthrough's start so its checks run during
  moments (b) to (d); the demo baseline's release id is kept in `${K2_RELEASES}/demo-baseline`.
- `make demo-reset` checks no mode: production mode is the to-release plan's (its file `005-release-gate.md`).

## Data path

**(a) The file list.** A change to any of these, merged and deployed, restarts the soak's clock.

| Path or service | Why |
|---|---|
| `services/capture-rust/**` but `tests/` and READMEs; `config/instruments.yaml` | capture |
| `docker/redpanda/**`; `schemas/avro/**` | the topics, their retention, the subjects `redpanda-init` registers |
| `docker/lake/**` but `README.md` | connectors, landing, bronze, expire, maintain, compaction, lake-init and the MinIO policies |
| `docker/spark/**`, `docker/fetch/**` | the engine image; the fetch one-shot |
| `domains/**` but `domains/*/tests/**` | parsers and audits, run in fetch |
| `docker/airflow/dags/**`, `docker/airflow/Dockerfile`, `docker/airflow/init-db.sh` | the factory, the one-shot dispatch, the scheduler's image |
| `docker/dbt-runner/**` but `test_k2_dbt.py` | the wrapper and its image |
| `dbt/**` but `dbt/tests/**` and READMEs | macros, profiles, the project, the package and uv locks (the Airflow and dbt-runner images both copy `dbt/uv.lock`) |
| `platform/runs/k2runs.py`, `run_record.sql`, `holds.sql` | `resolve` and `record` load k2runs from the release (`factory.py:94`, `:351-356`), and so does the wrapper (`k2_dbt.py:864-872`) |
| `platform/k2gen/k2gen/**`, `platform/k2gen/uv.lock`, `contracts/schema/**`, `scripts/verify/catalog_drift.py` | copied into the dbt-runner image; data path unless the release pins that image (pinned releases) |
| `contracts/**` and `contracts/domains.yaml`, `contracts/access/*.yaml` | data path through what they compile to, below |
| Compiled into a release: `compiled/products/**`, `compiled/airflow/**`, `compiled/dbt/**`, `compiled/lake/**`, `compiled/trino/etc/**`, `compiled/trino/views.json`; the entries of `rules.json` and `groups.txt` for the writing principals (`dbt_*`, `pub_*`, `svc.runs`, `svc.platform`, `svc.operator`); the release's `platform/` copies of the run code | what the runs read; a change to Trino's etc restarts Trino and drains every DAG (`model.NEEDS_BY_PREFIX`, `model.py:148-157`) |
| `docker-compose.yml` services `redpanda`, `redpanda-init`, `capture-*`, `minio`, `prefect-db` (Airflow's and Lakekeeper's databases), `lakekeeper-migrate`, `lakekeeper`, `lake-init`, `spark-iceberg`, `trino`, `airflow-migrate`, `airflow-api-server` (Airflow 3's execution API: every task reports through it), `airflow-scheduler`, `airflow-dag-processor`, `fetch`, `dbt-runner`; networks `k2-net`, `k2-catalog`, `k2-egress`; volumes `redpanda-data`, `minio-data`, `postgres-data`, `k2-spool` | the services the data path runs on |
| Live operations: a deploy `make soak-diff` does not call SAME; `make restore`, `make restore-drill`, `make rebuild`, `make drop` of a live product, an accept-data-loss run, `make hold` of a soaked product, `make engine-keys ROTATE=`, a rotated builder, publisher or `svc.runs` password, `make lake-init`, a stopped or recreated data-path container, a `.env` change to a data-path variable | each changes what runs without a file |

**Not data path:** `services/k2-api/**`; `platform/catalog-site/**`; `scripts/**` but `catalog_drift.py`; `mk/**`,
`Makefile`, `tests/**`, `docs/**`; `docker/prometheus/**`, `docker/grafana/**`, `docker/alertmanager/**`,
`docker/tools/**`, `docker/airflow/statsd-mapping.yml`, `docker/airflow/tests/**`; compose services `prometheus`,
`grafana`, `cadvisor`, `alertmanager`, `airflow-statsd`, `redpanda-console`, `tools`, `k2-api`, `clickhouse`
(paused); compiled `compiled/catalog/**`, `compiled/api/**`, `compiled/prometheus/**`, and the reader principals'
rules and groups.

**The borderline cases, and why each falls where it does:**

- **The DAG factory** is data path: it is every product's run, and Airflow reparses it when each task starts
  (`factory.py:13-16`).
- **The dbt wrapper** is data path: every build and the publish guard.
- **k2gen's emitters** fall by output: `pipeline`, `dbt`, `lake` and `trino_etc` feed the runs; `catalog`, `api` and
  `alerts` do not; `trino_rules` splits by principal (a writer's rule decides whether a build can write, a reader's
  only what a reader sees). But all of k2gen is in the dbt-runner image, so any k2gen change is data path by image
  unless the release pins that image. The pin is what lets the catalog work deploy during the soak.
- **`k2runs.py`** is data path. The catalog page imports it (`k2site.py:36-37`) for `state` and `offset_gaps`; any
  new reader of run records for the page goes in `platform/catalog-site/`, never in `k2runs.py`, until the soak ends.
- **Compose** falls by service, as listed; a deploy recreates only the services whose definition or image changed.
- **Trino** is data path at its etc (dbt builds run on it; a restart drains every DAG), not at a reader's rule (a
  rules-only change is live in 5 s with no restart, `emit/trino_etc.py:10-13`).
- **Lakekeeper** is data path ("the catalog service"); the catalog site is not.

**(b) Each step is marked DP or not in the tables below.** **(c) The order:** every DP step is in wave 1 (B1),
built in parallel, reviewed (W1-17), merged at M1 and deployed once as `v3.0.0-alpha.8-rc.1` (W1-18). Everything
after it is a pinned release that `make soak-diff` calls SAME. **Soak restarts implied: one**, at B1's deploy, a few
hours after `v3.0.0-alpha.7` (about 6 hours of work once the owner answers, estimated below); **zero** if the owner
counts the clock from B1's deploy (D10), which ends the 48 hours at the same moment. The only later restarts are
unplanned: a critical or high finding in B1 after its deploy, which W1-17 exists to prevent. The demo's live
onboarding deploys come after the soak and its 12 hours (D10).

**Option (a) of D4, weighed honestly.** A flag that defaults off does not help: the soak would never run the
emitters, and turning them on at beta changes every soaked task's behaviour with no soak behind it. So (a) must be
on from B1, adding the Airflow image, the dbt-runner image, its network, the wrapper and the factory to the batch:
still one restart, but five more DP steps and two runtime emitters in every task of the soak. Option (b) gives
readers the same events with nothing added to the run path, at the cost of emission minutes to a day late. That is
why (b) is recommended.

## Interfaces first

| Id | Freezes | Files | Profile | Proof | Depends on |
|---|---|---|---|---|---|
| I-1 | The data path as code: the list above as a table of globs, compose services and compiled prefixes; the writing principals of the rules; the pin rule (data-path images from the soaked release); what `make soak-diff` prints | `docs/development/phase-001-interfaces.md` (a dated section) | unit | `$DOCGATES` pass | none |
| I-2 | The usage record (D5): the topic; the listener's events (completed only) and the fields kept and dropped; bronze (`payload` and lineage columns) and silver columns; what counts as a query of a product (any of its reader relations or bases among the inputs); the platform's own principals excluded from the retirement count; retention; readers | interfaces doc; `contracts/schema/k2-v2.schema.json` (descriptions only) | unit | `make test-k2gen` exits 0 | D5 |
| I-3 | The Kafka JSON payload: `envelope.format` `json`, no framing and no registry; bronze's columns; the audit (each payload a JSON object); the landing and staging by offset unchanged | `contracts/schema/pipeline.schema.json`, `k2-v2.schema.json` (the enum and descriptions), interfaces doc | unit | `make test-k2gen` exits 0 | none |
| I-4 | Lineage: the route (path, `direction`, the answer: release, nodes with contract id, product, domain, relation, layer and build; edges with `kind` `declared` or `read`), the catalog document's `lineage` additions (`up` and `down` closures, edge kinds, node domain and layer), additive; under D4, the OpenLineage event (job namespace `k2`, job name `<dag_id>.<task>`, run id rule, the snapshot facet, event types from run-record events) | `contracts/schema/catalog-product.schema.json`, `services/k2-api/openapi.yaml` (the route), interfaces doc | unit | `make test-k2gen && $PYTEST tests/test_frozen_interfaces.py -q` exit 0 | D4 |
| I-5 | REST completion: the cursor token and `next`; 422 `snapshot_moved` added to the error enum; the three headers' formats and source; 410 `retired`; `as_of` per D1; `make api-key-revoke` | `services/k2-api/openapi.yaml`, interfaces doc | unit | `$PYTEST tests/test_frozen_interfaces.py -q && make test-api` exit 0 | D1 |
| I-6 | The catalog site's additions: the search page and index (D6), the lineage section, quality per test, usage aggregates (D5), the snapshots the newest build read; the CSP for `/catalog/` | `platform/catalog-site/k2site.py` (its docstring only), interfaces doc | unit | `make test-platform` exits 0 | D5, D6 |
| I-7 | The retirement rule's input: `k2gen check --usage <file>`, `{"windowDays": 30, "products": {"<id>": "<newest query, UTC>" \| null}}`; codes `versions.retired-with-readers` and `versions.retired-while-queried`; who writes the file (deploy's preflight as `svc.platform`); CI's line | `platform/k2gen/INTERFACES.md`, interfaces doc | unit | `make test-k2gen` exits 0 | I-2 |
| I-8 | The demo (D3, D7, D8): `make demo`'s line per moment and its exit; `make demo-reset`'s scope and checks; `make demo-baseline` and its record | interfaces doc | unit | `$DOCGATES` pass | D3, D7, D8 |

## Wave 0: the unknowns

| Id | Unknown | Why risky | Throwaway proof | Command, expected line | Profile | Fallback | DP |
|---|---|---|---|---|---|---|---|
| W0-1 | Trino 484's Kafka event listener: the plugin is in the image; Trino starts and serves with no broker (the throwaway lakes of every stage but `run` have none); a query never waits on a down broker; events carry only I-2's fields; a k2-api read records the caller as session user and `svc.api` as the authenticated identity | the listener is new to Trino's start path, which every dbt build depends on; a listener that fails Trino's start on a missing broker would make Redpanda a hard dependency of every query | `scripts/verify/usage-listener.sh` (new), on a scratch release of W1-2's etc, with and without a throwaway Redpanda | `bash scripts/verify/usage-listener.sh <release>` prints `usage-listener: 6 PASS, 0 FAIL` | slot | the listener's own failure settings; else every throwaway lake gets a Redpanda and the live Trino a start dependency on it, recorded in the usage ADR | no (throwaway) |
| W0-2 | A JSON Kafka product lands, stages by offset, audits and publishes exactly once (killed before and after the landing commit, retried), and the Avro path is unchanged | `kafka.py` runs Kraken's trades every five minutes; a regression there is the soak's worst case | `scripts/verify/kafka-path.sh` group `j` (new) over a JSON fixture product, then groups a to c over Kraken's fixture | `bash scripts/verify/kafka-path.sh <release> j` prints `0 FAIL`; the same for `a`, `b`, `c` | slot | none: the batch waits until it holds | no (throwaway); proves W1-3, W1-4 |
| W0-3 | Under D4 (b): events built from run records and a release validate against OpenLineage 2-0-2's schema, one per run-record step, run ids stable over a rerun. Under (a): the provider and `dbt-ol` emit into a throwaway Redpanda from one DAG run and one wrapper build, validated by the same check | the emitter's output is a standard others read; an invalid event is silent | (b) `platform/catalog-site/k2lineage.py` (new) and `test_k2lineage.py` (new), `contracts/schema/openlineage-2-0-2.json` (vendored); (a) `scripts/verify/openlineage-path.sh` (new) | (b) `make test-platform` exits 0, the schema test among its passes; (a) `bash scripts/verify/openlineage-path.sh <release>` prints `0 FAIL` | (b) unit; (a) slot | (b) none needed; (a) D4 (b) | (b) no; (a) yes |
| W0-4 | The reset's path: a release adding a product of a new domain deployed (lake-init makes the warehouse, Trino restarts with two new catalogs), the baseline release redeployed (both catalogs gone, verify names the baseline), the product's namespaces dropped, then the product deployed again | never run: section 7b of the rehearsal adds a product of an existing domain only | `scripts/verify/deploy_rehearsal.py` section 7c (new, FAST too) | `make deploy-rehearsal FAST=1` exits 0, its `7c` lines PASS | slot | the reset redeploys the baseline and leaves the namespaces, dropped by hand | no (rehearsal project) |
| W0-5 | The live pull request's cost: CI wall time for a contracts-only change; one real fetch of D2's series (owner-approved outbound call) in a throwaway fetch container, its format, size and pagination; its terms page quoted once | a walkthrough moment that waits on a slow CI fails in front of the audience; a guessed response shape makes a wrong parser | `gh run list --workflow ci.yml --json databaseId,createdAt,updatedAt,conclusion -L 20` (durations); a `fetch` one-shot on a scratch release; nothing it fetches is committed | the durations' median printed; the fetch's `fetch.json` and exit 0 | unit (CI), slot (fetch) | the pull request opened before the session; D3 (c) | no |
| W0-6 | Only under D1 (b): an audited snapshot older than the tag read under the caller's own policies through a rolling-tag view, with the h1.09 rows rewritten | it is the one new read path through the enforcement point | `scripts/verify/as-of-tags.sh` (new) | `bash scripts/verify/as-of-tags.sh <release>` prints `0 FAIL` | slot | D1 (a) | no (throwaway) |
| W0-7 | Moment (d) beside the live stack: `fx-bad-file.sh` and `dbt-failing-test.sh` against the live release's directory, while the soak runs; their memory in Docker Desktop's VM and their time | a throwaway lake beside the live stack is the one-slot rule's failure case | the existing scripts, a log of the VM's memory | `bash scripts/chaos/fx-bad-file.sh <live release dir>` prints `fx-bad-file: 3 PASS, 0 FAIL`; `dbt-failing-test.sh` `6 PASS, 0 FAIL` | slot | D8 asked again | no |

**Assessed and dropped as unknowns:**

- **The lineage diagram without script:** inline SVG is markup, which `default-src 'none'` does not block; a
  rendering test holds it (W2-3).
- **A keyset cursor's walk:** pure code over a fake Trino; `make test-api` holds every case (W3-2).
- **Retention as code:** built; `retention.sh` (W2-11) proves it the way `runrecord-expiry.sh` proved the run
  records' expiry (`scripts/verify/runrecord-expiry.sh:1-16`).
- **Trino query events as a usage source:** the listener is that source; W0-1 holds its fields.

## Wave 1: the data-path batch (B1)

Every DP step of both phases, then its review, one merge point and one release candidate. Steps W1-7a to W1-7c run
only under D5 (b); W1-9 to W1-11b only under D4 (a); W1-12 only under D4 (b).

| Id | Builds | Files owned | Profile | Proof, expected line | Depends on | DP |
|---|---|---|---|---|---|---|
| W1-1 | The governance topics: `init.sh` creates both (one partition, seven days); the governance domain lists them; a test holds every listed topic to one `init.sh` creates | `docker/redpanda/init.sh`, `contracts/domains.yaml`, `tests/test_topics.py` (new) | unit | `$PYTEST tests/test_topics.py -q` passes | I-2 | yes |
| W1-2 | Trino's `event-listener.properties` (the Kafka listener, completed events, the usage topic, I-2's exclusions, its failure settings from W0-1) | `platform/k2gen/k2gen/emit/trino_etc.py`, `platform/k2gen/tests/golden/trino_etc/`, `platform/k2gen/tests/test_emit_trino_etc.py` | unit | `make test-k2gen` exits 0 | I-2 | yes |
| W1-3 | k2gen compiles a JSON Kafka product (I-3): the pipeline's bronze with `payload`; no registry for `json`; a JSON fixture product | `platform/k2gen/k2gen/emit/pipeline.py`, `platform/k2gen/k2gen/checks/connectors.py`, `platform/k2gen/tests/fixtures/v2/` (the fixture), `platform/k2gen/tests/golden/pipeline/`, tests | unit | `make test-k2gen` exits 0, the Kafka goldens unchanged | I-3 | yes |
| W1-4 | `kafka.py` stages a JSON payload (UTF-8 text, the JSON-object audit); the Avro branch unchanged | `docker/lake/kafka.py`, `tests/test_lake_kafka.py` | unit | `$PYTEST tests/test_lake_kafka.py -q` passes | I-3 | yes |
| W1-5 | `governance.query-usage` documents: the Kafka connector on the usage topic (JSON, hourly at minute 25), bronze and silver contracts (I-2), retention (D5), no grant, terms not needed (platform-written) | `contracts/governance/query-usage/` (new) | unit | `bash scripts/verify/ci-validate.sh <out dir>` exits 0 | W1-1, W1-3 | yes |
| W1-6 | Its silver model and unit tests on synthetic events in Trino's JSON shape (a REST read, a failed query, a query of two products); under D5 (c) the 90-day bound | `contracts/governance/query-usage/models/`, `unit_tests.yml` | slot | `make test-dbt SELECTOR=query_usage` exits 0 | W1-5 | yes |
| W1-7a | D5 (b) only: the row-expiry pass in `maintain.py --compact` for a product declaring `rowRetentionDays` (landing and bronze, the Spark key) | `docker/lake/maintain.py`, `tests/test_lake_maintain.py`, `contracts/schema/k2-v2.schema.json` (the property) | unit | `$PYTEST tests/test_lake_maintain.py -q` passes | W1-3 | yes |
| W1-7b | D5 (b) only: offset continuity and `product-verify` read an expired prefix as accounted (the expiry commit's summary) | `docker/lake/maintain.py`, `scripts/product_verify.py`, `tests/test_product_verify.py` | unit | `$PYTEST tests/test_product_verify.py tests/test_lake_maintain.py -q` passes | W1-7a | yes |
| W1-7c | D5 (b) only: the expiry on a throwaway, resume after it unchanged | `scripts/verify/kafka-path.sh` (group `e`) | slot | `bash scripts/verify/kafka-path.sh <release> e` prints `0 FAIL` | W1-7b, W0-2 | no |
| W1-8a | `governance.lineage-events` documents (D4 (a) or (b)): Kafka connector on the OpenLineage topic, JSON, hourly at minute 35 | `contracts/governance/lineage-events/` (new) | unit | `bash scripts/verify/ci-validate.sh <out dir>` exits 0 | W1-1, W1-3, I-4 | yes |
| W1-8b | Its silver `run_event` model, deduplicated by run id and event type, with unit tests on events W0-3 validated | `contracts/governance/lineage-events/models/`, `unit_tests.yml` | slot | `make test-dbt SELECTOR=lineage_events` exits 0 | W1-8a, W0-3 | yes |
| W1-9 | D4 (a) only: the Airflow image with the OpenLineage provider and its Kafka transport, under the constraints file | `docker/airflow/Dockerfile` | slot | `make test-airflow` exits 0 | W0-3 | yes |
| W1-10 | D4 (a) only: lineage facets on the factory's operators from each task's result | `docker/airflow/dags/factory.py`, `docker/airflow/tests/test_factory.py` | slot | `make test-airflow` exits 0 | W1-9 | yes |
| W1-11a | D4 (a) only: `openlineage-dbt` in dbt's lock; dbt-runner on `k2-net` for Redpanda, the fence tests moved with it | `dbt/pyproject.toml`, `dbt/uv.lock`, `docker-compose.yml` (service `dbt-runner`), `tests/test_catalog_fence_compose.py` | unit | `$PYTEST tests/test_catalog_fence_compose.py -q` passes | W0-3 | yes |
| W1-11b | D4 (a) only: the wrapper runs `dbt-ol build` with the transport's configuration, its exits unchanged | `docker/dbt-runner/k2_dbt.py`, `docker/dbt-runner/test_k2_dbt.py` | unit | `make test-platform` exits 0 | W1-11a | yes |
| W1-12 | D4 (b) only: the emitter W0-3 proved, run by deploy's site step after the catalog site and by `make site`, producing through Redpanda's HTTP proxy | `platform/catalog-site/k2lineage.py`, `scripts/deploy.py` (`sites`), `tests/test_deploy.py` | unit | `$PYTEST tests/test_deploy.py -q` passes | W0-3, W1-8a | no |
| W1-13 | `make soak-diff RELEASE=<id> [FROM=<id>]`: I-1's table as code over two releases' manifests, compose services, images and rules; prints `soak-diff: SAME` or each change | `scripts/verify/soak_diff.py` (new), `tests/test_soak_diff.py` (new), `mk/soak.mk` (new) | unit | `$PYTEST tests/test_soak_diff.py -q` passes, a changed file of each class reported | I-1 | no |
| W1-14 | `make release-pinned TAG=<tag> FROM=<release id>`: the data-path services' images taken from that release, the rest built from the tag | `scripts/deploy.py` (`compile_release`, `build_images`), `tests/test_deploy.py`, `mk/soak.mk` | unit | `$PYTEST tests/test_deploy.py -q` passes | W1-13, W1-12 (same file) | no |
| W1-15 | Access rows for the two governance products: every reader view denied to the consumers who probe it, `svc.catalog` and `svc.platform` read; the owner reviews each row | `tests/access/expectations.yaml` | slot | `make access-verify RELEASE=<scratch release>` exits 0 | W1-6, W1-8b | no |
| W1-16 | The run stage's claims 23 and 24: a query by a test principal reaches `query-usage`'s silver after one usage run (Trino's listener to the throwaway Redpanda, then load, audit, publish, build); lineage events built from the lake's own run records land in `lineage-events`' silver and validate; and `scripts/verify/usage-tick.sh` (plan 006's line) on the same machinery, `--live` for the stack | `scripts/verify/run-path.sh`, `scripts/lib/run-path-lib.sh`, `scripts/verify/usage-tick.sh` (new) | slot | `ONLY="run" make spine-e2e` prints `PASS run` with `run-path: 24 PASS, 0 FAIL` | W1-2 to W1-6, W1-8b, W1-12, W0-1, W0-2 | no |
| W1-17 | The batch's independent adversarial review: the DP diff (`kafka.py`, Trino's etc, `init.sh`, the two products; `maintain.py` and the OpenLineage path when chosen); critical and high fixed, each on its own profile, before the release candidate | `docs/audits/` (findings carried into W2-14's audit) | unit | its table holds; `$DOCGATES` pass | W1-16 | per fix |
| W1-18 | Merge point M1 and the release candidate: B1 merged, `make spine-e2e` (fast); a scratch `make release` against real images; live: `make backup`, the four new builder and publisher password files (`make password PRINCIPAL=dbt_query_usage TO_FILE=1` and the other three), `git checkout v3.0.0-alpha.8-rc.1`, `make release`, `make deploy` (drains, restarts Trino), `docker compose up -d --force-recreate --no-deps redpanda-init` (its script is a checkout mount whose compose definition does not change, so deploy never reruns it; `docker-compose.yml:1249-1250` says so), `make release-verify`, both DAGs unpaused and triggered; **the soak's clock restarts** at the verify | none (the rc tag) | slot, rc | `spine-e2e: PASS`; `make release-verify` exits 0; both first runs audited | W1-17, W1-13 to W1-15 | yes |

## Wave 2: phase 006, in the soak

No step here is DP: each deploys as a pinned release `make soak-diff` calls SAME.

| Id | Builds | Files owned | Profile | Proof, expected line | Depends on | DP |
|---|---|---|---|---|---|---|
| W2-1 | The catalog emitter: read edges from `model_reads` beside the declared ones, edge kinds, node domain and layer, the `up` and `down` closures over every product (I-4); goldens | `platform/k2gen/k2gen/emit/catalog.py`, `platform/k2gen/tests/golden/catalog/`, `platform/k2gen/tests/test_emit_catalog.py` | unit | `make test-k2gen` exits 0; `candles-eur`'s `up` names three domains | I-4 | no (pinned) |
| W2-2 | `GET /v1/lineage/{domain}/{product}?direction=up\|down` from the document's closure; 400 on a bad direction, 404 unknown | `services/k2-api/k2api/app.py`, `services/k2-api/tests/test_lineage.py` (new) | unit | `make test-api` exits 0 | W2-1 | no |
| W2-3 | The lineage diagram: a layered inline SVG (columns by distance, a box per table grouped by product, arrows), every text escaped, no script | `platform/catalog-site/lineage_svg.py` (new), `platform/catalog-site/test_lineage_svg.py` (new) | unit | `make test-platform` exits 0 | I-6 | no |
| W2-4 | The search page and its index (D6): every product, table, column and join key; under (b) the filter script, same-origin, no inline code | `platform/catalog-site/search.py` (new), `platform/catalog-site/test_search.py` (new) | unit | `make test-platform` exits 0 | I-6 | no |
| W2-5 | Rules for the page and the retirement rule: `svc.catalog` and `svc.platform` read `query-usage`'s silver view; goldens | `platform/k2gen/k2gen/emit/trino_rules.py`, `platform/k2gen/tests/golden/trino_rules/` | unit | `make test-k2gen` exits 0 | W1-6 | no (reader rules) |
| W2-6 | The page's new facts, read as `svc.catalog`: each test's newest status by name and the last builds' outcomes (quality results), the snapshots the newest build read (run records' `inputs`), usage counts per product over 30 days (D5) | `platform/catalog-site/k2site.py` (`read_facts`), `platform/catalog-site/test_k2site.py` | unit | `make test-platform` exits 0 | W2-5, I-6 | no |
| W2-7 | The sections wired into each page and the index (lineage, quality, usage, search link); the catalog's CSP per D6 | `platform/catalog-site/k2site.py` (sections, `page`), `platform/catalog-site/test_k2site.py`, `services/k2-api/k2api/app.py` (CSP), `services/k2-api/tests/test_site.py` | unit | `make test-platform && make test-api` exit 0 | W2-2 to W2-4, W2-6 | no |
| W2-8 | `catalog-site.sh` checks every product and column in the search index and each page's lineage, quality and readers; the one allowed script | `scripts/verify/catalog-site.sh` | unit | `bash scripts/verify/catalog-site.sh` prints `catalog-site: <n> products, <m> pages, 0 failures` and its planted-secret line | W2-7 | no |
| W2-9 | The retirement rule (I-7): `versions.retired-with-readers`, `versions.retired-while-queried` from `--usage`; a failing fixture each | `platform/k2gen/k2gen/checks/versions.py`, `platform/k2gen/k2gen/cli.py`, `platform/k2gen/tests/fixtures/v2/bad/versions/`, `platform/k2gen/tests/test_checks_versions.py` | unit | `make test-k2gen` exits 0, each fixture failing its code | I-7 | no (pinned) |
| W2-10 | Deploy's preflight writes the usage file as `svc.platform` and runs the rule for each product the target release retires; `make usage-summary` | `scripts/deploy.py` (preflight), `tests/test_deploy.py`, `mk/usage.mk` (new) | unit, rc | `$PYTEST tests/test_deploy.py -q` passes; W2-13's rc | W2-9, W2-5, W1-14 | no |
| W2-11 | Retention as code proven: `retention.sh`, a fixture table at one day's retention, maintain two days on, its old snapshots expired and the newest kept, the maintain record's detail naming them; under D1 (b) only, the floor for a table a reader role reads | `scripts/verify/retention.sh` (new), `scripts/lib/retention_probe.py` (new); D1 (b): `platform/k2gen/k2gen/checks/docs.py` | slot | `bash scripts/verify/retention.sh <release>` prints `retention: 4 PASS, 0 FAIL` | W1-18 | no |
| W2-12 | Every product's grants and rows (D11): the coverage listed per product, rows added where missing; the canary's read rows `via: [sql, rest]` for `make demo` and `api-verify LIVE=1` (`make api-key PRINCIPAL=p.canary-full TO_FILE=1` on live); `fx-crosses`' grant per D11; the owner reviews each row | `tests/access/expectations.yaml`, `contracts/fx-reference/fx-crosses/grants.yaml` | slot | `make access-verify RELEASE=<scratch release>` exits 0 | W1-15, D11 | no (reader rules) |
| W2-13 | Merge point M2 and 006's release candidate: `make spine-e2e` (fast); live: `make release-pinned TAG=v3.0.0-alpha.8-rc.2 FROM=<rc.1 id>`, `make soak-diff` SAME, `make deploy`, `make release-verify`; then the plan's `curl` of the lineage route, `bash scripts/verify/usage-tick.sh --live`, `bash scripts/verify/catalog-site.sh <release dir> <site dir>` | none (the rc tag) | slot, rc | `soak-diff: SAME`; the route names `fx-reference`, `market-analytics` and `reference-data`; `usage-tick: 0 FAIL`; `catalog-site: ... 0 failures` | W2-1 to W2-12 | no |
| W2-14 | The independent adversarial review and the phase audit with `/audit` at PR open; critical and high fixed, medium and low logged | `docs/audits/2026-11-<dd>-phase-006-catalog-metadata-lineage-usage.md` (new) | unit (fixes take their own profiles) | the audit's table holds; `$DOCGATES` pass | W2-13 | per fix |
| W2-15 | Documents once: ADRs for usage capture, lineage events and retention as code (next free numbers, from ADR-064), ADR-028's Outcome for its section 12, chapter 26 (metadata and standards) with the privacy note (D5), the runbook widened to verify access end to end, the interface notes' dated amendments, `CLAUDE.md`, `README.md`, `docs/development/spine-e2e.md`, `CHANGELOG.md` | `docs/adr/`, `docs/architecture/26-*.md` (new), `docs/runbooks/verify-access-after-a-release.md`, those files | unit | `$DOCGATES` pass | W2-14 | no |
| W2-16 | The tag: a scratch release against real images, `FULL=1 make spine-e2e`, the 006 pull request merged on green CI, tag `v3.0.0-alpha.8`, `make release-pinned`, `make soak-diff` SAME, `make deploy`, `make release-verify` | none | slot | `spine-e2e: PASS in <s> s (full rehearsal)`; `soak-diff: SAME`; `make release-verify` exits 0 | W2-15 | no |

## Wave 3: phase 007, REST complete

| Id | Builds | Files owned | Profile | Proof, expected line | Depends on | DP |
|---|---|---|---|---|---|---|
| W3-1 | State headers and 410 (I-5) on the product, contract, data and lineage routes | `services/k2-api/k2api/app.py`, `services/k2-api/tests/test_metadata.py`, `test_data.py` | unit | `make test-api` exits 0 | I-5, W2-2 | no |
| W3-2 | The keyset cursor (I-5): `next` on a truncated page, the expanded key predicate with bound values, `snapshot_moved` when the tag moved, `result_too_large` for a table with no key | `services/k2-api/k2api/app.py`, `services/k2-api/tests/test_data.py` | unit | `make test-api` exits 0, a walk over a fake table repeating and skipping nothing | W3-1 | no |
| W3-3 | `as_of` per D1: under (a) the refusal and the documents' wording ("not offered at 3.0.0-beta.1"); under (b) the rolling-tag read | `services/k2-api/k2api/app.py`, `services/k2-api/openapi.yaml`, tests | unit | `make test-api && $PYTEST tests/test_frozen_interfaces.py -q` exit 0 | W3-2, D1 | no; (b) after B1's tags |
| W3-4 | A key's revocation alone: `principal-secret.py api-key --revoke`, `make api-key-revoke PRINCIPAL=` | `scripts/principal-secret.py`, `tests/test_principal_secret.py`, `mk/api.mk` (new) | unit | `$PYTEST tests/test_principal_secret.py -q` passes | I-5 | no |
| W3-5 | `key-rotation.sh`: a throwaway k2-api over a throwaway lake, key 1 answered, rotated (key 1 401, key 2 200, no restart), revoked (key 2 401) | `scripts/verify/key-rotation.sh` (new) | slot | `bash scripts/verify/key-rotation.sh <release>` prints `key-rotation: 4 PASS, 0 FAIL` | W3-4 | no |
| W3-6a | `make api-verify`: every route of `openapi.yaml` answers; REST equal to SQL for every `via: rest` row (the access suite's REST leg as a library); a retired fixture 410 (planted in a scratch copy, never a real product); a cursor walk against SQL's ordered rows; `as_of` per D1; `RELEASE=` and `LIVE=1` | `scripts/api_verify.py` (new), `tests/test_api_verify.py` (new), `mk/api.mk` | unit | `$PYTEST tests/test_api_verify.py -q` passes | W3-3, W3-4 (same mk file) | no |
| W3-6b | Its first run on a throwaway lake | none | slot | `make api-verify RELEASE=<scratch release>` prints `api-verify: <n> PASS, 0 FAIL` | W3-6a | no |
| W3-7 | spine-e2e gains a stage `api-verify` after `access-verify` | `scripts/verify/spine-e2e.sh` | slot | `ONLY="api-verify" make spine-e2e` prints `PASS api-verify` | W3-6b | no |
| W3-8 | Merge point M3 and the REST release candidate: `make spine-e2e` (fast); live: `make release-pinned TAG=v3.0.0-beta.1-rc.1 FROM=<B1 id>`, `make soak-diff` SAME, `make deploy`, `make release-verify`, `make api-verify LIVE=1`, `bash scripts/verify/key-rotation.sh --live` on the canary's key | none | slot, rc | `soak-diff: SAME`; `api-verify: ... 0 FAIL`; `key-rotation: 4 PASS, 0 FAIL` | W3-1 to W3-7 | no |

## Wave 4: phase 007, the demo and the tag

The onboarding product (W4-1 to W4-5) lives on branch `demo/<product>`, never merged before the walkthrough.

| Id | Builds | Files owned | Profile | Proof, expected line | Depends on | DP |
|---|---|---|---|---|---|---|
| W4-1 | The onboarding product's documents (D2): the new domain in `contracts/domains.yaml` and `.github/CODEOWNERS`; the product file (public-API connector, allowed host, pagination, schedule, terms as quoted, licence link), bronze and silver contracts, grants | on the branch: `contracts/domains.yaml`, `.github/CODEOWNERS`, `contracts/<domain>/<product>/` (new) | unit | `bash scripts/verify/ci-validate.sh <out dir>` exits 0 on the branch | D2, W0-5 | no (branch) |
| W4-2 | Its parser and audits, a hand-written synthetic response in the publisher's format (in `tests/fixtures/SHA256SUMS` through `scripts/make-synthetic-fixtures.py`) | on the branch: `domains/<domain>/parsers/<name>.py`, `domains/<domain>/tests/` (new) | unit | `make test-platform` exits 0 | W4-1 | no (branch) |
| W4-3 | Its dbt model and unit tests | on the branch: `contracts/<domain>/<product>/models/`, `unit_tests.yml` | slot | `make test-dbt SELECTOR=<fence>` exits 0 | W4-1 | no (branch) |
| W4-4 | Its access rows (`p.analyst-a`'s read `via: [sql, rest]` if granted, denials otherwise); the owner reviews them | on the branch: `tests/access/expectations.yaml` | slot | `make access-verify RELEASE=<branch scratch release>` exits 0 | W4-3, W2-12 | no (branch) |
| W4-5 | The branch through the spine's first stages (claim 9 builds every dbt product of the release, this one with no rows) | none | slot | `ONLY="release access-verify run" make spine-e2e` on the branch prints three PASS lines | W4-2 to W4-4 | no (branch) |
| W4-6 | `make demo` (I-8): the live release is the recorded baseline, or it plus the onboarded product, and verified; (a) when onboarded, its newest `audited` run record and its page's 200; (b) the canary's page and SQL equal to REST as `p.canary-full`; (c) the live suite's delayed and full canary rows; (d) per D8 the two chaos scripts on throwaway lakes from the live release, and the lineage route's three domains for `candles-eur`; one line per moment, exit 0 when all hold | `scripts/demo.py` (new), `tests/test_demo.py` (new), `mk/demo.mk` (new) | unit | `$PYTEST tests/test_demo.py -q` passes | W3-6a, W2-2, D7, D8 | no |
| W4-7 | `make demo-baseline RELEASE=` and `make demo-reset` per D3: the baseline redeployed when the live release differs, the onboarded DAG paused and deleted (it would come back unpaused at the next onboarding), its namespaces dropped through `make drop`, the domain's catalogs checked absent as `svc.platform` over TLS, `make release-verify` | `scripts/demo.py` (reset), `tests/test_demo.py`, `mk/demo.mk` | unit | `$PYTEST tests/test_demo.py -q` passes | W4-6, W0-4 | no (its live use is a DP event, W4-13) |
| W4-8 | A dry run of `make demo` on the live baseline, read-only plus throwaways (an overlap logged) | none | slot | `make demo` exits 0, the (a) line saying "not onboarded" | W4-7, W0-7 | no |
| W4-9 | `make screenshots` gains the catalog index, a product page, `candles-eur`'s lineage, a REST answer; per D9 a Kraken-derived page goes to an ignored directory | `scripts/screenshots/shots.py`, `scripts/screenshots/capture.py` (the output path), `.gitignore` | unit | `python3 scripts/screenshots/check.py --since <date>` after W4-13's capture exits 0 | D9 | no |
| W4-10 | The independent adversarial review and the phase audit at PR open; critical and high fixed, medium and low logged | `docs/audits/2026-11-<dd>-phase-007-rest-complete-and-demo-tag.md` (new) | unit (fixes take their own profiles) | the audit's table holds; `$DOCGATES` pass | W4-8 | per fix |
| W4-11 | Documents once: the walkthrough `docs/operations/demo.md` (what to say and run at each moment, what it shows, results read live, never copied); runbooks: a key's issue, rotation and revocation in `create-or-rotate-a-principal.md`, and `docs/runbooks/run-and-reset-the-demo.md` (new); `README.md` pointing at the walkthrough; `CLAUDE.md`, `CHANGELOG.md`, `spine-e2e.md`, the interface notes' amendments | those files | unit | `$DOCGATES` pass | W4-10 | no |
| W4-12 | Merge point M4 and the final beta build: `make spine-e2e` (fast), a scratch release against real images, `FULL=1 make spine-e2e`, the 007 pull request merged on green CI; live: `make release-pinned TAG=v3.0.0-beta.1-rc.2 FROM=<B1 id>`, `make soak-diff` SAME, `make deploy`, `make release-verify`, `make demo-baseline RELEASE=<id>`; **the 12 hours on the final build start** (by the soak's hour 36 they end with it) | none | slot, rc | `spine-e2e: PASS ... (full rehearsal)`; `soak-diff: SAME`; `make release-verify` exits 0 | W4-11, W3-8 | no |
| W4-13 | After the soak and the 12 hours (D10): the rehearsal on the live stack: `make backup`; the onboarding pull request opened, `gh pr checks <n>` green and the `k2gen diff` in its run's summary, merged, tag `v3.0.0-beta.1-rc.3`, `make release` (not pinned: a new domain changes lake-init and Trino's etc), `make deploy`, `make release-verify`, the DAG unpaused and triggered, its first run audited, `curl -s -o /dev/null -w '%{http_code}\n' 127.0.0.1:8095/catalog/<domain>/<product>/` 200; `make demo`; `make demo-reset && make release-verify`, the revert merged on `main`; `make demo && make demo` | none | slot, rc | each command exits 0; the page 200; `make demo` twice in a row from the reset | W4-12, the soak | yes (by design, after the soak) |
| W4-14 | The four moments live with the audience, recorded (`script --log-timing`), `make screenshots` of the new shots; the reset; tag `v3.0.0-beta.1` on `main`'s head (the baseline's content), `make release-pinned`, `make soak-diff` SAME, `make deploy RELEASE=<beta.1 id> && make release-verify`; the walkthrough names the recording and screenshots of that run | `docs/operations/demo.md` (the run's names) | slot | `make release-verify` exits 0; the audit has no open critical or high finding | W4-13 | no |

**Counts.** On the recommended options (D1 (a), D4 (b), D5 (c)): interfaces 8 (unit); wave 0 six (W0-6 dropped), of
which five take the slot (W0-5 for its fetch only); wave 1 twenty-two rows less the seven conditional (W1-7a to W1-7c,
W1-9 to W1-11b) is fifteen, of which five slot (W1-6, W1-8b, W1-15, W1-16, W1-18) and nine DP; wave 2 sixteen, of
which four slot (W2-11, W2-12, W2-13, W2-16); wave 3 nine, of which four slot; wave 4 fourteen, of which seven slot.
In all **68 steps, 25 of them slot rows**, which hold **about 49 container jobs** in the queue below (a merge point
row is a spine-e2e run, a scratch release and a deploy; W0-2 is four `kafka-path.sh` runs). Every row, the
conditional ones included, is 76. D4 (a) adds five DP steps and three slot jobs; D5 (b) three DP steps
and one slot job; D1 (b) about four steps and two slot jobs.

## Order, parallel work and the slot queue

**Parallel, no container** (any number of workers at once, on disjoint files): I-1 to I-8 (each a dated section of
the interface notes, merged in id order); W1-1 to W1-4, then W1-5 and W1-8a; W1-12, then W1-14 (the same file); W1-13;
W0-3 under (b); W2-1, W2-3, W2-4, W2-5, W2-9; then W2-2, W2-6, W2-10; then W2-7, W2-8; W3-4 beside W3-1 to W3-3 (one
file, in order); W3-6a; W4-1, W4-2 on the branch; W4-6, then W4-7; W4-9; the documents W2-15 and W4-11 drafted from
what has run.

**The slot queue**, in order:

1. W0-1 (the listener), after W1-2 (its etc)
2. W0-2 (JSON and Avro through `kafka-path.sh`), after W1-3 and W1-4
3. W1-6 (`test-dbt` usage)
4. W1-8b (`test-dbt` lineage events)
5. W1-15 (access rows)
6. W1-16 (the run stage)
7. W1-18 (M1 fast spine-e2e, scratch release, the rc deploy): **the soak's clock restarts**
8. W0-4 (rehearsal 7c), W0-5's fetch, W0-7 (beside the live stack, logged)
9. W2-11 (`retention.sh`), W2-12 (access rows)
10. W2-13 (M2, the 006 rc, live checks)
11. W2-16 (scratch release, `FULL=1`, tag `v3.0.0-alpha.8`, deploy)
12. W3-5, W3-6b, W3-7, W3-8 (REST, M3, the rc)
13. W4-3, W4-4, W4-5 (the branch), W4-8 (`make demo` dry run)
14. W4-12 (M4, `FULL=1`, the final beta build): the 12 hours start
15. after the soak: W4-13, W4-14

```mermaid
flowchart LR
  D["Owner decisions D1 to D11"] --> IF["Interfaces I-1 to I-8"]
  IF --> W0["Wave 0: listener, JSON Kafka,<br/>lineage events, reset path"]
  W0 --> B1["Wave 1: the data-path batch<br/>review, M1, rc.1"]
  B1 --> SK["Soak: 48 h of the data path"]
  B1 -.->|"pinned releases, soak-diff SAME"| W2["Wave 2: catalog, lineage,<br/>retirement, alpha.8"]
  W2 -.-> W3["Wave 3: REST complete"]
  W3 -.-> W4["Wave 4: demo prep,<br/>final build"]
  W4 --> TW["12 h on the final build"]
  SK --> LV["Live rehearsal, four moments"]
  TW --> LV
  LV --> TAG["v3.0.0-beta.1"]
```

*Reading guide.* A solid arrow means the later box cannot start before the earlier one ends; a dashed arrow is work
built and deployed while the soak runs, each deploy a pinned release that changes no data-path file. The live
rehearsal waits for both the soak and the 12 hours on the final build.

## Shared files: who edits, in what order

| File | Steps, in order | Rule |
|---|---|---|
| `docs/development/phase-001-interfaces.md` | I-1 to I-8, then W2-15, W4-11 | dated sections appended; the frozen text above them unchanged |
| `services/k2-api/openapi.yaml` | I-4, I-5, W3-3 | additive; `tests/test_frozen_interfaces.py` validates it |
| `services/k2-api/k2api/app.py` | W2-2, W2-7, W3-1, W3-2, W3-3 | in order |
| `scripts/deploy.py` | W1-12, W1-14, W2-10 | in order; each proven by an rc deploy |
| `contracts/schema/k2-v2.schema.json` | I-2, I-3, W1-7a | descriptions, then the enum, then the property |
| `platform/k2gen/k2gen/emit/pipeline.py` | W1-3, W1-7a | in order, both in B1 |
| `docker/lake/maintain.py` | W1-7a, W1-7b | D5 (b) only |
| `platform/catalog-site/k2site.py` | I-6, W2-6, W2-7 | the docstring, then the facts, then the sections |
| `tests/access/expectations.yaml` | W1-15, W2-12, W4-4 (branch) | rows appended; the owner reviews every row |
| `scripts/verify/run-path.sh`, `scripts/lib/run-path-lib.sh` | W1-16 | claims 23 and 24 appended |
| `mk/api.mk`; `mk/demo.mk`, `scripts/demo.py`; `mk/soak.mk` | W3-4, W3-6a; W4-6, W4-7; W1-13, W1-14 | one target block each, new files only |
| `contracts/domains.yaml` | W1-1; W4-1 (branch) | the branch's domain stays off `main` until the walkthrough |
| `CLAUDE.md`, `README.md`, `CHANGELOG.md` | W2-15, W4-11 | the documents steps only |

## spine-e2e at each merge point

| Stage | Gains | When |
|---|---|---|
| `release` | the two governance products; the onboarding product on its branch only | M1; W4-5 |
| `access-verify`, `test-access` | the governance products' rows, the canary's REST rows, `fx-crosses`' grant | M1, M2 |
| `api-verify` (new) | every route, REST equal to SQL per `via: rest` row, the retired fixture's 410, a cursor walk, `as_of` per D1 | M3 (W3-7) |
| `rules` | no change; its throwaway Trino now starts with the listener and no broker, which W0-1 proves | from M1 |
| `run` | claim 23 (a query reaches usage within one run), claim 24 (lineage events landed and valid) | M1 (W1-16) |
| `rehearsal` | section 7c: a product of a new domain added, the baseline back, the namespaces dropped, the product again | M2 (W0-4) |

Each merge point runs `make spine-e2e` (fast); W2-16 and W4-12 run `FULL=1` before their tags. Retention is proven by
`retention.sh` and usage on the live stack by `usage-tick.sh --live`, neither a stage.

## The soak

**Before it starts:** `v3.0.0-alpha.7` live with maintain and the hourly run-record expiry clean (alpha.7's own
exit), then B1 deployed and verified (W1-18), both governance DAGs' first runs audited, Redpanda holding both
topics. The daily measurement the owner named (snapshot counts per table, Lakekeeper's memory, the run record's data
files, each with an action threshold) runs from the clock's start; if alpha.7 does not ship it, it is the first unit
step of wave 2 (`scripts/verify/soak-measure.sh`, read-only, as `svc.catalog` and from Prometheus).

**What restarts the clock:** a deploy whose release `make soak-diff` does not call SAME; any live operation in the
data path list; a soaked product's bronze stuck for 30 minutes, as in phase 004.

**What does not:** every wave 2, 3 and 4 deploy (pinned, SAME); throwaway jobs beside the stack (each logged, so
the soak's report gives the chain's times over every run and over the runs no throwaway overlapped); a manual run of
a soaked DAG (`usage-tick.sh --live` triggers `query_usage` once), counted and named in the report.

**After it:** the 12 hours on the final build end (W4-12 deployed by the soak's hour 36 makes them end together);
then W4-13 and W4-14.

## The four demo moments, mapped

| Moment | What is shown | Steps that make it work | What `make demo` prints |
|---|---|---|---|
| (a) Onboard a product live | the pull request, its checks with the `k2gen diff` in the run's summary, the merge, the tag, `make deploy`, the first audited run, the catalog page | W0-4, W0-5, W4-1 to W4-5, W4-7, W4-13; the public-API connector and its runbook (phase 004) | the onboarded product's newest `audited` run record and its page's status, when it is in the live release; otherwise that it is not onboarded |
| (b) Find, trust, query | the catalog page (owner, state, quality, lineage, terms, readers), search, then the same rows through SQL and REST | W2-1 to W2-8, W2-12, W3-2, W3-6a | the canary's page 200 and an empty difference between SQL's and REST's rows as `p.canary-full`; the presenter repeats it on ECB gold as `p.analyst-a` |
| (c) Permissions in action | two roles on one table (D7): `delayed_reader` sees only rows older than 20 minutes with `note` null, `full_reader` sees both | the canary (phase 001), W2-12 | the live suite's canary rows, each PASS |
| (d) Bad data stopped, and the enriched product | a corrupt ECB file lands and never reaches bronze `main`; a failing test rolls back; `candles-eur` with its lineage across three domains | W0-7, W2-1, W2-2, W2-7; the chaos scripts (phase 002), `candles-eur` (phase 005) | the two chaos scripts' PASS lines from throwaway lakes of the live release (D8 (a)), and the lineage route's three domains |

**What `make demo` must do:** check the live release is the recorded baseline, or it plus the onboarded product,
and `make release-verify` it; print one line per moment from real commands only (the routes, the access suite's
rows, the chaos scripts, the run records); exit 0 when every moment holds; run in about ten minutes; change nothing
live. `make demo-reset` returns the stack to the baseline release and nothing else (D3 (b)).

## Exit criteria and verification lines, each mapped

**Plan 006 exit:** `make access-verify` over every expectation of every product: W1-15, W2-12 (release scope), with
`LIVE=1` for the held rows. The upstream lineage of `candles-eur` crosses three domains: W2-1, W2-2, W2-13. A test
principal's query in usage within one tick: W0-1, W1-16, W2-13. A retirement of a product queried in 30 days refused:
W2-9 (fixture), W2-10 (deploy). The site lists and finds every product and column, each page with its lineage
diagram, quality and readers: W2-3 to W2-8. The tag: W2-16.

**Plan 006 verification block:** `make access-verify` W1-15, W2-12; the lineage `curl` W2-13; `usage-tick.sh` W1-16,
W2-13; `make test-k2gen` (retirement fixture) W2-9; `retention.sh` W2-11; `catalog-site.sh` W2-8, W2-13;
`make check-docs` at W2-16; `make test` at every merge point.

**Plan 007 exit:** `make api-verify` W3-6b, W3-8; a rotated key refused and its successor accepted W3-5, W3-8; the
onboarding pull request's checks and `k2gen diff`, merge, tag, deploy, first audited run and page W4-13; `make demo`
twice in a row from its reset W4-13; the reset returns the baseline release W4-7, W4-13; the four moments live
W4-14; no open critical or high finding W4-10, W4-14; the tag W4-14.

**Plan 007 verification block:** `make api-verify` W3-8; `key-rotation.sh` W3-5, W3-8; `gh pr checks` W4-13;
`make deploy RELEASE=v3.0.0-beta.1 && make release-verify` W4-14; the page's `curl` W4-13; `make demo && make demo`
W4-13; `make demo-reset && make release-verify` W4-13; the catalogs absent W4-7; `make test`, `make check-docs` at
W4-12.

**Lines that cannot run as written, and their stated replacements:**

- Plan 006's `make access-verify`: `make access-verify RELEASE=<scratch release>` (every row) and `LIVE=1` (the rows
  whose secrets the platform holds).
- Plan 006's `curl -s '127.0.0.1:8095/v1/lineage/candles-eur?direction=up'`:
  `curl -s '127.0.0.1:8095/v1/lineage/market-analytics/candles-eur?direction=up'`.
- Plan 007's `bash scripts/verify/key-rotation.sh  # old key 401 after the deploy`: no deploy is involved; the old
  key is refused at k2-api's next read of `keys.json`.
- Plan 007's `gh pr checks <onboarding pull request>  # ... k2gen diff in the summary`: `gh pr checks <n>` for the
  checks, the run's summary page for the diff.
- Plan 007's `make demo && make demo  # passes twice in a row from its reset`: `make demo-reset && make demo && make demo`.
- Plan 007's `docker exec k2-trino trino --execute "SHOW CATALOGS"`: names no login; `make demo-reset` checks the
  catalogs as `svc.platform` over TLS, or the Trino CLI on the host with a password and the CA
  (`docs/runbooks/tls-and-passwords.md`).
- Under D1 (a), plan 007's `as_of` line and `api-verify`'s "an `as_of` before a rollback returns no failed row":
  `as_of` refused with 422 `as_of_unavailable`, asserted by `api-verify`.

## Estimate

Measured rates of this build: the `run` stage alone about 29 minutes (`PASS run 1765s`), a fast `make spine-e2e`
about 65 minutes (`spine-e2e: PASS in 3926 s`), a full one about 97 minutes (`5799 s`), all from
[`spine-e2e.md`](../development/spine-e2e.md); a deploy about 5 minutes (the orchestrator's measure). Not measured
here, so estimates: a `make test-dbt SELECTOR=` run 10 minutes, `make access-verify RELEASE=` 6 minutes (the two
access stages took 329 s together), a `kafka-path.sh` group 5 to 10 minutes (the Kafka chaos scripts of the same
machinery took 160 to 418 s, `scripts/chaos/README.md:169-173`), a scratch release against real images 15 minutes, a
review 60 to 90 minutes beside the slot. Each merge point's fast run is taken at 75 minutes and the full at 110, since
claims 23 and 24, the `api-verify` stage and section 7c add to them.

| Wave | Slot time | Elapsed, unit work beside it | Notes |
|---|---|---|---|
| Interfaces, wave 0 and B1, to the soak's restart | about 3.8 h | **about 6 h** after the owner's answers | +2 h under D4 (a), +1.5 h under D5 (b), +2 h under D1 (b) |
| Wave 2, phase 006 to `v3.0.0-alpha.8` | about 5 h | about 7 h | in the soak |
| Wave 3, REST | about 2.5 h | about 4 h | in the soak |
| Wave 4 to the final build | about 5 h | about 6 h | in the soak; the 12 hours start at its end |
| After the soak: rehearsal, the moments, the tag | about 3 h | **about 4 h** | CI's wall time (W0-5) sets much of it |

**Critical path to `v3.0.0-beta.1`:** the owner's answers, then interfaces, wave 0 and B1 (about 6 hours), then the
48-hour soak, then the rehearsal and the live moments (about 4 hours): **about 58 hours of wall clock**, the soak
most of it. Waves 2 to 4 (about 17 hours elapsed) fit inside the soak with about 30 hours to spare, so the final build
can start its 12 hours by the soak's hour 20 and end long before it. These are estimates from the rates above, not
measurements. Each restart of the clock adds 48 hours; the likeliest cause is a data-path finding after B1's deploy,
which W1-17 runs before it to prevent.

## Cut or deferred

Nothing of plans 006 and 007 is cut or deferred. The hardening the owner agreed to leave until after the beta tag,
listed so the reader sees it, each kept in `CHANGELOG.md`'s "Known and open":

- the results tables' snapshots, `<domain>_build.<fence>__base.dq_test_results`, never expired (`CHANGELOG.md:150-153`);
- the run record's data files never compacted (`CHANGELOG.md:154-156`);
- deploy's verify after a restore failing until each recreated table is rebuilt (`CHANGELOG.md:382-383`);
- an alert for a container near its memory limit (only `ContainerRestarted` fires today);
- the low findings of the phase reviews: phase 005's A-L1, A-L2, A-L3, B-L1 and E3
  (`docs/audits/2026-11-29-phase-005-enriched-product.md:81-89`), and 006's and 007's own as they are logged.

## Risks

| Risk | Sign | Response |
|---|---|---|
| Trino will not start, or a query waits, without a broker | W0-1 fails | the listener's failure settings; else a broker in every throwaway and a start dependency, recorded in the usage ADR |
| The JSON branch changes the Avro path | W0-2's groups a to c fail | the batch waits; nothing deploys |
| A data-path finding after B1's deploy | W2-14's audit or the soak | the clock restarts once more; the fix is not deferred past the tag |
| A k2gen change reaches dbt builds through the image | `make soak-diff` reports the dbt-runner image | deploy only pinned releases after B1 |
| `redpanda-init` not rerun by deploy | the topics missing after W1-18 | the force-recreate line in W1-18; the bind-mount note in `CLAUDE.md` |
| The usage landing grows without bound | the soak's disk line | D5; the release gate's review |
| Usage records read as people's activity | the privacy note | D5 (ii): counts only on pages, rows to platform-team |
| A throwaway job beside the live stack during the soak | the VM's memory | one slot, floors read in the VM, every overlap logged |
| CI too slow for a live moment | W0-5's median | the pull request opened at the walkthrough's start; else D3 (c) |
| The onboarded DAG returns unpaused at the next rehearsal and publishes mid-verify | W4-13 | `make demo-reset` deletes it (W4-7) |
| Kraken-derived rows before the audience or in a committed image | review of the walkthrough and the shots | D9 |
| A retired fixture built from a real product | W3-6a's plant | planted in a scratch copy only, as `run-path.sh` plants its failing releases |
