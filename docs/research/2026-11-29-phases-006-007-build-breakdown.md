# Phases 006 and 007: the build breakdown

**Question:** what exactly is built in phase 006 (catalog, metadata, lineage and usage) and phase 007 (REST
complete, demo readiness and the tag), in what order, in steps of 15 to 30 minutes, each with its files, its
kind (no container, one container slot, or the live stack), its proving command and whether it touches the data
path the 48-hour soak covers; and when can `v3.0.0-beta.1` be tagged?
**Status:** the version the build follows. Written 2026-11-29 at `b3d386d`, revised 2026-11-30 before it was
published, against an independent adversarial review of `b3d386d` and the owner's final decisions (below).
Checked against the tree at `2381fc4` (branch `phase/005-enriched-product`, merged into this one: the restore
history fix and `make restore-prune`), live as `v3.0.0-alpha.7-rc.2`, `v3.0.0-alpha.7` not yet tagged. Where it
differs from an earlier document, these win, later over earlier: the plan files
[`006-catalog-metadata-lineage-usage.md`](../plans/2026-11-26-unified-product-platform/006-catalog-metadata-lineage-usage.md)
and [`007-rest-complete-and-demo-tag.md`](../plans/2026-11-26-unified-product-platform/007-rest-complete-and-demo-tag.md)
(their full text in scope); [`DECISIONS-FINAL.md`](./2026-11-26-unified-platform-architecture/DECISIONS-FINAL.md)
and the [decisions addendum](./2026-11-26-decisions-addendum.md); the owner's decisions table below; ADR-056 and
ADR-058 to ADR-063 with their Outcomes; the frozen interfaces
[`phase-001-interfaces.md`](../development/phase-001-interfaces.md) and `contracts/schema/`. Its shape is the
[phases 004 and 005 breakdown](./2026-11-28-phases-004-005-build-breakdown.md); its step ids are its own.

## For the owner, first

**The first parallel wave: startable now, no container, no dependency on an unbuilt step.** Every file is
owned by one row; the interface rows append dated sections to one file, each on its own branch, merged in id
order (two appended sections never overlap). Every B1 row below depends only on text this document fixes.

| Step | Builds | Files owned | Proof, expected line |
|---|---|---|---|
| I-1 | The data path as code: the table of "Data path" (a), SAME and serving, soak-diff's lines and exits, what restarts the 12 hours | `docs/development/phase-001-interfaces.md` (a dated section) | `$DOCGATES` pass |
| I-2 | Usage (D5): the topic, the fields kept and dropped, bronze and silver, what counts as a query, the 90 days, the readers | same file, its own section | `$DOCGATES` pass |
| I-3 | The Kafka JSON payload | same file, its own section | `$DOCGATES` pass |
| I-4 | Lineage: the catalog document's additions, the route, the OpenLineage path | its section; `contracts/schema/catalog-product.schema.json`; `services/k2-api/openapi.yaml` (the route) | `make test-k2gen && $PYTEST tests/test_frozen_interfaces.py -q` exit 0 |
| I-8 | The demo, the reset (R4: the second product), the baseline record | its section | `$DOCGATES` pass |
| I-9 | The day slots, data side | its section | `$DOCGATES` pass |
| I-10 | The paged public API | its section | `$DOCGATES` pass |
| B1-U1 | The two governance topics in `init.sh`, listed by the governance domain, a test that every listed topic is created | `docker/redpanda/init.sh`, `contracts/domains.yaml`, `tests/test_topics.py` (new) | `$PYTEST tests/test_topics.py -q` passes |
| B1-L1 | The Airflow image with the OpenLineage provider under the constraints file; base image and uv pinned by digest | `docker/airflow/Dockerfile` | written now; `make test-airflow` exits 0 in the slot queue (row 3) |
| B1-L5 | `openlineage-dbt` in dbt's lock beside dbt-core 1.12.7 | `dbt/pyproject.toml`, `dbt/uv.lock` | `make test-dbt-tree` exits 0 |
| B1-L10 | OpenLineage's 2-0-2 schema vendored, a test over hand-written events | `contracts/schema/openlineage-2-0-2.json` (new), `tests/test_openlineage_schema.py` (new) | `$PYTEST tests/test_openlineage_schema.py -q` passes |
| B1-A5 | `make access-verify` with no argument: the live release, every row, on a throwaway | `mk/access.mk` | `make -n access-verify` shows a throwaway run of `pointers/trino` |
| B1-T1a | `soak_diff.py`: every release path classified by "Data path" (a), unclassified fails | `scripts/verify/soak_diff.py` (new), `tests/test_soak_diff.py` (new) | `$PYTEST tests/test_soak_diff.py -q` passes |
| B1-T2 | `soak-measure.sh`, the daily measurement | `scripts/verify/soak-measure.sh` (new) | `bash -n scripts/verify/soak-measure.sh` exits 0 |
| B1-T3 | `chain_times.py`: p50 and p90 with n per step, clean and overlapped | `scripts/verify/chain_times.py` (new), `tests/test_chain_times.py` (new) | `$PYTEST tests/test_chain_times.py -q` passes |
| B1-T5a | Rehearsal section 7c: a fixture product of a new domain deployed (the merge path) | `scripts/verify/deploy_rehearsal.py` | `python3 -m py_compile scripts/verify/deploy_rehearsal.py` exits 0 |

Also startable now, outside B1 and not data path: W2-8 (`retention.sh`, `scripts/lib/retention_probe.py`), W4-7e
(`scripts/drop.sh`, `tests/test_drop.py`), and W0-5a (the World Bank's terms page, once you approve the call). The second wave
(B1-U2, J1, J2, L2, P2, S1 and the rest) starts as each interface merges.

**Decided on 2026-11-30, recorded below (R1 to R4); no plan line still needs your answer.** The plan lines these
change, and how:

| # | Plan line | As built | Why |
|---|---|---|---|
| R1 | 006: OpenLineage events "into the same governance topic" as usage | two topics, two products: `k2.governance.query-usage` landed by `governance.query-usage`, `k2.governance.openlineage` by `governance.lineage-events` | a topic is read by exactly one product (`connectors.topic-claimed-twice`, `phase-001-interfaces.md:665-667`) |
| R2 | 007: rotation "replaces the stored hash in a pull request; the old key stops at the deploy that carries it" | `make api-key PRINCIPAL=<id> ROTATE=1`, an operator command, effective at k2-api's next read of its key file; `key-rotation.sh` states and proves a bound of 10 s from the command's exit to the old key refused and the new accepted; every issue, rotation, revocation and removal appended to `<releases root>/key-log.jsonl` (principal, kind, action, operator, time; never a key, password or hash) | no hash in git (`decisions-addendum.md:29`); k2-api stats `keys.json` on every authenticated request and rereads it on any change (`services/k2-api/k2api/keys.py:27-49`), so only the file share's lag delays it |
| R3 | 007: `docker exec k2-trino trino --execute "SHOW CATALOGS"  # the onboarding domain's catalogs absent after the reset` | the reset's check is `make release-verify`'s existing catalog comparison: its drift check names no namespace, table or view of the removed product, neither as DRIFT nor as LEFT. `SHOW CATALOGS` is printed as `svc.catalog` over TLS, a read-only identity that already sees every reader catalog (`model.REFS_READERS`, `platform/k2gen/k2gen/emit/trino_rules.py:309-315`): no rule change | the in-container CLI names no login and Trino has no HTTP port (`emit/trino_etc.py:54-58`); under R4 the onboarded domain stays, so its catalogs are present after a reset by design |
| R4 | 007: the reset reverts the onboarding, or the product is onboarded once at the tag | `macro-economy.world-gdp` is merged once, for real, after the soak, and stays: `v3.0.0-beta.1` contains it and plan 007's `curl` of its page passes on the tag. Each showing after it onboards `macro-economy.world-population` from the same source: its pull request opened and its checks shown, its head tagged as a release candidate and deployed, never merged; `make demo-reset` drops it and redeploys the baseline | no merge and revert, no lifecycle check bypassed: a deploy back to an older release is a supported deploy (`scripts/deploy.py:307-324`), refused while the newer one's storage is held (`:908-929`, `:957-959`), so the reset drops first |

**One option, yours to take or leave (not taken):** the 12 hours on the final build now run after the real
onboarding (D10's words: on the final beta build), which adds about 12 hours to the tail. Counting instead the
12 hours on the pre-onboarding build of W4-13, with `v3.0.0-beta.1` differing from it by `world-gdp` alone,
would save about 9.5 hours and replace D10's line.

**Contingent questions**, asked only if a wave 0 proof fails or measures over the line it names:

- C1, if W0-1 shows Trino's listener cannot drop a nested field (the query text sits in `metadata.query`):
  the drop moves to the landing (`kafka.py` keeps I-2's fields only), so the query text would sit in
  Redpanda for the topic's 48 hours, never in the lake. D5 says "dropped at the listener"; this weakens it.
- C2, if W0-3b shows `dbt-ol`'s command cannot run beside dbt-core 1.12.7 under the dbt-runner image's lock
  pins (`docker/dbt-runner/Dockerfile`, its k2gen pin assertion): the wrapper calls the same package's artifact
  processor in-process after a plain `dbt build`. Same events, same package, not its command line.
- C3, if W0-1 or W0-3 measures the usage or lineage landing over 2 GiB a month: a retention for that landing,
  as D5 decided for usage's silver. Every Kafka landing is kept today (owner, 2026-11-28).

**One sitting for access:** every grant and expectation row both phases add is listed together in
"Access rows and grants for one sitting" below. All but the two World Bank products' are in B1, so the sitting
gates B1's merge.

**Owner actions** (not decisions): approve the outbound calls to the World Bank (its terms page once, W0-5b's
fetch, W4-5b's rehearsal fetches, then `world-gdp`'s DAG from its merge on and `world-population`'s at each
showing); `make site-install` for the catalog's daily rerun (`mk/run.mk:49-56`, not installed; the backup
timer is); the audience session, if the four moments must be shown to people before the tag (W5-2, W5-3).

## Terms used once and then assumed

- **Data path (DP):** what the soak covers: capture, connectors, landing, bronze, dbt builds, maintain, the
  table catalog (Lakekeeper) and storage, and every file and image they run. Its exact list is "Data path"
  below. A step marked DP changes it.
- **B1:** the one data-path batch: every DP change of both phases, every k2gen change and every
  `scripts/deploy.py` change, reviewed, merged and deployed once, as `v3.0.0-alpha.8-rc.1`.
- **Soak:** 48 hours of the live data path with no DP change, from B1's live `make release-verify`; then 12
  hours on the final beta build for the REST and catalog parts (owner, D10).
- **SAME:** what `make soak-diff` (built by B1-T1) prints when a release changes no DP file, image, one-shot or
  rule against B1's release, as I-1 defines it. It fails closed on any path it cannot classify.
- **Kind:** `unit` runs with no container (any number of workers at once); `slot` is one container job on a
  throwaway, in the one queue; `live` is an operation on the live stack and holds the slot; `review` is a
  reviewer working beside the slot.
- **`$PYTEST`, `$DOCGATES`:** `$PYTEST` is `uv run --no-project --with pytest==9.2.0 --with pyyaml==6.0.4
  --with fastavro==1.12.2 --with duckdb==1.4.4 pytest`; `$DOCGATES` is `python3 scripts/check_docs.py words
  <files>`, `counts` and `data`, and section (a) of `scripts/check-docs.sh`; `make check-docs` starts
  promtool, so it is a slot.
- **The onboarding product:** plan 007's third product, `macro-economy.world-gdp` (D2, the domain name
  proposed), on branch `demo/world-gdp` until its one real merge after the soak (R4).
- **The showing product:** `macro-economy.world-population`, a second indicator from the same source, on branch
  `demo/world-population`, deployed from a release candidate tag at each later showing and never merged (R4).

## Method

- **One branch, `phase/006-007-catalog-rest-demo`, two pull requests.** Steps are short-lived branches merged
  into it. The 006 pull request (B1 and the rest of 006) merges to `main` and is tagged `v3.0.0-alpha.8`; the 007
  pull request merges during the soak; after it, the onboarding pull request of `demo/world-gdp` merges once,
  live, and `main` is tagged `v3.0.0-beta.1` (R4). `-rc.N` tags are what the maintainer deploys, the showing
  product's among them, tagged on its branch's head and never merged.
- **Decisions are made** (table below); **interfaces** (I-n) freeze every shared surface before its steps;
  **wave 0** (W0-n) proves each unknown on a throwaway before anything builds on it.
- **The data path changes once.** Everything DP is in B1, reviewed on its own, merged at B1-M1 and deployed by
  B1-D1, where the soak's clock starts. Every later deploy is a release built from its tag (ADR-058 decision
  1, every local image from the tag's tree), whose DP images rebuild to B1's ids because their inputs are byte
  identical and the build cache is kept; `make soak-diff` proves it and its SAME line is reported at each.
- **alpha.8 is B1 plus the rest of 006.** The rest of 006 (the site, the lineage route, `retention.sh`, the
  documents) is not DP, so it is built beside B1 and rides B1's release candidate when ready, or is deployed
  as SAME in the soak's first hours. B1 also carries 007's DP parts (the `as_of` day slots, the paged
  connector), live and soaked from B1 on, dormant until 007's REST reads them. That keeps one soak for both
  phases and still tags 006 when its exit criteria hold.
- **Steps of 15 to 30 minutes on disjoint files.** A shared file is edited in the order of the shared-file
  table. Steps the review timed at 45 to 90 minutes are split (M12).
- **One container job at a time.** Every step is `unit`, `slot`, `live` or `review`; slot and live steps form
  one queue. During the soak each job beside the live stack is logged in `soak-overlaps.log` (start, end, job)
  so the soak's run times split clean runs from overlapped ones; the memory rule is W0-8's.
- **`make spine-e2e` at each merge point**, one FULL run before each tag on the commit it tags (M10).
- **One adversarial review round per pull request**, plus B1's own review before its deploy (access, identity,
  secrets, deploy, data correctness); critical and high fixed, medium and low logged, a medium that silently
  produces wrong data counted as high. Documents once per phase.
- **No real venue data or market-derived numbers are committed.** The usage, lineage and onboarding fixtures
  are synthetic, written by hand in Trino's, OpenLineage's or the publisher's format.

## Decisions

All decided by the owner; dates are the popups of 2026-11-29 and 2026-11-30, which the revision inputs do not
split by day.

