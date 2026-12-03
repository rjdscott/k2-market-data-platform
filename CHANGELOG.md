# Changelog

All notable changes to this platform are recorded here, in the
[Keep a Changelog 1.1](https://keepachangelog.com/en/1.1.0/) format.

A version names one tested set of everything in this repository: capture, the lake,
Trino, dbt, Airflow, the contracts and the gates, under one
[SemVer](https://semver.org/) number. An alpha may change anything, including table
layouts and commands, without notice. `3.0.0` is reserved for the release gate that ends
[the plan to release](docs/plans/2026-11-26-unified-product-platform-to-release/README.md);
`3.0.0-beta.1` marks the demo point of
[the unified product platform plan](docs/plans/2026-11-26-unified-product-platform/README.md).

## [Unreleased]

Since `3.0.0-beta.4` (`41756015`): the fresh install proven as documented on that tag, `make start`'s first run
on the live stack, and what the rerun found (#294).

### Proved

- The fresh-install sequence ran as written on 2026-12-02 at `v3.0.0-beta.4`, from an empty host state, with zero
  workarounds: the first healthy stack 66 s after `git clone`, the first deploy verified on its first try at
  9 min 04 s (its SKIP line for the `airflow` database, `airflow-statsd` recreated before the Airflow services), all
  15 products with a passing first run at 18 min 10 s, `make health` PASS at 19 min 13 s with no Airflow restart,
  `make release-verify` exit 0, and `make demo` PASS 4 of 4 under a compose project not named `k2-*`. The live stack
  was down for it 26 min 21 s.
- `make start`, first run on the live stack: after `make down`, 23 services back on the release's pinned images in
  54 s, then `make release-verify` exit 0, `make health` PASS and `make demo` PASS 4 of 4.

### Fixed

- Deploy forces each planned recreate (`--force-recreate`, `--no-deps` kept) and fails the step when compose keeps
  the old container. The `v3.0.0-beta.4` deploy had printed `recreated, healthy in 0.1 s` for the three Airflow
  services while compose, which hashes no `depends_on`, left them as they were.
- Deploy's network line names the services that use a network it creates; `make start` had said "no service
  compose starts uses it yet" of `k2-net` and `k2-catalog`.

### Security

- The `.env.v2` passwords in public history (ClickHouse and Grafana) were rotated on 2026-12-03 and the rotation is
  recorded in `SECURITY.md`; history is not rewritten.

### Changed

- Dependabot no longer proposes major or minor `python` bumps for the live images (`docker/dbt-runner`,
  `docker/fetch`, `docker/tools`, `services/k2-api`); patch and digest bumps still arrive.
- `docs/runbooks/fresh-install.md` is proven as documented, with the rerun's times, the literal command for the
  four paths, `airflow dags list-runs` beside the unpause line, and a minute's wait before rerunning `make health`
  after the last product's first success.
- The operator guide's stop waits for no DAG run queued or running before it pauses every DAG, then for no task
  queued or running, and records `make start` as it ran live. The walkthrough (`docs/operations/demo.md`) is at
  `v3.0.0-beta.4`.

### Known and open

Changes to `3.0.0-beta.4`'s list:

- Closed: the `.env.v2` passwords' rotation (see Security above).
- Closed: the fresh-install sequence is rerun from empty (above); `make start` has run on a real stack, though its
  refusals are still tested on fakes only.
- New: a pause mid-run loses that run's record. A run frozen by the pause ends `failed` after the restart with
  `record` skipped, and `ProductRunFailed` fires for 15 minutes (seen on 2026-12-02). The guide's stop now avoids
  it; that procedure has not been run as a whole on the live stack.
- New: `make health` step (3) can still name the last product for up to about a minute after its first success,
  until Prometheus has scraped it and evaluated the rule.
- Still unproven: a cold image cache, `make site-install`, the second-machine probe, and a fresh install on a host
  with no K2 state at all.
- Still open: the MinIO root credential, declared compromised in SECURITY.md, is not yet rotated. MinIO publishes no
  host port, so the owner's rotation (each Lakekeeper warehouse's stored copy included) is unblocked.

## [3.0.0-beta.4] - 2026-12-02

Since `3.0.0-beta.3` (`72f2cf05`): the first fresh install from an empty host, the three defects it found and their
fixes (#290), the product alerts that survive an exporter restart (#292), the reviewer's walkthrough (#291) and
refreshed screenshots (#289).

### Fixed

- The fresh-install sequence ran end to end from an empty host on 2026-12-02 at `v3.0.0-beta.3`, from `git clone`
  to `make health` PASS in 32 min 03 s on a warm image cache, with the live stack down for 35 min 29 s. It found
  three defects, fixed in #290:
  - A first deploy refused with `FATAL: database "airflow" does not exist`: it dumped every `<database>-migrate`
    database before the migration that creates `airflow` had run. A database that does not exist yet is now skipped
    with a SKIP line on a first deploy.
  - Deploy recreated services sorted by name, so `airflow-statsd` came after the Airflow services, whose StatsD
    client resolves the sink once at start: no run reached Prometheus and every `ProductStale` fired. The planner
    now orders recreates by compose `depends_on` (a cycle is refused) and the three Airflow services declare
    `airflow-statsd: service_started`. The same rule puts Prometheus before Grafana.
  - `k2-api` had no `container_name`, so on a project not named `k2-*` the slot guards counted it as another job and
    `make demo` refused. It is now `k2-api`, as every other service is named.
- `ProductStale_<dag>` and `ProductRunSlow_<dag>` read the run-duration summary's `_sum` and `_count`, which
  `airflow-statsd` keeps in memory: after an exporter restart they gave false alerts (`+Inf` means, a stale product
  with a fresh success). Both now read the summary's `quantile="0.99"` series, which holds each run's duration for
  10 minutes (#292). `ProductRunSlow` now means a run took over 80 % of its interval; `ProductStale` can fire up to
  10 minutes late, never early. Six promtool cases fail against the old rules and pass on the new.

### Added

- `make start` (#290): after `make down`, brings the good release back on its pinned images, starts only what does
  not run or did not exit 0, and refuses without a good release, during an unfinished attempt, when a pointer names
  another release or when a default service has no pin. `make up` now points at `fresh-install.md` and `make start`.
- `docs/operations/demo.md` (#291): the walkthrough a viewer, a stakeholder or an engineer follows in 20 to 30
  minutes, in ten stops from contract to reader, with what is not built or not proven.
- Screenshots (#289, #291): the dashboard gallery recaptured at `v3.0.0-beta.3`, with the catalog home, a product
  page, catalog search, the Airflow DAG list and the lineage page.

### Changed

- `docs/runbooks/fresh-install.md` is the runbook that ran, with each step's measured time, the product waves and
  what is not proven (#290). The operations guide defines idle as no task queued, running or restarting, and says
  to use `make start` after `make down` and never a bare compose up (#290). `.env.example` names `K2_BACKUP_DIR` and
  `K2_THROWAWAY_ROOT` (#290).
- The Airflow services' compose definitions change (`depends_on`) and `k2-api` is renamed, so `make soak-diff`
  reports CHANGED and the deploy recreates them.

### Known and open

- The fresh-install sequence has not been rerun from empty since #290; it is planned on this tag.
- `make start` is tested on fakes only.
- A cold image cache (pulls and builds) was never timed.
- `candles-eur` fails a dbt unit-test compile (`k2_inputs is set but has no entry candles/ohlcv_1d`) when its
  optional input is absent, instead of applying `whenAbsent`.
- The init one-shots leave their anonymous volumes behind on every down and recreate.
- `ProductRunFailed` still reads the failed `_count`, which the exporter resets on a restart; the weakness is untested.
- `as_of` day slots exist only since 2026-11-30.
- `make release-verify` fails one canary row (`p.canary-delayed`) after a stop longer than 20 minutes, until the
  next `access_canary` run.
- Run-record compaction runs only in deploy's site step and `make site`.
- The full `scripts/check-env.py` check runs only as an explicit fresh-install step.
- `make deploy-rehearsal FAST=1` section 10 fails its checks on main (carried over from beta.2).
- The archived `legacy/v1` lock pins a vulnerable protobuf that cannot be bumped.
- `.env.v2` passwords are in public history; rotation is pending.
- The audit's still-open rows are listed at the end of `docs/audits/2026-12-02-presentation-readiness.md`.

## [3.0.0-beta.3] - 2026-12-02

Since `3.0.0-beta.2` (`af26df3c`): the fetch fix found in running the platform, the audit of presentation readiness
(`docs/audits/2026-12-02-presentation-readiness.md`) and its fixes, and a security hygiene pass.

### Fixed

- `fetch` waits for a response's head up to the download's 300 s deadline, not 30 s (#273). `world_gdp` failed twice
  on 2026-12-01 because the World Bank's origin answered a cache miss after about 100 s. The TLS handshake and every
  body read keep 30 s. The image changes, so `make soak-diff` reports CHANGED.
- The catalog site's run-time facts (#281). Every run record was its own data file, so the site's reads ran past
  Trino's 30 s limit and every page showed `unknown`. Deploy's site step and `make site` now compact
  `governance_build.run_records.run_record` first (`run records compacted (N s)`), read one publish lookup for all
  outputs and only the newest build's rows, and each group of facts is read on its own: a query Trino stops leaves
  only that group unknown, named by Trino's error name. A refused compaction is named and the site is still written.
- `make health` step (3) is a real lake check (#281): it fails when any `ProductStale_<dag>` alert is firing, or
  Prometheus does not answer, holds no such rule or a rule errs. It was a fixed SKIP.
- `make up` and `make dev-up` exit 2 and name the bring-up order, since a bare `docker compose up` does not bring the
  stack up under ADR-058 (#281).
- `k2runs.record` retries on `trino.exceptions.TrinoConnectionError`, the error the client raises; it caught the
  builtins and never retried (#281).
- `services/k2-api/openapi.yaml` (1.1.0) declares the 503 responses and `not_published` the service answers (#281).

### Changed

- Documentation describes `v3.0.0-beta.2`, not the state before phases 004 to 007: README and the newcomer path
  (one bring-up path, `docs/runbooks/fresh-install.md`, marked unproven from an empty host) (#277), operations and
  runbooks (#276), the architecture book chapters 00 to 19 (#279), ADR statuses and Outcomes, with ADR-018, 020, 022,
  023 and 031 accepted (#278, #280), and the leftovers (#280). The presentation audit lists each row resolved.
- `SECURITY.md` names GitHub private vulnerability reporting (enabled 2026-12-02), records the `.env.v2` exposure
  in history and replaces its VERIFY markers with what the live stack showed; Dependabot's docker ecosystem watches
  every image the stack builds (#282).
- The first live showing cycle ran on 2026-12-01 (UTC): `v3.0.0-beta.2-rc.1` deployed over `v3.0.0-beta.2`,
  `make demo` PASS 4 of 4, `make demo-reset` back to the baseline in 280 s, `make demo` PASS twice after.
  `docs/runbooks/run-the-demo-and-reset-it.md` records those times and three things the cycle showed: unpausing
  a product DAG starts a catch-up run, a deploy's catalog site step can warn that Trino did not answer and still
  finish ok, and a reset waits for zero running one-shots and runs from `main` after the pre-reset backup.
- `docs/runbooks/run-the-demo-and-reset-it.md`: `make health` step (3) FAILs for a newly onboarded product until its
  DAG's first successful run, so trigger the DAG before `make health` in a showing.

### Known and open

- Run-record compaction runs only in deploy's site step and `make site`. A scheduled pass is the home; the table
  refragments between deploys.
- The full `scripts/check-env.py` check no longer runs in a start path.
- A fresh install from an empty host is not yet proven; it is planned on this tag.
- `make deploy-rehearsal FAST=1` section 10 fails its checks on main (carried over from beta.2).
- The archived `legacy/v1` lock pins a vulnerable protobuf that cannot be bumped.
- `.env.v2` passwords are in public history; rotation is pending.
- `SECURITY.md`'s probe from a second machine is not run. The GitHub "latest release" is an old v1.1.0 until a
  beta.3 release is published.
- The audit's still-open rows are listed at the end of `docs/audits/2026-12-02-presentation-readiness.md`.

## [3.0.0-beta.2] - 2026-12-02

### Added

- `ContainerMemoryNearLimit` (warning): a `k2-*` container's resident memory over 90 % of its limit for 5
  minutes, with promtool cases and section 10 of `docs/runbooks/failure-recovery.md`.
- Host memory alerts outside Prometheus, which cannot see the host: `scripts/k2-hostmem.py` under a systemd user
  timer (`make hostmem-install`) logs one line a minute to `~/k2-logs/host-mem.log` and posts `HostMemoryLow`
  (warning) and `HostMemoryPressure` (critical) to Alertmanager. It cannot report a hang or a dead VM.

### Changed

- `docs/runbooks/docker-vm-oom-kill.md` records the VM kill of 2026-12-01 (about 01:08 UTC) and the host hang
  and reboot after it (about 03:20 and 04:19 UTC, cause not yet diagnosed); `docs/operations/observability.md`
  lists all 18 rules.

### Fixed

- `make demo-reset` on a product with a connector and landed data, never yet run live. Each drop's own backup
  copied the live release's backup set, which names the product's restore tables, so the landing's drop, after
  `k2.<fence>` was dropped, failed its backup and the baseline's deploy was refused with the landing still held;
  every later `make backup` failed until the release changed. The reset's backup and its drops now copy the
  baseline's set (`K2_BACKUP_RELEASE`, read by `scripts/backup-lake.sh` from the environment alone; an ordinary
  backup is unchanged). The builder's and publisher's passwords are removed before the deploy, whose preflight
  counts a password line the checkout does not declare as STALE and refused the deploy from `main`. A rerun
  finishes from any failed step: once the baseline is live it takes the products from the release before it in
  the deploy log, skips the deploy, and skips a DAG Airflow no longer holds, instead of "nothing to reset". A
  failed deploy prints the recovery, never `make rollback`. Rehearsal section 7d's showing product is now a
  public-API connector beside `world-gdp` with an object landed, run once after its `k2` namespace was dropped
  by hand and once more after it passed. `docs/runbooks/run-the-demo-and-reset-it.md` says which checkout runs
  each step of the cycle.

### Known and open

- `make deploy-rehearsal` section 10 fails 10 checks on main. Cause recorded: it deploys this checkout's
  documents, which include macro_economy, over alpha.5.1 with a compose that has no lake-init; not yet fixed.

## [3.0.0-beta.1] - 2026-12-01

The first beta, in a reduced shape: `main` at the merge of this pull request. The owner decided on 2026-12-01
to tag before several of the exit steps of phase 007 and to observe the running beta instead; "Known and open"
below says which steps and why. Since `3.0.0-alpha.8` (`56f59fc5`, whose detail is the entry below):

### Added

- `macro-economy.world-gdp`, the demo's onboarding product: the World Bank's GDP indicator, paged daily into
  `silver_gdp`, a `full_reader` grant for `p.analyst-a`, the access rows and its catalog golden, its parser
  and audits, and `onboard-rehearsal.sh`, a paged product end to end with a real fetch (pull request #263).

### Changed

- Trino's container limit is 7G: the resident set passed 5 GiB at a fixed heap (pull request #266).

### Fixed

- `make spine-e2e` keeps the logs of a failed run (pull request #265), and the rehearsal's canary delay is 600
  minutes, so rows published at R1 stay hidden for the whole chain.
- A dbt build that fails inside a model no longer wedges its product. On 2026-12-01 a Trino error during
  `kraken_trades`'s MERGE at 04:36 UTC left dbt's temporary view `silver_trade__dbt_tmp`, which the rollback did
  not drop, and the drift check refused the next 25 builds (04:40 to 06:40 UTC) until the view was dropped by
  hand as `dbt_kraken_trades` at 06:41; `load`, `audit` and `publish` passed throughout, so bronze lost nothing,
  and the 06:45 build passed and published. The wrapper now drops each output's `<table>__dbt_tmp` and
  `<table>__dbt_backup` as the builder after a rollback and again before the drift check of every build, never
  a table holding a tag; a drop that fails is in the result line as `transientLeft`, the build's own exit
  unchanged, and the next drift check still refuses what is left (`clear_transient()` in
  `docker/dbt-runner/k2_dbt.py`; [airflow-scheduling.md](docs/runbooks/airflow-scheduling.md) section 2, pull
  request #267).

### Proved

On the tagged tree, 2026-12-01:

- `make test` passed.
- `make spine-e2e`, every stage but the full rehearsal, passed: eight stages in 3006 s.
- `make demo` passed 4 of 4 moments on the live stack.
- `make release-verify` was clean.
- The full rehearsal last passed at `56f59fc5` (tag `v3.0.0-alpha.8`) and was not run again on this commit.

### Known and open

- **The 48-hour data-path soak did not complete.** The first run reached hour 26 and the second hour 2 before
  the host went down, twice on 2026-12-01: the first an out-of-memory kill of the Docker Desktop VM, the second
  a hard hang with no kernel record. The owner decided there is no soak gate: the running beta is observed
  instead. No soak benchmark is published; the delete-file bound and the chain's p50 and p90 are unmeasured.
- **The cause of the two host failures is not diagnosed.** The Docker Desktop VM was capped at 40 GiB after the
  first.
- **Trino's resident memory grows at a fixed heap.** The container limit is 7G (pull request #266); the cause
  is not diagnosed.
- **No phase audit or adversarial review exists for phases 006 and 007.** One full review follows the beta tag.
  Plan 007's "no open critical or high finding" is therefore unproven at this tag.
- **Not built, planned before the demo tag:** the replay export over the Kraken landing; notebooks through
  Trino (`make test` still skips them); a deprecate-and-retire runbook; the ADR-028 Outcomes for its section 4
  and for REST under section 6; the walkthrough `docs/operations/demo.md`; the catalog, lineage, search and
  REST screenshots and the recorded run.
- **Not yet run on the live stack:** `make demo-reset`, the second-product showing cycle, `make demo` twice
  from a reset, and the 12-hour window on the final build.
- **`tests/test_demo.py` fails when the live `.env` is loaded into the shell that runs `make test`**: two
  cases read `K2_COMPOSE_PROJECT`. Run `make test` in a clean shell.
- **`make release-verify` run without `.env` loaded reports 21 storage-key rows as failures** instead of
  refusing at the start: the preflight that deploy has is not run by verify.
- **After a host restart Airflow started overdue runs before Trino had loaded its authenticators.** Three
  hourly runs failed once, and one hourly listing snapshot of `kraken_instruments` was missed.
- **A one-off Trino `Checksum verification failure` on its single node** was seen once, at 2026-12-01 04:36
  UTC, reading a task's results inside `kraken_trades`'s MERGE (`GENERIC_INTERNAL_ERROR`). It is not diagnosed.
- **The stack was down from about 03:20 to 04:22 UTC on 2026-12-01**, so Kraken trades of that hour were not
  captured.
- Still open from `3.0.0-alpha.8`, below, except its line "Not in this entry", which this entry supersedes.

## [3.0.0-alpha.8] - 2026-12-01

Phases 006 and 007 of the unified product platform plan, "Catalog, metadata, lineage and usage" and "REST
complete, demo readiness and the tag", toward `3.0.0-alpha.8` and `3.0.0-beta.1`: pull request #261 (the
data-path batch, B1, branch `phase/006-007-b1`) and #262 (the serving wave, `phase/006-007-serving`), built
to `docs/research/2026-11-29-phases-006-007-build-breakdown.md` and its frozen interfaces I-1 to I-10.
Live: `v3.0.0-alpha.8-rc.2-904066994831` deployed 2026-11-30 at 09:47 UTC, the 48-hour soak's clock from
09:50; `v3.0.0-alpha.8-rc.3-bc4b050ec46c` deployed at 11:47 after `make soak-diff` printed `soak-diff:
data path SAME` and `soak-diff: serving CHANGED`. Each entry says what proves it: a unit suite, a throwaway
lake, or the live stack.

### Decided

- [ADR-064](docs/adr/ADR-064-query-usage-from-trinos-own-event-listener.md): query usage from Trino's
  Kafka event listener, the query text, client address and agent and every field that can carry them
  dropped at the listener; platform-team readers only; silver 90 days (the owner's D5).
- [ADR-065](docs/adr/ADR-065-lineage-events-from-the-run-path-posted-after-each-run.md): OpenLineage from
  the run path, file transport, posted by each run's `record` task through Redpanda's HTTP proxy, the dbt
  events from the wrapper's forked child (D4); two topics, two products (R1).
- [ADR-066](docs/adr/ADR-066-past-days-through-eight-daily-slots-each-its-own-view.md): `as_of` by day
  slots, eight rolling tagged slots and one guarded view per slot, extending ADR-061 (D1).
- [ADR-067](docs/adr/ADR-067-retention-declared-per-table-and-applied-per-product.md): retention as code,
  `compiled/lake/retention.json` applied by each product's `maintain`; ADR-028's Outcome lifts its section
  12 in part.
- `fx-crosses` takes `full_reader` for `p.analyst-a`, the ECB's terms recorded on the product first (D11);
  Kraken-derived products and `candles-eur` keep no grant; the governance products are platform-team only.
- A key's rotation is `make api-key ... ROTATE=1`, effective at k2-api's next read of its key file, with a
  key record and a stated bound; no hash in git (R2). The demo's onboarding product is merged once at the
  beta tag and each later showing's product is reset, never merged and reverted (R4).

### Added

- `governance.query-usage`: Trino 484's Kafka event listener, compiled per release into
  `compiled/trino/etc/event-listener.properties` (completed events only, 28 fields excluded, Trino starting
  and serving with no broker), topic `k2.governance.query-usage`, landed hourly at minute 13; silver
  `query_usage`, one row per query and input table over 90 days, read by `svc.catalog` and `svc.platform`
  alone, with a test that fails a build when no event of the last 2 hours landed.
  `scripts/verify/usage-listener.sh`; `run-path.sh` claim 23 and `scripts/verify/usage-tick.sh`.
- `governance.lineage-events`: the Airflow OpenLineage provider 2.20.1 (file transport, volume
  `k2-openlineage` in `airflow-scheduler`), openlineage-dbt 1.55.0's processor in the wrapper
  (`--openlineage-parent`, events in its result line, 512 KiB at most), `record` posting each event through
  `http://redpanda:8082` and filling the run record's `openlineage_run_id`; topic `k2.governance.openlineage`,
  landed hourly at minute 43; silver `run_event`, one row per event identity, read by `svc.catalog`; the
  OpenLineage 2-0-2 schema vendored. `scripts/verify/openlineage-path.sh`, `dbt-ol-path.sh`;
  `run-path.sh` claim 24.
- The Kafka connector's `json` payload kind (UTF-8 text, no framing, no registry), with `onMalformed:
  set-aside` for domain `governance` alone: a record that is not one JSON object is landed, never staged,
  counted, and `record` fails so `AirflowTaskFailed` fires. `kafka-path.sh` group `j`.
- The two governance topics in `docker/redpanda/init.sh` (one partition, 48 hours, 1 GiB), listed by the
  governance domain; compose starts Trino after `redpanda-init`.
- Lineage in the release: `make release` runs `dbt parse` in the tag's `dbt-runner` image with no network
  and compiles the manifest's model edges, with `declared` and `read` edges, into each catalog document's
  `up` and `down` closures; `GET /v1/lineage/{product}?direction=up|down` serves them with the catalog
  site's run facts.
- The retirement rule: no grant (`versions.retired-with-readers`) and no query by a counted principal in
  30 days, from usage deploy's preflight reads as `svc.platform` (`versions.retired-while-queried`,
  `versions.usage-history-short` failing closed until usage is 30 days old).
- Day slots: tags `asof_<i>` and markers `asof_<i>_<yyyymmdd>` moved with `audited` in the publish's one
  commit, slot views `<table>__asof_<i>` with the reader view's rules, deploy's views steps, drift lines,
  `maintain` dropping a slot older than eight days, the access suite's slot rows. `as-of-slots.sh`.
- REST complete: the keyset cursor (`next`, `cursor`, 422 `snapshot_moved`), `as_of` through the day
  slots (`asOf` on the page, 422 `as_of_unavailable`), `K2-Product-State`, `Deprecation` and `Sunset`, 410
  `retired`. `make api-verify` (`RELEASE=`, default the live release, or `LIVE=1`): in `make spine-e2e` on
  the serving branch, `api-verify: 22 PASS, 0 FAIL, 0 SKIP`.
- The catalog site: a search page over every product, table, column and join key with one same-origin
  script (`script-src 'self'` on `/catalog/` alone), each page's lineage diagram as inline SVG, tests by
  name and the last five builds, usage counts over 30 days, the snapshots the newest build read, and
  `run-facts.json`. `catalog-site.sh` holds them.
- `make api-key-revoke PRINCIPAL=<id>` and the key record `<releases root>/key-log.jsonl`, one line per
  issue, rotation, revocation and removal, never a secret. `key-rotation.sh`: `key-rotation: 5 PASS, 0
  FAIL` in `make spine-e2e` on the serving branch.
- `make demo`, `make demo-baseline`, `make demo-reset` (`scripts/demo.py`); on the live stack `demo: PASS 4
  of 4 moments in 314 s`; the reset on the rehearsal only (section 7d).
- The paged public-API connector: `pagination: page` compiles, `records` may be a JSON pointer, and a page
  run lands one object and one landing row per kept page.
- `make drop TARGET=landing:<domain>/<product>`; a release that adds a data domain runs lake-init's
  domain scope at deploy; the rehearsal's sections 7c (a new domain) and 7d (the demo's reset, twice).
- The soak's tools: `make soak-from`, `make soak-diff` (`scripts/verify/soak_diff.py`, every release path
  classified as data path, serving or other, an unclassified one refused), `scripts/verify/soak-measure.sh`,
  `scripts/verify/chain_times.py`.
- `make access-verify` with no argument runs the live release's every row on a throwaway lake.
- `scripts/verify/retention.sh`: `retention: 4 PASS, 0 FAIL` in `make spine-e2e` on the serving branch.
- Documents: chapter 26, the runbooks `run-the-demo-and-reset-it.md` and `soak-a-data-path-release.md`,
  `deploy-a-release.md` section 9, `create-or-rotate-a-principal.md` section 6.

### Changed

- `fx-crosses` is 1.0.1: the ECB's terms and its stated modification, and its grant.
- `make spine-e2e` has nine stages: `api-verify`, `key-rotation` and `retention` after `run`, whose claims
  are 24. On the serving branch, 2026-11-30: nine stages PASS in 5604 s, `run-path: 24 PASS, 0 FAIL`. The
  full rehearsal on B1: 100 claims PASS.
- The Airflow image's base and uv are pinned by digest, so a rebuild from a tag gives the same image.

### Fixed

- Trino 484 sent three fields the usage interface had not named (`originalRoles`, `timezone`, `fatal`):
  all three are excluded at the listener (`usage-listener.sh`'s first run).
- Deploy's views-widen dropped every slot view whose tag's snapshot no audited run record named, so on the
  full rehearsal of 2026-11-30 every deploy and rollback that touched the slots failed verify and a dropped
  slot view was never made again; it now makes a slot view wherever its tag stands and is within its life,
  as a reader view is made over `audited`, and leaves an unrecorded slot tag to the drift check.
- `fx-crosses` changed its grant and terms at version 1.0.0; it is 1.0.1, found at the live `make release`.

### Known and open

- **Deploy does not create or check Kafka topics.** `redpanda-init` creates them from the checkout. On
  2026-11-30 the first live deploy of the data-path batch ran before `k2.governance.openlineage` existed:
  `lineage_events.load` and the `record` task of two products failed once, fixed by `docker compose run
  --rm redpanda-init` from the live checkout. Run it before `make deploy`
  (`docs/runbooks/deploy-a-release.md` section 9).
- **CI's version gate compiles with no previous release**, so a product changed at an unchanged version is
  caught only at the live `make release`: it happened to `fx-crosses`, now 1.0.1.
- **`make api-verify LIVE=1` fails on the live stack**: every data row skips there, so its check that every
  served path was asked fails on the data route. `make demo`'s moment (b) covers the data route live.
- **Redpanda has no ACLs**: any container on `k2-net` can read the two governance topics for their 48
  hours, or write them; the HTTP proxy has no login.
- **A new product's stale alert fires until its first success**: `ProductStale_<dag>` for each DAG a
  release adds, created paused, until it is unpaused and its first run succeeds.
- The usage listener, started without its broker, stays off until Trino's next start; `query_usage`'s
  test fails its build, and `ProductRunFailed_query_usage` fires, within about 3 hours of the last event.
- No product can retire before 2026-12-30: the 30-day rule fails closed until usage is 30 days old.
- Not in this entry: the onboarding product `macro-economy.world-gdp` (branch `demo/world-gdp`, not
  merged), the walkthrough `docs/operations/demo.md`, the phase audit, and the tags `3.0.0-alpha.8` and
  `3.0.0-beta.1`.
- From phase 005, still open: each product's own test results, `<domain>_build.<fence>__base.dq_test_results`,
  have no `retention.json` entry and are never expired; the run record's data files are never compacted.

## [3.0.0-alpha.7] - 2026-11-30

Phase 005 of the unified product platform plan, "The enriched product", for `3.0.0-alpha.7`: branch
`phase/005-enriched-product`, pull request #260, live as release candidates from 2026-11-29: rc.1 on
`ede21f2` and rc.2 on `560a71a`. Each entry says what proves it: a unit suite, a throwaway lake, or the
live stack. Three
of the phase's steps merged with phase 004 and are already in `3.0.0-alpha.6`, though its entry does not
name them: `k2_as_of` and `k2_known_to` (`dbt/macros/`), the relationship checks with their `asOf` and
`asOfColumn` properties, and the enriched exit fixture. The phase audit is
`docs/audits/2026-11-29-phase-005-enriched-product.md`.

### Decided

- FX content at 3.0 is plan 005's option (a), capability only: `ecb-fx-rates`, `fx-crosses` and
  `candles-eur`, with no returns, volatility, bars in reporting currencies or stablecoin basis, and no
  `make parity-fx`.
- Neither new product takes a grant yet: `candles-eur` is derived from Kraken's trades, whose terms are
  not ruled on, and `fx-crosses` records no terms (the ECB's apply to what is derived from its rates).
  What a grant would give is compiled: `full_reader` on both, and on `candles-eur` `delayed_reader`,
  only rows whose `window_end` is at least 20 minutes old.
- Defaults taken in the build, each with its reason:
  - The ECB daily fixing is read as a history: `valid_from` the start of `rate_date` in UTC,
    `recorded_at` its `rate_available_at`, which the ECB product derives from `rate_date` (16:00
    Frankfurt time), not when the platform landed the file: a fixing landed late values the candles a
    build rewrites as an on-time landing would have.
  - A fixing values candles for six days at most; one seven days or more before a candle's day is no
    rate, so rates that stop arriving without a pause do not price every later candle on the last one.
  - A stablecoin or crypto quote has no currency, so its row is `rate_missing`, never priced as if a
    stablecoin were a dollar.
  - The wrapper refuses neither a first build nor a full refresh while the ECB input is absent: the
    first build with a rate values every row left `rate_missing`, and a refusal would block the
    rebuild that recovers a lost table for as long as the input stays paused.
  - `k2runs.state` still does not compare an input's lag with its `maxLagMinutes` (the to-release
    plan's freshness work).

### Added

- `market-analytics/candles-eur` (`ohlcv_1d_eur`, key `venue`, `instrument_id`, `window_start`): each
  daily candle's prices in euros, the instrument as of `window_end` by valid time, the quote asset's
  currency from the security master, the newest ECB fixing known at `window_end` by knowledge time;
  four optional inputs from three domains, the ECB one read as zero rows when absent (`whenAbsent:
  empty`), so a paused ECB input gives `rate_missing` rows and `partial`. Incremental: a build rewrites
  the seven days to the older of the candles' newest day and its own, every candle it does not hold and
  every `rate_missing` row of a currency. Each price is cast to `decimal(28,18)` before the division, so
  the quotient keeps 18 digits on Trino 484. Daily, 00:40 UTC.
- `fx-reference/fx-crosses` (`fx_rates_daily`): every ordered pair of currencies from two euro legs of
  one day, in exact decimals rounded half up to 18 digits; one required input; weekdays, 15:50 UTC.
- Both products built with their tests by `make test-dbt SELECTOR=candles_eur` and on the run path,
  `scripts/verify/run-path.sh` claims 19 to 22 (`run-path: 22 PASS, 0 FAIL in 1594 s`), and the ECB
  case of `scripts/chaos/pause-input.sh` (`pause-input: 8 PASS, 0 FAIL in 676 s`), throwaway lakes,
  2026-11-29; after the review fixes, `run-path: 22 PASS, 0 FAIL in 1741 s` in `FULL=1 make
  spine-e2e` at `ba876fb`. On the live stack from rc.1, each DAG's first run, triggered by hand, a
  success, and the plan's `curl` of `candles-eur`'s catalog document listing inputs from
  `fx-reference`, `market-analytics` and `reference-data`.
- The column property `neverEarlierThan: {input, latest}` (`k2-v2.schema.json`), compiled into a dbt
  test of the column at or after `latest` on every row; candles' four tables declare it on `window_end`
  through `last_trade_at`.
- k2gen checks: a registered transform is held to the policy of every input port of its product;
  `transformSourceObjects` naming a table of the product's own is followed to the input columns it
  derives from; `access.lineage-unknown` for an entry naming no column of an input or of the product;
  a failing fixture for a relationship's host-less form.
- Catalog pages list what each product is "Joinable to", from the declared keys; each catalog
  `joinKeys` entry carries the target's `product` and, with `asOf`, its `asOfColumn`. CI's contracts
  job runs `catalog-site.sh` and `api-schema.sh --release`, which need no Docker.
- `make test-dbt` runs `k2_as_of`'s boundary unit tests on the throwaway lake's Trino after the
  products it builds; a fact exactly on `valid_from` takes the new version.
- dbt lab 6 (point-in-time joins) and architecture chapter 25 (joins across domains).
- Access rows for the two products by principals the catalog rules let in, so the tables' own rules
  decide: `p.analyst-a` on `fx-crosses`, `dbt_candles` on `candles-eur`, `dbt_candles_eur` on its input
  port and two of its inputs' inputs; `dbt_candles_eur` declared (A-M1, the owner's approval of
  2026-11-29). `ONLY="access-verify test-access" make spine-e2e` at `560a71a`: `spine-e2e: PASS in 329 s`.

### Changed

- candles is 1.0.2 (its four contracts and output ports 1.0.1), for `neverEarlierThan` and its test;
  `candles-eur`'s port on `ohlcv_1d` reads 1.0.1.
- `make spine-e2e`'s `run` stage carries 22 claims.

### Fixed

Found by the phase's two reviews before any release:

- A delay or a row scope moved to an output column merely derived from the input's policy column passed
  `k2gen check`: a candle's `window_start` derives from `trade_ts` as its `window_end` does, so a
  delayed reader could have seen a day's candle holding trades seconds old. A carrier is now the input's
  column passed through, or, for a delay, a column declaring `neverEarlierThan` it on a dbt table, whose
  compiled test fails the build before publish (A-H1; nobody held `delayed_reader` on a market product).
- `candles-eur` rows written `rate_missing` while the ECB input was paused, never audited, or absent at a
  first build or `make rebuild` stayed `rate_missing` once they left the seven days; any later build
  with a rate now values them (B-H1). A fixing of any age no longer values later candles (B-M1); the
  window no longer skips days after failed builds or late candles (B-M2); run-path claims 21 and 22 and
  `pause-input.sh` claims 7 and 8 now fail on either regression (B-M3).
- The rate's "known" time is stated as the ECB product's 16:00 convention, and two stale statements
  corrected (B-L2, B-L3).

Found while building:

- A mask failed open through a product's own table (a column derived from a masked input column by way
  of a sibling passed shown), and a delay through one failed closed: the lineage is now followed.
- dbt refused at parse `candles-eur`'s incremental unit test, which gave no `this` input; `make
  test-dbt-tree` had missed it, since its proof tree overrides `is_incremental`. The test now gives
  `this`.

Found by the phase audit:

- The Airflow factory test listed ten compiled DAGs where the release has twelve, so the required CI job
  `Docker build (airflow)` failed at the pull request's head; it lists `candles_eur` and `fx_crosses`
  (E1, `3a532ae`).

Found on the live stack (2026-11-29):

- Nothing expired the run records' snapshots: `run_record` held 5,812 (every run appends its rows, one <!-- counts-ok: catalog snapshots, a platform figure -->
  commit each, about 300 an hour), Lakekeeper loaded the whole list on each load and commit, and it was
  killed at its 256M limit 8 times between 00:37 and 03:20 UTC, failing five runs in flight. The run
  record and the holds are now expired every hour by `quality_results`' `maintain`, down to their last
  hour (`retention.json` gives them 0 days, `maintain.IN_FLIGHT` keeps the hour; rows are never
  expired), and `lakekeeper` has 512M of headroom (the ADR-010 Outcome of 2026-11-29; its deploy needs
  `ALLOW_STATEFUL=lakekeeper`). `ContainerRestarted` now fires on any restart in place of a `k2-*`
  container, where nothing fired before. Proven by `tests/test_lake_maintain.py`, the k2gen emitter tests,
  the rule's promtool test and, on a throwaway lake, `scripts/verify/runrecord-expiry.sh` (4 PASS). On the
  live stack the limit was raised by hand at 03:30 UTC, with no restart after it, and rc.2 carries it
  from compose (`ALLOW_STATEFUL=lakekeeper`, `lakekeeper recreated, healthy in 7.3 s`). The audit's E4.
- The Airflow runbook said no alert covers a DAG that never runs: `ProductStale_<dag>` fired, critical,
  for both new DAGs from the rc.1 deploy until their first successes. The runbook now names it and says
  to unpause and trigger each new DAG, inputs first, as `deploy-a-release.md` does (A-L4).
- A restored table kept the history it did not restore: the restore registered (or, after the catalog
  replay, kept) the backup's metadata, which lists every snapshot the table had, while the backup holds
  its ref's snapshot's files alone. After the live drill of 2026-11-28, 4106 <!-- counts-ok: catalog snapshots, a platform figure --> of 10909 catalog snapshots <!-- counts-ok: catalog snapshots, a platform figure -->
  named a manifest list that is not in the store, and `maintain` failed on them (`kraken_trades` at
  04:05 UTC, `kraken_instruments` at 06:17, `quality_results` at 06:51: `NoSuchKeyException` from
  `AllManifestsTable$ManifestListReadTask.file`, Iceberg's expiry and orphan removal reading every
  snapshot's manifest list). `make restore` now removes each snapshot that is not whole from a restored
  table's metadata by one commit through Lakekeeper (no file deleted, the table and every ref asserted),
  with any other ref at one; a table whole at the backup's snapshot is kept as it is, so a second
  restore does not bring the history back; and the backup copies a Kafka landing whose head is a
  compaction back to the commit its next load resumes from. `make restore-prune` cuts a lake restored
  before this the same way, a dry run unless `CONFIRM=<live release id>`. Proven by
  `tests/test_restore.py` and `tests/test_backup_lake.py` (mutation-checked) and, on a throwaway lake,
  `restore-path.sh` claims 24 to 27 (phase 004 audit E7). The proof also missed `candles-eur`, which the
  drill leaves for rebuild since phase 005 (claims 14 and 17).

### Known and open

- Run on the live stack (2026-11-29 UTC): rc.1 refused at its first deploy, exit 2 before any change,
  until the four new builder and publisher password files were made, then deployed and verified, `make
  health` and `make release-verify` PASS, both new DAGs unpaused and triggered by hand, each first run a
  success, and the plan's `curl`; rc.2 deployed with `ALLOW_STATEFUL=lakekeeper` and verified. On
  throwaway lakes after the review fixes: `make test-dbt SELECTOR=candles` PASS at `35ded27`, `make
  spine-e2e` at `35ded27` (`spine-e2e: PASS in 3926 s`, fast) and `FULL=1` at `ba876fb` (`spine-e2e: PASS
  in 5799 s`), and at `ba876fb` W3-16's scratch release against real images, exit 0.
- Measured on the live stack, 2026-11-29 and 2026-11-30 (UTC): the hourly expiry cut `holds` from 39 snapshots to 1 at 06:51
  and `run_record` from 6,969 to 399 at 07:51, each on a pass that then failed reading the manifest lists the <!-- counts-ok: platform tables' snapshot counts -->
  drill had not restored; from 08:50 every pass succeeded. From 08:00 on the 29th to 22:00 no task failed, the
  catalog service held under 40 MiB with no restart.
- `make restore-prune CONFIRM=v3.0.0-alpha.7-rc.3-17bce1cb6732` ran on the live stack at 23:44 on 2026-11-29 after
  `make backup`: 278 snapshot entries removed from 8 restore tables, from the metadata only, `restore-prune: done`; <!-- counts-ok: platform tables' snapshot counts -->
  a second dry run found none, and no catalog snapshot's manifest list is missing from the store.
- Each dbt product's own test results, `<domain>_build.<fence>__base.dq_test_results`, are never
  expired either (967 snapshots on 2026-11-29): no `retention.json` entry and not a table of its
  `maintain`. A five-minute product adds 288 a day. Fixing it needs the entry and the catalog drift check
  to take a results table that is not there yet.
- The run record's data files are never compacted, one small file per row written, about 7,000 a day; <!-- counts-ok: platform files, from the DAG schedules -->
  every read plans over all of them. The existing compaction is a Kafka product's, with a key that writes
  warehouse `k2` only.
- The `pause-input.sh ecb-fx-rates` result above predates the access fix's merge.
- The `delayed_reader` filter on `window_end` has no holder to test it; the canary's rows of the same
  compiled shape stand in (A-L3).
- Hardening, open: `transformSourceObjects: []` passes the mask rule whatever the model computes
  (A-L1); nothing enforces the owner's "no grants on Kraken-derived products" for an in-team grantee
  (A-L2); nothing compares the model's `k2_as_of` mode with the relationship's `asOf`, the rate join's
  time is declared nowhere a check reads, and the instrument key is declared as `instrument_id` alone
  (B-L1).
- A valued candle before a build's seven days keeps the instrument and rate it was built with until
  `make rebuild`; the products' run times are measured by one live run each, so neither has a timeout
  yet.

## [3.0.0-alpha.6] - 2026-11-29

Phase 004 of the unified product platform plan, "Kraken trades, instruments and the security master":
pull request #257 (live as release candidates from 2026-11-28), its exit work in #258 (rebuild, restore,
verify, parity and the chaos scripts), and the fix the live restore drill called for. The release
candidates rc.1, rc.3, rc.4 and rc.6 ran on the live stack; rc.2 was refused at `make release` and rc.5
was rolled back at its verify step. Each entry says what proves it: a unit
suite, a throwaway lake, or the live stack.

### Decided

- A Kafka product lands every record of its offset range in a landing of its own, then stages bronze
  from it by offset with the envelope decoded (ADR-063, **Proposed**, for the owner's acceptance). It
  would narrow ADR-021's shared archive and keeps ADR-022 and ADR-047.
- Owner's decisions of 2026-11-28: the Kafka landing is never expired (plan 004's option (a)), its
  growth reported by the soak and decided at the 3.0 gate; `LAKEKEEPER_ENCRYPTION_KEY` stays in `.env`
  for now, so the first restore drill does not prove a host loss; the nightly backup timer is not
  installed yet; the independent review's thirteen findings on the build breakdown are all accepted.
- Defaults taken in the build, each with its reason (departures from the plan's text):
  - The landing holds every record of the range, control frames included, and the `stream = trade`
    filter runs at bronze staging: the offset checks of phase 001 hold only over an unbroken range,
    and the frozen landing has no column for a skipped record (plan 004 said "the kept records").
  - Bronze carries the decoded `RawMessage` envelope, by name, beside the offset key and lineage:
    Trino has no SQL function that decodes Avro, so silver could not read it out of the bytes.
  - The connector's `envelope.contract` names `bronze_trade`, not a separate `raw_message` contract as
    the frozen I-1 section says: the schema has no build kind for a contract with no lake table.
  - A paused Kafka product resumed after its position left the log fails loudly like any other run
    below the log start, never a silent jump to the log start (plan 004 said it "resumes at the log
    start"): a silent jump is the unrecorded hole ADR-022 exists to prevent.
  - Every DAG is created paused, whatever its status: a release's new Kafka product would otherwise
    read its whole retained backlog under the deploy that adds it. The operator unpauses after `make
    release-verify`; an existing DAG keeps its state.
  - The holds have one writer, `svc.operator`, whose password file only the host holds, not
    `svc.runs` as the breakdown proposed: `svc.runs`'s password is in every dbt-runner one-shot and
    the scheduler, so its holder could forge or end a hold (review A4).
  - The role order: a role may be `within` others; `delayed_reader` is within `full_reader`, so
    `silver_trade` offers `delayed_reader` over the security master, which offers `full_reader` only
    and has no event time to delay; `public_reader` is within none (review A6).
  - `silver_trade`'s `delayed_reader` masks `kafka_offset` and `received_at` as well as `conn_id` and
    `conn_msg_seq` (plan 004 named the last two): a row is delayed by its trade time, so every column
    that counts or dates deliveries would show the last 20 minutes' activity on old rows.
  - Each input port states `whenAbsent`: `fail` for a consumer built as a `table` model (zero rows
    would rebuild it empty), `empty` for `canonical-trades`' optional venue, which then shows
    `partial`.
  - A `kraken-trades` build degraded by `unresolved_rows_zero` starts one `kraken-instruments` run, by
    the product property `refresh` (`{product, rules}`), one hop, never waiting for it, at most once
    an hour: the venue's public API allows a few calls an hour.
  - A dbt output is compacted inside the wrapper after its tests, once it holds 12 delete files or 48
    small files beyond one per partition; a Kafka product's landing and bronze are compacted once a
    day in the product's own DAG with the Spark key, skipped while bronze's `audit` holds a batch.
  - `maxOffsetsPerPartition: 150000` and the ten-minute timeouts are engineering bounds, stated as
    such in the documents, until the first measured runs set them.

### Added

- The Kafka connector (`docker/lake/kafka.py`): plan from the landing's newest connector snapshot,
  land every record by one commit that requires `main` unmoved, stage bronze by offset past its
  through-offset, audit (`accounting`, `parses`, `keys_unique`) and publish; below the log start
  refused, an accept-data-loss run resuming at the log start with the loss in `k2.kafka-gaps`,
  cumulative. Proven on throwaway lakes by `scripts/verify/kafka-path.sh`, groups a, b and c (10, 5
  and 6 PASS, 0 FAIL on 2026-11-28).
- The public-API connector: the `public-api` fetch kind under the existing address guard, and its
  landing, audit and publish through the file connector.
- Five products: `market-capture/kraken-trades` (landing, `bronze_trade`, `silver_trade`, the held
  `silver_trade_unresolved`), `market-capture/kraken-instruments` (Kraken's `AssetPairs`, hourly, into
  `silver_listing`), `reference-data/security-master` (`asset`, type-2 `instrument` and
  `venue_symbol`, the claims and the held spellings, two hand-written seeds the owner reviews),
  `market-analytics/canonical-trades` (a union over its venue ports, Kraken the only one) and
  `market-analytics/candles` at 1m, 5m, 1h and 1d. `make test-dbt SELECTOR=candles` built all six in
  order with every test passing, on empty bronze.
- The operator hold: the platform's second table, `governance_build.run_records.holds`, append-only;
  `make hold PRODUCT= REASON=` and `make unhold` (`scripts/hold.py`); `resolve` refuses a held
  product's run; the principal `svc.operator`.
- Per-product alert rules compiled into each release (`compiled/prometheus/product-alerts.yml`):
  `ProductRunFailed_<dag>`, `ProductStale_<dag>`, `ProductRunSlow_<dag>`, with a promtool test file
  for `kraken_trades` (`platform/k2gen/tests/promtool/`).
- The wrapper reports a degraded build (a failed `warn` test), each input's `lagMinutes` and state,
  reads an absent optional input as zero rows per its port, and compacts after its tests; the one
  write it accepts on the tested snapshot is this run's own `replace` reading as many rows.
- `k2runs.state`: `complete`, `partial: <inputs>` or `degraded`, shown on the catalog page with the
  offset gaps an accept-data-loss run gave up.
- `maintain` for a Kafka product: whole-table offset continuity, expiry that keeps the newest
  connector snapshot, orphan cleanup with a 24-hour floor, and the compaction pass.
- k2gen checks: `connectors.*` (bronze shape, envelope, topic ownership, stack hosts, pagination,
  auth, url host), `refresh.*`, `access.role-within-invalid`, `access.input-undeclared`,
  `docs.empty-input-into-table`; `contracts/domains.yaml` lists each domain's topics.
- `make test-dbt SELECTOR=<name>` builds one product and the products its inputs name.
- `scripts/verify/dbt-patterns.sh` (type-2 from listings, a held table taken back, a `warn` test,
  compaction after the tests) and `scripts/verify/delete-files.sh` (each dbt output's delete files
  against a bound of 24, for the soak; not yet run).
- The principal `svc.partner-dashboard`, declared with no role, and the access rows for the new
  products and the holds table in `tests/access/expectations.yaml`.
- ADR-063, runbooks for onboarding a Kafka product and a public-API product, holding a product,
  accepting data loss and a blocked Kafka batch; architecture chapter 23, as target text.

From the exit branch, in no release yet:

- `make product-verify PRODUCT=<domain/name>` (`scripts/product_verify.py`): a Kafka product proved
  read-only from snapshot summaries, refs and run records, in a `tools` one-shot as `svc.catalog`:
  every landing commit's spans whole and abutting, bronze's staged plus skipped equal to each range,
  bronze level with the landing, each output's `audited` tag its newest run record's. Run on the live
  stack against rc.1: every check PASS.
- `make rebuild PRODUCT=<domain/name> [UNLOCK=1]` (`scripts/rebuild.py`) under a rebuild hold: the
  DAG paused and drained, a Kafka product's bronze replaced from its release DDL and restaged from its
  landing as one batch, then `k2-dbt build --full-refresh` (new); the hold and the pause undone only
  where it placed them. Proven on a throwaway lake (`scripts/verify/kafka-path.sh <release dir> d`, `8
  PASS, 0 FAIL`, 2026-11-28).
- `make restore` and `make restore-drill CONFIRM=<live release id>` (`scripts/restore.py`), generated
  from the live backup set: every DAG paused and drained, every product held, the catalog database
  replayed only when it is lost, restore tables registered or re-pointed, landings put back, rebuild
  tables not whole recreated empty, the drift check against the run records, then the products left
  for rebuild kept held in order. They write with a new restore storage key (get, put and list, no
  delete; `K2_RESTORE_S3_*`, `make engine-keys`). Proven on a throwaway lake
  (`scripts/verify/restore-path.sh <release dir>`, `19 PASS, 0 FAIL in 661 s`, the drill's restore
  32.0 s, 2026-11-28).
- `make parity-silver PRODUCT=market-capture/kraken-trades` and `make parity-ohlcv`, re-pinned on
  Kraken: DuckDB recomputes `silver_trade` from the landing's bytes, and every candle timeframe from
  canonical-trades, at the snapshots one build's run records name, and compares every column. DuckDB
  1.4.4 and its `httpfs`, `avro` and `iceberg` extensions are baked into the `tools` image. Proven on a
  throwaway lake (`scripts/verify/duckdb-landing.sh <release dir>`, `7 PASS, 0 FAIL in 546 s`,
  2026-11-28).
- Plan 004's six chaos scripts on throwaway lakes (`scripts/chaos/`): `kafka-connector-kill.sh`,
  `kafka-below-log-start.sh`, `unknown-symbol.sh`, `bronze-failed-then-repaired.sh`,
  `venue-test-fails.sh`, `pause-input.sh`, each with its recorded result in `scripts/chaos/README.md`
  (2026-11-28, each `0 FAIL`).
- Runbooks: rebuild a product, verify a Kafka product; the restore and the drill in the backup runbook's
  section 3; dbt labs 4 (`UNNEST WITH ORDINALITY` and window flags) and 5 (type-2 history from listings).

### Changed

- Deploy never unpauses a held product's DAG, names the DAGs a release adds and never pauses or
  unpauses them; the drift check reports a platform table a rolled-back release added as LEFT, not
  drift.
- `docs.terms-missing` holds a grant outside the owning team to terms on every product upstream, not
  only the product granted.
- The currency master's `currency` and the security master's `asset` offer `full_reader`, held by
  nobody (both products 1.1.0); SIX's terms for the ISO 4217 lists are not established, so no terms
  are recorded, and a grant outside the owning team on either product, or on one downstream, is refused.
- Principal kind `partner`, another organisation's service whose credential the platform never holds:
  `svc.partner-dashboard` is one; it holds only the reader roles its grants give, a grant to it always
  needs terms, the live access suite skips its rows by kind, and `make password TO_FILE=1` refuses it.
- A delayed reader never sees a delivery or build counter.
- From the exit branch: the `tools` one-shot is 1 CPU / 2G (was 0.25 CPU / 256M), for DuckDB, behind
  its profile (ADR-010's Outcome); `make chaos` says the lake faults run apart, each on a throwaway
  lake; `make parity-ohlcv` is no longer a SKIP.

### Fixed

Found by the restore drill on the live stack (rc.4), fixed in rc.6:

- `make rebuild` of a product whose own dbt output a restore had recreated empty was refused by the
  wrapper's reconcile (no tag against an audited record). Under `--full-refresh` such an output is now
  recorded as reconciled and built over; any other run and any other drift line is refused as before.
  A failed or killed rebuild of such an output leaves a state the next rebuild accepts; its reader
  view is dropped until the rebuild publishes. `restore-path.sh` now destroys and rebuilds the access
  canary's output (23 claims); a second `make restore` before the rebuilds no longer fails its drift
  check on the recreated output.

Found by `make parity-ohlcv` on the live stack (rc.3), fixed in rc.4:

- Candles `quote_volume` kept only six fractional digits of each price times quantity: Trino 484 types
  `decimal(30,12) * decimal(30,10)` as `decimal(38,6)`. The operands are now `decimal(20,12)` and
  `decimal(18,10)`, whose product is exact (`decimal(38,22)`); a price or quantity of more than eight
  integer digits fails the build rather than round. candles 1.0.1; `make rebuild
  PRODUCT=market-analytics/candles` rebuilt the live tables and the parity check is clean. The test
  trades of the throwaway proofs had too few digits to show it.
- canonical-trades is 1.0.1: its model and contract text changed after rc.1, and the release gate
  refused rc.2 for reusing 1.0.0 (`versions.version-reused`). rc.2 was never deployed.

Found by the phase's reviews before any release:

- A partition bronze never staged starts at the landing's first offset, never 0, so a first run on a
  trimmed topic no longer plans rows that were never there (D1).
- A Kafka batch killed before its audit or publish is restaged by the next run (D2); only a registry
  404 makes a schema id unresolvable, and `parses` compares what bronze staged (D3); two loads at once
  land a range once (D4).
- An input a model reads but does not declare is refused (A1); a topic belongs to one product of its
  owning domain (A2); terms are checked upstream (A3); the role order names declared roles with no
  cycle (A6).
- A grant to a partner over terms that say `redistribution: forbidden`, on the product or upstream, is refused (`docs.terms-forbid-redistribution`); the check read only whether terms were recorded.
- A Kraken trade frame `silver_trade` cannot type (not JSON, no data array, a field missing or not of
  its type) no longer fails every later build at a NOT NULL column: it is kept whole, with its reason
  and bytes, in the owner-only `silver_trade_rejected`, its warn rule `rejected_frames_zero` degrades
  the build and the rest publishes; and a quality rule's dbt test now carries the rule's name, so
  `warned` and `dq_test_results` say `unresolved_rows_zero`, not dbt's argument-made id.

Found on the exit branch, none of them yet in a release:

- A full refresh of `canonical-trades` numbered `load_seq` from 1 again, so candles' next build would
  never read a row at or below its stored watermark; it now numbers after the highest `load_seq` the
  table held, and candles' next build recomputes every window (D5).
- `make release-verify` took a throwaway lake's Spark container, a `docker run` of the image compose
  built, for the live `spark-iceberg` and failed while a throwaway ran; it now reads only the containers
  compose created.
- The compiled `tools` one-shot kept 0.25 CPU / 256M after compose's `tools` service moved to 1 CPU / 2G;
  the emitter now follows compose.
- The restore, before any live run, from the exit branch's review: the drill checks every refusal, says
  what it destroys and needs `CONFIRM` before any damage (R1); the catalog database counts as lost only
  on a definite answer from Postgres (R2); a product with a table registered, re-pointed or recreated,
  and every product downstream, stays held until `make rebuild` passes, upstream first (R3); every DAG is
  drained and a rebuild lock refuses (R4); only the DAGs the restore paused are unpaused, none after a
  catalog replay that then stopped (R5); a table is whole only with every manifest and data file of
  `main` and its tag (R6); the restore key reaches only the two phases that write (R7); the rebuild says
  bronze reads no row until its restage publishes (R8).

### Known and open

- Run on the live stack before the tag (rc.4 to rc.6, 2026-11-28 UTC): `make product-verify`, `make
  parity-silver`, `make parity-ohlcv`, `make hold` and `make unhold`, `make restore-drill` (which runs
  `make restore`), and `make rebuild` of every product the restore left. Not yet run on a stack: an
  accept-data-loss run through Airflow; a restore after the loss of the host.
- The 48-hour soak is not a gate of this tag: the owner moved it to the beta gate on 2026-11-29 (one
  formal soak there). The five DAGs have run on the live stack since 2026-11-28 with no failed run.
- After a restore, rebuild what it prints before any deploy: the drift check and the live access suite
  fail on a recreated table until its rebuild, and a deploy is rolled back at its verify step.
- A backup taken while DAGs run cannot feed the drill: pause and drain them first
  (`lake-backup-and-restore.md` section 3b).
- `make engine-keys` must run before the first deploy of a release with the restore key: its compose
  file refuses lake-init without `K2_RESTORE_S3_*`, and that deploy's lake-init makes the MinIO user.
  The drill checks only that the key is set, not that MinIO accepts it.
- A restore after the loss of the host is not proven: the restore uses the `LAKEKEEPER_ENCRYPTION_KEY`
  the running Lakekeeper already holds.
- `make rebuild` restages a Kafka product's whole landing in one Spark batch, unmeasured at live size,
  and bronze reads no row until that restage publishes; the landing is never expired, by the owner's
  decision, so it only grows. Nothing rebuilds a file product's bronze from its landing.
- `scripts/verify/kafka-path.sh` claims a11, a12 and b6 were added by the review fixes; merge `95e12a0`
  records groups a, b and c green after them, and no PASS line of that run is kept.
  `scripts/verify/dbt-patterns.sh`'s fixed and added claims are pending their rerun (its last run
  printed `10 PASS, 1 FAIL`).
- Kraken's terms of reuse are not recorded, so no grant on any phase 004 product: `svc.partner-dashboard`
  holds no role, and the delayed role on the new tables is unexercised until a grant.
- A product's `degraded` and `partial` states are not alertable in Prometheus (no series carries them);
  they show on the catalog page only. The catalog page does not show holds.
- The soak has not ended, so the chain's run times and the landing's growth on disk are not published.

## [3.0.0-alpha.5.1] - 2026-11-27

### Fixed

- A deploy that does not drain no longer fails beside a running product build: the drift check at
  verify read dbt's `<model>__dbt_tmp` relation as drift and the deploy rolled back
  (`scripts/chaos/deploy-mid-run.sh` on the live stack, `2 PASS, 2 FAIL`). The check is run again, for
  300 s at most, while every difference is such a relation; one that stays is still drift. The script
  then printed `4 PASS, 0 FAIL in 105 s`.
- `scripts/chaos/deploy-mid-run.sh` reads Airflow's JSON past its log lines and asks the `tasks`
  command group for a run's task states.

### Added

- The "landed" lines of phases 002 and 003 in their plan files.

## [3.0.0-alpha.5] - 2026-11-27

Phase 003 of the unified product platform plan, "serving and teaching": `k2-api` serves the product
catalog and the data products over REST, asking Trino as the caller, so REST and SQL give one answer; a
generated catalog site and the dbt docs are served beside it; the dbt labs teach the platform's dbt.

### Decided

- Owner's decision of 2026-11-27: a reader's API key is written by the operator to a mode-600 file under
  `${K2_SECRETS}/api/`, never shown, and only its sha256 is kept in `keys.json`.
- Defaults taken in the build, each with its reason (departures from the plan's text):
  - `k2-api` is in the default service set: the phase's exit has every part report its release, and a
    deploy moves only the default set (17.30 CPU / 29.375 GiB at the bootstrap peak,
    `python3 scripts/check-budget.py`).
  - The data route orders rows by the table's declared key, so a REST page and the same SQL compare row
    for row, and phase 007's cursor has an order.
  - API keys come from `${K2_SECRETS}/api/keys.json`; the release holds only the principals `k2-api` may
    act as (`compiled/api/principals.json`), never a key map.
  - `k2-api` reads each output's tested snapshot from the base's `$refs` through Trino as `svc.api`, never
    the run records or Lakekeeper, so it never joins the catalog's network.
  - The catalog site is generated in `tools` as `svc.catalog` and served from a volume, so `k2-api` keeps
    one Trino identity; it and the dbt docs are regenerated after each deploy and rollback and daily.

### Added

- `k2-api` (`services/k2-api/`, `127.0.0.1:8095`): `/healthz`, `/v1/openapi.json` (the frozen OpenAPI 3.1
  document), `/v1/release`, `/v1/products`, one product's catalog document with the caller's access, its
  ODCS contracts, and `/v1/data/{domain}/{product}/{table}` with `fields`, `limit` and equality filters,
  read through the reader view as the caller (401 without a key, 403 when Trino denies); `make test-api`
  and `scripts/verify/api-schema.sh`.
- The catalog site's first version (`platform/catalog-site/k2site.py`): a static page per product and an
  index, at `/catalog/`; the dbt docs at `/dbt-docs/` (`k2-dbt docs`, which opens no connection);
  `make site`, `make site-install` (a daily timer) and `scripts/verify/catalog-site.sh`.
- The access suite's read and denial rows also run through `k2-api` for a principal with a key, and the
  REST answer must equal the SQL one.
- dbt labs 1 to 3 (`docs/development/dbt-labs/`), the owner's guide to reviewing dbt work
  (`docs/development/reviewing-dbt-work.md`) and a pull request template.

### Changed

- `release-verify` asks `k2-api` which release it serves; deploy writes both sites after every deploy and
  rollback, and a site failure never fails a deploy.
- Architecture chapter 22 describes `k2-api`, its keys and the catalog site.

### Security

- `k2-api` decides no access: it logs in as `svc.api`, which may become only the declared `p.*`
  principals, and every rule is Trino's. It never writes, accepts SQL, reads storage or Lakekeeper, or
  keeps a row; it sits on `k2-net` only, with a read-only root and no capability.
- A caller the rules deny learns whether an output is published: Trino analyses a view before it checks
  permission, so a never-published output answers 404 rather than 403.

## [3.0.0-alpha.4] - 2026-11-27

Phase 002 of the unified product platform plan, "the run spine, through ECB FX": the first product
pipelines run from a release. A publisher's file is fetched under a host allow-list, landed verbatim,
published to bronze only after its audit, built to silver and gold by dbt, and shown to readers only
once its tests passed. Each engine holds its own storage key.

### Decided

- dbt builds each product's silver and gold on Trino through one wrapper that publishes only tested data
  (ADR-062), superseding ADR-035's Spark and dbt boundary.
- Each engine holds its own storage key, and the catalog's remote signing is off on every warehouse
  (ADR-054), finished from the draft of #227.
- Owner's decisions of 2026-11-27: the parsers' tests use synthetic files in the publishers' formats,
  never the published files; a storage key per engine, generated by `make engine-keys`; the ECB
  product's reader `p.analyst-a` is granted gold only, after the ECB's terms page was read (free use,
  the ECB cited as the source, modifications stated; the rates are "for information purposes only");
  the scratch bucket of phase 000 is dropped (#254). Rotating the MinIO root password stays the owner's.
- Defaults taken in the build, each with its reason (departures from the plan's text):
  - No `governance/run-records` product document: the namespace is reserved in k2gen and the table has
    one DDL, so a document would be a second definition.
  - Maintenance has its own key, held in the Spark container where it runs, not in the scheduler, which
    holds no storage key.
  - Parser audits run in the fetch container beside the parser and reach Spark through `audits.json`:
    they are product code, kept away from every storage key.
  - dbt's target and logs live under the container's `/tmp`, its only writable path, not the spool,
    which is fetch's.
  - `build` runs when nothing upstream failed (`none_failed`): an unchanged file skips load, audit and
    publish, and a build fixed by a deploy, or an input that moved, still builds.
  - One `dbt build` with unit tests inside it, not unit tests first: the split fails on a product's
    first run. A rollback across a column change restores by create-or-replace, since a rollback
    restores rows and not schema.
  - The backup uses a read-only backup key, not the root pair.
  - fetch runs on its own egress-only network, `k2-egress`, with a spool mount per DAG: a parser is
    product code and must reach no service of the stack and no other product's files.
  - Landings expire after 14 days per product, built in this phase, which builds the landings, rather
    than the Kraken phase.
  - The drain waits at most 300 s; `make rollback` does not drain.
  - Notebooks through Trino move to phase 004, where `notebooks/` returns.
  - The plan's consumer check `docker exec k2-trino trino --execute "ALTER TABLE ... EXECUTE optimize"`
    names no password, so it is a statement row of the access suite for `p.analyst-a`, over TLS.

### Added

- The fetch container (`docker/fetch/`) and the `https-file` connector: declared hosts only, every
  resolved address public, the socket pinned to the checked address with TLS verified, redirects followed
  by hand over `https` to declared hosts at most five times, a 64 MiB cap and a 300 s deadline;
  `make test-connectors`, with no network.
- The Spark connector (`docker/lake/connector.py`): the spooled sha256 re-checked, a conditional write to
  the landing, rows onto bronze's `audit` branch, the audit, and a fast-forward of `main`; `expire` of a
  failed build's snapshots by id; a daily `maintain` that expires snapshots by retention and landings
  after 14 days.
- One DAG per product, built from the release by `docker/airflow/dags/factory.py`, pinned to one release
  per run; the one-shot operator `docker/airflow/dags/oneshot.py`.
- The dbt wrapper `k2-dbt` and its image `docker/dbt-runner/`; `k2_input` pins each input at its tested
  snapshot; the `k2_results` hook records every test.
- Run records, written by `platform/runs/k2runs.py`.
- Four products: `reference-data.currency-master` (the ISO 4217 list), `reference-data.calendars`
  (TARGET closing days from a seed), `fx-reference.ecb-fx-rates` (the ECB's 90-day reference rates to
  bronze, silver and gold) and `governance.quality-results`.
- A MinIO user and policy per engine (`docker/lake/minio/policies/`) and `make engine-keys`.
- `make backup` copies the live release's backup set, compiled from the contracts; `make backup-verify`.
- The access suite's storage-key rows, a new row shape; fence rows for fetch and for MinIO from the host.
- `scripts/verify/storage-keys.sh`, `oneshot-slots.sh` and `dbt-wrapper.sh`, each on a throwaway stack;
  a fast deploy rehearsal (`FAST=1`), which `make spine-e2e` runs unless `FULL=1`.

### Changed

- A release carries its run code under `platform/`; Airflow, Spark and Prometheus read their DAGs,
  scripts and alert rules from the release, and a run pins its release once.
- Deploy drains the DAGs it affects, runs `lake-init` from the release, creates missing networks, names
  every missing secret file in preflight, and removes a service the target puts behind a profile.
- The `fetch` and `dbt-runner` stubs are real images, under the same limits.
- `fx-reference.ecb-fx-rates` 1.1.1 stops a run at 10 minutes (`timeoutMinutes`), factor 5 on its
  largest measured run; the run times, with their commands, in `docs/benchmarks/2026-11-27-ecb-fx-run-times.md`.
- `make test` and CI run the connector, run-records, catalog site and wrapper tests; CI builds the Spark
  image its throwaway lakes need.

### Fixed

- Deploy's `views-narrow` skips a view the release it moves from does not declare, so a release that adds
  a product no longer fails there; the plan lists such views as `views new in this release`.
- A rollback across a release that added a product exits 1, not 3: the drift check reports what a release
  deployed or attempted since the live one created as `LEFT` lines (`--left-by`, `K2_DRIFT_LEFT_BY`),
  not `DRIFT`.
- `make lake-init [RECREATE="<service> ..."]` reruns `lake-init` from the live release, for use after
  `make engine-keys ROTATE=<engine>`.
- fetch stops reading at a response that has closed its connection: on a server that closes after the
  body, the next read set a timeout on the closed socket and the fetch exited 1 with `OSError: [Errno 9]
  Bad file descriptor`; a body short of its `Content-Length` now fails the task.
- `maintain` skips a dbt output not built yet, names it in its result's `notBuilt` and exits 0, instead
  of exiting 1 before a product's first good build; a missing bronze, checks or landing table still fails.
- The dbt wrapper's publish guard knows every statement of its build by a fresh Trino client tag per run,
  so a table that builds empty, whose `main` is the `CREATE OR REPLACE`'s snapshot that dbt never
  reports, publishes; an earlier run's leftover query and any write without this run's tag are still
  refused.
- The catalog fence admits the platform's own one-shots on `k2-catalog` (labels `com.k2.oneshot` and
  `com.k2.project`, the name `k2-<kind>-<dagId>-<try>`, the image the live release gives the kind),
  where a running dbt build failed `release-verify` before; any other container still fails it.
- `make backup` reads a gzip-compressed Iceberg metadata file (`<v>.gz.metadata.json`), which failed the
  first backup of real tables.

### Removed

- MinIO's host ports, 9000 and 9001, and with them the MinIO console screenshot.

### Security

- Every warehouse has remote signing and STS off, so each engine's own key is the one MinIO checks;
  Trino no longer holds the root pair. The root pair stays with MinIO, `lake-init`, Lakekeeper's stored
  warehouse credential and `make drop`.
- From the host, the lake's objects are reached only through Trino: neither MinIO nor Lakekeeper
  publishes a port.
- fetch, where product parsers run, is alone on `k2-egress` and holds no key or secret; the scheduler
  starts each one-shot only with what its kind may have, never its own variables or other secret files.
- Known and deferred: test results are written by the builder, so quality results are self-attested;
  the Spark container holds the maintenance key beside its own; a parser can reach the internet beyond
  its allow-list.

### Known and open
- The connector's publish reads the `audit` branch's head, then fast-forwards `main` in a second call
  with no compare-and-set between them, so a write to `audit` in between would be published unaudited
  (`docker/lake/connector.py`, `publish`).
- `lake-init` prints Lakekeeper's whole error body when a call fails, and nothing checks that body for
  the warehouse's stored credential (`docker/lake/init-lake.sh`, `post`).
- k2-api allows inline script on `/dbt-docs/`, where model descriptions render, and no test covers a
  description that carries script (`services/k2-api/k2api/app.py`, `DBT_DOCS_CSP`).
- k2-api caches the key file by its inode, modification time and size, so a rewrite that keeps all
  three is not read until it restarts (`services/k2-api/k2api/keys.py`).

## [3.0.0-alpha.3.2] - 2026-11-27

Since `3.0.0-alpha.3.1` (`31e7ba4e`): one fix (#252).

### Fixed

- The MinIO mirror is pinned by digest alone, `<repo>@sha256:<digest>`, the form every other digest pin in the
  stack and the release manifest's schema take. A reference with both a tag and a digest is not a form that
  schema takes, so `make release` refused `v3.0.0-alpha.3.1` on the live host before any change.

## [3.0.0-alpha.3.1] - 2026-11-27

Since `3.0.0-alpha.3` (`a66c6ef1`): one fix (#251).

### Fixed

- `make release` refused `v3.0.0-alpha.3` on the live host: the mirror's pin was `<repo>:<tag>@sha256:<digest>`, and
  the repository name was cut at the last colon before the digest was removed, so no recorded digest matched. The
  digest comes off first. Nothing on the stack had changed.

## [3.0.0-alpha.3] - 2026-11-27

Phase 001 of the unified product platform plan, "the release and rules spine": the platform runs only sealed releases compiled from documents, and Trino
decides who sees what by rules compiled from them, behind passwords over TLS. No product
pipeline runs yet; the run spine (phase 002) brings the first.

### Decided

- Readers see a dbt output only through a generated view over its tested tag, owned by a
  publishing identity, its policies as Trino rules on the view's name (ADR-061); the view
  guards on its base's refs, so a forged base serves nothing. ADR-056's rule against
  definer views is narrowed to that one shape.
- Access rules are compiled per release and deny by default, over a read-only reader catalog
  and a build catalog per domain; the catalog service moves onto a network of its own
  (ADR-059, superseding ADR-044's one writer per domain).
- Every Trino login is a password over HTTPS under a local certificate authority (ADR-060).
- Releases are deployed by moving a pointer per service and rolled back by the same steps
  (ADR-058).
- Products are defined once in ODPS and ODCS documents (ADR-055, superseding ADR-032's
  descriptor format in part) and connectors land verbatim before bronze is published
  (ADR-036, revised).
- Owner's rulings of 2026-11-27: Airflow, Spark and Prometheus mount the releases root now and
  read their DAGs, scripts and rules through a pointer from phase 002; Trino keeps the MinIO
  root pair until phase 002's scoped keys; the compose project keeps its live name, given to
  deploy by `K2_COMPOSE_PROJECT`; folding the review's extra rows into the main rules suite
  waits for the hardening sprint; a fresh install of the release-shaped stack on an empty
  host is not yet proven.
- The decisions taken under the owner's delegation, and the owner's two rulings on FX content
  and landing retention, are listed in `docs/research/2026-11-26-decisions-addendum.md`.

### Added

- `k2gen release`: compiles a tag's documents into a sealed, read-only release named by the
  hash of its files and images, after the document, version, access and SQL checks pass;
  `k2gen diff` prints what deploying it would need.
- Emitters for Trino's configuration, rules and identity, the lake's DDL and reader views,
  the per-product pipelines, the dbt project and the catalog JSON.
- The first two products: an access canary that exercises every policy on the live stack,
  and the paused ClickHouse hot tier as a serving-only product.
- Principals and roles declared in `contracts/access/`; `make password`, `make api-key`,
  `make principal-remove` and `make principals-status`, with every secret generated under
  `${K2_SECRETS}` and never committed.
- `make tls-init`, `make tls-rotate` and `make tls-status` for the local CA and Trino's
  certificate.
- `make release`, `make deploy`, `make release-verify`, `make rollback`, `make release-status`,
  `make release-diff` and `make deploy-rehearsal`.
- The hand-written access suite (`tests/access/`, `make access-verify`, `make test-access`),
  the tested-data marker check and the catalog drift check.
- Alertmanager, delivering every alert to one Slack channel through a webhook kept as a local
  secret.
- `make spine-e2e`, the release and rules spine end to end from a scratch clone, run at merge
  points; `make catalog-fence`, which checks on the running stack that the catalog publishes
  no port, sits on its own network and shares it only with the listed services, and which
  every `release-verify` runs.
- CI compiles every pull request: `k2gen check`, a trial release and `k2gen diff` against the
  newest tag in the job summary, the emitted dbt trees, the rules suite and the access suite
  on a throwaway lake, and a test that holds the compose file to the catalog's allow-list.
- Architecture chapters 21 (releases and deploy) and 22 (access and identity); runbooks to
  deploy, roll back, verify access, manage TLS and passwords, and create or rotate a principal.

### Changed

- The stack runs from releases: services read their configuration through pointers under
  `${K2_RELEASES}`, not from the git checkout.
- Trino listens only on HTTPS and its Web UI is off; every client connects by name, verifies
  the local CA and logs in with its own password.

- The live stack was cut over to releases on 2026-11-27 (`docs/runbooks/first-cutover-to-releases.md`):
  the captures, Redpanda, MinIO and Postgres were not restarted.
- Generated files left git: `make generate`, `make new-product`, the old generator and
  validator, `docs/products/`, `docker/lake/generated/` and `docker/trino/etc/` are removed. A
  release is the only generated output.
- `lake-init` creates the warehouses of the release's storage plan.
- A deploy dumps a database before a one-shot migrates it, refuses when the image a rollback
  would need is gone, and rolls back with Trino down.

### Fixed

- A capture whose connect never returns is abandoned after a bound and retried, and a capture
  that delivers nothing for ten minutes exits to be restarted: on 2026-11-26 the Coinbase
  capture sat in its connect for 80 minutes with nothing logged.

- `scripts/principal-secret.py` no longer fails when two runs create the secrets directory at
  once.

### Security

- No credential, and no hash of one, is in git, a document or a release; a deploy record
  names each secret file the deploy used by presence, mode and size, never by content or
  digest.
- Readers cannot reach a dbt output's untested rows, its base table, its metadata tables or
  time travel; the catalog service has no host port and is reachable only from the
  platform's own services. Delay and row-scope policies suit trusted readers only: a delayed
  or scoped reader can infer value ranges of hidden rows (ADR-061, Outcome).
- The Docker socket is inside the catalog's trust boundary: the Airflow scheduler and cAdvisor
  hold it, and a network fence does not stop a service that can start containers (ADR-059,
  Outcome of 2026-11-27).
- The pinned MinIO image is no longer published by its vendor; the stack runs an unmodified
  mirror, `ghcr.io/rjdscott/minio`, pinned by digest (NOTICE). Replacing MinIO is a decision
  for the hardening sprint.

## [3.0.0-alpha.2] - 2026-11-26

Phase 000 of the unified product platform plan, "clear the ground": the old pipeline is
retired so the new platform is built once, on an empty lake. From this version until the
Kraken phase lands, no live crypto data reaches the lake; the captures keep writing to
Redpanda.

### Decided

- K2 will be rebuilt as a domain-agnostic data product platform: products defined once in
  contracts, one ingestion framework with connectors, dbt for silver and gold, one catalog,
  one enforcement point for SQL and REST (ADR-056, #245). The plan to the demo tag and to
  release (#246) supersedes phases P4 to P7 of the earlier plan; the target is drawn in
  architecture chapter 20 (#247) and the reasoning is kept in the research note (#244).
  Nothing in the running system changes with these documents.

- The ClickHouse hot tier is paused while the platform is built (ADR-057).
- ADR-048 and ADR-049, never built, are superseded by ADR-056.

### Added

- `make drop`: copies a lake table, namespace or bucket to the host, compares object count
  and bytes, and only then drops it; it refuses a bucket under object lock before copying
  (runbook `drop-and-rebuild.md`).
- Runbooks: pause and resume a serving product; upgrade a pinned component; drop and rebuild.
- The measured experiments the release spine depends on, as runnable scripts under
  `scripts/spikes/`, with their findings (`docs/research/2026-11-26-release-spine-spikes.md`)
  and the cost of one product run (`docs/benchmarks/2026-11-26-product-run-cost.md`).

### Changed

- Order-book capture is paused on every venue while the platform is built; trades are
  unaffected and the nine order-book tables keep their history (#232; ADR-050).

- The Spark image is built on the official Apache Spark 3.5.9 image, pinned by digest, and
  runs as a non-root user; the old base carried a Python and an OpenSSL past their end of
  life. Between jobs the container runs only the Spark History Server, on port 18080.
- ClickHouse starts only under the compose profile `hot-gold`; its volumes are kept.
- `make health` fails, where it used to warn, when a venue's capture is unhealthy or
  delivers nothing to Redpanda for two minutes.
- The declared budget at the bootstrap peak is 16.70 CPU / 28.688 GiB over 21 services
  (was 21.30 CPU / 37.812 GiB over 24).
- Gates that read the old tables print a SKIP line naming the phase that restores them:
  `lake-verify`, `parity-ohlcv`, `parity-bars`, `test-notebooks`, the lake chaos faults, the
  lake step of `make health`, the table copy of `make backup`, the dbt build of `make test-dbt`.

### Removed

- The v3 lake ingest: its Spark stages, the DAGs `lake_ingest`, `lake_maintenance`,
  `lake_rebuild` and `dbt_marts`, the dbt marts, the thirteen old-format product contracts,
  the notebooks, the lake exporter and its alerts and dashboard, and the services `lake-ddl`
  and `lake-metrics`. All of it is archived, unchanged, in `legacy/v3-lake-ingest/`, with a
  README that records the retirement.
- The data of the old pipeline: the `raw`, `bronze`, `silver`, `gold` and `audit` namespaces,
  the marts and the scratch namespaces, each dropped after a verified copy on the host. One
  scratch bucket under object lock is dropped when its lock expires.
- ClickHouse's alerts, scrape job, dashboard, chaos scripts and screenshots.

### Fixed

- Spark no longer shows the storage key in its job and history pages or keeps it in its event
  logs: the redaction pattern now covers the key names the lake catalog uses.
- A disk alert exists again: `DockerDiskUsageHigh` and `DockerDiskUsageCritical` read the
  volumes' disk from Redpanda, replacing the two rules that retired with the lake exporter.
- `make test` and `make gates` no longer rebuild the image tag the running Airflow services
  start from.
- Spark event logs are compressed and deleted after two days; they grew without bound in
  the Spark container.
- The ingest no longer fails when a batch holds no frame for a venue, which a paused
  order book produces on every run.

## [3.0.0-alpha.1] - 2026-11-26

First numbered version. It covers the work of phases P0 to P3 of the plan above, on top of the
v3 lake-first stack (tag `v3-phase-e`).

### Added

- Product descriptors and ODCS contracts for every lake table, with `k2gen validate`,
  `make generate` and a CI drift job (#183, #184; ADR-032, ADR-033).
- Airflow 3 runs the lake schedules, with the lake DAGs cut over from Prefect
  (#189, #195; ADR-034).
- Trino 484 over the lake through a read-only catalog, and one mart warehouse per data
  domain (#200; ADR-035, ADR-044).
- A dbt project and its first mart, `market_analytics.candles.ohlcv_1m`, with a
  `dbt_marts` DAG, delayed and scorecard marts, and mart maintenance (#201, #202).
- A governance domain, and one view of quality results across domains (#204; ADR-046).
- A batch audit: the ingest checks each batch after publishing it and never blocks the
  commit (#206; ADR-047).
- A nightly check that every live table matches its contract (#224).
- A nightly copy of the irreplaceable tables and the catalog database (#231).
- A per-venue order-book capture switch, all venues on (#230; ADR-050).
- cAdvisor, resource dashboards and reproducible screenshots (#194), and five guided
  lakehouse labs (#211).

### Changed

- The parity gate skips only a listed, recorded loss window, and a pin that cannot be
  resolved fails (#220, #226).
- Resource ceiling is 25 CPU / 48 GiB at the bootstrap peak, checked in CI
  (#180, #200; ADR-045).
- Readers resolve the snapshot `main` points at (#214).
- Branch protection on `main` requires CI to pass before merge.

### Fixed

- The ingest exits 75 when the writer lock is held, and one row per Binance book second
  survives across ingest runs (#181, #188).
- Ingest driver heap and offset cap raised for the bars recompute, with an alert on a
  sustained backlog (#203, #205).
- Guardrail gates that passed while violating what they guard (#228).
- A skipped dbt unit test is recorded on its model (#212).

### Removed

- The Prefect scheduler: its two services and the `legacy` compose profile are gone, and
  its code is archived in `legacy/prefect/` (#235; ADR-034 Outcome). There is no
  rollback to it in the compose file.

### Security

- Every published port binds to loopback, with a startup guard and a CI gate (#218).
- Every container log is capped (#229).
- Security bumps for the capture crates, notebooks and legacy v1 (#168, #177).

### Known limitations

- The restore from backup has not been drilled; a drill is planned for the hardening
  sprint (`docs/runbooks/lake-backup-and-restore.md`).
- The candle parity pin carries one recorded gap, a host out-of-memory kill, listed in
  `tests/parity/README.md` (ADR-029 Outcome).
- ADR-048 (the gold step reads only touched data and writes bars once) is Accepted and
  not built; ADR-049 (event bars extended, not recomputed) is Proposed.
- The plan's later phases (P4 to P7) are not done, so the contracts, marts and gates
  may still change.

[Unreleased]: https://github.com/rjdscott/k2-market-data-platform/compare/v3.0.0-beta.4...HEAD
[3.0.0-beta.4]: https://github.com/rjdscott/k2-market-data-platform/compare/v3.0.0-beta.3...v3.0.0-beta.4
[3.0.0-beta.3]: https://github.com/rjdscott/k2-market-data-platform/compare/v3.0.0-beta.2...v3.0.0-beta.3
[3.0.0-beta.2]: https://github.com/rjdscott/k2-market-data-platform/compare/v3.0.0-beta.1...v3.0.0-beta.2
[3.0.0-beta.1]: https://github.com/rjdscott/k2-market-data-platform/compare/v3.0.0-alpha.8...v3.0.0-beta.1
[3.0.0-alpha.8]: https://github.com/rjdscott/k2-market-data-platform/compare/v3.0.0-alpha.7...v3.0.0-alpha.8
[3.0.0-alpha.7]: https://github.com/rjdscott/k2-market-data-platform/compare/v3.0.0-alpha.6...v3.0.0-alpha.7
[3.0.0-alpha.6]: https://github.com/rjdscott/k2-market-data-platform/compare/v3.0.0-alpha.5.1...v3.0.0-alpha.6
[3.0.0-alpha.5.1]: https://github.com/rjdscott/k2-market-data-platform/compare/v3.0.0-alpha.5...v3.0.0-alpha.5.1
[3.0.0-alpha.5]: https://github.com/rjdscott/k2-market-data-platform/compare/v3.0.0-alpha.4...v3.0.0-alpha.5
[3.0.0-alpha.4]: https://github.com/rjdscott/k2-market-data-platform/compare/v3.0.0-alpha.3...v3.0.0-alpha.4
[3.0.0-alpha.3.2]: https://github.com/rjdscott/k2-market-data-platform/compare/v3.0.0-alpha.3.1...v3.0.0-alpha.3.2
[3.0.0-alpha.3.1]: https://github.com/rjdscott/k2-market-data-platform/compare/v3.0.0-alpha.3...v3.0.0-alpha.3.1
[3.0.0-alpha.3]: https://github.com/rjdscott/k2-market-data-platform/compare/v3.0.0-alpha.2...v3.0.0-alpha.3
[3.0.0-alpha.2]: https://github.com/rjdscott/k2-market-data-platform/compare/v3.0.0-alpha.1...v3.0.0-alpha.2
[3.0.0-alpha.1]: https://github.com/rjdscott/k2-market-data-platform/releases/tag/v3.0.0-alpha.1
