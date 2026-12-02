# Walkthrough: the platform at `v3.0.0-beta.4`

The one page to follow to see every part of K2 demonstrated, in 20 to 30 minutes, from a product's
contract to a reader. Each stop names a command or URL, shows what it printed on 2026-12-02 on the live
stack at release `v3.0.0-beta.4-2107329a4f0d`, and names the file to read next.

Two kinds of evidence, each marked. **Run today**: a read-only command run against the live stack at
`v3.0.0-beta.4` between 08:41 and 08:52 UTC on 2026-12-02; every one was rerun for `v3.0.0-beta.4`, and
where its output is the same as on `v3.0.0-beta.3` that morning, only its release id and times moved.
**From the log**: a step that changes the stack or holds the container slot (a release, a deploy,
`make demo`, a backup) is not rerun for this page; its output is quoted from the operator's log of that
day under `~/k2-logs/`, on the host and not in the repository, with its time and its release, which is
`v3.0.0-beta.3` for the deploy quoted in stop 2 and the fetch log in stop 3, and `v3.0.0-beta.4` for the
rest. The screenshots were captured at `v3.0.0-beta.3`. Output is trimmed where it shows `...`. A count of captured venue data is
shown as `<n>` ([NOTICE](../../NOTICE)). No command here prints a password or a key.

Run every `make` target from the repo root of the live checkout with `.env` loaded:
`set -a && . ./.env && set +a`.

## 1. What you are looking at

K2 is a single-host data product platform. Each dataset is defined once in a contract under
[`contracts/`](../../contracts/), compiled by `k2gen` into a sealed release, deployed by moving a
pointer, and run by one Airflow DAG that lands it, audits it, publishes it and builds it with dbt; readers
see only tested rows, through Trino (SQL under default-deny rules) or k2-api (read-only REST), and find
each product on a generated catalog site with its lineage, tests and run facts. Today it runs 15
products in six domains, from Kraken trades read off Redpanda every five minutes to ECB rates, World
Bank GDP and the platform's own query usage and lineage; it is a research lab on one host, not a
trading path or a hosted service.