| # | Decision | Decided | What it changes in the work |
|---|---|---|---|
| Scope | Full 006 and 007, nothing deferred | 2026-11-29/30 | every plan line built; R1 to R4 are the only differences in form, each decided |
| R1 | Two topics, two products (`query-usage`, `lineage-events`) | 2026-11-30 | as designed: B1-U1, U4, L8 |
| R2 | Rotation is `make api-key ... ROTATE=1`, effective at k2-api's next read of its key file; the test states and proves a maximum delay; an audit record of every issue, rotation and revocation (principal, operator, time; never the key or its hash); no hash in git | 2026-11-30 | I-5 (the record and the bound); W3-4a, W3-4b (revocation, the record); W3-5a, W3-5b (the bound proven); the runbook (W4-12b) |
| R3 | The post-reset catalog check runs least-privileged: inside `make release-verify`'s catalog comparison or as a read-only identity over TLS; never unauthenticated at Trino, never `svc.platform` | 2026-11-30 | W4-7d: the drift lines of `make release-verify` (no DRIFT or LEFT line of the removed product) and `SHOW CATALOGS` as `svc.catalog`, which already reads every reader catalog read-only: no rule change |
| R4 | `world-gdp` merged once, for real, at beta, and kept; each later showing onboards a second indicator from the same source by a release candidate of its branch's head, never merged, removed by `make demo-reset`; no merge and revert, no lifecycle-check bypass | 2026-11-30 | W4-1a, W4-1b (two branches); W4-7a to W4-7h (the reset, the rehearsal's merge path and its cycle run twice); W5-2 (the merge), W5-3 (the cycle live); the 12 hours move after the merge |
| D1 | REST `as_of` at day granularity: rolling daily tags per output, one guarded view per day slot, `as_of=<date>` picks the view; readers still enter through views only | 2026-11-29/30 | I-9; B1-S1 to S8 (k2gen views, rules and coverage, the wrapper's tag commit, deploy's views step, the drift check, the access rows); W3-3; a new ADR extending ADR-061 (Accepted ADRs are immutable, `docs/adr/README.md:26-27`; ADR-061's status line names it). DP, in B1 |
| D2 | Third product: the World Bank Indicators API, paged mode of the connector; a new domain; terms fetched once, quoted with the link, recorded before any grant; `p.analyst-a` granted once recorded | 2026-11-29/30 | the paged mode does not compile and cannot read the World Bank's page today (contradictions 20, 21): B1-P1, P2 make it, DP; W0-5; W4-1a to W4-5b on the two branches. Domain proposed: `macro-economy` |
| D3 | `make demo-reset` resets only what the demo changed: the recorded baseline release redeployed; the onboarded product removed (DAG, namespaces in every warehouse, landing, principals' passwords); verified. `make demo` runs on any live release (the release smoke test). `make backup` before each rehearsal. Its "reverted on `main`" is replaced by R4: the product it removes was never merged | 2026-11-29/30, amended 2026-11-30 | I-8; W4-6a, W4-6b, W4-7a to W4-7h; W0-4 (rehearsal 7c, 7d); the spool and landing a later showing needs cleared (contradiction 25) |
| D4 | OpenLineage from the run path: the Airflow provider and `dbt-ol`, a file transport, events handed back through each one-shot's result and posted by the existing `record` task; no new network for the dbt runner; `openlineage_run_id` keeps its frozen meaning; wave 0 proves it on a throwaway (events valid, a failing emitter never fails a run, cost per task) | 2026-11-29/30 | I-4; B1-L1 to L10, O1, O2; W0-3. DP, in B1 |
| D5 | Usage: the query id, session user, authenticated identity, source, state, error code, times, tables and columns; query text, client address and user agent dropped at the listener; readers platform-team only; the catalog shows counts, never identities; the table readers query bounded to 90 days by its model; the raw landing kept, platform-only | 2026-11-29/30 | I-2; B1-U1 to U6; W0-1; the privacy note (W2-11b) |
| D6 | Search: a generated page that works without script, plus one same-origin filter script; CSP `script-src 'self'`; a line in the access chapter | 2026-11-29/30 | I-6; W2-3, W2-4, W2-6b, W2-7 |
| D7 | Moment (c) on the access canary's table | 2026-11-29/30 | W4-6b |
| D8 | Moment (d) on throwaway lakes built from the live release | 2026-11-29/30 | W4-6b |
| D9 | No Kraken-derived rows shown or recorded; rows only from ECB, the World Bank and the canary | 2026-11-29/30 | W4-9, W4-10, W5-2, W5-3 |
| D10 | The 48-hour clock starts at the one data-path batch's deploy; 12 hours on the final beta build; live onboarding rehearsals after the 48 hours | 2026-11-29 | B1-D1; the final beta build is the release of `world-gdp`'s merge (R4), so its 12 hours run after the soak (W5-4) |
| D11 | `fx-crosses` gets `full_reader` for `p.analyst-a`, the ECB's terms recorded against the product first; Kraken-derived products and `candles-eur` keep no grant; governance products platform-team only | 2026-11-29/30 | B1-A2 (rules and documents: DP, in B1) |
| Discipline | One adversarial review round per pull request; critical and high fixed, medium and low logged; documents once per phase | 2026-11-29/30 | B1-V1, W2-10, W4-11 |
| Hardening | Before beta, soak-breakers only. After beta: results-table snapshot expiry, run-record compaction, deploy verify after a restore (E5), a near-limit memory alert, the low review findings, phase 005's A-L4 | 2026-11-29/30 | "After the beta tag" below; `make restore-prune` on live is a soak-breaker (`CHANGELOG.md:165-167`) and runs before the clock |

**Defaults taken** (engineering choices, each changeable at review):

- **Day slots:** eight per dbt or code output, slot `i` = the UTC epoch day of the publish mod 8, so the seven
  days before today are always held; on the base, tag `asof_<i>` and a marker tag `asof_<i>_<yyyymmdd>` on the
  same snapshot, moved in the same catalog commit as `audited`; view `<table>__asof_<i>` beside the reader view,
  the same guard over its own tag. `as_of=D` reads the slot whose marker is the newest at or before `D`, `D` from
  today minus 7 to yesterday (UTC); otherwise 422 `as_of_unavailable`, as for a `main`-ref output. No retention
  floor is added: Iceberg never expires a tagged snapshot and `maintain` fails if a ref vanishes
  (`docker/lake/maintain.py:268-272`); W0-6 proves a slot survives a 1-day retention.
- **Usage:** topic `k2.governance.query-usage`, one partition, 48 hours and 1 GiB per partition (M11: Redpanda
  has no ACLs, `phase-001-interfaces.md:670-671`, so any container on `k2-net` can read it for that long);
  completed events only; silver `query_usage` a `table` model over 90 days of bronze, one row per query and
  input table; the platform's own principals (`dbt_*`, `pub_*`, `svc.*`, the release canary) excluded from every
  count. DAG `query_usage` hourly at minute 13.
- **Lineage:** topic `k2.governance.openlineage` (R1), the same retention; DAG `lineage_events` hourly at minute
  43. Minutes 13 and 43 are three minutes after a five-minute chain start (`kraken-trades` is `*/5`,
  `contracts/market-capture/kraken-trades/product.odps.yaml:116`), clear of the hourly DAGs at 17, 37 and 50.
  The provider writes one file per event (the file transport's non-append mode, which W0-3a checks) to a
  spool on a new volume `k2-openlineage` in `airflow-scheduler`
  (where LocalExecutor runs every task, `docker-compose.yml:141`); `dbt-ol` writes to the one-shot's `/tmp`,
  and the wrapper hands its events back in its result line (at most 512 KiB, over it a count). `record` posts
  the spool to Redpanda's HTTP proxy (`redpanda:8082`, `docker-compose.yml:204`) with the standard library,
  each file claimed by an atomic rename and deleted on a 2xx; a failed post or a task with no event fails
  `record` as a task after the run record is written, so `AirflowTaskFailed` fires
  (`docker/prometheus/rules/airflow-alerts.yml:59`) and the run's state is unchanged (`record` is a teardown,
  `docker/airflow/dags/factory.py:58-61`). An event is identified by job namespace, job name, run id, event
  type and time; silver keeps one row per identity. Datasets use Trino's naming (`trino://trino:8443`,
  `<catalog>.<schema>.<table>`), as `dbt-ol` names them for a Trino profile; job namespace `k2`.
- **The lineage route** is `GET /v1/lineage/{product}` as plan 006 writes it: product names are unique
  platform-wide (`platform/k2gen/k2gen/model.py:351`). It serves the catalog document's closure (ports, the dbt
  manifest's model edges, `model_reads`) and the run facts the site generator writes as `svc.catalog` (each
  node's newest run, the snapshots its newest build read, the newest OpenLineage run per job) with their time,
  so `svc.api` (which may read `t$refs` and nothing else, `model.py:295`) is not widened.
- **Model-level lineage from the dbt manifest, in the release:** `make release` runs `dbt parse` in the tag's
  dbt-runner image with `--network none`, as deploy's docs step already does (`scripts/deploy.py:1620-1626`),
  and k2gen compiles the manifest's parent map, sorted, into each product's catalog document. Only the derived
  edges are kept, so a release stays reproducible.
- **Retirement:** `k2gen check --usage <file>`, written by deploy's preflight as `svc.platform` for each product
  the target release retires; the rule fails closed while usage history is shorter than its 30 days (M4), so no
  product can retire until 30 days after B1's deploy. CI, which has no stack, prints that the rule was not
  evaluated.
- **The cursor** is opaque base64url JSON (the snapshot id, the slot when `as_of` is given, the last key),
  compared by an expanded lexicographic predicate with bound values; a moved tag refuses the next page with 422
  `snapshot_moved`, which openapi.yaml says a walk across a publish meets; a table with no key keeps
  `result_too_large`.
- **State headers:** `K2-Product-State` on every product, contract and data answer; `Deprecation` as an RFC
  9745 date (`@<epoch>`), `Sunset` as an RFC 8594 HTTP date, both from `lifecycleChange`; 410 `retired` on the
  product, contract, data and lineage routes while a retired product is in the release, 404 once it leaves.
  Plan 007's "lifecycle table" is read as the release's catalog index, where status and `lifecycleChange` live
  (`platform/k2gen/k2gen/emit/catalog.py:154-155`); no other lifecycle table exists.
- **A key's revocation** alone is `make api-key-revoke PRINCIPAL=` (new file `mk/api.mk`).
- **The key record (R2):** `<releases root>/key-log.jsonl`, one JSON line per issue, rotation, revocation and
  removal of an API key or a password, `{"at", "principal", "kind": "api-key"|"password", "action":
  "issue"|"rotate"|"revoke"|"remove", "operator", "toFile"}`, the operator the host user as deploy records it;
  appended under an exclusive flock and fsynced by `scripts/principal-secret.py` after the secret file is
  written; never a key, a password or a hash of either. The place is the deploy log's: the releases root,
  outside every checkout, backed up whole by `make backup` (`scripts/backup_lake.py:21`, `:410-413`), appended
  from the host as `scripts/deploy.py:268-279` appends `deploy-log.jsonl`. Not that file itself: its frozen schema
  is a deploy step's (`contracts/schema/deploy-record.schema.json`, `additionalProperties: false`) and
  `history()` and `left_by()` read every line as one (`scripts/deploy.py:282-324`). No schema file, since
  `contracts/schema/**` is in the images (data path): the line's fields are frozen in I-5 and held by its test.
- **The rotation bound (R2):** 10 s from `make api-key ... ROTATE=1`'s exit to the old key's 401 and the new
  key's 200 (and from `make api-key-revoke`'s exit to its 401). k2-api has no poll of its own: it stats
  `keys.json` on every authenticated request and rereads it on any change of inode, time or size
  (`services/k2-api/k2api/keys.py:27-49`), so the bound covers Docker Desktop's file-share lag alone.
- **Search:** the filter script is generated by the site from a string in `platform/catalog-site/search.py`:
  a release ships only `.py` files of `platform/catalog-site/` (`model.PLATFORM_CODE`, `model.py:80-87`).
- **`make access-verify` with no argument** runs every row of the live release on a throwaway lake (today a
  usage error, `mk/access.mk:37`), so plan 006's line runs as written: "every expectation of every product".
- **The onboarding product (R4):** `macro-economy.world-gdp`, GDP in current US dollars for every economy,
  yearly, from `api.worldbank.org`, `page=1, 2, ...` (the connector's page mode, `docker/fetch/fetch.py:305`),
  records at JSON pointer `/1`, a daily schedule (an unchanged fetch exits 10), granted to `p.analyst-a`. Merged
  once, with a merge commit, so `demo/world-population`, cut from its head, shows only its own product against
  `main`.
- **The showing product (R4):** `macro-economy.world-population`, total population by economy, the same source,
  parser module and terms (a parser belongs to its domain, not to one product, `contracts/schema/k2-v2.schema.json:89-90`);
  no grant, so its pull request changes no reader's access. At each showing its pull request is opened (the last
  one closed unmerged), its head tagged `v3.0.0-beta.1-rc.<n>` (after the tag, the next version's candidate
  numbering) and deployed: a product of a domain the baseline already has, so the deploy changes rules and
  DDL and adds a DAG, and Trino does not restart.