The whole system on one diagram: [chapter 04, "System"](../architecture/04-system-overview.md#system).

## 2. Three paths

**Five-minute viewer.**

1. Section 1 above.
2. [Stop 4](#stop-4-the-catalog-site), the catalog screenshots.
3. [Stop 5](#stop-5-access-control-default-deny-and-the-canary)'s `make demo` lines.
4. [Section 4](#4-what-is-not-built-or-not-proven), what is not built or not proven.

**Stakeholder demo: the four demo moments** ([plan 007](../plans/2026-11-26-unified-product-platform/007-rest-complete-and-demo-tag.md)).

1. (a) Onboard a product: [stop 1](#stop-1-a-product-defined-once-in-its-contract), [stop 2](#stop-2-sealed-releases-deployed-by-pointer), [stop 3](#stop-3-the-run-path-one-dag-per-product).
2. (b) Find it, trust it, query it: [stop 4](#stop-4-the-catalog-site), [stop 7](#stop-7-the-rest-api).
3. (c) Permissions in action: [stop 5](#stop-5-access-control-default-deny-and-the-canary).
4. (d) Bad data stopped, and an enriched product: [stop 8](#stop-8-data-quality-and-alerts), [stop 6](#stop-6-lineage-and-usage).
5. Then [stop 9](#stop-9-operations-proof), the showing cycle and its reset, and [section 4](#4-what-is-not-built-or-not-proven).

**Engineer deep-dive.**

1. Stops 1 to 10 in order, each with its "Read next".
2. [Section 4](#4-what-is-not-built-or-not-proven), then [section 5](#5-where-to-go-next).

## 3. The tour

### Stop 1. A product defined once in its contract

**What it shows.** Everything about a product (its source, schedule, tables, tests, terms and grants)
is in one directory. k2gen compiles that directory into every file the platform runs for it: the DAG's
entry, the Spark DDL, the dbt models, the Trino rules and views, the alerts, the backup set and the
catalog page. Nobody writes those by hand. `macro-economy/world-gdp` is the small product, a paged
public API; `market-capture/kraken-trades` is the live one, read off a Redpanda topic.

**Run today.**

```bash
ls contracts/macro-economy/world-gdp/ contracts/macro-economy/world-gdp/models/
```

```text
contracts/macro-economy/world-gdp/:
bronze_observations.odcs.yaml
grants.yaml
models
product.odps.yaml
silver_gdp.odcs.yaml
unit_tests.yml

contracts/macro-economy/world-gdp/models/:
silver_gdp.sql
```

The product file names its source, schedule, terms and an example query; the grants file is the only
place a reader is named ([`product.odps.yaml`](../../contracts/macro-economy/world-gdp/product.odps.yaml),
[`grants.yaml`](../../contracts/macro-economy/world-gdp/grants.yaml)), trimmed:

```yaml
customProperties:
  - property: connector
    value:
      kind: public-api
      url: "https://api.worldbank.org/v2/country/all/indicator/NY.GDP.MKTP.CD"
      allowHosts: [api.worldbank.org]
      pagination: page
      maxPages: 30
      parser: world_bank_indicator
  - property: schedule
    value:
      cron: "26 6 * * *"
      timeoutMinutes: 10
  - property: terms
    value:
      redistribution: allowed
# grants.yaml
grants:
  - principal: p.analyst-a
    role: full_reader
```

What k2gen compiled from it into the live release:

```bash
R=~/k2-releases/v3.0.0-beta.4-2107329a4f0d/compiled
grep -rlE 'world_gdp|world-gdp' "$R" | sed "s#$R/##" | sort
```

```text
airflow/dags.json
catalog/products/macro-economy.world-gdp.json
dbt/models/macro_economy/world_gdp/_models.yml
dbt/models/macro_economy/world_gdp/_unit_tests.yml
dbt/models/macro_economy/world_gdp/world_gdp__silver_gdp.sql
...
lake/backup-set.json
lake/ddl/spark/k2.world_gdp.audit_checks.sql
lake/ddl/spark/k2.world_gdp.bronze_observations.sql
lake/ddl/spark/k2.world_gdp.landing_files.sql
lake/retention.json
products/macro-economy.world-gdp/pipeline.json
prometheus/product-alerts.yml
trino/groups.txt
trino/rules.json
trino/views/macro_economy.world_gdp.silver_gdp.sql
trino/views/macro_economy.world_gdp.silver_gdp__asof_0.sql    (and __asof_1 to __asof_7)
```

```bash
jq -c '{dagId, connector: .connector.kind, bronze: [.bronze[] | {table, audits}], build: .build.outputs}' \
  "$R/products/macro-economy.world-gdp/pipeline.json"
jq -c '.dags[] | select(.dagId == "world_gdp" or .dagId == "kraken_trades") | {dagId, schedule, tasks}' "$R/airflow/dags.json"
```

```text
{"dagId":"world_gdp","connector":"public-api","bronze":[{"table":"lake.world_gdp.bronze_observations","audits":["complete_against_total","no_future_year"]}],"build":["macro_economy_build.world_gdp__base.silver_gdp"]}
{"dagId":"kraken_trades","schedule":"*/5 * * * *","tasks":["resolve","load","audit","publish","build","expire","record","maintain"]}
{"dagId":"world_gdp","schedule":"26 6 * * *","tasks":["resolve","fetch","load","audit","publish","build","expire","record","maintain"]}
```

The live one, `kraken-trades`, declares a Kafka connector (`kind: kafka`, topic
`market.crypto.v3.raw.kraken`, the `trade` stream only) and `grants: []`: no reader outside its team
until Kraken's terms are recorded
([`product.odps.yaml`](../../contracts/market-capture/kraken-trades/product.odps.yaml),
[`grants.yaml`](../../contracts/market-capture/kraken-trades/grants.yaml)). Its DAG has no `fetch`: the
load reads the topic itself (above).

**Read next.** [Chapter 21](../architecture/21-releases-and-deploy.md), "The document set of a tag" and
"The compiler and its emitters"; [onboard-a-public-api-product.md](../runbooks/onboard-a-public-api-product.md).

### Stop 2. Sealed releases, deployed by pointer

**What it shows.** A tag's documents become one sealed directory under `~/k2-releases/`. Deploy runs a
preflight, plans what changes, backs up, then moves five pointers (Trino, Airflow, Spark, Prometheus,
k2-api) and recreates only what changed; a failed verify rolls everything back, and `make rollback` is
the same move in reverse ([ADR-058](../adr/ADR-058-deploy-sealed-releases-by-pointer-swap.md)).

**Run today.**

```bash
make release-status
```

```text
releases root ~/k2-releases; good release v3.0.0-beta.4-2107329a4f0d
  pointer trino -> ../v3.0.0-beta.4-2107329a4f0d (as the host sees it)
  pointer airflow -> ../v3.0.0-beta.4-2107329a4f0d (as the host sees it)
  pointer spark -> ../v3.0.0-beta.4-2107329a4f0d (as the host sees it)
  pointer prometheus -> ../v3.0.0-beta.4-2107329a4f0d (as the host sees it)
  pointer k2-api -> ../v3.0.0-beta.4-2107329a4f0d (as the host sees it)
  canary lines in trino/password.db: k2_release_de304715a5e7
  DAGs a deploy paused and has not yet unpaused: none
  releases kept: v3.0.0-alpha.3-rc.1-490b0533ff56, ... v3.0.0-beta.3-77d84252ac2d, v3.0.0-beta.4-2107329a4f0d, verify
  rollback images of v3.0.0-beta.4-2107329a4f0d: all 27 on this host
  2026-12-02T07:23:17.176711Z v3.0.0-beta.4-2107329a4f0d drain ok (from v3.0.0-beta.3-77d84252ac2d, by <operator>)
  ...
  2026-12-02T07:23:52.470119Z v3.0.0-beta.4-2107329a4f0d done ok (from v3.0.0-beta.3-77d84252ac2d, by <operator>)
  2026-12-02T07:24:12.397260Z v3.0.0-beta.4-2107329a4f0d site ok (from v3.0.0-beta.3-77d84252ac2d, by <operator>)
deploy: exit 0: done
```

```bash
curl -s 127.0.0.1:8095/v1/release
```

```text
{"release":"v3.0.0-beta.4-2107329a4f0d","tag":"v3.0.0-beta.4","commit":"41756015ae5fd038b1f42a8eb35c2cdb901613df","builtAt":"2026-12-02T07:20:17Z"}
```

**From the log**, the `v3.0.0-beta.3` deploy, 2026-12-02 about 02:25 UTC: `make deploy
RELEASE=v3.0.0-beta.3-77d84252ac2d PLAN=1`, which stops before any change:

```text
  access-verify at release time: {'PASS': 249, 'FAIL': 0, 'SKIP': 7}
  tested-data marker: 182 PASS
deploy: preflight ok (114.8 s)
deploy: images ok (1.5 s)
deploy: plan v3.0.0-beta.2-af26df3c98c7 -> v3.0.0-beta.3-77d84252ac2d
  recreate, one at a time: k2-api
  one-shots run: none
  Trino restart: no; DDL: none
  views to re-sync: none
  drain: no Trino restart and no DAG's task list changes
deploy: plan ok (0.0 s)
deploy: PLAN=1: stopped before any change
```

and the deploy itself, one line per step, at 02:26 UTC:

```text
deploy: preflight ok (2.9 s)
deploy: backup ok (0.0 s)
deploy: drain ok (0.0 s)
deploy: canary ok (0.0 s)
deploy: swap ok (1.7 s)
deploy: recreate ok (7.5 s)
deploy: rules-loaded ok (5.1 s)
deploy: verify ok (16.6 s)
deploy: site ok (45.3 s)
deploy: v3.0.0-beta.3-77d84252ac2d is live and verified
```

The `v3.0.0-beta.4` deploy, at 07:23 UTC, planned the three Airflow services for their new `depends_on`
and printed `recreated, healthy in 0.1 s` for each, while compose, which hashes no `depends_on`, had left
their containers as they were. Since [#294](https://github.com/rjdscott/k2-market-data-platform/pull/294)
deploy forces each planned recreate and checks that compose made a new container. On the live stack the
three were recreated, with the dependency, by the `make start` that brought it back at 08:14 UTC (stop 10).

**Read next.** [Chapter 21](../architecture/21-releases-and-deploy.md), "The deploy" and "Verification and
rollback"; [deploy-a-release.md](../runbooks/deploy-a-release.md); [roll-back-a-release.md](../runbooks/roll-back-a-release.md).

### Stop 3. The run path: one DAG per product

**What it shows.** Airflow reads its DAGs through its pointer, and the factory builds one DAG per product
of the release ([`factory.py`](../../docker/airflow/dags/factory.py)). A run pins one release at
`resolve` (which also refuses a held product); `fetch` downloads in a one-shot on the egress network
alone; Spark lands the bytes (or a Kafka offset range) unchanged, audits the batch on a branch and only
then publishes bronze; dbt builds silver and gold through its wrapper, tests them and moves the tested
tag or rolls back; `record` writes a run record and posts the run's OpenLineage events on every outcome.

**Run today.**

```bash
docker exec -e PYTHONWARNINGS=ignore k2-airflow-scheduler airflow dags list -o plain | awk '{print $1, $4}' | column -t
```

```text
dag_id              is_paused
access_canary       False
calendars           False
candles             False
candles_eur         False
canonical_trades    False
currency_master     False
ecb_fx_rates        False
fx_crosses          False
kraken_instruments  False
kraken_trades       False
lineage_events      False
quality_results     False
query_usage         False
security_master     False
world_gdp           False
```

![Airflow DAG list at v3.0.0-beta.3](../images/dashboards/21-airflow-dags.png)

One Kafka run, every five minutes:

```bash
docker exec -e PYTHONWARNINGS=ignore k2-airflow-scheduler \
  airflow tasks states-for-dag-run kraken_trades 'scheduled__2026-12-02T08:45:00+00:00' -o plain \
  | awk '{print $3, $4, $5, $6}' | column -t
```

```text
task_id   state    start_date                        end_date
resolve   success  2026-12-02T08:45:00.580465+00:00  2026-12-02T08:45:01.304294+00:00
load      success  2026-12-02T08:45:01.837828+00:00  2026-12-02T08:45:22.989464+00:00
audit     success  2026-12-02T08:45:23.130042+00:00  2026-12-02T08:45:41.588064+00:00
publish   success  2026-12-02T08:45:42.143075+00:00  2026-12-02T08:45:48.476110+00:00
build     success  2026-12-02T08:45:48.988117+00:00  2026-12-02T08:46:17.640545+00:00
expire    skipped  2026-12-02T08:46:18.147903+00:00  2026-12-02T08:46:18.326906+00:00
maintain  skipped  2026-12-02T08:46:19.225637+00:00  2026-12-02T08:46:19.335391+00:00
refresh   skipped  2026-12-02T08:46:18.147656+00:00  2026-12-02T08:46:18.365557+00:00
compact   skipped  2026-12-02T08:46:20.078948+00:00  2026-12-02T08:46:20.078948+00:00
record    success  2026-12-02T08:46:21.123397+00:00  2026-12-02T08:46:25.865661+00:00
```

`maintain` and `compact` run once a day, at the product's maintenance time, and skip otherwise;
`expire` runs only when the build names snapshots to expire; `refresh` starts `kraken-instruments` only
when a build warns that a symbol did not resolve ([`factory.py`](../../docker/airflow/dags/factory.py)).

**From the log**, `v3.0.0-beta.3`: one public-API run of `world_gdp` (`manual__2026-12-02T03:42:32.993971+00:00`):
the fetch found the World Bank's answer unchanged, so nothing was landed and the run still built,
maintained and recorded. Its fetch task's log, trimmed:

```text
one-shot: docker run --rm --name k2-fetch-world_gdp-1 --label com.k2.oneshot=fetch ... --read-only
  --cap-drop ALL --security-opt no-new-privileges --pids-limit 256 --cpus 0.5 --memory 512M
  --network k2-market-data-platform_k2-egress ...
fetch: GET https://api.worldbank.org/v2/country/all/indicator/NY.GDP.MKTP.CD
fetch: page 1, 227550 bytes, sha256 0944fc82...
...
fetch: unchanged, 19 pages as before but for their volatileFields
Skipping task.
```

The run record, as the catalog site reads it:

```bash
curl -s 127.0.0.1:8095/catalog/run-facts.json | jq -c '{generatedAt, release, worldGdp: .products["macro-economy.world-gdp"].lastRun}'
```

```text
{"generatedAt":"2026-12-02T08:23:00.000000Z","release":"v3.0.0-beta.4-2107329a4f0d","worldGdp":{"at":"2026-12-02T06:26:59.994173Z","failedTasks":"","lastOkAt":"2026-12-02T06:26:59.994173Z","ok":true,"runId":"world_gdp/scheduled__2026-12-02T06:26:00+00:00"}}
```

**Read next.** [Chapter 23](../architecture/23-crypto-as-products.md), "The chain" and "How a trade
travels"; [airflow-scheduling.md](../runbooks/airflow-scheduling.md); the dbt wrapper,
[`k2_dbt.py`](../../docker/dbt-runner/k2_dbt.py).

### Stop 4. The catalog site

**What it shows.** Deploy writes a static catalog site from the release, served by k2-api: every
product by domain, a search page over products, tables, columns and join keys, and a page per product
with its owner, purpose, terms, tests, lineage and run-time facts read from the run records.

**Run today.**

| URL | Answered |
|---|---|
| `http://127.0.0.1:8095/catalog/` | 200 |
| `http://127.0.0.1:8095/catalog/search.html` | 200 |
| `http://127.0.0.1:8095/catalog/macro-economy/world-gdp/` | 200 |
| `http://127.0.0.1:8095/dbt-docs/` | 200 |

![Catalog site: every product of the release by domain](../images/dashboards/17-catalog-home.png)

![Catalog site: the kraken-trades page, with its run-time status](../images/dashboards/18-catalog-product.png)

![Catalog site: search](../images/dashboards/19-catalog-search.png)

The images were captured on 2026-12-02 at `v3.0.0-beta.3` (`make screenshots`;
[dashboards and consoles](dashboards.md)). The world-gdp page's "Run-time status" section, as text:

```text
State                     complete
Newest tested publish     2026-12-02 06:26 UTC
Last run                  world_gdp/scheduled__2026-12-02T06:26:00+00:00, finished 2026-12-02 06:26 UTC: passed
Tests, newest invocation  tests passing 9 pass (dbt invocation afc2d31b-afe0-4114-9792-cea21016c3bd, started 2026-12-02 06:26 UTC)
Freshness                 Current: the newest successful run finished 2026-12-02 06:26 UTC, after the run due 2026-12-02 06:26 UTC.
                          The newest build read no input.
As read at 2026-12-02 08:23 UTC.
```

**Read next.** [Chapter 22](../architecture/22-access-and-identity.md), "The catalog site and the dbt docs";
[chapter 26](../architecture/26-metadata-usage-and-lineage.md), "The catalog site's additions".

### Stop 5. Access control: default deny and the canary

**What it shows.** Trino's rules are compiled per release from the grants files, with no rule that
matches everyone except a refusal, so a principal no rule names is refused its first statement
([ADR-059](../adr/ADR-059-access-rules-compiled-default-deny-over-two-catalogs-per-domain.md)). A reader
sees a dbt output only through a view over its tested tag
([ADR-061](../adr/ADR-061-readers-see-dbt-outputs-through-a-view-over-the-tested-tag.md)). The proof is
not a test generated from the same documents: hand-written expectation rows are asked of a running
Trino, and a synthetic product, `governance.access-canary`, holds five rows that each canary principal
must see differently.

**Run today.** Every reader membership in the release, and the rules that match everyone:

```bash
R=~/k2-releases/v3.0.0-beta.4-2107329a4f0d/compiled
cat "$R/trino/groups.txt"
jq -c '{tableRules: (.tables | length), ruleForEveryone: [.[][] | select((has("user") or has("group") or has("original_user")) | not)]}' "$R/trino/rules.json"
cat "$R/trino/views/macro_economy.world_gdp.silver_gdp.sql"
```

```text
access_canary__delayed_reader:p.canary-delayed
access_canary__full_reader:p.canary-full
access_canary__public_reader:p.canary-scoped
ecb_fx_rates__full_reader:p.analyst-a
fx_crosses__full_reader:p.analyst-a
world_gdp__full_reader:p.analyst-a
{"tableRules":507,"ruleForEveryone":[{"catalog":"system","allow":"none"}]}
SELECT "economy_id", "year", ... FROM "macro_economy"."world_gdp__base"."silver_gdp" FOR VERSION AS OF 'audited'
  WHERE EXISTS (SELECT 1 FROM "macro_economy"."world_gdp__base"."silver_gdp$refs" WHERE "name" = 'audited' AND "type" = 'TAG')
```

No Kraken-derived product has a reader group. The view reads only the snapshot the `audited` tag names,
which moves only after the tests pass; with no tag, or with anything but an Iceberg table at the base's
name, the query fails with an error and serves no row.

**From the log**, `v3.0.0-beta.4`, 2026-12-02 08:18 UTC, `make release-verify` after the live stack was
brought back by `make start` (trimmed):

```text
  canary k2_release_de304715a5e7 admitted, k2_release_b4b8ed90b04a refused
  access-verify LIVE=1 passed: {'PASS': 115, 'FAIL': 0, 'SKIP': 141}
  catalog-fence: 10 PASS, 0 FAIL
  identity.sh: 18 PASS, exit 0
release-verify: v3.0.0-beta.4-2107329a4f0d everywhere
```

The first line is the release's own login canary: the new release's login is admitted and the previous
one refused, which proves Trino loaded the new rules. On the live stack a read row runs only for the
canary principals the platform holds passwords for; the full suite (249 PASS above) runs at release time
on a throwaway lake.

**From the log**, `v3.0.0-beta.4`, 2026-12-02 08:19 to 08:23 UTC, `make demo` moments (b) and (c):

```text
demo: (b) PASS governance.access-canary: page 200; 5 rows by SQL and 5 by REST as p.canary-full, difference empty
demo: (c) PASS 65 canary rows of the live access suite, 0 FAIL, 1 SKIP
```

**Read next.** [Chapter 22](../architecture/22-access-and-identity.md), "Rules compiled from documents,
default deny" and "The access verification suite"; [`tests/access/expectations.yaml`](../../tests/access/expectations.yaml);
[verify-access-after-a-release.md](../runbooks/verify-access-after-a-release.md).

### Stop 6. Lineage and usage

**What it shows.** Each release carries every product's lineage, compiled from the products' declared
inputs and the dbt manifest's model edges, and k2-api serves it with the catalog's run facts. Two
governance products record what actually happened: `query-usage` from Trino's own event listener
([ADR-064](../adr/ADR-064-query-usage-from-trinos-own-event-listener.md)) and `lineage-events` from the
run path's OpenLineage events ([ADR-065](../adr/ADR-065-lineage-events-from-the-run-path-posted-after-each-run.md)).

**Run today.**

```bash
curl -s '127.0.0.1:8095/v1/lineage/candles-eur?direction=up' | jq -c '{release, product, direction,
  nodes: (.nodes | length), edges: (.edges | length), domains: ([.nodes[].domain] | unique), kinds: ([.edges[].kind] | unique)}'
curl -s '127.0.0.1:8095/v1/lineage/candles-eur?direction=up' | jq -c '.nodes[0], .edges[0]'
curl -s '127.0.0.1:8095/v1/lineage/candles-eur'
```

```text
{"release":"v3.0.0-beta.4-2107329a4f0d","product":"market-analytics.candles-eur","direction":"up","nodes":17,"edges":32,"domains":["fx-reference","market-analytics","market-capture","reference-data"],"kinds":["declared","model","read"]}
{"id":"fx-reference.ecb-fx-rates.bronze_daily","product":"fx-reference.ecb-fx-rates","domain":"fx-reference","relation":"lake.ecb_fx_rates.bronze_daily","layer":"bronze","build":"connector"}
{"from":"fx-reference.ecb-fx-rates.bronze_daily","to":"fx-reference.ecb-fx-rates.silver_rates","kind":"declared"}
{"error":"bad_direction","message":"direction is up or down, given once"}
```

`candles-eur` declares inputs from three domains; its upstream closure spans four, since candles reach
back through Kraken's trades and listings in `market-capture`. Each catalog page draws the same edges:

![Catalog site: the ecb-fx-rates lineage, upstream from reference-data and downstream into market-analytics](../images/dashboards/22-catalog-lineage.png)

The governance products, run today:

```bash
curl -s 127.0.0.1:8095/catalog/run-facts.json | jq -c '.products | to_entries[] | select(.key | startswith("governance")) | {p: .key, ok: .value.lastRun.ok, at: .value.lastRun.at}'
```

```text
{"p":"governance.access-canary","ok":true,"at":"2026-12-02T08:20:46.838961Z"}
{"p":"governance.lineage-events","ok":true,"at":"2026-12-02T07:43:56.124149Z"}
{"p":"governance.quality-results","ok":true,"at":"2026-12-02T08:16:53.272367Z"}
{"p":"governance.query-usage","ok":true,"at":"2026-12-02T08:17:32.935728Z"}
```

Their rows are readable by the platform team alone; query text, client addresses and user agents are
dropped at the listener. A product page's "Usage" section shows the result, for example on
`ecb-fx-rates`: "No data yet: no query of this product by a reader in the 30 days before 2026-12-02
08:23 UTC."

**Read next.** [Chapter 26](../architecture/26-metadata-usage-and-lineage.md), "Usage" and "Lineage".

### Stop 7. The REST API

**What it shows.** k2-api serves read-only REST from the release it runs. Metadata routes need no key;
a data route needs `Authorization: Bearer <key>`, and k2-api runs the query on Trino as the caller, so
Trino's rules decide what comes back. Pages are walked by a keyset cursor, and `as_of=<day>` reads one
of the last seven days through that day's slot view
([ADR-066](../adr/ADR-066-past-days-through-eight-daily-slots-each-its-own-view.md)).

**Run today.**

```bash
curl -s 127.0.0.1:8095/v1/openapi.json | jq -r '.info.version, (.paths | keys[])'
curl -s 127.0.0.1:8095/v1/products | jq -r '.[] | "\(.id)  \(.status)  \(.owner)"'
curl -s -D - -o /dev/null 127.0.0.1:8095/v1/products/market-analytics/hot-gold | grep -i '^k2-product-state'
curl -s -w ' [%{http_code}]\n' '127.0.0.1:8095/v1/data/governance/access-canary/events?limit=2'
```

```text
1.1.0
/healthz
/v1/data/{domain}/{product}/{table}
/v1/lineage/{product}
/v1/openapi.json
/v1/products
/v1/products/{domain}/{product}
/v1/products/{domain}/{product}/contracts/{table}.odcs.yaml
/v1/release
fx-reference.ecb-fx-rates  active  fx-reference-team
fx-reference.fx-crosses  active  fx-reference-team
governance.access-canary  active  platform-team
...
macro-economy.world-gdp  active  macro-economy-team
market-analytics.candles-eur  active  analytics-team
market-analytics.hot-gold  paused  analytics-team
market-capture.kraken-trades  active  capture-team
...
k2-product-state: paused
{"error":"unauthorized","message":"this route needs Authorization: Bearer <key>"} [401]
```

**The data route, described.** A key is issued once per principal with `make api-key
PRINCIPAL=<id>` (printed once, or written under `${K2_SECRETS}/api-keys/` with `TO_FILE=1`); k2-api
keeps only its sha256, and `make api-key ... ROTATE=1` and `make api-key-revoke` replace or remove it
([create-or-rotate-a-principal.md](../runbooks/create-or-rotate-a-principal.md)). A call looks like
`curl -H "Authorization: Bearer <key>" '127.0.0.1:8095/v1/data/<domain>/<product>/<table>?limit=<n>'`
and answers a page of this shape:

```text
{"release": "<release id>", "snapshot": "<tested snapshot id>", "rows": [ { ... }, ... ], "next": "<cursor>" | null}
```

Send `cursor=<next>` with the same parameters for the next page; `next` is null exactly when no row
follows. A publish between pages answers 422 `snapshot_moved`. `as_of=YYYY-MM-DD` adds
`"asOf": {"requested": ..., "published": ...}`; a day whose slot holds no tag answers 422
`as_of_unavailable`, never today's rows. On 2026-12-02 the post-deploy `make release-verify` listed most
slot views as `PENDING` (no publish has filled their day yet, so they fail closed): `as_of` answers only
for the few days since the slots were deployed with `v3.0.0-alpha.8` on 2026-11-30.

What proves it, without a key on this page: `make api-verify` on a throwaway lake of the tagged commit,
`api-verify: 24 PASS, 0 FAIL, 0 SKIP` (a cursor walk and `as_of` among them; `make spine-e2e`,
2026-12-02, from the log), and on the live stack `make demo`'s moment (b), the canary's rows equal by
SQL and REST (stop 5).

**Read next.** [`services/k2-api/openapi.yaml`](../../services/k2-api/openapi.yaml);
[chapter 26](../architecture/26-metadata-usage-and-lineage.md), "The REST API, complete" and "Past days";
[chapter 22](../architecture/22-access-and-identity.md), "k2-api, the REST door".

### Stop 8. Data quality and alerts

**What it shows.** Bad data stops at three gates. Spark audits each landed batch on a branch and
publishes bronze only when the audits pass, and a failed batch holds back the next. dbt runs each
product's tests, and a failing test rolls the build back, so the tested tag and every reader stay on
the last good snapshot. Prometheus holds three alerts per product, compiled into the release, each
pointing at its runbook.

**Run today.** The audits a product declares are in its compiled pipeline (stop 1: world-gdp's
`complete_against_total` and `no_future_year`); each page lists its tests by name, for example
`ecb-fx-rates`:

```text
Tests of the newest dbt invocation, ca3957d7-caa9-46c0-96f8-962c3321c13e
Test                                                          Status  Failures
gold_carries_a_rate_at_most_five_target_days                  pass    0
gold_uses_cest_in_summer                                      pass    0
...
silver_rates_incremental_run_adds_no_duplicate                pass    0
silver_rates_newest_file_wins                                 pass    0
```

```bash
make health
```

```text
== (1) container health (<= 5 min) ==
(1) health: PASS (all services healthy or have no healthcheck)
(1) long-running services: PASS (every one is running)

== (2) venues, last 2 minutes ==
(2) clickhouse gold.trades: SKIP (the ClickHouse hot tier is paused, ADR-057: not queried; each venue is judged below from its capture and Redpanda's acknowledgements)
(2) binance: PASS (<n> records delivered to Redpanda in 2 min; healthcheck ok: pong is the stalest, 7.8s behind)
(2) kraken: PASS (<n> records delivered to Redpanda in 2 min; healthcheck ok: heartbeat is the stalest, 0.2s behind)
(2) coinbase: PASS (<n> records delivered to Redpanda in 2 min; healthcheck ok: heartbeats is the stalest, 0.9s behind)

== (3) lake ==
(3) lake: PASS (15 scheduled products, each with a successful run within three schedule intervals: no ProductStale firing)

== (4) order-book switch (ADR-050) ==
(4) binance book_capture: PASS (books off: process off, host file off)
(4) kraken book_capture: PASS (books off: process off, host file off)
(4) coinbase book_capture: PASS (books off: process off, host file off)

== (5) backup ==
(5) backup: PASS (last successful backup 1h ago, ~/k2-backup)

== summary ==
health: PASS
```

The generated alerts, read from Prometheus:

```bash
curl -s 'localhost:9090/api/v1/rules?type=alert' | jq -r '.data.groups[] | select(.name == "product:macro-economy.world-gdp") | .rules[] | "\(.name)  \(.labels.severity)  \(.annotations.runbook)  \(.state)"'
```

```text
ProductRunFailed_world_gdp  warning  docs/runbooks/airflow-scheduling.md  inactive
ProductStale_world_gdp  warning  docs/runbooks/airflow-scheduling.md  inactive
ProductRunSlow_world_gdp  warning  docs/runbooks/airflow-scheduling.md  inactive
```

Prometheus holds 63 alert rules: 18 platform rules and 45 compiled per product, three for each of the
15 scheduled products. None was firing at 08:51 UTC. On `v3.0.0-beta.3`, at 04:27 UTC, two
`ProductRunSlow` warnings were firing, for `world_gdp` and `calendars`, after a stack restart, though
their last runs took under 80 s against a 480 s threshold: false alarms, read from the run-duration
summary's `_sum` and `_count`, which `airflow-statsd` keeps in memory. Since
[#292](https://github.com/rjdscott/k2-market-data-platform/pull/292) (in `v3.0.0-beta.4`) both product
rules read the summary's 0.99 quantile, which holds each run's duration for 10 minutes. After the live
stack was brought back at 08:14 UTC, a restart of the exporter, no `ProductStale` and no `ProductRunSlow`
fired; the one alert in the next 15 minutes, `ProductRunFailed_canonical_trades`, was true: a run frozen
by the pause before the stop, which ended `failed` at the unpause
([operator guide](README.md#5-stop-without-losing-data)).

**From the log**, `v3.0.0-beta.4`, 2026-12-02 08:23 UTC, `make demo` moment (d), both chaos scripts on
throwaway lakes of the live release: a corrupt ECB file that never reaches bronze `main`, and a failing
dbt test that rolls back:

```text
demo: (d) PASS fx-bad-file: 3 PASS, 0 FAIL in 130 s; dbt-failing-test: 6 PASS, 0 FAIL in 163 s; lineage candles-eur up: fx-reference, market-analytics, reference-data
```

**Read next.** [file-source-audit-failed.md](../runbooks/file-source-audit-failed.md);
[lab 3, a failing test that rolls back](../development/dbt-labs/lab-3-a-failing-test-that-rolls-back.md);
[observability.md](observability.md); [airflow-scheduling.md](../runbooks/airflow-scheduling.md).

### Stop 9. Operations proof

**What it shows.** The operations a product's life needs are commands with recorded runs, not plans.
None is rerun for this page; each number is the one recorded where it was measured.

| Operation | Command | Recorded | Where |
|---|---|---|---|
| Back up what nothing can rebuild | `make backup` | `backup-lake: OK in 8 s`, live, 2026-12-02 07:46 UTC, on `v3.0.0-beta.4` before the fresh-install rerun (from the log) | [lake-backup-and-restore.md](../runbooks/lake-backup-and-restore.md) |
| Bring a stack back after `make down` | `make start` | live, 2026-12-02 08:13 UTC, `v3.0.0-beta.4`: 23 services on the release's pinned images in 54 s, then `make release-verify` exit 0 | [operator guide](README.md#2-start-a-machine-that-already-holds-data), section 2 |
| Restore drill | `make restore-drill CONFIRM=<id>` | live, 2026-11-28, `v3.0.0-alpha.6-rc.4`: damage in 10.4 s, `restore: OK in 60.3 s`, 124.4 s with checks | [lake-backup-and-restore.md](../runbooks/lake-backup-and-restore.md), table row 5 |
| Rebuild a product | `make rebuild PRODUCT=<domain>/<product>` | live, 2026-11-28: candles 44 s; kraken-trades 127 s, its whole landing restaged after the drill | [rebuild-a-product.md](../runbooks/rebuild-a-product.md), table rows 1 and 2 |
| Hold and release a product | `make hold PRODUCT=<domain>/<product> REASON=<text>`, `make unhold` | run live on 2026-11-28 (rc.4 to rc.6); the output was not recorded, so no time is published | [hold-a-product.md](../runbooks/hold-a-product.md); [CHANGELOG, 3.0.0-alpha.6](../../CHANGELOG.md#300-alpha6---2026-11-29) |
| The showing cycle | `make release`, `make deploy`, `make demo`, `make demo-reset` | live, 2026-12-01: a candidate onboarding a product deployed over `v3.0.0-beta.2` in 129 s, `make demo` PASS 4 of 4 in 293 s, `make demo-reset` back to the baseline in 280 s, then `make demo` PASS twice (304 s, 306 s) | [run-the-demo-and-reset-it.md](../runbooks/run-the-demo-and-reset-it.md), section 3 |
| The reset, from a stopped step | `make demo-reset PROJECT=k2-rehearsal` | rehearsal, 2026-12-02: 109 s; 91 s after a drop done by hand; 60 s run again | the same runbook, section 3 |

**From the log**, 2026-12-02: `make demo` on `v3.0.0-beta.4` at 08:23 UTC, after the live stack was
brought back; its baseline, which the next reset returns to, is `v3.0.0-beta.4` itself:

```text
demo: release v3.0.0-beta.4-2107329a4f0d; baseline v3.0.0-beta.4-2107329a4f0d
demo: (a) PASS macro-economy.world-gdp: run world_gdp/scheduled__2026-12-02T06:26:00+00:00 audited snapshot 162929651808060402 under v3.0.0-beta.3-77d84252ac2d; /catalog/macro-economy/world-gdp/ 200
...
demo: PASS 4 of 4 moments in 306 s
```

**Read next.** [run-the-demo-and-reset-it.md](../runbooks/run-the-demo-and-reset-it.md);
[drop-and-rebuild.md](../runbooks/drop-and-rebuild.md); [chapter 23](../architecture/23-crypto-as-products.md), "Holds".

### Stop 10. Fresh install

**What it shows.** Whether the stack comes up from nothing by the documented sequence.

**From the log**, 2026-12-02: [fresh-install.md](../runbooks/fresh-install.md) was run as written at
`v3.0.0-beta.4`, with zero workarounds, from an empty host state (a fresh clone in a directory of
another name, its own `.env`, secrets, releases root and backup directory, no volumes) on a warm image
cache. From `git clone` at 07:48:07 UTC: the first healthy stack at 66 s, the first deploy verified on its
first try at 9 min 04 s, all 15 products with a successful first run at 18 min 10 s, `make health` printing
`health: PASS` at 19 min 13 s, and `make demo` PASS 4 of 4 at 25 min 18 s, moment (d) included, under a
compose project named `k2fresh2`. The live stack was down for it 26 min 21 s and came back with `make
start` in 54 s ([operator guide](README.md#2-start-a-machine-that-already-holds-data)). A first run at
`v3.0.0-beta.3` the same morning found three defects, fixed in
[#290](https://github.com/rjdscott/k2-market-data-platform/pull/290) before `v3.0.0-beta.4`. Not proven: a
cold image cache, `make site-install`, the second-machine probe, and a host with truly no K2 state (the
run was kept apart from the live stack's volumes and directories by its directory name and paths).

**Read next.** [fresh-install.md](../runbooks/fresh-install.md); [setup.md](../development/setup.md).

## 4. What is not built or not proven

For a reviewer this section matters as much as the tour. Sources: the "Known and open" lists of the
[CHANGELOG](../../CHANGELOG.md) from `3.0.0-alpha.8` to `3.0.0-beta.4` and its `[Unreleased]` section, and
the open rows of the [presentation-readiness audit](../audits/2026-12-02-presentation-readiness.md#open-after-v300-beta4).

**Not built.**

- No SQL through REST: k2-api reads one table at a time. No replication or failover: one broker, one
  host. No paging: alerts go to one Slack channel. No load test above 1×.
- One venue in the lake, Kraken; Binance and Coinbase reach Redpanda only. Order-book capture is paused
  on every venue ([ADR-050](../adr/ADR-050-order-book-capture-paused-during-platform-build.md)), and the
  ClickHouse hot tier is paused ([ADR-057](../adr/ADR-057-clickhouse-hot-tier-paused-during-platform-build.md)).
- No grant on any Kraken-derived product until the venue's terms are recorded.
- Planned before the demo tag and not built: the replay export over the Kraken landing, notebooks
  through Trino, a deprecate-and-retire runbook, and the recorded run.
- Redpanda has no ACLs: any container on `k2-net` can read or write the two governance topics.
- Deploy creates no Kafka topic: `redpanda-init` must run from the live checkout first
  ([deploy-a-release.md](../runbooks/deploy-a-release.md) section 9).
- Run-record compaction runs only in deploy's site step and `make site`, so the table fragments between
  deploys.
- No product can retire before 2026-12-30: the 30-day usage rule fails closed until usage is 30 days old.

**Not proven.**

- **The 48-hour soak did not complete**: the host went down twice on 2026-12-01 (a Docker VM
  out-of-memory kill, then a hard hang), and the cause is not diagnosed. No soak benchmark exists; the
  chain's run-time percentiles are unmeasured. Trino's resident memory grows at a fixed heap, cause not
  diagnosed.
- **No phase audit or adversarial review of phases 006 and 007.** One full review follows the beta.
- **`make spine-e2e` is not green**: on the `v3.0.0-beta.4` commit (2026-12-02) eight stages passed and the
  deploy rehearsal failed section 10, ten checks, carried over from beta.2 with its cause recorded and not
  fixed. `make test` passed on the same commit.
- **The 12-hour window on the final build** was not run.
- **A restore after the loss of the host** is not proven: the restore uses the encryption key the running
  Lakekeeper already holds.
- **`make api-verify LIVE=1` fails on the live stack**: its data rows skip there; `make demo`'s moment (b)
  is the live proof of the data route.
- **Fresh install**: proven as documented on `v3.0.0-beta.4` (stop 10), on a warm image cache. Not proven: a
  cold image cache (pulls and builds never timed), `make site-install`, `SECURITY.md`'s probe from a second
  machine, and a host with truly no K2 state.
- **`make start`** ran once on the live stack (2026-12-02, 54 s); its refusals are held by tests only.
- **A pause mid-run loses that run's record**: a run frozen by a pause ends `failed` after the restart with
  its `record` skipped, and `ProductRunFailed` fires for 15 minutes (seen on 2026-12-02). The operator
  guide's stop now waits for no run in flight before the pause; that procedure has not been run as a
  whole on the live stack.
- **Known product and alert gaps**: `candles-eur` fails a dbt unit-test compile when its optional input is
  absent, instead of applying `whenAbsent`; `ProductRunFailed` still reads the failed `_count`, which the
  exporter resets on a restart, untested; `make release-verify` fails one canary row (`p.canary-delayed`)
  after a stop longer than 20 minutes, until the next `access_canary` run; the init one-shots leave their
  anonymous volumes behind on every down and recreate; `as_of` day slots exist only since 2026-11-30; the
  full `scripts/check-env.py` check runs only as an explicit fresh-install step.
- **Credentials**: two passwords from an old `.env.v2` are in public history and treated as compromised,
  and the MinIO root pair is the well-known default; both rotations are pending
  ([SECURITY.md](../../SECURITY.md)).
- **Open audit rows that a reviewer will notice**: ADR-058 to ADR-061, the deploy and access core, still
  say "flagged to the owner for confirmation" (P-29); the demo's "three domains" for `candles-eur` is its
  declared inputs, while its lineage spans four (P-75, stop 6). The audit's "Open after v3.0.0-beta.4"
  list names the rest.

## 5. Where to go next

- The decisions, one per file: [the ADR index](../adr/README.md). Start with
  [ADR-056](../adr/ADR-056-unified-data-product-platform.md), then 058, 059 and 061.
- The architecture book's four reading paths: [chapter 00](../architecture/00-start-here.md); chapters
  21 to 26 describe what runs.
- The audits, dated and never rewritten: [the audit index](../audits/README.md), the
  [phase 004 audit](../audits/2026-11-29-phase-004-kraken-chain.md) and the
  [presentation-readiness audit](../audits/2026-12-02-presentation-readiness.md).
- Running the stack day to day: [the operator guide](README.md); every console and its screenshot:
  [dashboards and consoles](dashboards.md).
- Learning dbt on the live products: [the dbt labs](../development/dbt-labs/README.md).