- **`make demo-reset`, in this order:** refused without a recorded baseline, and for any product the baseline
  holds; `make backup`; the product's DAG paused and its running task waited for; `make drop` of its namespaces
  in its domain's warehouse (reader and base) and of `k2.<fence>` (landing and bronze), and of its landing prefix,
  each with its backup; only then `make deploy RELEASE=<baseline>`, since deploy refuses a release whose backup
  set drops storage still held (`scripts/deploy.py:908-929`, `:957-959`); the DAG deleted (`airflow dags delete
  <id> -y` through deploy's Airflow command path, `scripts/deploy.py:619-632`); the DAG's spool directory removed;
  `make principal-remove` of `dbt_<fence>` and `pub_<fence>`; then R3's checks. A deploy back to an older release
  reports what the newer one left as LEFT (`scripts/deploy.py:307-324`), so after the drops no LEFT line may name
  the product.
- **`make demo`** prints one line per moment from real commands on whatever release is live; `make demo-reset`
  alone checks the recorded baseline, which `make demo-baseline` writes as `${K2_RELEASES}/demo-baseline`
  inside the tools container (ADR-058: the releases root is written only there). No mode check:
  production mode is the to-release plan's.
- **The recording:** browser moments as video from the existing Playwright image (`scripts/screenshots/Dockerfile`,
  `make screenshots`), the terminal by util-linux `script --log-timing`.

## What exists today, line by line against the plans

### Plan 006

| Plan line | Exists (where) | Missing |
|---|---|---|
| Every grant and expectation; the coverage rule | the coverage rule (`platform/k2gen/k2gen/checks/access.py:100-112`); grants per product (`contracts/*/*/grants.yaml`, the Kraken-derived ones empty, their comments say why); `tests/access/expectations.yaml` | rows for the two governance products, the slot views, `fx-crosses`' grant (D11); REST rows a platform-held principal can run live (only `p.analyst-a`'s are `via: [sql, rest]`, `expectations.yaml:143,150`, and live runs skip a person's rows, `scripts/access_verify.py:40-52`) |
| The catalog site: search over products, columns and join keys | static HTML, no script (`platform/catalog-site/k2site.py:8-11`; `services/k2-api/k2api/app.py:46-47`, CSP `default-src 'none'`); `scripts/verify/catalog-site.sh:8-9` asserts no script | the search page, its script (D6) |
| Per product a lineage diagram | product-level nodes and edges from output ports' `inputContracts`, direct edges only (`emit/catalog.py:146-151`); not drawn | the closure, model edges, the diagram |
| Quality from the governance tables | the newest dbt invocation's test counts per product (`k2site.py:111`, `read_facts`) | each test's status by name, the last builds' outcomes |
| Who can read; examples, join keys, dbt docs links | `readers` from grants (`emit/catalog.py:142`), drawn per role (`k2site.py:466`); `_sec_examples`, `_sec_joinable`, `_sec_dbt` (`k2site.py:539-559`) | nothing |
| Reruns after each deploy and on a schedule, at `/catalog/` | after each deploy and rollback (`scripts/deploy.py:1603-1643`); daily by `make site-install` (`mk/run.mk:49-56`, not installed); served by k2-api (`app.py:108`) | the timer (owner) |
| Usage: Trino's Kafka event listener to a governance topic, landed by the platform's Kafka connector as `governance.query-usage` | no listener (`emit/trino_etc.py:194-206`); nine market topics, none governance (`docker/redpanda/init.sh:186-196`, `contracts/domains.yaml:12-21`); the connector decodes Confluent-framed Avro only (`docker/lake/kafka.py`), the listener writes JSON | the listener, the topics, a JSON payload kind, the product |
| A privacy note | pseudonymous principals (`contracts/access/principals.yaml`, `kind: person`) | the note (D5, M11) |
| Product level from ports, model level from the dbt manifest, in the release | ports as above; each model's reads parsed by k2gen (`platform/k2gen/k2gen/checks/sql.py:276`, `model_reads`); the manifest made at deploy by `k2-dbt docs` (`docker/dbt-runner/k2_dbt.py:1078-1086`), with no network (`scripts/deploy.py:1620-1626`), not in the release | the manifest's edges in the release (B1-C1 to C3) |
| The reference snapshot each enriched run read, from run records | every build's `started` rows carry each input's snapshot, state and lag (`k2_dbt.py:833-837`) | shown nowhere |
| OpenLineage events from the Airflow provider and `dbt-ol` | a reserved, null `openlineage_run_id` ("the OpenLineage run id the step emitted lineage under, a UUID; null while no lineage is emitted", `contracts/schema/run-record.schema.json:61`); the factory turns parent injection off on its one trigger (`factory.py:230`) | the provider (not in `docker/airflow/Dockerfile:28`), `dbt-ol` (not in `dbt/pyproject.toml`), the transport, the post, the product |
| `GET /v1/lineage/{product}?direction=up\|down` | no such route (`services/k2-api/openapi.yaml`) | the route, added to the frozen document (I-4) |
| Retirement: deprecation first, sunset passed, no declared reader, no query in 30 days | the transitions (`platform/k2gen/k2gen/checks/versions.py:41-48`, `:119-136`); no live input port on a retired table (`:171`); no new reader of a deprecated product (`:177`) | no declared reader, no query in 30 days (I-7) |
| Retention as code, never below the floor rollback and `as_of` need | `compiled/lake/retention.json` (`emit/lake.py:224-319`); applied by `maintain` (`maintain.py:249-275`), its result in the run record's detail (`factory.py:378-399`); the 7-day floor for a table another product reads (`checks/docs.py:119`, `:450-451`) | `scripts/verify/retention.sh`; the ADR; ADR-028's Outcome for its section 12 |
| Runbook: verify access end to end; chapter 26 | `docs/runbooks/verify-access-after-a-release.md` | the widening; chapter 26 |

### Plan 007

| Plan line | Exists (where) | Missing |
|---|---|---|
| Keyset cursor, `next` null on the last page | the key order (`services/k2-api/k2api/app.py:409-413`); a cursor refused (`:332-333`); a page over `limit` 422 `result_too_large` (`:435-436`) | the cursor (I-5) |
| `as_of` only to audited snapshots in the 7-day window | refused, 422 `as_of_unavailable` (`app.py:330-331`); a version on a view is refused by Trino and the access suite holds it (`tests/access/expectations.yaml:80-82`, gate h1.09) | the day slots (D1, I-9) and their read |
| State headers, 410 for a retired product | declared, never sent (`openapi.yaml`); state and sunset in the release's catalog document (`emit/catalog.py:154-155`) | the headers and 410 (I-5) |
| Key rotation and revocation | rotation (`scripts/principal-secret.py`, `mk/principals.mk:15-17`), effective at once (`keys.py:5-8`, `:27-49`); a principal's removal (`mk/principals.mk:20-21`) | a key's revocation alone; an audit record of each issue, rotation and revocation (R2); `scripts/verify/key-rotation.sh` |
| `make api-verify` | REST equal to SQL per row, in the access suite's REST leg (`scripts/access_verify.py:30-35`) | the target and its script |
| The onboarding product on the public-API connector, checks posting a `k2gen diff` | the connector kind (`docker/fetch/fetch.py`, `docs/runbooks/onboard-a-public-api-product.md`); CI writes the diff to the run's summary (`scripts/verify/ci-validate.sh:40-44`, `.github/workflows/ci.yml:97-98`); CI's median wall time 606 s, n=26 of the last 30 runs (`gh run list --workflow ci.yml --json databaseId,createdAt,updatedAt,conclusion -L 30`, 2026-11-29 22:36 UTC) | the product (D2); the paged mode it needs (contradictions 20, 21) |
| `make demo`, its reset, the walkthrough | `make restore` restores the newest complete backup run only (`scripts/restore.py:155-162`) | all three (D3) |
| Screenshots, a recorded run | `make screenshots` (`Makefile:184-192`, `scripts/screenshots/capture.py`, Playwright), checked by `scripts/screenshots/check.py` | the catalog and REST shots; the recording |

## Contradictions found

Between the plans and the code, and between documents; each resolved by a decision, a default or R1 to R4.

| # | Says | Reality | Resolution |
|---|---|---|---|
| 1 | 006: usage and OpenLineage "into the same governance topic" | one reading product per topic (`phase-001-interfaces.md:665-667`) | R1 |
| 2 | 006: `GET /v1/lineage/{product}` | the frozen API addresses products by `{domain}/{product}` | as written: product names are platform-unique (`model.py:351`) |
| 3 | 006: "model level from the dbt manifest, in the release" | the release is compiled in `tools` with no dbt (`scripts/deploy.py:2050-2057`) | `make release` runs `dbt parse` in the tag's dbt-runner image, no network (B1-C3) |
| 4 | 006: usage "landed the same way" | the connector decodes Confluent-framed Avro only | a JSON payload kind (I-3, B1-J1, J2) |
| 5 | 006: "every grant" | no grant on a Kraken-derived product (owner) | D11 |
| 6 | 006: the privacy note says "how long it is kept" | every Kafka landing is kept (owner, 2026-11-28) | D5: the landing kept, platform-only; silver 90 days |
| 7 | 006: "retiring a product queried within 30 days fails" in `make test-k2gen` | checks are pure functions of a document set (ADR-056 part 1); `make release` has no network | usage enters as a file (I-7) |
| 8 | 007: `as_of` resolves to audited snapshots | Trino 484 refuses a version on a view and readers have no base (ADR-061) | D1: one guarded view per day slot; the time-travel rows stay true |
| 9 | 007: rotation through a pull request and a deploy | no credential hash is committed; `keys.json` reread on change | R2, decided |
| 10 | 007: "state headers from the lifecycle table" | the state is the release's catalog document | read as that document (defaults) |
| 11 | 007: `make demo` restores a baseline "with `make restore` from a named backup set" | `restore.py` refuses a run older than the newest (`scripts/restore.py:160-162`); a restore rewinds Kraken's landing | D3 |
| 12 | 007: `make demo` prints the onboarded product's first audited run after restoring a baseline | the baseline does not hold it | D3: `make demo` runs on any release |
| 13 | 007: the reset is a revert, a redeploy and `make drop` | a release compiled from the revert against the onboarded release fails `versions.transition-not-allowed`: an active product may not leave the set (`versions.py:41-48`, `:127`) | R4: the product the reset removes was never merged, so nothing is reverted and no release is compiled without it; the reset redeploys the baseline by id |
| 14 | 007: `docker exec k2-trino trino --execute "SHOW CATALOGS"` | no login, no HTTP port | R3, decided |
| 15 | 007: `gh pr checks <pr> # k2gen diff in the summary` | `gh pr checks` prints statuses; the diff is on the run's summary page | as written: the line's "summary" is that page |
| 16 | 006: `make access-verify` | a usage error without `RELEASE=` or `LIVE=1` (`mk/access.mk:37`) | B1-A5: no argument means the live release, every row, on a throwaway |
| 17 | 006: "the plugin is in `trinodb/trino:484`" | unproven here | W0-1 |
| 18 | (code) the dbt-runner image copies all of `platform/k2gen/k2gen`, `contracts/schema` and `catalog_drift.py` (`docker/dbt-runner/Dockerfile`); the wrapper parses the release's documents with the image's k2gen (`k2_dbt.py:281-290`), as does the drift check (`scripts/verify/catalog_drift.py:255-262`) | any k2gen change is a dbt-runner image change; a release pinned to an older image would parse new documents with old k2gen | every k2gen change is in B1 (H1); `make release-pinned` dropped |
| 19 | (code) the Airflow image is built from a tag, not a digest (`docker/airflow/Dockerfile:14`), and copies uv by tag (`:39`) | a rebuild after a re-push or a pruned cache gives new image ids, and soak-diff then cannot say SAME | both pinned by digest in B1-L1; the build cache is not pruned from B1's build to the tag |
| 20 | D2: "paged mode of the connector" | k2gen refuses any pagination but `none` (`platform/k2gen/k2gen/checks/connectors.py:144-145`, `connectors.pagination-unsupported`) | B1-P1: `page` compiles, its meaning fixed as `page=<n>` from 1 |
| 21 | the World Bank's response | a page is a JSON array `[metadata, records]`; fetch's page mode needs an object with a `records` field (`fetch.py:286-291`) | B1-P2: `records` may be a JSON pointer (`/1`); W0-5b checks the real shape |
| 22 | D6: one same-origin script | a release ships only `.py` files of `platform/catalog-site/` (`model.py:80-87`) | the site writes `search.js` from a string in `search.py` |
| 23 | a throwaway Airflow for W0-3 | the factory's Spark tasks `docker exec` into a fixed container name, the live one (`factory.py:92`) | W0-3a runs test DAGs over the factory's helpers, never its Spark task |
| 24 | M6: the onboarding product through its DAG on a throwaway | the deploy rehearsal's Airflow is a CLI stand-in that runs no task (`scripts/verify/deploy_rehearsal.py:730-738`) | W4-5a, W4-5b: the run-path machinery with a real fetch, and the factory building each branch's DAG; the DAGs run for real only live (W5-2, W5-3). The stand-in gains `dags delete` for the reset (W4-7g) |
| 25 | H5, R4: the showing product shown again the same day | fetch compares with its DAG's newest earlier fetch in the spool (`fetch.py:12-23`), so the same bytes exit 10 and nothing lands; the landing keeps the same key | the reset clears the DAG's spool directory and the product's landing prefix (W4-7c, W4-7d) |
| 26 | D3: the reset removes the landing | `make drop` takes a table, a namespace or a whole bucket, not a prefix (`scripts/drop.sh:4-6`) | W4-7e: `TARGET=landing:<domain>/<product>`, the same copy, compare and backup steps |
| 27 | a new DAG is created paused (`factory.py:472-476`) | `ProductStale_<dag>` fires from the deploy until its first success (phase 005's A-L4) | B1-D1 unpauses and triggers both governance DAGs at once and records the alert's output; the same at each showing |
| 28 | R4: the reset redeploys the baseline | deploy refuses a release whose backup set drops a table or landing prefix storage still holds (`scripts/deploy.py:908-929`, `:957-959`) | the reset drops the product first, then deploys the baseline (W4-7c) |
| 29 | R4: the reset's cycle on a throwaway | `scripts/drop.sh` finds the stack by the fixed container name `k2-minio` (`scripts/drop.sh:90`), the live one, and `make backup` likewise | W4-7f: both take the MinIO container (default the live name), and `make demo-reset PROJECT=` refuses a project whose containers do not carry its prefix |
| 30 | R3: the reset checks the catalogs | under R4 the onboarded domain stays, so `SHOW CATALOGS` is the same before and after a reset | the check is at namespace level, in `make release-verify`'s drift lines (R3) |

## Data path

**(a) The list.** A change to any of these after B1-D1, deployed, restarts the clock.

| Path, service or release part | Why |
|---|---|
| `services/capture-rust/**` but tests and READMEs; `config/instruments.yaml` | capture |
| `docker/redpanda/**`; `schemas/avro/**` | topics, retention, the subjects `redpanda-init` registers |
| `docker/lake/**` but README | connectors, landing, bronze, expire, maintain, compaction, lake-init, the MinIO policies |
| `docker/spark/**`, `docker/fetch/**` | the engine image; the fetch one-shot |
| `domains/**` but `domains/*/tests/**` | parsers and audits, run in fetch |
| `docker/airflow/dags/**`, `docker/airflow/Dockerfile`, `docker/airflow/init-db.sh` | the factory, the one-shots, the scheduler's image |
| `docker/dbt-runner/**` but `test_k2_dbt.py` | the wrapper and its image |
| `dbt/**` but tests and READMEs | macros, profiles, packages, the lock both the Airflow and dbt-runner images copy |
| `platform/runs/k2runs.py`, `run_record.sql`, `holds.sql` | loaded from the release by `resolve`, `record` and the wrapper (`factory.py:351-356`, `k2_dbt.py:864-872`) |
| `platform/k2gen/**` but tests; `contracts/schema/**`; `scripts/verify/catalog_drift.py` | copied into the dbt-runner and tools images; the wrapper parses documents with them |
| `scripts/deploy.py` | every change in B1 by rule: its views, DDL, drain and lake-init steps write the lake and the catalog |
| `contracts/**`, `tests/access/expectations.yaml` | the release's documents, which the wrapper parses on every build (`k2_dbt.py:288-290`) |
| Release: `documents/` and `platform/` paths of the classes above; `compiled/products/**`, `compiled/airflow/**`, `compiled/dbt/**`, `compiled/lake/**`, `compiled/trino/etc/**`, `compiled/trino/views.json`; `compiled/oneshots.json` keys `fetch` and `dbt-runner`; all of `compiled/trino/rules.json` and `groups.txt` but the release canary's entries; `manifest.json`'s images of the services below | what the runs read. Reader rules are not exempt: the wrapper's drift check reads every table rule (`catalog_drift.py:290-306`) and Trino takes the first rule that matches |
| Compose services `redpanda`, `redpanda-init`, `capture-*`, `minio`, `prefect-db`, `lakekeeper-migrate`, `lakekeeper`, `lake-init`, `spark-iceberg`, `trino`, `airflow-migrate`, `airflow-api-server`, `airflow-scheduler`, `airflow-dag-processor`, `fetch`, `dbt-runner`; networks `k2-net`, `k2-catalog`, `k2-egress`; volumes `redpanda-data`, `minio-data`, `postgres-data`, `k2-spool`, `k2-openlineage` | the services the data path runs on, compared parsed, per service |
| Live operations: a deploy soak-diff does not call SAME; `make restore`, `restore-drill`, `restore-prune`, `rebuild`, `drop` of a live product; an accept-data-loss run; `make hold` of a soaked product; `make engine-keys ROTATE=`; a rotated builder, publisher or `svc.runs` password; `make lake-init`; a stopped or recreated data-path container; a `.env` change to a data-path variable; `docker builder prune` or `docker system prune` | each changes what runs, or what the next build gives, without a file |

**Not data path:** `services/k2-api/**`; `platform/catalog-site/**` (copied into the release, never parsed:
`model.document_kind` returns None for it, `model.py:666-678`); `scripts/**` but `catalog_drift.py` and
`deploy.py`; `mk/**`, `Makefile`, `tests/**` but `expectations.yaml`; `docs/**`; the releases root's own logs
(`deploy-log.jsonl`, `key-log.jsonl`), no release's files; `docker/prometheus/**`,
`docker/grafana/**`, `docker/alertmanager/**`, `docker/tools/k2tools.py`, `docker/airflow/statsd-mapping.yml`,
`docker/airflow/tests/**`; compose services `prometheus`, `grafana`, `cadvisor`, `alertmanager`,
`airflow-statsd`, `redpanda-console`, `tools`, `k2-api`, `clickhouse` (paused); `compiled/catalog/**`,
`compiled/api/**`, `compiled/prometheus/**`, `oneshots.json` key `tools` (no DAG task runs it: the factory runs
`fetch` and `dbt-runner` only, `factory.py:484`), `provenance.json`.

**(b) `make soak-diff RELEASE=<id> [FROM=<id>]`** (B1-T1; `FROM` defaults to B1's release) classifies every
path of both releases' manifests by (a), and prints two lines: `soak-diff: data path SAME` when classification
is complete and every DP file, DP image id, DP one-shot entry, compose DP service and rule (but the canary's)
is equal, else `CHANGED` with each difference; and `soak-diff: serving SAME|CHANGED` over the k2-api image,
`platform/catalog-site/**`, `compiled/catalog/**` and `compiled/api/**`. An unclassified path prints
`soak-diff: UNCLASSIFIED <path>` and exits 2; a DP change exits 1. Its tests compile two releases of one tree
under two tags and expect SAME, then change one file of each class.

**(c) The borderline cases:** k2gen is DP whole, by image, so the catalog emitter's changes are in B1 too; a
later k2gen fix is a DP change. The factory is DP (Airflow reparses it at each task, `factory.py:13-16`).
Trino is DP at its etc and at every rule. The catalog site is not, nor k2-api; their changes after the final
build's deploy restart the 12 hours instead.

**(d) If a DP fix is needed after B1-D1.** The clock restarts at that fix's live `make release-verify`, and the
12 hours restart too if the final build is already live. Fixes are batched: every DP fix known then goes into
one release, `B1.1`, with its own adversarial review of the fix's diff on the same five lenses, the tests of
what it touched, a fast `make spine-e2e` (FULL if W0-8 allows it beside the stack), a scratch release, an rc on
live and `make soak-diff` showing only the fix's files. Non-DP work keeps deploying as SAME. A DP finding of
medium or low that produces no wrong data is logged for after the tag, never shipped into the soak. Plan 004's
escape rule (a chain p90 over 200 s takes the escapes in order: one Spark session for the venue connectors,
Spark Connect, derived products every 15 minutes, `docs/plans/2026-11-26-unified-product-platform/004-kraken-trades-instruments-security-master.md:95-97`)
is a DP change too: predicted by W0-7, it goes into B1; found at the soak's end, it is B1.1 and the soak runs
again.

## Interfaces first

All `unit`; each appends a dated section to `docs/development/phase-001-interfaces.md` on its own branch,
merged in id order (the sections do not overlap).

| Id | Freezes | Files beyond the interface notes | Proof | Depends on |
|---|---|---|---|---|
| I-1 | The data path as code: (a)'s table as globs, services, release prefixes and one-shot keys; SAME and serving; soak-diff's lines and exits; what restarts the 12 hours | none | `$DOCGATES` pass | none |
| I-2 | Usage (D5): the topic; completed events; the fields kept (`metadata.queryId`, `metadata.queryState`, `context.user`, `context.principal`, `context.source`, `failureInfo.errorCode`, `createTime`, `executionStartTime`, `endTime`, `ioMetadata.inputs[]` catalog, schema, table, columns) and every field dropped, nested ones named; bronze and silver columns; what counts as a query of a product (any of its reader relations, slot views or bases among the inputs); the excluded principals; the 90 days; readers | none | `$DOCGATES` pass | none |
| I-3 | The Kafka JSON payload: `envelope.format: json`, no framing, no registry; bronze `payload` (UTF-8 text) with the landing's lineage columns; the audit (each payload a JSON object); landing and staging by offset unchanged | none | `$DOCGATES` pass | none |
| I-4 | Lineage: the catalog document's `lineage` additions (`up`, `down` closures; nodes with contract id, product, domain, relation, layer, build; edges with kind `declared`, `read` or `model`); the route; the OpenLineage path of the defaults (spool, transport, the wrapper's `--openlineage-parent` and result key, `record`'s post and failure, identity, datasets, `openlineage_run_id` filled with the run id the task's events carry) | `contracts/schema/catalog-product.schema.json`, `services/k2-api/openapi.yaml` (the route) | `make test-k2gen && $PYTEST tests/test_frozen_interfaces.py -q` exit 0 | none |
| I-5 | REST completion: the cursor and `next`; 422 `snapshot_moved` (a walk across a publish meets it); the three headers; 410 `retired`; `as_of` read through I-9's slots, `asOf` added to the page; `make api-key-revoke`; the key record's line and the 10 s rotation bound (R2) | `services/k2-api/openapi.yaml` | `$PYTEST tests/test_frozen_interfaces.py -q && make test-api` exit 0 | I-4 (same file), I-9 |
| I-6 | The site's additions: search page and script (D6), lineage section, quality per test, usage counts (D5), the snapshots the newest build read, the run-facts file the route reads; the CSP for `/catalog/` | `platform/catalog-site/k2site.py` (docstring only) | `make test-platform` exits 0 | I-2, I-4 |
| I-7 | The retirement input: `{"windowDays": 30, "historyStart": "<UTC>", "products": {"<id>": {"newestQuery": "<UTC>" \| null}}}`; codes `versions.retired-with-readers`, `versions.retired-while-queried`, `versions.usage-history-short` (fail closed); who writes it; CI's line | `platform/k2gen/INTERFACES.md` | `make test-k2gen` exits 0 | I-2 |
| I-8 | The demo (D3, D7, D8, D9, R4): `make demo`'s line per moment on any release; `make demo-reset`'s scope (only products the baseline lacks: the DAG, every namespace in every warehouse, the landing prefix, the spool, the passwords), its order (drops before the baseline's deploy) and its R3 checks; `PROJECT=` for the rehearsal; `make demo-baseline` and where it writes | none | `$DOCGATES` pass | none |
| I-9 | The day slots, data side: the defaults' names and rule; the tag commit; slot views' SQL and owner; deploy's views step; the drift rules for slot views, tags and markers; the coverage rule; maintain unchanged | none | `$DOCGATES` pass | none |
| I-10 | The paged public API: `pagination: page` is `page=<n>` from 1, stopping at the first page whose records are empty or absent; `records` a field name or a JSON pointer; `next-link` still refused | none | `$DOCGATES` pass | none |

## Wave 0: the unknowns

Each proof's script is written by the B1 step named, as a `unit` step; the run is a `slot`. Nothing fetched or
measured here is committed but the scripts and their PASS lines.

| Id | Unknown | Why risky | Proof, written by | Command, expected line | Fallback |
|---|---|---|---|---|---|
| W0-1 | Trino 484's Kafka event listener: in the image; Trino starts and serves with no broker (every throwaway lake but `run` has none); a query never waits on a down broker (`max.block.ms`); only I-2's fields leave Trino, nested ones dropped (M14); k2-api's impersonated read records the caller as session user and `svc.api` as the identity; the broker killed mid-run; bytes per event | the listener joins Trino's start path, which every dbt build needs | `scripts/verify/usage-listener.sh` (B1-U3a, U3b), on a scratch release of B1-U2's etc, with and without a throwaway Redpanda | `bash scripts/verify/usage-listener.sh <release>` prints `usage-listener: 6 PASS, 0 FAIL` and the bytes per event | the listener's failure settings; nested fields: C1 |
| W0-2 | A JSON Kafka product lands, stages by offset, audits and publishes exactly once (killed before and after the landing commit); the Avro path unchanged; Spark seconds per task of an hourly JSON product | `kafka.py` runs Kraken's trades every five minutes | `scripts/verify/kafka-path.sh` group `j` (B1-J3) on `platform/k2gen/tests/fixtures/kafka-json-fixture/`, then groups a to c | `bash scripts/verify/kafka-path.sh <release> j` prints `0 FAIL`; the same for `a`, `b`, `c` | none: B1 waits |
| W0-3a | The provider under the constraints file, the file transport, the factory's facets, `record`'s post: events per task and DAG run valid against the vendored schema; a raising facet leaves its task green; a dead proxy fails `record` with the run's state unchanged; a repost gives one silver row; cost per task, provider on and off | the emitter runs inside every soaked task | `scripts/verify/openlineage-path.sh` (B1-O1a, O1b): a throwaway `airflow standalone` from the built image (the pattern of `scripts/verify/oneshot-slots.sh`, its file untouched) and a throwaway Redpanda, test DAGs over the factory's helpers | `bash scripts/verify/openlineage-path.sh` prints `openlineage-path: 6 PASS, 0 FAIL` and the cost per task | the provider off by default is no fallback (the soak would not run it); a design change before B1 |
| W0-3b | `dbt-ol` in the dbt-runner beside dbt-core 1.12.7 and k2gen's pins: a wrapper build's events valid; a failing build exits as before with its events; an unwritable transport path changes no exit; bytes per build | the wrapper is every build and the publish guard | `scripts/verify/dbt-ol-path.sh` (B1-O2) on a throwaway lake with the tree's dbt-runner image | `bash scripts/verify/dbt-ol-path.sh <release>` prints `dbt-ol-path: 3 PASS, 0 FAIL` | C2 |
| W0-4 | R4's two live paths on the rehearsal project: (7c) the merge path, a product of a new domain deployed (lake-init's warehouse, two catalogs, Trino restarts), which becomes the baseline; (7d) the cycle, run twice: a second product of that domain deployed from its own release, the baseline's deploy refused while its storage is held, `make demo-reset PROJECT=k2-rehearsal`, verify with no DRIFT or LEFT line of it | never run: rehearsal section 7b adds a product of an existing domain only, and nothing has deployed back to an older release over a held product | 7c by B1-T5a (a fixture product, at B1-M1); 7d by W4-7g, and both with the two real branches at W4-7h | `make deploy-rehearsal FAST=1` exits 0, its `7c` and `7d` lines PASS | the reset's steps by hand, from the runbook |
| W0-5 | (a) the World Bank's terms quoted once with the link; (b) one real paged fetch: the page shape, the stop page, sizes; (c) CI's wall time | a guessed shape makes a wrong parser and a fetch fix after B1 is a DP change | (a) the terms page, read once (owner-approved), quoted into W4-1a; (b) a `fetch` one-shot on a scratch release of B1-P1, P2 with a draft product, on `k2-egress`; (c) measured: median 606 s (above) | (b) `fetch.json` lists every page and exit 0 | (b) B1-P2 fixed before B1's merge |
| W0-6 | The day slots end to end: one commit moves `audited`, the slot and its marker; a reader reads the slot view under its own policy and `FOR VERSION AS OF` on it errors; drift clean; `maintain` at a 1-day retention keeps every slot ref; deploy's views step across a column change; a slot moved by an unrecorded commit is drift | the one new read path through the enforcement point | `scripts/verify/as-of-slots.sh` (B1-S7a, S7b) on a throwaway lake | `bash scripts/verify/as-of-slots.sh <release>` prints `as-of-slots: 6 PASS, 0 FAIL` | none: B1 waits |
| W0-7 | The chain's run time with the two hourly DAGs and the provider (H4, M3): the five-minute chain shares the `lake_spark` pool of one (`factory.py:98-99`, `platform/k2gen/k2gen/emit/pipeline.py:17`) | plan 004's 200 s rule | `scripts/verify/chain_times.py` (B1-T3) over the live run records of 48 hours as `svc.platform` (read-only), plus W0-2's Spark seconds and W0-3a's cost per task (B1-T6) | p50 and p90 with n per step today, and the predicted p90 per chain DAG against 200 s | the escapes, in B1 |
| W0-8 | Memory beside the live stack (M2): the engine has 49.5 GiB (`docs/operations/docker-resources.md:9`), the stack declares 28.000 GiB at steady state (`:18`), a throwaway lake refuses under 6 GiB available and the run stage and rehearsal under 10 (`docs/development/spine-e2e.md:77-79`); the host killed the VM on 2026-11-25 (`docs/operations/README.md:93-95`) | a throwaway beside the soak is the one-slot rule's failure case | `MemAvailable` (`/proc/meminfo`, what `scripts/lib/throwaway-lake.sh:248-250` reads) and `docker stats --no-stream` every 10 s during B1-M1's FULL run, beside the live stack before the soak | the minimum `MemAvailable` and the peak sum | the rule below |

**The memory rule for the soak (from W0-8):** if, during B1-M1's FULL run beside the live stack, the containers'
summed memory peaked at or under 44 GiB (the engine's 49.5 less the 1.5 its own system keeps,
`docs/operations/docker-resources.md:9-11`, less 4 of margin) and the host's `MemAvailable` stayed at or above 6
GiB, any one slot job may run beside the soak, logged; otherwise only single throwaway lakes may, and every
`make spine-e2e` waits for the soak's end (adding about 2.5 hours to the tail for M3's and M4's runs).

**Assessed and dropped as unknowns:** the lineage diagram without script (inline SVG is markup, unblocked by
`default-src 'none'`; W2-2's tests hold it); the keyset cursor (pure code over a fake Trino, `make test-api`);
retention as code (built; `retention.sh`, W2-8, proves it as `scripts/verify/runrecord-expiry.sh` proved the run
records'); moment (d) beside the live stack (its two chaos scripts, `scripts/chaos/README.md:140-142`, are
throwaway lakes of 126 s and 160 s under W0-8's rule).

## B1: the data-path batch

Every step below merges into the phase branch before B1-M1. `unit` steps run in parallel on disjoint files
(the shared-file table orders the rest). "DP" marks a step whose files are data path.

**Usage (D5)**

| Id | Builds | Files owned | Kind | Proof, expected line | Depends on | DP |
|---|---|---|---|---|---|---|
| B1-U1 | The two governance topics (one partition, 48 h, 1 GiB); the governance domain lists them; every listed topic is one `init.sh` creates | `docker/redpanda/init.sh`, `contracts/domains.yaml`, `tests/test_topics.py` (new) | unit | `$PYTEST tests/test_topics.py -q` passes | none (names and retention in the defaults) | yes |
| B1-U2 | Trino's `event-listener.properties`: the Kafka listener, completed events, the usage topic, I-2's exclusions, its failure settings | `platform/k2gen/k2gen/emit/trino_etc.py`, `platform/k2gen/tests/golden/trino_etc/`, `platform/k2gen/tests/test_emit_trino_etc.py` | unit | `make test-k2gen` exits 0 | I-2 | yes |
| B1-U3a | `usage-listener.sh` claims 1 to 3 (start with no broker; a query under 2 s with the broker down; only I-2's fields) | `scripts/verify/usage-listener.sh` (new) | unit | `bash -n scripts/verify/usage-listener.sh` exits 0 | B1-U2 | no |
| B1-U3b | Claims 4 to 6 (the impersonated read's two identities; the broker killed mid-run; bytes per event) | same | unit | same | B1-U3a | no |
| B1-U4 | `governance.query-usage`'s documents: the Kafka connector, JSON, hourly at minute 13; bronze and silver contracts; no grant | `contracts/governance/query-usage/` (new) | unit | `bash scripts/verify/ci-validate.sh <out dir>` exits 0 | B1-U1, B1-J1 | yes |
| B1-U5 | Its silver model, 90 days, one row per query and input table; unit tests on synthetic events in Trino's shape (a REST read, a failed query, two products in one query) | `contracts/governance/query-usage/models/`, `unit_tests.yml` | unit, then slot | `make test-dbt SELECTOR=query_usage` exits 0 | B1-U4 | yes |
| B1-U6 | Rules: `svc.catalog` and `svc.platform` read `query-usage`'s reader view, `svc.catalog` `lineage-events`'; goldens | `platform/k2gen/k2gen/emit/trino_rules.py`, `platform/k2gen/tests/golden/trino_rules/`, `platform/k2gen/tests/test_emit_trino_rules.py` | unit | `make test-k2gen` exits 0 | B1-U4, B1-L8 | yes |

**The JSON payload kind (I-3)**

| Id | Builds | Files owned | Kind | Proof, expected line | Depends on | DP |
|---|---|---|---|---|---|---|
| B1-J1 | k2gen compiles a JSON Kafka product: bronze `payload`, no registry for `json`; a fixture product in a new set (M13) | `platform/k2gen/k2gen/emit/pipeline.py`, `platform/k2gen/k2gen/checks/connectors.py`, `contracts/schema/pipeline.schema.json`, `contracts/schema/k2-v2.schema.json`, `platform/k2gen/tests/fixtures/kafka-json-fixture/` (new), `platform/k2gen/tests/golden/pipeline/`, `test_emit_pipeline.py` | unit | `make test-k2gen` exits 0, the Avro goldens unchanged | I-3 | yes |
| B1-J2 | `kafka.py` stages a JSON payload (UTF-8 text, the JSON-object audit); the Avro branch unchanged | `docker/lake/kafka.py`, `tests/test_lake_kafka.py` | unit | `$PYTEST tests/test_lake_kafka.py -q` passes | I-3 | yes |
| B1-J3 | `kafka-path.sh` group `j` and JSON values in the seed | `scripts/verify/kafka-path.sh`, `scripts/lib/kafka_seed.py` | unit | `bash -n scripts/verify/kafka-path.sh` exits 0 | B1-J1 | no |

**OpenLineage from the run path (D4)**

| Id | Builds | Files owned | Kind | Proof, expected line | Depends on | DP |
|---|---|---|---|---|---|---|
| B1-L1 | The Airflow image with `apache-airflow-providers-openlineage` under the constraints file; the base image and uv pinned by digest | `docker/airflow/Dockerfile` | unit, then slot | `make test-airflow` exits 0 | none | yes |
| B1-L2 | Compose: the transport and namespace for the four Airflow services; volume `k2-openlineage` in `airflow-scheduler`; no resource change | `docker-compose.yml`, `tests/test_compose_openlineage.py` (new) | unit | `$PYTEST tests/test_compose_openlineage.py -q` passes | I-4 | yes |
| B1-L3 | The factory's data tasks give lineage facets from their results; the method never raises | `docker/airflow/dags/factory.py`, `docker/airflow/tests/test_factory.py` | unit | `make test-airflow` exits 0 (one slot run for L3 to L7) | B1-L1 | yes |
| B1-L4a | `record`: reads the spool; each task's run id into `openlineage_run_id`; the build's events from its XCom into the spool; `detail` without them | same | unit | same | B1-L3 | yes |
| B1-L4b | `record`: posts the spool through the HTTP proxy, claims by rename, deletes on 2xx; fails as a task after the rows when a post fails or a task has no event | same | unit | same | B1-L4a | yes |
| B1-L5 | `openlineage-dbt` in dbt's lock, the newest release that installs beside dbt-core 1.12.7 (checked on PyPI by the step); the dbt-runner image's k2gen pin assertion still holds | `dbt/pyproject.toml`, `dbt/uv.lock` | unit | `make test-dbt-tree` exits 0; the image's assertion at W0-3b's build | none | yes |
| B1-L6a | The wrapper: `--openlineage-parent`; `dbt-ol build` (or the in-process processor, C2); an `openlineage.yml` in its work directory with the file transport | `docker/dbt-runner/k2_dbt.py`, `docker/dbt-runner/test_k2_dbt.py` | unit | `make test-platform` exits 0 | B1-L5 | yes |
| B1-L6b | The wrapper: events into its result line as `openlineage` (512 KiB, over it a count); build rows' `openlineage_run_id`; exit codes unchanged | same | unit | same | B1-L6a | yes |
| B1-L7 | The build task passes `--openlineage-parent` from the provider's `lineage_run_id` (an import failure passes none) | `docker/airflow/dags/factory.py`, `test_factory.py` | unit | `make test-airflow` exits 0 | B1-L4b, B1-L6a | yes |
| B1-L8 | `governance.lineage-events`' documents: the Kafka connector on the OpenLineage topic, JSON, hourly at minute 43 | `contracts/governance/lineage-events/` (new) | unit | `bash scripts/verify/ci-validate.sh <out dir>` exits 0 | B1-U1, B1-J1 | yes |
| B1-L9 | Its silver `run_event`, one row per event identity; unit tests on events B1-L10 validates | `contracts/governance/lineage-events/models/`, `unit_tests.yml` | unit, then slot | `make test-dbt SELECTOR=lineage_events` exits 0 | B1-L8, B1-L10 | yes |
| B1-L10 | OpenLineage's 2-0-2 JSON schema vendored (named without `.schema.json`, so k2gen's registry, `model.py:684`, does not load it) and a test over hand-written events | `contracts/schema/openlineage-2-0-2.json` (new), `tests/test_openlineage_schema.py` (new) | unit | `$PYTEST tests/test_openlineage_schema.py -q` passes | none | yes |
| B1-O1a | `openlineage-path.sh`: the throwaway Airflow and Redpanda, the test DAGs | `scripts/verify/openlineage-path.sh` (new) | unit | `bash -n` exits 0 | B1-L1, B1-L4b | no |
| B1-O1b | Its six claims and the cost per task | same | unit | same | B1-O1a | no |
| B1-O2 | `dbt-ol-path.sh` and its three claims | `scripts/verify/dbt-ol-path.sh` (new) | unit | `bash -n` exits 0 | B1-L6b | no |

**`as_of` day slots (D1, I-9)**

| Id | Builds | Files owned | Kind | Proof, expected line | Depends on | DP |
|---|---|---|---|---|---|---|
| B1-S1 | Slot names; slot views in `views.json` (`slotOf`, `slot`); `view_sql` takes the tag. Merges together with B1-S6a: a third parameter on `view_sql` reaches the drift check's signature branch (`catalog_drift.py:248-252`), which would pass a snapshot id as the tag | `platform/k2gen/k2gen/model.py`, `platform/k2gen/k2gen/emit/lake.py`, `platform/k2gen/tests/golden/lake/`, `test_emit_lake.py` | unit | `make test-k2gen` exits 0 | I-9 | yes |
| B1-S2 | Each slot view gets its main view's rules, adjacent and in order; a test per policy kind (mask, row scope, delay) | `emit/trino_rules.py`, its golden and test | unit | `make test-k2gen` exits 0 | B1-S1, B1-U6 | yes |
| B1-S3 | Coverage: a slot view is covered by its main view's rows | `platform/k2gen/k2gen/checks/access.py`, `test_checks_access.py` | unit | `make test-k2gen` exits 0 | B1-S1 | yes |
| B1-S4a | The wrapper's tag commit sets the day's slot and marker beside `audited`, removes the slot's old marker, asserts each ref | `docker/dbt-runner/k2_dbt.py`, `test_k2_dbt.py` | unit | `make test-platform` exits 0 | B1-S1, B1-L6b | yes |
| B1-S4b | The day's slot view narrowed and widened with the main view (ADR-061 part 5) | same | unit | same | B1-S4a | yes |
| B1-S5 | Deploy's views step: each slot view whose tag exists, over the contract's columns its snapshot holds | `scripts/deploy.py`, `tests/test_deploy.py` | unit | `$PYTEST tests/test_deploy.py -q` passes | B1-S1 | yes |
| B1-S6a | Drift: each slot view's SQL equal to the generated over its slot's columns; the signature line | `scripts/verify/catalog_drift.py`, `tests/test_catalog_drift.py` (new) | unit | `$PYTEST tests/test_catalog_drift.py -q` passes | B1-S1 | yes |
| B1-S6b | Drift: each slot tag on an audited run record's snapshot, each marker on its slot's snapshot and in its slot, no other `asof_` ref; `k2runs.audited_snapshots` | `catalog_drift.py`, `platform/runs/k2runs.py`, `platform/runs/test_k2runs.py`, `tests/test_catalog_drift.py` | unit | `make test-platform && $PYTEST tests/test_catalog_drift.py -q` exit 0 | B1-S6a | yes |
| B1-S7a | `as-of-slots.sh` claims 1 to 3 | `scripts/verify/as-of-slots.sh` (new) | unit | `bash -n` exits 0 | B1-S4b, B1-S6b | no |
| B1-S7b | Claims 4 to 6 | same | unit | same | B1-S7a | no |
| B1-S8 | The canary's slot rows (the sitting reviews them) | `tests/access/expectations.yaml` | unit | B1-A6 | B1-S3, B1-A3 | yes |

**The paged connector (D2, I-10)**

| Id | Builds | Files owned | Kind | Proof, expected line | Depends on | DP |
|---|---|---|---|---|---|---|
| B1-P1 | `page` compiles; `records` a field name or a JSON pointer; `next-link` still refused; a kinds-overlay case each | `contracts/schema/k2-v2.schema.json`, `platform/k2gen/k2gen/checks/connectors.py`, `platform/k2gen/tests/fixtures/v2/kinds/`, `test_checks_connectors.py` | unit | `make test-k2gen` exits 0 | I-10, B1-J1 | yes |
| B1-P2 | `fetch.py` reads records through a pointer and an array page; ECB's path unchanged | `docker/fetch/fetch.py`, `tests/test_fetch.py` | unit | `make test-connectors` exits 0 | I-10 | yes |

**The catalog document and the manifest (H6, M5)**

| Id | Builds | Files owned | Kind | Proof, expected line | Depends on | DP |
|---|---|---|---|---|---|---|
| B1-C1 | `k2gen dbt-tree` and `k2gen release --dbt-manifest`; model edges from the manifest's parent map, sorted, into each product's document; without the flag (CI, the spine's `release` stage) the document marks model edges not compiled | `platform/k2gen/k2gen/cli.py`, `platform/k2gen/k2gen/emit/catalog.py`, `platform/k2gen/tests/golden/catalog/`, `test_emit_catalog.py`, `test_release.py` | unit | `make test-k2gen` exits 0 | I-4 | yes |
| B1-C2 | The closures up and down over every product; edge kinds; node domain, layer and build | `emit/catalog.py`, its golden and test | unit | `make test-k2gen` exits 0; `candles-eur`'s `up` names three domains | B1-C1 | yes |
| B1-C3 | `make release`: tools (docset, dbt tree), the tag's dbt-runner image (`dbt parse`, `--network none`), tools (`k2gen release --dbt-manifest`); the same with `IMAGES=` | `scripts/deploy.py` (`compile_release`), `tests/test_deploy.py` | unit; the scratch release proves it | `$PYTEST tests/test_deploy.py -q` passes | B1-C1, B1-S5 | yes |

**Retirement (I-7)**

| Id | Builds | Files owned | Kind | Proof, expected line | Depends on | DP |
|---|---|---|---|---|---|---|
| B1-R1 | The three codes from `--usage`; a failing fixture each | `platform/k2gen/k2gen/checks/versions.py`, `cli.py`, `platform/k2gen/tests/fixtures/v2/bad/versions/`, `test_checks_versions.py` | unit | `make test-k2gen` exits 0, each fixture failing its code | I-7, B1-C1 | yes |
| B1-R2 | Deploy's preflight writes the usage file as `svc.platform` and runs the rule for each product the target retires | `scripts/deploy.py` (preflight), `tests/test_deploy.py` | unit | `$PYTEST tests/test_deploy.py -q` passes | B1-R1, B1-C3 | yes |

**Access (the sitting)**

| Id | Builds | Files owned | Kind | Proof, expected line | Depends on | DP |
|---|---|---|---|---|---|---|
| B1-A1 | The governance products' rows | `tests/access/expectations.yaml` | unit | B1-A6 | B1-U4, B1-L8 | yes |
| B1-A2 | `fx-crosses`: the ECB's terms with the modification stated, the grant, its rows | `contracts/fx-reference/fx-crosses/product.odps.yaml`, `grants.yaml`, `expectations.yaml` | unit | `make test-k2gen` exits 0; B1-A6 | B1-A1 | yes |
| B1-A3 | The canary's read rows `via: [sql, rest]` | `expectations.yaml` | unit | B1-A6 | B1-A2 | yes |
| B1-A4 | Every product's coverage listed in the pull request (D11's reading), rows added where missing | `expectations.yaml` | unit | `make test-k2gen` exits 0 over `contracts/` | B1-S8 | yes |
| B1-A5 | `make access-verify` with no argument: the live release, every row, on a throwaway | `mk/access.mk` | unit | `make -n access-verify` shows a throwaway run of `pointers/trino` | none | no |
| B1-A6 | The rows run | none | slot | `make access-verify RELEASE=<scratch release>` exits 0; `make test-access RELEASE=<scratch release>` exits 0 | B1-A4, the sitting | no |

**Tooling the soak needs before its clock**

| Id | Builds | Files owned | Kind | Proof, expected line | Depends on | DP |
|---|---|---|---|---|---|---|
| B1-T1a | `soak_diff.py`: every path classified by "Data path" (a), which I-1 freezes; unclassified fails | `scripts/verify/soak_diff.py` (new), `tests/test_soak_diff.py` (new) | unit | `$PYTEST tests/test_soak_diff.py -q` passes | none | no |
| B1-T1b | Images, one-shots by key, rules but the canary, compose per service; the two lines; `make soak-diff` | same, `mk/soak.mk` (new) | unit | same; one change of each class and an unclassified path reported | B1-T1a | no |
| B1-T2 | `soak-measure.sh`, daily: snapshots per table, Lakekeeper's memory, the run record's data files, each landing's size, each against a threshold | `scripts/verify/soak-measure.sh` (new) | unit | `bash -n` exits 0 | none | no |
| B1-T3 | `chain_times.py`: p50 and p90 with n per step from run records as `svc.platform`, clean and overlapped by `soak-overlaps.log` | `scripts/verify/chain_times.py` (new), `tests/test_chain_times.py` (new) | unit | `$PYTEST tests/test_chain_times.py -q` passes | none | no |
| B1-T4a | The run stage's claim 23 (a test principal's query in `query_usage` after one run) and `usage-tick.sh`, with `--live` | `scripts/verify/run-path.sh`, `scripts/lib/run-path-lib.sh`, `scripts/verify/usage-tick.sh` (new) | unit | `bash -n` exits 0 | B1-U2, B1-U5, B1-J2 | no |
| B1-T4b | Claim 24: a build's events in its result, posted by the factory's helper, landed and built into `run_event`, a repost deduplicated | same two files | unit | same | B1-T4a, B1-L4b, B1-L9 | no |
| B1-T5a | Rehearsal section 7c, in FAST too: a fixture product of a new domain deployed onto the rehearsal (the merge path), verified, its DAG created paused; it takes a branch's product instead when given one (W4-7h) | `scripts/verify/deploy_rehearsal.py` | unit | `python3 -m py_compile scripts/verify/deploy_rehearsal.py` exits 0 | none | no |
| B1-T6 | W0-7's prediction | none (the pull request) | unit | `chain_times.py` prints p50 and p90 per step; the prediction under 200 s, or the escape moved into B1 | B1-T3, W0-2, W0-3a | no |

**B1's gate and deploy**

| Id | What | Kind | Proof, expected line | Depends on |
|---|---|---|---|---|
| B1-V1 | B1's own adversarial review, of B1 alone: access (the slot rules, the governance readers, `fx-crosses`' grant), identity (the listener's two identities, the new principals), secrets (none in events, the spool, the result line), deploy (the views step, `compile_release`, the preflight), data correctness (the tag commit, the JSON audit, the paged stop, the pointer); findings carried into the phase 006 audit | review | its table holds; `$DOCGATES` pass | every B1 step |
| B1-V2 | Fixes: critical, high, and any medium that silently produces wrong data, each on its own profile | per fix | per fix | B1-V1 |
| B1-M1 | Merge point: `make test`; `FULL=1 make spine-e2e` with W0-8's log; a scratch `make release` against real images | slot | `make test` exits 0; `spine-e2e: PASS in <s> s (full rehearsal)`; the scratch release prints its id | B1-V2, B1-A6 |
| B1-D1 | Live, the clock: `make restore-prune` already run and the next `maintain` clean; `make backup`; `make password PRINCIPAL=dbt_query_usage TO_FILE=1`, the same for `pub_query_usage`, `dbt_lineage_events`, `pub_lineage_events`; `make api-key PRINCIPAL=p.canary-full TO_FILE=1` and the other two canary readers; the live checkout at tag `v3.0.0-alpha.8-rc.1`; `docker compose up -d --force-recreate --no-deps redpanda-init` before the deploy, so the topics exist when Trino's listener starts (deploy never reruns it, its script a checkout mount, `docker-compose.yml:1249-1250`); `make release`; `make deploy` (drains, restarts Trino, recreates the Airflow services); `make release-verify`; both governance DAGs unpaused and triggered at once (A-L4's alert output recorded); **the clock starts** at the verify | live | `make release-verify` exits 0; both first runs audited | B1-M1 |
| B1-D2 | Live checks: `bash scripts/verify/usage-tick.sh --live` (one manual `query_usage` run, counted); `make access-verify LIVE=1`; `make access-verify` (no argument: a throwaway, logged); `bash scripts/verify/delete-files.sh` (the soak's baseline); `bash scripts/verify/soak-measure.sh` (day 0); the next day-slot publish seen by the drift check | live | `usage-tick: 0 FAIL`; both access runs exit 0; `delete-files` exit 0 | B1-D1 |

**B1 counts:** 10 interfaces and 56 build steps, every one written with no container, 39 of them DP; 12 slot
rows before B1-M1 (about 19 container jobs, the queue below); then the review, its fixes, B1-M1 and the two
live steps.

## The soak window: the rest of 006, REST, the demo

Nothing here is DP. Each deploy is `make release`, `make soak-diff` (its `data path SAME` line in the deploy's
notes), `make deploy`, `make release-verify`.

**Wave 2: the rest of 006** (built beside B1 from the moment I-4 and I-6 freeze; rides B1's rc if merged by
B1-M1, otherwise deployed at W2-9)

| Id | Builds | Files owned | Kind | Proof, expected line | Depends on |
|---|---|---|---|---|---|
| W2-1 | `GET /v1/lineage/{product}?direction=up\|down`: the document's closure with the site's run facts and their time; 400 on a bad direction, 404 unknown | `services/k2-api/k2api/app.py`, `services/k2-api/tests/test_lineage.py` (new) | unit | `make test-api` exits 0 | I-4 |
| W2-2 | The lineage diagram: layered inline SVG, every text escaped, no script | `platform/catalog-site/lineage_svg.py` (new), `platform/catalog-site/test_lineage_svg.py` (new) | unit | `make test-platform` exits 0 | I-6 |
| W2-3 | The search page: every product, table, column and join key, linked, usable with script off | `platform/catalog-site/search.py` (new), `platform/catalog-site/test_search.py` (new) | unit | `make test-platform` exits 0 | I-6 |
| W2-4 | The filter script, written from a string in `search.py`: same-origin, no inline code, no network call | same files | unit | same | W2-3 |
| W2-5a | Page facts: each test's newest status by name, the last builds' outcomes | `platform/catalog-site/k2site.py` (`read_facts`), `test_k2site.py` | unit | `make test-platform` exits 0 | I-6 |
| W2-5b | Page facts: the snapshots the newest build read, usage counts over 30 days (counts only), the run-facts file for the route | same | unit | same | W2-5a |
| W2-6a | The sections on each page and the index (lineage, quality, usage, search link) | `k2site.py` (sections, `page`), `test_k2site.py` | unit | `make test-platform` exits 0 | W2-2, W2-4, W2-5b |
| W2-6b | The catalog's CSP: `script-src 'self'` added | `services/k2-api/k2api/app.py`, `services/k2-api/tests/test_site.py` | unit | `make test-api` exits 0 | W2-1 |
| W2-7 | `catalog-site.sh`: every product and column in the search index; each page's lineage, quality and readers; exactly one script, the generated file | `scripts/verify/catalog-site.sh` | unit | `bash scripts/verify/catalog-site.sh` prints `catalog-site: <n> products, <m> pages, 0 failures` and its planted-secret line | W2-6a, W2-6b |
| W2-8 | `retention.sh`: a fixture table at one day's retention, `maintain` two days on, its old snapshots expired and the newest kept, the record naming them (no dependency on the live deploy) | `scripts/verify/retention.sh` (new), `scripts/lib/retention_probe.py` (new) | unit, then slot | `bash scripts/verify/retention.sh <release>` prints `retention: 4 PASS, 0 FAIL` | none |
| W2-9 | If W2 missed B1's rc: merge point M2 (fast `make spine-e2e` under the memory rule, a scratch release), a SAME deploy; then the lineage `curl`, `catalog-site.sh <release dir> <site dir>` | slot, live | `soak-diff: data path SAME`; the route names `fx-reference`, `market-analytics` and `reference-data`; `catalog-site: ... 0 failures` | W2-1 to W2-8 |
| W2-10 | The phase 006 audit (`/audit`) at pull request open, B1-V1's findings carried in, and the review round of what B1-V1 did not cover | review | the audit's table holds; `$DOCGATES` pass | W2-7, B1-D2 |
| W2-11a | Documents: ADRs (usage capture from Trino's listener; lineage events from the run path; retention as code; readers' `as_of` through day-slot views, extending ADR-061, whose status line names it), next free numbers from ADR-064; ADR-028's Outcome for section 12 | `docs/adr/` | unit | `$DOCGATES` pass | W2-10 |
| W2-11b | Chapter 26 (metadata and standards) with the privacy note (D5, M11); the access chapter's line on the CSP (`docs/architecture/22-access-and-identity.md`); the runbook widened to verify access end to end | `docs/architecture/26-*.md` (new), `22-access-and-identity.md`, `docs/runbooks/verify-access-after-a-release.md` | unit | `$DOCGATES` pass | W2-10 |
| W2-11c | The interface notes' amendments, `CLAUDE.md`, `README.md`, `docs/development/spine-e2e.md`, `CHANGELOG.md` | those files | unit | `$DOCGATES` pass | W2-10 |
| W2-12 | The tag: the 006 pull request merged on green CI; `v3.0.0-alpha.8`; release, SAME, deploy, verify. B1-M1's FULL run stands for the tag when the commits differ in `docs/**` and top-level Markdown only, which no stage reads; otherwise a FULL run under the memory rule, or, if the rule forbids it, the tag waits for the soak's end | slot, live | `soak-diff: data path SAME`; `make release-verify` exits 0 | W2-11c |

**Wave 3: REST complete (007)**

| Id | Builds | Files owned | Kind | Proof, expected line | Depends on |
|---|---|---|---|---|---|
| W3-1 | State headers and 410 on the product, contract, data and lineage routes | `app.py`, `services/k2-api/tests/test_metadata.py`, `test_data.py` | unit | `make test-api` exits 0 | I-5, W2-6b |
| W3-2a | The cursor: token, `next`, the expanded key predicate with bound values | `app.py`, `test_data.py` | unit | `make test-api` exits 0 | W3-1 |
| W3-2b | `snapshot_moved` on a moved tag, `result_too_large` with no key; a walk over a fake table repeating and skipping nothing | same | unit | same | W3-2a |
| W3-3a | `as_of`: the base's `$refs` as `svc.api`, the newest marker at or before the date in the window, 422 otherwise and for a `main`-ref output | `app.py`, `test_data.py` | unit | same | W3-2b, I-9 |
| W3-3b | `as_of`: the slot view read as the caller, refs read again for a move, the cursor pinned to the slot, `asOf` in the page | `app.py`, `services/k2-api/openapi.yaml` (wording), `test_data.py` | unit | `make test-api && $PYTEST tests/test_frozen_interfaces.py -q` exit 0 | W3-3a |
| W3-4a | A key's revocation alone: `principal-secret.py api-key --revoke`, `make api-key-revoke PRINCIPAL=` | `scripts/principal-secret.py`, `tests/test_principal_secret.py`, `mk/api.mk` (new) | unit | `$PYTEST tests/test_principal_secret.py -q` passes | I-5 |
| W3-4b | The key record (R2): one line in `<releases root>/key-log.jsonl` for every issue, rotation, revocation and removal, of a key or a password, under an exclusive flock and fsynced, after the secret file is written; tests: exactly I-5's fields, the operator and the time present, no value equal to or holding the key, the password or either hash, a failed write leaving the secret change refused | `scripts/principal-secret.py`, `tests/test_principal_secret.py` | unit | `$PYTEST tests/test_principal_secret.py -q` passes | W3-4a |
| W3-5a | `key-rotation.sh`: a throwaway k2-api over a throwaway lake and a scratch releases root: key 1 answered; `make api-key ROTATE=1`, then polling every 0.25 s: key 1 401 and key 2 200 within the 10 s bound, the time printed; `make api-key-revoke`: key 2 401 within the bound; the key record holding issue, rotate and revoke lines for the principal, with operator and time and no secret; `--live` the same on the canary's key | `scripts/verify/key-rotation.sh` (new) | unit | `bash -n` exits 0 | W3-4b |
| W3-5b | Its run | slot | `bash scripts/verify/key-rotation.sh <release>` prints `key-rotation: 5 PASS, 0 FAIL` with the measured delays under the bound | W3-5a |
| W3-6a | `api_verify.py`: every route answers; REST equal to SQL for every `via: rest` row, importing the access suite's REST leg and never editing `scripts/access_verify.py` (M12) | `scripts/api_verify.py` (new), `tests/test_api_verify.py` (new) | unit | `$PYTEST tests/test_api_verify.py -q` passes | W3-3b |
| W3-6b | A retired fixture 410 (planted in a scratch copy, never a real product); a cursor walk against SQL's ordered rows | same | unit | same | W3-6a |
| W3-6c | `as_of`: a slot date's rows equal SQL's on its slot view; an `as_of` before a rollback returns no failed row (a planted failing build moved no slot); `RELEASE=`, `LIVE=1`; `make api-verify` | same, `mk/api.mk` | unit | same | W3-6b, W3-4a |
| W3-7 | Its first run on a throwaway | slot | `make api-verify RELEASE=<scratch release>` prints `api-verify: <n> PASS, 0 FAIL` | W3-6c |
| W3-8 | spine-e2e's stage `api-verify` after `access-verify` | `scripts/verify/spine-e2e.sh` | slot | `ONLY="api-verify" make spine-e2e` prints `PASS api-verify` | W3-7 |
| W3-9 | Merge point M3: `make test`, fast `make spine-e2e` (memory rule), a scratch release; a SAME deploy; `make api-verify LIVE=1`; `bash scripts/verify/key-rotation.sh --live` | slot, live | `soak-diff: data path SAME`; `api-verify: ... 0 FAIL`; `key-rotation: 5 PASS, 0 FAIL` | W3-1 to W3-8 |

**Wave 4: the demo and the final build (007)**

Two prepared branches (R4): `demo/world-gdp`, merged once after the soak and kept, and `demo/world-population`,
cut from its head after W4-2, deployed from a release candidate at each showing and never merged; it merges
`demo/world-gdp` in after each change there (a merge, never a rebase), so its pull request shows its own product
alone.

| Id | Builds | Files owned | Kind | Proof, expected line | Depends on |
|---|---|---|---|---|---|
| W4-1a | On `demo/world-gdp`: the domain in `contracts/domains.yaml` and `.github/CODEOWNERS`; the product file (public-API, `page`, records `/1`, allowed host, schedule, the terms W0-5a quoted, the licence link), bronze and silver contracts, the grant to `p.analyst-a` | branch: `contracts/domains.yaml`, `.github/CODEOWNERS`, `contracts/macro-economy/world-gdp/` (new) | unit | `bash scripts/verify/ci-validate.sh <out dir>` exits 0 on the branch | W0-5, B1-P1 |
| W4-1b | On `demo/world-population`, cut from W4-1a's head: the second product's documents (the same parser and terms, no grant) | branch: `contracts/macro-economy/world-population/` (new) | unit | the same, on that branch | W4-1a, W4-2 |
| W4-2 | The domain's parser and audits, one module for both products; a hand-written synthetic page in the publisher's shape, in `tests/fixtures/SHA256SUMS` through `scripts/make-synthetic-fixtures.py` | `demo/world-gdp`: `domains/macro-economy/` (new), `tests/fixtures/` | unit | `make test-platform` exits 0 | W4-1a |
| W4-3a | `world-gdp`'s model and unit tests | `demo/world-gdp`: `contracts/macro-economy/world-gdp/models/`, `unit_tests.yml` | slot | `make test-dbt SELECTOR=world_gdp` exits 0 | W4-1a |
| W4-3b | `world-population`'s model and unit tests | `demo/world-population`: its `models/`, `unit_tests.yml` | slot | `make test-dbt SELECTOR=world_population` exits 0 | W4-1b |
| W4-4a | `world-gdp`'s access rows (the sitting reviews them) | `demo/world-gdp`: `tests/access/expectations.yaml` | slot | `make access-verify RELEASE=<branch scratch release>` exits 0 | W4-3a, B1-A4 |
| W4-4b | `world-population`'s rows: denials only | `demo/world-population`: `tests/access/expectations.yaml` | slot | the same on its branch | W4-3b, W4-4a |
| W4-5a | `onboard-rehearsal.sh` (M6): on the run-path machinery, a branch's product with a real paged fetch (owner-approved), landed, audited, built, read through SQL and REST (as `p.analyst-a` for `world-gdp`, its denials for `world-population`), its page rendered; the factory builds the branch's DAG | `scripts/verify/onboard-rehearsal.sh` (new) | unit | `bash -n` exits 0 | W4-2 |
| W4-5b | Its runs on both branches, and each through `ONLY="release access-verify run" make spine-e2e` | slot | `onboard-rehearsal: <n> PASS, 0 FAIL` twice; three PASS lines twice | W4-3a, W4-3b, W4-4b, W4-5a |
| W4-6a | `make demo`, moments (a) and (b): products of the live release that the baseline lacks, each one's newest `audited` run record under the live release's id and its page's status; with none, the newest onboarded product's (`world-gdp` once merged); the canary's page and SQL equal to REST as `p.canary-full` | `scripts/demo.py` (new), `tests/test_demo.py` (new), `mk/demo.mk` (new) | unit | `$PYTEST tests/test_demo.py -q` passes | W3-6a, W2-1, I-8 |
| W4-6b | Moments (c) and (d): the live suite's delayed and full canary rows; the two chaos scripts on throwaway lakes of the live release, and the lineage route's three domains for `candles-eur`; exit 0 when all four hold | same | unit | same | W4-6a |
| W4-7a | `make demo-baseline RELEASE=`: the record written in a tools one-shot | `scripts/demo.py`, `mk/demo.mk`, `tests/test_demo.py` | unit | same | W4-6b |
| W4-7b | `make demo-reset`, part 1: refused without a baseline and for any product the baseline holds; `make backup`; the product's DAG paused and its running task waited for, through deploy's Airflow command path | same | unit | same | W4-7a |
| W4-7c | Part 2: `make drop` of the product's namespaces in its domain's warehouse and of `k2.<fence>`, and of its landing prefix, each with its backup (`scripts/drop.sh:17-18`); only then `make deploy RELEASE=<baseline>` (contradiction 28) | same | unit | same | W4-7b, W4-7e |
| W4-7d | Part 3: the DAG deleted (`airflow dags delete <id> -y`); its spool directory removed; `make principal-remove` of `dbt_<fence>` and `pub_<fence>` (the key record gains their `remove` lines); R3: `make release-verify` exits 0 and its drift lines name no DRIFT or LEFT relation of the product, `SHOW CATALOGS` printed as `svc.catalog` over TLS | same | unit | same | W4-7c |
| W4-7e | `make drop TARGET=landing:<domain>/<product>`: a prefix of `k2-landing`, with the same copy, compare and backup | `scripts/drop.sh`, `docs/runbooks/drop-and-rebuild.md` (its target line), `tests/test_drop.py` (new) | unit | `$PYTEST tests/test_drop.py -q` passes | none |
| W4-7f | `scripts/drop.sh` and `scripts/backup-lake.sh` take the MinIO container (`K2_MINIO_CONTAINER`, default `k2-minio`, unchanged when unset); `make demo-reset PROJECT=` refuses a project whose containers do not all carry its name, so the rehearsal never reaches the live stack | `scripts/drop.sh`, `scripts/backup-lake.sh`, `scripts/demo.py`, `tests/test_drop.py`, `tests/test_demo.py` | unit | `$PYTEST tests/test_drop.py tests/test_demo.py -q` passes | W4-7e, W4-7d |
| W4-7g | Rehearsal section 7d: on 7c's baseline, a second product's release deployed, the baseline's deploy refused while its storage is held, `make demo-reset PROJECT=k2-rehearsal`, verify clean; run twice. The stand-in scheduler gains `dags delete` | `scripts/verify/deploy_rehearsal.py` | unit | `python3 -m py_compile scripts/verify/deploy_rehearsal.py` exits 0 | W4-7f, B1-T5a |
| W4-7h | Its run with the two real branches: 7c with `world-gdp` (one real merge path), 7d with `world-population` (the cycle twice); a throwaway compose project, under the memory rule, else after the soak | slot | `make deploy-rehearsal FAST=1` exits 0, its `7c` and `7d` lines PASS | W4-7g, W4-5b |
| W4-8 | A dry run of `make demo` on the live release, read-only plus two throwaways, logged | slot | `make demo` exits 0, (a) saying no onboarded product yet | W4-7d |
| W4-9 | `make screenshots` gains the catalog index, a product page, `candles-eur`'s lineage (metadata only), the search page, a REST answer of the canary | `scripts/screenshots/shots.py`, `scripts/screenshots/capture.py` | unit | `python3 scripts/screenshots/check.py --since <date>` after W5-2's capture exits 0 | D9 |
| W4-10 | The recording: Playwright video of the browser moments, `script --log-timing` of the terminal | `scripts/screenshots/capture.py` (`--record`) | unit | `python3 scripts/screenshots/capture.py --help` lists it | W4-9 |
| W4-11 | The phase 007 review round and audit at pull request open | review | the audit's table holds; `$DOCGATES` pass | W4-8, W4-7h |
| W4-12a | The walkthrough `docs/operations/demo.md`: what to say and run at each moment, the merge once and the showings after it, results read live | that file | unit | `$DOCGATES` pass | W4-11 |
| W4-12b | Runbooks: a key's issue, rotation, revocation and the key record in `create-or-rotate-a-principal.md`; `run-and-reset-the-demo.md` (new) | those files | unit | `$DOCGATES` pass | W4-11 |
| W4-12c | `README.md` pointing at the walkthrough; `CLAUDE.md`, `CHANGELOG.md`, `spine-e2e.md`, the interface notes | those files | unit | `$DOCGATES` pass | W4-11 |
| W4-13 | Merge point M4: `make test`; one `make spine-e2e`, FULL under the memory rule, else fast; a scratch release; the 007 pull request merged on green CI; tag `v3.0.0-beta.1-rc.<n>` on `main`; a SAME deploy. Not yet the final build: that is `world-gdp`'s merge (W5-2) | slot, live | `soak-diff: data path SAME`; `make release-verify` exits 0 | W4-12c, W3-9 |

**What restarts the 12 hours** (they run on W5-2's release, from W5-3's reset): `soak-diff`'s `serving` line
CHANGED against that release (k2-api, the site, `compiled/catalog/**`, `compiled/api/**`), any other release
deployed, or any DP change. `docs/**`, operator scripts and tests but `expectations.yaml` do not.

## After the soak

| Id | What | Kind | Proof, expected line | Depends on |
|---|---|---|---|---|
| W5-1a | Soak-end report (H4), part 1: `bash scripts/verify/delete-files.sh` against B1-D2's baseline; landing growth (Kraken, usage, lineage) from `soak-measure.sh`'s daily lines | live (read-only) | `delete-files` exit 0; growth per day printed | the 48 hours |
| W5-1b | Part 2: `chain_times.py`, p50 and p90 with n per step, for clean runs and for overlapped ones; plan 004's rule read against them | unit (read-only) | p90 per chain DAG under 200 s, or "Data path" (d) | W5-1a |
| W5-1c | Part 3: `/benchmark-report`, `docs/benchmarks/<date>.md`, the command per row | unit | `$DOCGATES` pass | W5-1b |
| W5-2 | The one real onboarding, recorded (R4): `make backup`; `make password PRINCIPAL=dbt_world_gdp TO_FILE=1` and `pub_world_gdp`; the pull request of `demo/world-gdp` opened, `gh pr checks <n>` green, the `k2gen diff` on its run's summary page, merged with a merge commit; tag `v3.0.0-beta.1-rc.<n>` on `main`; `make release`; `make release-diff RELEASE=<id>` naming `world-gdp` alone; `make deploy` (a new domain: lake-init, Trino restarts); `make release-verify`; the DAG unpaused and triggered, its first run audited; `curl -s -o /dev/null -w '%{http_code}\n' 127.0.0.1:8095/catalog/macro-economy/world-gdp/`; `make demo`; `make demo-baseline RELEASE=<id>`: the final beta build | live | each exits 0; the page `200`; (a) names its run record | W5-1c, W4-13 |
| W5-3 | The showing cycle, live and recorded (R4): `make password` for `dbt_world_population`, `pub_world_population`; the pull request of `demo/world-population` opened, its checks shown; its head tagged `v3.0.0-beta.1-rc.<n+1>`, `make release`, `make deploy` (rules, DDL and a DAG; no Trino restart), verify, the DAG triggered, its first run audited, its page `200`; `make demo`; `make demo-reset` (W4-7b to W4-7d, each drop's backup timed, M9: the daily backup took 6 s on 2026-11-29, `journalctl --user -u k2-backup.service`); the pull request closed unmerged; `make demo && make demo` | live | each exits 0; `make demo-reset` ends with `make release-verify` exit 0 and no DRIFT or LEFT line of `world-population`; `make demo` twice in a row | W5-2 |
| W5-4 | **The 12 hours start** at W5-3's verify, on W5-2's release redeployed by the reset; inside them: W5-5 and W5-6, nothing else deployed | live | `make release-status` names W5-2's release | W5-3 |
| W5-5 | The recordings and screenshots of W5-2 and W5-3 named in the walkthrough | `docs/operations/demo.md` | unit | `$DOCGATES` pass | W5-3 |
| W5-6 | `FULL=1 make spine-e2e` on the exact commit to be tagged (M10), beside the stack under the memory rule, else after the 12 hours | slot | `spine-e2e: PASS in <s> s (full rehearsal)` | W5-5 |
| W5-7 | The 12 hours end with no change | unit | `make soak-diff RELEASE=<live> FROM=<W5-2 id>` prints both lines SAME | W5-4 + 12 h |
| W5-8 | Tag `v3.0.0-beta.1` on `main` (W5-6's commit); `make release`; `make soak-diff RELEASE=<beta.1> FROM=<W5-2 id>` both lines SAME; `make deploy RELEASE=v3.0.0-beta.1 && make release-verify`; plan 007's `curl` of `world-gdp`'s page `200` on the tag; no open critical or high finding in either audit | live | `make release-verify` exits 0; `200` | W5-6, W5-7 |

Against B1's release, `v3.0.0-beta.1`'s data path differs by `world-gdp` alone, by design: `make release-diff`
names it as W5-2's only product change. The shared data path has its 48 hours; `world-gdp`'s own path has the 12
hours (its daily DAG may fire once in them) and W4-5b's and W4-7h's real fetches. The paged branch of `fetch.py`
first runs live at W5-2; the soak ran its unchanged `none` branch.

The audience session is a named dependency: W5-2 and W5-3 are the four moments shown live on this host and
recorded; if the owner wants people present, one of them is that session and the tag waits for it.

## Access rows and grants for one sitting

All in B1 (rules and documents are DP) but the last group, on the two World Bank branches (R4).

1. **`fx-crosses` (D11):** its product file gains the ECB's terms: redistribution allowed, attribution "Source:
   European Central Bank", the modification stated (cross rates computed from the ECB's reference rates), as
   the ECB's terms ask (`contracts/fx-reference/ecb-fx-rates/product.odps.yaml:98-103`); `grants.yaml` grants
   `p.analyst-a` `full_reader` on `fx_rates_daily`. Rows: `p.analyst-a` reads
   `fx_reference.fx_crosses.fx_rates_daily` `via: [sql, rest]` with every column; `p.canary-full` denied it;
   `p.analyst-a` denied its base and the base's `$files`.
2. **`governance.query-usage`:** no grant. Rules: `svc.catalog` and `svc.platform` SELECT on its reader view.
   Rows: both read it (platform-held, so they run live); `p.analyst-a` and `p.canary-full` denied the view;
   the base, the bronze and the landing denied.
3. **`governance.lineage-events`:** no grant. Rule: `svc.catalog` reads its reader view. Rows as for usage, with
   `svc.platform` denied.
4. **Day slots (D1):** each role's read on one slot view of the canary's `events`, under the same policy as the
   main view (`p.canary-full` every column; `p.canary-delayed` the 20-minute delay and `note` null;
   `p.canary-scoped` its region); the slot's base denied; `FOR VERSION AS OF` on a slot view an error; the
   comment at `tests/access/expectations.yaml:80` reworded ("no time travel on any view; a past day is its
   slot view, under the same policy"), its two rows (`:81-82`) unchanged. The coverage rule: a slot view is covered by its main
   view's rows, the rules emitter's test proving the slot's rules equal the main view's.
5. **The canary over REST:** its read rows `via: [sql, rest]`, and `make api-key PRINCIPAL=<canary reader>
   TO_FILE=1` for its three readers on live, for `make demo` and `make api-verify LIVE=1`.
6. **The writers B1 adds:** `dbt_query_usage`, `pub_query_usage`, `dbt_lineage_events`, `pub_lineage_events`,
   compiled from the products as every builder and publisher is.
7. **The catalog's CSP:** `script-src 'self'` on `/catalog/` only (D6); `/dbt-docs/` unchanged.
8. **Restated, unchanged:** the five Kraken-derived products and `candles-eur` keep no grant, their denial rows
   standing; governance products platform-team only.
9. **For the record (M11):** Redpanda has no ACLs, so any container on `k2-net` can read and write the two
   governance topics for their 48 hours; a forged usage event can only delay a retirement, which fails closed.
10. **On the two branches (R4):** `macro-economy.world-gdp`, merged at W5-2 and kept in `v3.0.0-beta.1`, grants
    `p.analyst-a` `full_reader` once W0-5a's terms are recorded; its read row `via: [sql, rest]`; its base,
    bronze and landing denied. `macro-economy.world-population`, deployed only from release candidates and never
    merged, grants nobody: denial rows only, so no showing changes any reader's access.

## The slot queue

One container job at a time; the daily backup timer runs at 04:30 UTC (`systemctl --user list-timers`; the
site timer, 05:15 UTC once installed), so no slot job is started between 04:15 and 05:00 UTC.

| # | Job | Minutes | When |
|---|---|---|---|
| 1 | W0-1 `usage-listener.sh` | 15 | after B1-U3b |
| 2 | W0-2 `kafka-path.sh` j, a, b, c | 30 | after B1-J3 |
| 3 | `make test-airflow` | 10 | after B1-L7 |
| 4 | W0-3a `openlineage-path.sh` | 20 | after B1-O1b |
| 5 | W0-3b `dbt-ol-path.sh` | 20 | after B1-O2 |
| 6 | W0-5b the World Bank fetch | 10 | after B1-P2 |
| 7 | `make test-dbt SELECTOR=query_usage`, `=lineage_events` | 15 | after B1-U5, L9 |
| 8 | W0-6 `as-of-slots.sh` | 20 | after B1-S7b |
| 9 | B1-A6 `access-verify`, `test-access` | 20 | after the sitting |
| 10 | `ONLY="run" make spine-e2e` (claims 23, 24) | 35 | after B1-T4b |
| 11 | `make deploy-rehearsal FAST=1` (7c) | 15 | after B1-T5a |
| 12 | reruns after B1-V2 | 45 | after the fixes |
| 13 | B1-M1: `make test`, FULL `make spine-e2e` with W0-8's log, a scratch release | 155 | the merge |
| 14 | B1-D1, B1-D2 live: **the clock starts** | 70 | |
| 15 | W2-8 `retention.sh`; W2-9 if needed (fast spine-e2e, scratch, deploy) | 15 (+100) | soak |
| 16 | W2-12 alpha.8: release, deploy | 15 | soak |
| 17 | W3-5b, W3-7, W3-8 | 50 | soak |
| 18 | W3-9 M3 | 120 | soak |
| 19 | W4-3a, W4-3b, W4-4a, W4-4b, W4-5b (both branches) | 120 | soak |
| 20 | W4-7h: rehearsal 7c with `world-gdp`, 7d with `world-population` twice | 30 | soak, under the memory rule |
| 21 | W4-8 `make demo` dry run | 15 | soak |
| 22 | W4-13 M4 | 145 | soak |
| 23 | W5-1a, W5-2, W5-3 live: the merge, the cycle | 240 | after the 48 hours |
| 24 | W5-6 FULL on the tag's commit | 110 | inside the 12 hours, under the memory rule |
| 25 | W5-8 the tag's release and deploy | 30 | after the 12 hours |

About 90 container jobs in all, counting each throwaway, build, deploy and backup: about 30 before the clock,
32 in the soak, 28 after it. During the soak, each row is logged in `soak-overlaps.log`.

**Parallel, no container:** I-1 to I-10 at once; then the B1 streams side by side (usage, JSON, lineage, slots,
paged, catalog, retirement, access, tooling), each stream's steps in the order its shared files give; W2-1 to
W2-7 from I-4 and I-6 on, beside B1; W3-4a, W3-4b beside W3-1 to W3-3; W3-6a after W3-3b; W4-1a, W4-2, then
W4-1b on the branches; W4-6a to W4-7d in order, W4-7e then W4-7f beside them, W4-7g after W4-7f; W4-9, W4-10;
every document step from what has run.

```mermaid
flowchart LR
  D["Decisions and interfaces"] --> W0["Wave 0 proofs"]
  W0 --> B1["B1: every data-path change<br/>review, FULL, rc.1"]
  B1 --> SK["48 h soak from B1's deploy"]
  B1 -.->|"SAME deploys"| A8["Rest of 006, alpha.8"]
  A8 -.-> R["REST complete"]
  R -.-> FB["Demo prep, M4"]
  SK --> RP["Soak report"]
  FB --> RP
  RP --> OB["world-gdp merged once:<br/>the final build"]
  OB --> CY["Showing cycle and reset"]
  CY --> TW["12 h on the final build,<br/>FULL on the commit"]
  TW --> TAG["v3.0.0-beta.1"]
```

*Reading guide.* A solid arrow: the later box cannot start before the earlier one ends. A dashed arrow: work
built and deployed while the soak runs, each deploy one `make soak-diff` calls SAME. The merge and the showing
wait for the 48 hours and the soak's report, since a new domain's deploy is a data-path event by design; the 12
hours run on what the merge made, after the showing's reset returns it.

## Shared files: who edits, in what order

| File | Steps, in order | Rule |
|---|---|---|
| `docs/development/phase-001-interfaces.md` | I-1 to I-10, then W2-11c, W4-12c | dated sections appended |
| `services/k2-api/openapi.yaml` | I-4, I-5, W3-3b | additive; `tests/test_frozen_interfaces.py` validates it |
| `services/k2-api/k2api/app.py` | W2-1, W2-6b, W3-1, W3-2a, W3-2b, W3-3a, W3-3b | in order |
| `scripts/deploy.py` | B1-S5, B1-C3, B1-R2 | in order, all in B1 |
| `docker/dbt-runner/k2_dbt.py` | B1-L6a, B1-L6b, B1-S4a, B1-S4b | in order |
| `docker/airflow/dags/factory.py` | B1-L3, B1-L4a, B1-L4b, B1-L7 | in order |
| `contracts/schema/k2-v2.schema.json`; `checks/connectors.py` | B1-J1, B1-P1 | in order |
| `platform/k2gen/k2gen/emit/trino_rules.py` | B1-U6, B1-S2 | in order |
| `platform/k2gen/k2gen/emit/catalog.py`; `cli.py` | B1-C1, B1-C2; B1-C1, B1-R1 | in order |
| `emit/lake.py` with `catalog_drift.py` | B1-S1 and B1-S6a merge together; then B1-S6b | one merge |
| `tests/access/expectations.yaml` | B1-A1, B1-A2, B1-A3, B1-S8, B1-A4; W4-4a, W4-4b on their branches | rows appended; the sitting reviews every row |
| `scripts/verify/run-path.sh`, `scripts/lib/run-path-lib.sh` | B1-T4a, B1-T4b | claims 23 and 24 appended |
| `platform/catalog-site/k2site.py` | I-6, W2-5a, W2-5b, W2-6a | docstring, facts, sections |
| `scripts/demo.py`, `mk/demo.mk`, `tests/test_demo.py` | W4-6a, W4-6b, W4-7a, W4-7b, W4-7c, W4-7d, W4-7f | in order |
| `scripts/drop.sh`, `tests/test_drop.py`; `scripts/backup-lake.sh` | W4-7e, W4-7f; W4-7f | in order |
| `scripts/verify/deploy_rehearsal.py` | B1-T5a, W4-7g | 7c, then 7d |
| `scripts/principal-secret.py`, `tests/test_principal_secret.py` | W3-4a, W3-4b | in order |
| `mk/api.mk` | W3-4a, W3-6c | one target block each |
| `contracts/domains.yaml` | B1-U1; W4-1a on `demo/world-gdp` | the new domain reaches `main` with W5-2's merge; `demo/world-population` adds no domain |
| `CLAUDE.md`, `README.md`, `CHANGELOG.md` | W2-11c, W4-12c | the document steps only |

## spine-e2e at each merge point

| Stage | Gains | When |
|---|---|---|
| `release` | the two governance products; the manifest's edges (`make release`'s `dbt parse` runs in the scratch release, not this stage, which runs `k2gen` in `uv`); the onboarding product on its branch only | B1-M1; W4-5b |
| `access-verify`, `test-access` | the governance rows, the slots', the canary's REST rows, `fx-crosses`' grant | B1-M1 |
| `api-verify` (new) | every route, REST equal to SQL, the retired fixture's 410, a cursor walk, `as_of` | W3-9 on |
| `rules` | its throwaway Trino starts with the listener and no broker (W0-1) | B1-M1 on |
| `run` | claim 23 (usage within one run), claim 24 (lineage events landed, valid, deduplicated); every build through `dbt-ol` and the slots | B1-M1 on |
| `rehearsal` | section 7c | B1-M1 on |

FULL runs: B1-M1 (beside the live stack before the soak, with W0-8's log), W4-13 if the memory rule allows,
W5-6 on the exact commit of the tag (inside the 12 hours under the same rule, else after them).

## The soak

**Before the clock:** `v3.0.0-alpha.7` live with its exit held: `maintain` and the hourly run-record expiry
clean, and `make restore-prune` run on live, since until then each daily `maintain` of a product with a restore
table fails (`CHANGELOG.md:165-167`); then B1-D1 verified, both governance DAGs' first runs audited, Redpanda
holding both topics, B1-D2's baselines taken.

**What restarts it:** a deploy whose release `make soak-diff` does not call `data path SAME`; any live operation of
the data-path list; a soaked product's bronze stuck for 30 minutes, as in phase 004; a pruned build cache.

**What does not:** every SAME deploy; throwaway jobs beside the stack (each logged); a manual run of a soaked DAG
(`usage-tick.sh --live` triggers `query_usage` once), counted and named in the report.

**Measured daily** from the clock's start: `soak-measure.sh` (snapshot counts per table, Lakekeeper's memory,
the run record's data files, each landing's size, each with its threshold); the chain's run times by
`chain_times.py`.

**At its end:** W5-1; then the one real merge (W5-2) and the showing cycle (W5-3); then the 12 hours (W5-4).

## The four demo moments, mapped

| Moment | What is shown | Steps | What `make demo` prints |
|---|---|---|---|
| (a) Onboard a product live | the pull request, its checks with the `k2gen diff` on the run's summary page, the merge, the tag, `make deploy`, the first audited run, the catalog page | W0-4, W0-5, B1-P1, P2, W4-1a to W4-5b, W4-7a to W4-7h; live once for real (W5-2, `world-gdp`, merged and kept) and at each later showing by a release candidate (W5-3, `world-population`, reset after) | on a release holding a product the baseline lacks, its newest `audited` run record under that release and its page's status; otherwise the newest onboarded product's (`world-gdp` from W5-2 on) |
| (b) Find, trust, query | the page (owner, state, quality, lineage, terms, readers), search, the same rows through SQL and REST | B1-C1, C2, W2-1 to W2-7, W3-2, W3-6 | the canary's page `200` and an empty difference of SQL's and REST's rows as `p.canary-full`; the presenter repeats it on ECB gold and `fx-crosses` as `p.analyst-a` |
| (c) Permissions in action | `delayed_reader` sees rows older than 20 minutes with `note` null; `full_reader` sees both (D7) | the canary (phase 001), B1-A3 | the live suite's canary rows, each PASS |
| (d) Bad data stopped, and the enriched product | a corrupt ECB file never reaches bronze `main`; a failing test rolls back; `candles-eur`'s lineage across three domains, metadata only (D9) | the chaos scripts (phase 002), `candles-eur` (phase 005), B1-C2, W2-1 | the two chaos scripts' PASS lines from throwaway lakes of the live release (D8), and the route's three domains |

`make demo` runs in about ten minutes, changes nothing live and exits 0 when all four hold. `make demo-reset`
returns the stack to the recorded baseline and removes what the onboarding added, nothing else.

## Exit criteria and verification lines, each mapped

**Plan 006 exit:** `make access-verify` over every expectation of every product: B1-A6, B1-D2 (no argument), with
`LIVE=1` for the held rows. `candles-eur`'s upstream lineage crosses three domains: B1-C2, W2-1, W2-9 or W2-12. A
test principal's query in usage within one tick: W0-1, B1-T4a, B1-D2. A retirement of a product queried in 30
days refused: B1-R1 (fixture), B1-R2 (deploy). The site lists and finds every product and column, each page with
its lineage diagram, quality and readers: W2-2 to W2-7. The tag: W2-12.

**Plan 006 verification block:** `make access-verify` B1-D2; the lineage `curl`
(`curl -s '127.0.0.1:8095/v1/lineage/candles-eur?direction=up'`, as written) W2-9 or W2-12; `usage-tick.sh` B1-T4a,
B1-D2; `make test-k2gen` (the retirement fixture) B1-R1; `retention.sh` W2-8; `catalog-site.sh` W2-7, W2-9;
`make check-docs` at W2-12; `make test` at B1-M1.

**Plan 007 exit:** `make api-verify` W3-7, W3-9; a rotated key refused and its successor accepted W3-5b, W3-9 (R2,
within the stated bound); the onboarding pull request's checks and `k2gen diff`, merge, tag, deploy, first
audited run and page W5-2; `make demo` twice in a row from its reset W5-3; the reset returns the baseline W4-7d,
W4-7h, W5-3; the four moments live W5-2, W5-3; no open critical or high finding W4-11, W5-8; the tag W5-8.

**Plan 007 verification block:** `make api-verify` W3-9; `key-rotation.sh` W3-5b, W3-9; `gh pr checks` W5-2, W5-3;
`make deploy RELEASE=v3.0.0-beta.1 && make release-verify` W5-8; the page's `curl`, as written, W5-2 and on the tag
W5-8; `make demo && make demo` W5-3; `make demo-reset && make release-verify` W5-3; the `SHOW CATALOGS` line as R3
decides it, W4-7d, W5-3; `make test` at W4-13; `make check-docs` at W4-13.

## Estimate

**Measured rates:** a fast `make spine-e2e` 3926 s and a full one 5799 s, the `run` stage 1765 s
(`docs/development/spine-e2e.md:73-77`); a first live deploy 144 s from the command to verified (`:154`); CI's
median 606 s (above); the daily backup 6 s (above); the chain's first medians `kraken_trades` 71 s,
`canonical_trades` 21 s, `candles` 30 s, n of 10 or 11 (`docs/audits/2026-11-29-phase-004-kraken-chain.md:115-118`).
**Estimated, not measured:** a step 25 minutes; `make test-dbt SELECTOR=` 5 to 10 minutes; `make access-verify
RELEASE=` 10; a `kafka-path.sh` group 5 to 10; a scratch release 15; `make test` 30; a review 60 to 90 beside the
slot; a fast run at a merge point 75 minutes and a full one 110, since claims 23 and 24, the `api-verify` stage
and section 7c add to them; a deploy that restarts Trino 10.

| Part | Work | Slot time | Elapsed |
|---|---|---|---|
| To B1's deploy, from now | 10 interfaces and 56 build steps (about 28 worker-hours, five workers, the longest file chains about 2.5 hours), 12 slot rows, the review, about four fixes and their reruns, B1-M1, B1-D1 | about 8 h | **about 18 h** (16 to 24): interfaces 1.5, building 5, the queue's tail 1.2, review 1.5, fixes and reruns 2.2, B1-M1 2.6, the deploy 1.2, hand-offs and the sitting 2.8 |
| The soak | 48 h from B1-D1 | | **48 h** |
| Inside it: alpha.8, REST, the demo prep, M4 | about 58 rows (43 if wave 2 rode B1's release), 42 of them steps with no container (about 18 worker-hours), two review rounds, about 12.5 h of slot | about 12.5 h | 26 to 32 h, done before the soak ends |
| After it | the soak report (1.5 h), the one real merge and its deploy (1.5 h), the showing cycle and its reset (2 h), the 12 hours on the final build with the walkthrough's names and FULL on the tag's commit inside them (12 h), the tag and its deploy (0.5 h) | about 6.5 h | **about 17.5 h** (19.5 if the memory rule puts FULL after the 12 hours) |

**Earliest `v3.0.0-beta.1`:** from 2026-11-29 22:36 UTC, B1 live about 2026-11-30 16:30 UTC, the soak ends about
2026-12-02 16:30 UTC, `world-gdp` merged and live about 2026-12-02 19:30 UTC, the showing cycle reset about
21:30 UTC, the 12 hours end and the tag **about 2026-12-03 10:00 UTC** (12:00 UTC if FULL must wait for the 12
hours' end), if the build runs around the clock, `v3.0.0-alpha.7` is live before B1-D1 (it is off the critical path
while it lands within 18 hours), and the recorded showings serve as the four moments shown live. R4 moved the 12
hours after the merge, which is about 9 hours of the change against the earlier estimate (01:00 UTC); the owner's
option at the top would take the tag back to about 2026-12-03 00:30 UTC. These are estimates from the rates above.

**The three biggest risks to that date:**

1. **A data-path defect after B1's deploy.** B1 touches the wrapper, the factory, `kafka.py`, `fetch.py`, k2gen,
   Trino's etc and deploy at once. Cost: the clock restarts, 48 hours plus 2 to 4 hours for the fix's batch
   (tag about 2026-12-05 12:00 UTC). B1-V1, wave 0, the FULL run and the live rc's first runs exist to prevent it.
2. **A wave 0 proof failing on a new emitter** (the listener's nested fields, `dbt-ol` against dbt-core 1.12.7 or
   the image's pins, the provider's cost per task). Cost: 4 to 12 hours of redesign before B1, and C1 or C2 to
   the owner; no clock restarts, since nothing has deployed.
3. **The chain over plan 004's 200 s p90, or a landing over its line,** with the two hourly DAGs and the
   provider in every task. Predicted by W0-7, the escape goes into B1 (2 to 4 hours); found in the soak report,
   it is B1.1 and the soak runs again (48 hours plus 4 to 8 for the escape). A Docker VM that dies under a job
   beside the soak (2026-11-25's precedent) is the same cost, which W0-8's rule bounds.

## After the beta tag

Plans 006 and 007 are built whole; R1 to R4 change four lines' form, not what they deliver. The hardening the
owner placed after the beta tag, each kept in `CHANGELOG.md`'s "Known and open":

- each product's results table, `<domain>_build.<fence>__base.dq_test_results`, never expired
  (`CHANGELOG.md:168-171`);
- the run record's data files never compacted (`CHANGELOG.md:172-174`);
- deploy's verify after a restore failing until each recreated table is rebuilt (phase 004's E5,
  `docs/audits/2026-11-29-phase-004-kraken-chain.md`; `CHANGELOG.md:400`);
- an alert for a container near its memory limit (only `ContainerRestarted` fires today,
  `docker/prometheus/rules/platform-alerts.yml:68`);
- the low findings of the phase reviews, and phase 005's A-L4
  (`docs/audits/2026-11-29-phase-005-enriched-product.md:84`), whose live alert output B1-D1 records.

## Risks

| Risk | Sign | Response |
|---|---|---|
| Trino will not start, or a query waits, without a broker | W0-1 | the listener's failure settings; else a broker in every throwaway and a start dependency, in the usage ADR |
| A nested field cannot be dropped at the listener | W0-1 | C1 |
| The JSON branch changes the Avro path | W0-2's groups a to c | B1 waits |
| `dbt-ol` cannot sit beside dbt-core 1.12.7 or k2gen's pins | W0-3b, the dbt-runner image's assertion | C2 |
| The provider's cost per task pushes the chain over 200 s | W0-3a, W0-7 | the escapes, in B1 |
| A failed emission goes unseen | W0-3a's dead-proxy claim | `record` fails as a task; `AirflowTaskFailed` fires |
| Duplicate lineage events | W0-3a's repost claim | silver keeps one row per identity |
| A slot serves the wrong day | W0-6; the drift check | a marker per slot; REST picks the newest marker at or before the date; no marker, 422 |
| The paged World Bank fetch differs from the fixture | W0-5b | B1-P2 fixed before B1's merge |
| A data-path finding after B1's deploy | W2-10, W4-11, the soak | B1.1, the clock restarts once more; never deferred past the tag |
| The build cache is pruned during the soak | soak-diff reports DP image ids changed | not SAME: the clock restarts; no prune from B1's build to the tag |
| The usage or lineage landing grows without bound | `soak-measure.sh`'s landing lines | C3 |
| Usage records read as people's activity | the privacy note | counts only on pages, rows to the platform team (D5) |
| A throwaway beside the soaking stack | W0-8's log | its rule; every overlap logged |
| CI too slow for a live moment | median 606 s | the pull request opened at the walkthrough's start, its checks running through (b) to (d) |
| A later showing lands nothing | W4-7h's second cycle, W5-3 | the reset clears the spool and the landing prefix (W4-7c, W4-7d) |
| The showing product's DAG returns unpaused at the next showing | W4-7h, W5-3 | the reset deletes it (W4-7d) |
| The reset's deploy of the baseline is refused | deploy's preflight (contradiction 28) | the reset drops first; 7d asserts the refusal before the drop and the deploy after it |
| The rehearsal's reset reaches the live MinIO | `drop.sh`'s fixed container name | W4-7f: the container a parameter, `PROJECT=` refused unless every container carries the project's name |
| A rotation slower than the 10 s bound | `key-rotation.sh`'s measured delay | the run fails; the cause (the file share) is found before the bound is changed, which is the owner's line |
| The real merge's deploy fails verify | W5-2 | deploy rolls back on its own; the fix is a release of the onboarding branch, the 12 hours not yet started |
| The paged fetch's first live run | W5-2's first run | W0-5b and W4-5b fetched the real pages on throwaways; `world-gdp`'s DAG is daily, one run in the 12 hours at most |
| Kraken-derived rows before the audience or in an image | the walkthrough's and the shots' review | D9 |
| A retired fixture built from a real product | W3-6b | planted in a scratch copy only |
