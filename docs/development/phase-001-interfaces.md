# Phase 001 interfaces: what is frozen, where, and who may change it

Frozen on 2026-11-26 by the interfaces step (S00) of
[phase 001](../plans/2026-11-26-unified-product-platform/001-release-and-rules-spine.md), before
any parallel building, so that two steps on either side of an interface build against one
definition. The step ran in three parts: **S00a** froze the document schemas, the k2gen types
and the fixtures (their page is [`platform/k2gen/INTERFACES.md`](../../platform/k2gen/INTERFACES.md));
**S00b** froze the shared files and the wiring listed here; **S00c** finalised both after an
independent review of the two and the gate
[`2026-11-26-tested-data-view-gate.md`](../research/2026-11-26-tested-data-view-gate.md), whose two
amendments ADR-061 records. The design inputs, dated, are in
[`2026-11-26-phase-001-interfaces.md`](../research/2026-11-26-phase-001-interfaces.md).
**S00d** later patched both additively, once the building steps had reported their gaps (the
last section of the k2gen page). The interfaces A1 to A13 are those of
[IMPLEMENTATION-N0-N1.md](../research/2026-11-26-unified-platform-architecture/IMPLEMENTATION-N0-N1.md)
section A, as revised for phase 001.

**Status:** these interfaces are built and live. They were frozen at the start of phase 001 as
target state, and phases 001 to 007 made each real: releases are deployed by pointer swap, the
`tools`, `fetch` and `dbt-runner` profiles are started by the scheduler and by deploy, and the
macros are used by every running product's dbt build. The running stack is release `v3.0.0-beta.4`, and no `make` target
says `NOT BUILT` any more. The text below is the frozen interface as written, kept as the
reference for each file's shape; where it says a thing is future, it was then. The documents
describing the running system are the operator guide and the architecture chapters.

**The rule.** A frozen file changes only through the step that owns it (the tables below). A
change to a frozen interface itself goes through the orchestrator, and every step that depends
on it is told.

## A1 to A13: the files that freeze them

| | Interface | Frozen in (shared files) | Frozen in (k2gen) | Built by |
|---|---|---|---|---|
| A1 | Release directory, manifest, pointers; the releases root mounted once, read-only, at `/k2/releases`; the deploy log | `docker-compose.yml` (`x-k2-releases-ro`, the `tools` read-write mount), `.env.example` (`K2_RELEASES`, `K2_HOME`), `mk/release.mk` | manifest and deploy-record schemas; the release paths, `NEEDS_BY_PREFIX` | S08, S19, S22 |
| A2 | Document set and provenance; the tag's `docker-compose.yml` is a document | | `platform/k2gen/INTERFACES.md` | S04 |
| A3 | Compiler and checks: one module per emitter and per check | | `platform/k2gen/INTERFACES.md` | S05 to S08, S11 to S18 |
| A4 | Connector configuration, the DAG list, one-shots; parser, fetch | the run-time contracts below | pipeline, dags and oneshots schemas | S16; phase 002 |
| A5 | Landing and bronze names, the platform tables' columns | | `model.PLATFORM_TABLES` | S15; phase 002 |
| A6 | The run-record table | `platform/runs/run_record.sql` | run-record schema | S15 emits its DDL, S19 applies it; phase 002 writes it |
| A7 | `k2_input`, the results hook, the dbt wrapper | `dbt/macros/k2_input.sql`, `dbt/macros/k2_results.sql` (stub), `dbt/tests/k2_input/`, `.env.example` (the wrapper's names, never set there), the run-time contracts below | | phase 002 |
| A8 | Naming, catalogs, the `k2-catalog` network, storage keys | `docker-compose.yml` (`k2-catalog`), `.env.example` (`K2_*_S3_*`) | `platform/k2gen/INTERFACES.md` | S11, S12, S22; keys phase 002 |
| A9 | Access expectations | `mk/access.mk` | expectations schema | S20 |
| A10 | Roles, principals, grants, policies, identity | `mk/identity.mk`, `mk/principals.mk`, `.env.example` (`K2_SECRETS`, `K2_TRINO_SHARED_SECRET`), `.gitignore`, the secrets table below | principals and grants schemas, `model.SECRET_FILES` | S13, S14, S22 |
| A11 | Catalog JSON, one document per product | `services/k2-api/openapi.yaml` (cites it) | catalog schema | S18 |
| A12 | REST: every `/v1` route | `services/k2-api/openapi.yaml` | | phase 003; phase 007 completes it |
| A13 | One-shot containers | `docker-compose.yml`: `tools`, `fetch`, `dbt-runner`, `k2-api` | oneshots schema | S19 (`tools`), phase 002, phase 003 |

The tests that hold them: `platform/k2gen/tests/test_interfaces.py` (`make test-k2gen`),
`tests/test_frozen_interfaces.py` (the OpenAPI document under a pinned validator; the run-record
DDL under a pinned parser, and equal to its JSON schema), `tests/test_secrets_untracked.py`,
`tests/test_mk_split.py`, `scripts/dbt-test.sh` step 4 (`k2_input`'s render cases), and
`python3 scripts/check-budget.py` (the stubs' limits and pins; the stubs leave the default
bootstrap peak unchanged, 16.80 CPU / 28.750 GiB with S09's Alertmanager).

## Who owns which shared file

| File | Owner | Wave |
|---|---|---|
| `Makefile` | S00b (the `include mk/*.mk` line); nobody after | W0 |
| `mk/alerts.mk`, `mk/identity.mk`, `mk/principals.mk`, `mk/dbt.mk`, `mk/access.mk`, `mk/release.mk` | S09, S13, S14, S17, S20, S19; no mk file names a target of the root Makefile or of another mk file (`tests/test_mk_split.py`) | W1, W2, W2, W2, W3, W3 |
| `docker-compose.yml` | S00b (stubs), then S09 alone, then S22 alone | W0, W1, W4 |
| `.github/workflows/ci.yml` | S21 only | W3 |
| `platform/k2gen/k2gen/cli.py`, `model.py`, `emit/__init__.py`, `checks/__init__.py` | S00a, S00c; each step fills its own module | W0 |
| `contracts/schema/` | S00a, S00c only | W0 |
| `platform/k2gen/tests/fixtures/v2/` | S00a, S00c the good set and `bad/schema/`; each check step adds only `bad/<its check>/` | W0, W1 |
| `platform/k2gen/tests/golden/` | S00c the marker `README.md`; each emitter step only `<its emitter>/` | W2 |
| `scripts/dbt-test.sh` | S00b, S00c (step 4), then S13 (TLS and passwords) | W0, W2 |
| `scripts/check_docs.py` gate (i) | S00c (the golden and seed passes); nobody else in phase 001 | W0 |
| `scripts/trino-rules-test.sh` | S12, then S13 after S12 merges | W2 |
| `scripts/lib/throwaway-lake.sh` | S12; S20 reuses it unchanged | W2, W3 |
| `scripts/drop.sh`, `CLAUDE.md`, `SECURITY.md` | S22 only | W4 |
| `.env.example` | S00b named every variable; each owning step uncomments its own line | any |
| Index files, `CHANGELOG.md` | one appended row each; the changelog by the orchestrator | any |
| ADR numbers | 058 (S19), 059 (S12), 060 (S13), 061 (S02), 062 (phase 002) | |

## Local secrets

Every credential is generated on the host into `${K2_SECRETS:-$HOME/k2-secrets}`, outside any
checkout, and never committed, compiled into a release or hashed into one: no document, schema
or release file has a field for a secret or a checksum of one. Deploy records each
secret file it found, by mode and size, in its own deploy record (`deploy-record.schema.json`, one line
per step of `<releases root>/deploy-log.jsonl`), never the content nor a digest of it (step S19b). A container mounts only the files it
reads, read-only, under `/run/k2-secrets/`. A file refreshed while its reader runs is mounted by
its directory and rewritten in place under an exclusive `flock` on the file itself, never renamed
over: through Docker Desktop's file sharing a container keeps reading the old file after a
rename, even under a directory mount (measured by S09 and S14, `scripts/principal-secret.py`).
Every writer of such a file takes that lock and writes in place, S19's canary line in
`password.db` included. The others are read at start, mounted as files, and a rotation
recreates their readers. The table is `model.SECRET_FILES` in code; `platform/k2gen/INTERFACES.md` repeats it,
and `tests/test_interfaces.py` holds both pages to the code.

| Under `${K2_SECRETS}` | What | Read-only in a container at | Mounted by | Written by |
|---|---|---|---|---|
| `trino/password.db` | Trino's file authenticator file: one `<user>:<bcrypt, cost 10>` line per principal with a password, the canary's included | `/run/k2-secrets/trino/password.db` (the directory; Trino rereads it every 5 s) | trino | S14 `scripts/principal-secret.py` (`make password`, `make principal-remove`); S19 `scripts/deploy.py` adds each release's canary line, in place under the same `flock`, never by a rename |
| `api/keys.json` | k2-api's key map, `{"<sha256 hex of the key>": "<principal id>"}` | `/run/k2-secrets/api/keys.json` (the directory) | k2-api | S14 `scripts/principal-secret.py` (`make api-key`) |
| `principals/<principal>.password` | one service principal's password, mode 600 | `/run/k2-secrets/<role>.password`: `builder` for `dbt_<fence>`, `publisher` for `pub_<fence>`, `<name>` for `svc.<name>` (`model.password_mount`) | dbt-runner (builder, publisher, runs, for one run), k2-api (api), tools | S14 `scripts/principal-secret.py` (`make password`) |
| `tls/ca.pem` | the local CA's certificate | `/run/k2-secrets/tls/ca.pem` | tools, dbt-runner, k2-api; the Trino CLI on the host reads it in place | S13 `scripts/tls.sh` (`make tls`) |
| `tls/ca.key` | the CA's private key | never mounted | | S13 `scripts/tls.sh` |
| `tls/trino.pem` | Trino's server key and certificate in one PEM file (`http-server.https.keystore.path`) | `/run/k2-secrets/tls/trino.pem` | trino | S13 `scripts/tls.sh` |
| `alertmanager/slack-webhook-url` | the Slack webhook URL, Alertmanager's `api_url_file`; mode 600, in a directory of mode 700 | `/run/k2-secrets/slack-webhook-url` (S09 mounts the directory `alertmanager/` there, and only it) | alertmanager | S09 `make alerts-install-webhook` |
| `canary/<canary>.password` | the password of the release canary `k2_release_<setSha256[:12]>` | never mounted: `release-verify` reads it on the host | | S19 `scripts/deploy.py`, with its `password.db` line |

The only principal-like name with one spelling and no declaration is the canary,
`k2_release_<setSha256[:12]>` (`model.canary_user`): S12's rules admit it, S19 writes its line,
and `contracts/access/principals.yaml` does not list it. Environment secrets
(`K2_TRINO_SHARED_SECRET`, the `K2_*_S3_*` key pairs) stay in `.env` and are named, never
compiled. A copy that lands inside a checkout is kept out all the same: `.gitignore` ignores
`k2-secrets/` and `*.password` at any depth, and `tests/test_secrets_untracked.py` fails if
either line goes or a matching file is tracked.

## Run-time contracts, frozen for phase 002

Phase 002 builds these; phase 001 freezes them so that the compiler (S16's `pipeline.json`,
`dags.json`, `oneshots.json`) and the code that reads them agree. They come from A4 and A7 of the
proposal and [ADR-036](../adr/ADR-036-connectors-land-verbatim-then-publish-bronze-after-audit.md).

**The DAG.** One per product with a schedule, id `<fence>`, `max_active_runs=1` (no global lock),
its tasks in the order of `dags.json`. The first task, `resolve`, takes `realpath` of
`/k2/releases/pointers/airflow` once and hands the rest, by XCom,
`{"release": "<id>", "releasePath": "/k2/releases/<id>"}`; no task reads the pointer again.
Pools: `lake_spark` 1, `fetch` 1, `dbt` 2.

**The fetch container** (file and API kinds) works in the run's spool, `/spool/<dagId>/<runId>/`.
It writes the bytes as they arrived, `raw.<ext>`, and the fetch record `fetch.json` before it
parses anything, then the parsed rows, `rows.jsonl`. `fetch.json` is
`{"url", "finalUrl", "sha256", "bytes", "fetchedAt", "httpStatus"}`: the URL fetched with `{{ds}}`
resolved and never a credential, the URL after redirects, the bytes' sha256, their size, the UTC
time and the final status. It holds no storage key and is never on `k2-catalog`. Its exit codes:

| Exit | Meaning | Left in the spool |
|---|---|---|
| 0 | fetched and parsed; the Spark task lands it | `raw.<ext>`, `fetch.json`, `rows.jsonl` |
| 10 | unchanged: the same bytes, or an API response unchanged but for its volatile fields | nothing new |
| 20 | refused under ADR-036 part 3 (host, redirect, address, size); the message names scheme and host only | nothing |
| 30 | parse failed; the bytes are kept and land, and the batch fails at bronze | `raw.<ext>`, `fetch.json` |

Added 2026-11-27: after a successful parse, fetch also writes `audits.json`,
`{"audits": [{"name", "passed", "failures", "detail"}]}`, one entry per parser audit the bronze
tables declare (`def <audit>(rows: list[dict]) -> list[str]`, in the parser module, run in fetch);
the Spark audit task reads it into `audit_checks`, and a declared audit with no entry fails.

Added 2026-11-27: fetch runs on `k2-egress` alone, a compose network no other service joins (its kind in `oneshots.json` names it, and only fetch may), and sees only `/spool/<dagId>` of the spool volume.

Any other exit is a task error. The Spark task recomputes the sha256 from `raw.<ext>`, refuses a
mismatch, writes the object by conditional PUT to `model.landing_key`, and adds one row to
`lake.<fence>.landing_files` (`model.PLATFORM_TABLES`).

**The dbt wrapper**, run in a `dbt-runner` one-shot:

```text
k2-dbt build --release <id> --product <domain>.<product> --run-id <dag_id>/<run_id>
```

- Its environment is exactly `K2_TRINO_HOST K2_TRINO_INTERNAL_PORT K2_TRINO_USER K2_PUB_USER
  K2_RUNS_USER K2_CATALOG_URI K2_RELEASE`. `K2_TRINO_INTERNAL_PORT` is Trino's port on the
  network (8443); `K2_TRINO_PORT` is only ever the host's published port. Its passwords are the
  files `/run/k2-secrets/{builder,publisher,runs}.password` and its CA
  `/run/k2-secrets/tls/ca.pem`, read by the wrapper alone. The dbt subprocess's environment
  carries only the builder's credentials, as `dbt/profiles.yml` names them; dbt's `target/` is
  `/spool/<dagId>/<runId>/dbt/`.
  Changed 2026-11-27: dbt's target and logs are under `/tmp` in the container (`/tmp/k2-dbt`,
  the one-shot's tmpfs, `docker/dbt-runner/k2_dbt.py`), never the spool, which `dbt-runner` does
  not mount.
- Its vars to dbt: `k2_inputs`, `{"<fence>/<table>": {"snapshot": <integer id>}}` for every input
  (`dbt/macros/k2_input.sql` refuses a missing, null or non-integer id at parse), and
  `k2_run_id`, which the results hook writes on every test row beside dbt's `invocation_id`.
  Added 2026-11-28 (step W0-7): an entry may instead be `{"absent": true}`, which `k2_input`
  renders as zero rows of the source's declared columns, each cast to its contract type. The
  wrapper passes it only for an optional input whose port says `whenAbsent: empty` (or
  `emptyIntoTable`), while that input is `paused` in the release or was never audited, and
  records it with `snapshot` and `lagMinutes` null and its `state`, so the product is `partial`.
  The default, `whenAbsent: fail`, is the rule above unchanged. `k2gen check` refuses `empty` in
  a product with a model that is not incremental (`docs.empty-input-into-table`), since the zero
  rows would rebuild it and publish it empty.
- Steps: (1) reconcile: the catalog drift check; an unfinished run's outputs restored to their
  tag (no tag: `DROP TABLE`), `reconciled`; a tag ahead of the records gets its `audited` row; the
  view rule of step 6 rerun until each view equals C ∩ the tagged schema. (2) Resolve every input
  once from `t$refs` at `model.tested_ref`, read twice and compared, since one read can straddle a
  publish; a required input never tested exits 4. (3) `started`, `snapshot_before`. (4) One
  `dbt build --selector <fence> --vars '<vars>'` as the builder, unit tests included. (5) On any
  failure, restore every output whose `main` moved, `rolled_back`. (6) On a pass, as the
  publisher: views to C ∩ old ∩ new where columns change, one multi-table tag commit, views to
  C ∩ new, `audited` (ADR-061 parts 4 and 5).
- Exits: 0 passed and published; 1 tests failed, outputs restored; 2 build error, outputs
  restored; 3 a restore, the tag commit, the view sync or the drift check failed (pages); 4 a
  required input was never tested.
- Its last line on stdout is the XCom:
  `{"exit": <n>, "expire": [{"table": "<relation>", "ids": [<snapshot id>, ...]}]}`.

**Expire**, a Spark task: `expire_snapshots(table => t, snapshot_ids => array(...), older_than =>
TIMESTAMP '1970-01-01 00:00:00')`, failing unless `deleted_manifest_lists_count >= len(ids)`.
Daily maintenance expires by `compiled/lake/retention.json`, the one retention source.

## The review's collision list, resolved

The independent review listed the surfaces two or more steps would otherwise each define. Each now
has one owner and one frozen place.

| Surface | Owner step | Frozen in |
|---|---|---|
| Stub assertions every filling step would edit | none: signatures only, discovery a superset | `platform/k2gen/tests/test_interfaces.py` |
| Secrets layout, canary password, TLS file names | S13 (TLS), S14 (password lines, keys, service passwords), S19 (canary line and password), S09 (webhook), S22 (mounts) | `model.SECRET_FILES`, the table above |
| dbt model naming, dbtDocs | S17 emits, S05 checks uniqueness, S18 links | `model.dbt_model`, `model.dbt_docs`, catalog schema `dbtDocs` |
| Relation dispatch by build kind | none: shared helpers | `model.reader_relation`, `input_relation`, `tested_ref` |
| `storage-plan.json` | S15 emits; S08 diffs; S19 applies | `storage-plan.schema.json` |
| `dags.json` | S16 emits; S08, S19 and phase 002 read | `dags.schema.json` |
| `oneshots.json` | S16 emits; S22 and phase 002 read | `oneshots.schema.json` |
| `lake/ddl` names, path to `needs` | S15 writes; S08 and S19 read | `model.ddl_path`, `model.NEEDS_BY_PREFIX` |
| The compose file in the release | S04 extracts, S08 copies, S19 runs | `model.COMPOSE`, `model.RELEASE_COMPOSE`, `k2gen release --compose` |
| YAML loader; a model's `config()` | none: shared helpers | `model.parse`, `model.model_config` |
| Golden files; seeds against gate (i) | each emitter step its own directory; S10 the canary's seed | `platform/k2gen/tests/golden/README.md`, `scripts/check_docs.py`, `k2-v2.schema.json#/$defs/seeds` |
| `$refs` for k2-api | S12 grants it | `model.REFS_READERS` |
| Platform tables' columns | S15 emits their DDL; phase 002 writes them | `model.PLATFORM_TABLES` |
| Who creates the run-record table | S15 emits it, S19 applies it | `platform/runs/run_record.sql`, `model.RUN_RECORD_SQL` |
| Retention | S15 emits it once; maintenance reads it | `model.RETENTION`; no `retainDays` in `pipeline.schema.json` |
| A compile over unfilled emitters | an error since S23 (every file or none) | `k2gen.emit.run` |
| Canary expectation rows | S20, after S10's product | `tests/access/expectations.yaml`, under `expectations.schema.json` |
| `trino-rules-test.sh`, `throwaway-lake.sh`, the drift CLI | S12 then S13; S20 | the shared-file table above |

## The compose project name

The proposal gives the compose file `name: k2`. It is not set, and step S22 did not set it: the
owner decided on 2026-11-27 to keep the live project name, because a rename recreates every
container and renames every volume. The compose file has no `name:`; `make deploy` is given the
live name by `K2_COMPOSE_PROJECT` in `.env`
([`docs/runbooks/first-cutover-to-releases.md`](../runbooks/first-cutover-to-releases.md)).

## Changed by the reviews, after S00d

The guarded reader view shape, `view_update`'s name-to-type maps and `lake.NoCommonColumns`, the
publisher's `$refs` grant, `password.db` in fixed slots and the Web UI switched off: each is stated,
with where it lives and why, in the last section of
[`platform/k2gen/INTERFACES.md`](../../platform/k2gen/INTERFACES.md#changed-by-the-reviews-of-s12-s15-and-s13-after-s00d).
For the wrapper above, step (6)'s two view statements are `emit/lake.view_update(view, old, new)`,
with `old` and `new` the tagged and tested snapshots' columns mapped to their types. The table
above holds for `trino/password.db` with one addition: each line sits in a fixed 128-byte slot,
rewritten by one aligned write in place, so a reader never sees a torn line.

## Run-record additions, 2026-11-28 (phases 004 and 005, step I-3)

Additions only: no column, enum value or key was renamed or removed, and a record written before
this section still validates against `contracts/schema/run-record.schema.json`.

- **Event `offset_gap`.** A load run with accept-data-loss writes one `offset_gap` row (task `load`)
  for the offsets it gave up. Its `detail` is JSON text shaped by `#/$defs/offsetGapDetail`: `partitions`
  (each `partition`, `fromOffset`, `toOffset`) and the operator's `reason`. `k2runs.EVENTS`, the schema
  enum and the `event` column's comment list it. The table gains no column.
- **The `lagMinutes` rule.** An input's `lagMinutes` is the run's start time minus the audited commit
  time of the snapshot it read, never below 0; null when the input was never audited. Stated in the
  schema's description of `inputs[].lagMinutes`.
- **The product state.** `#/$defs/productState` fixes the allowed forms of a derived product's
  completeness: `complete`, `partial: <contract ids of the inputs missing or late>` (comma and space
  separated) or `degraded`. It is computed from the newest run's inputs (`k2runs.state`, a later step), not
  stored in a column: the A6 columns are frozen, so a stored form would move them.
- **The `holds` table is not yet created.** The operator hold (columns `product_id`, `reason`,
  `held_by`, `held_at`, `released_at`, in the governance build catalog) needs the lake emitter,
  deploy, the drift check, the access expectations and the backup set to learn a second table, which this
  step does not touch; the step that writes `scripts/hold.py` owns it.

## A Kafka product's pipeline, 2026-11-28 (phases 004 and 005, step I-1)

Frozen against `docker/lake/kafka.py` as merged with W0-1 and W0-2; where the build breakdown and
the code differed, the code won and the line says so. Additions only, but for one departure from
plan 004 and one replaced plan sentence, each stated below. `model.SNAPSHOT_SUMMARY_KEYS` keeps its
four keys (a file connector's commits; `connector.py` zips them in order and
`tests/test_lake_connector.py` holds the two equal), so the Kafka keys are its sibling,
`model.KAFKA_SUMMARY_KEYS`.

**Snapshot summary keys.** `tests/test_frozen_interfaces.py` reads every `k2.*` key `kafka.py`
names, as a literal or through `offsets.py` and `connector.py`, and fails unless they are exactly
these. A renamed key orphans every earlier snapshot as a resume point (ADR-022).

| Commit | Key | Value |
|---|---|---|
| every Kafka connector commit | `k2.job` | `connector` (`model.KAFKA_JOB`), what the resume walk and expiry look for |
| | `k2.run-id`, `k2.release`, `k2.batch-id` | the run, its release, and the batch id, which is the run id |
| landing | `k2.kafka-offsets` | end offsets, exclusive, `{topic: {partition: offset}}`, every partition read before carried forward |
| | `k2.kafka-starts` | the batch's first offset per partition |
| | `k2.kafka-gaps` | only when the run accepted a loss: `{topic: {partition: [committed, log start]}}`, the offsets lost being committed to log start minus 1 |
| bronze | `k2.kafka-offsets` | the landing offsets bronze has staged through, exclusive: the landing's end offsets at the snapshot read, so trailing skipped records advance it and `max(kafka_offset) + 1` is not it |
| | `k2.src-snapshot-id` | the landing snapshot the stage read |
| | `k2.kafka-skipped` | the landing rows the filter skipped, per partition |

2026-11-28 (W0-4b): `k2.kafka-gaps` is cumulative. Every landing commit after the first accepted loss
carries every loss accepted so far, `{topic: {partition: [[committed, log start], ...]}}`, sorted and
merged where they meet, so expiring the commit that accepted a loss never drops its record; it is
absent until a loss is accepted.

The code over the breakdown: `k2.job` is on every Kafka connector commit only; a file connector's
commits carry `model.SNAPSHOT_SUMMARY_KEYS` and no `k2.job`, and a Kafka commit has no
`k2.source-sha256`.

**What the landing holds: a departure from plan 004.** Plan 004 says the landing table "holds the
kept records byte for byte". Frozen instead: `lake.<fence>.landing` holds every record of the
planned range, trade and control frames alike, `record_key` and `record_value` as read and never
decoded; the connector's `filter` (`stream` in `[trade]` for `kraken-trades`) runs at bronze
staging. The reason is the frozen landing columns (`model.PLATFORM_TABLES["landing"]`), which have
no place for a skipped record, and the offset checks reused from phase 001, which hold only over an
unbroken range: `offsets.batch_audit` passes a partition only if `end - start` rows landed at
`start..end - 1`, and `offsets.offset_gaps` calls it intact only if `max - min + 1` equals its row
count, so a landing without its control frames fails both at the first one, and skipped counts kept
only in summaries would go with the snapshots that carry them. Bronze accounting: per partition the
stage reads the landing rows from bronze's through-offset to the landing's end offset, at one
landing snapshot and never from the topic, and kept plus skipped must equal the rows read or
nothing stages. The descriptions of `kafkaConnector` and its `filter` in `k2-v2.schema.json` still
say the filter decides what lands; the next step to edit that file's descriptions brings them to
this.

2026-11-28 (review finding D1): a partition bronze has no through-offset for (the product's first
stage, or a partition added since) starts at the landing's first offset in it, its minimum
`kafka_offset` read from the landing's rows, never at 0. The landing lands from the log start
(`startFrom: earliest-retained`), so a range from 0 planned rows that were never there and the first
audit on a trimmed topic failed for good. The rows are the source because they are never expired;
the landing commit whose `k2.kafka-starts` recorded that start may be. The audit's accounting plans
from the same start, and Retention's "stages again from offset 0" reads "from the landing's first
offset".

2026-11-28 (review finding D4): the landing commit is no plain append to `main`, which Iceberg
retries on a newer head, so two loads at once landed one range twice. It is written on the
landing's branch `land`, set first to `main` as the plan read it (a landing with no `main`: made
again, empty), and made `main`'s head by one Iceberg REST commit requiring `main` to be that
snapshot and `land` the commit, as `connector.publish` moves bronze, and only if the commit's
parent is that snapshot. The loser of a race, or a load whose landing a compaction moved under
it, exits 2 having landed nothing, and the next run plans from what landed. The landing's refs
are `main` and `land`.

**Bronze.** A Kafka product has one bronze table (`kafka.py` stages into exactly one), staged from the landing
by offset, never by run id, so a retry, or a kill between the landing commit and the stage, stages
nothing twice and leaves no hole. Its columns are exactly the landing's nine, by name and type, as
`stage_rows` selects them from the landing row: the key `(kafka_partition, kafka_offset)`, primary
key positions 1 and 2, which is also each row's lineage to the landing and the topic; the source's
values `kafka_timestamp`, `record_key` and `record_value`; and the lineage columns `batch_id`,
`landed_at`, `run_id` and `release_id`, those of the landing batch that landed the record. The run
that staged it is the bronze commit's `k2.batch-id` and `k2.run-id`. A column decoded from the
envelope would be computed at stage; adding one changes this interface.

2026-11-28 (the envelope decoded at stage): this replaces the columns above and the `values` in
"What k2gen compiles" below. Trino has no SQL function that decodes Avro, so silver could not read
the envelope out of `record_value`; bronze therefore carries it decoded, written by Spark at stage,
which decodes it already for the filter. The landing is unchanged: every record, its bytes as read.
Bronze's columns, in order: `kafka_partition` integer, `kafka_offset` bigint, `kafka_timestamp`, then
`schema_id` integer (the frame's Confluent writer schema id), then the envelope's top-level fields by
name and type as the product's bronze contract declares them (for `RawMessage`: `exchange`,
`stream`, `symbol`, `recv_ts_ns` bigint, `conn_id`, `conn_msg_seq` bigint, `payload` varbinary, the
venue frame as sent), then `batch_id`, `landed_at`, `run_id` and `release_id`. `record_key` and
`record_value` are not in bronze: the landing holds them, and bronze is rebuilt from it. The key
stays `(kafka_partition, kafka_offset)`; the compiled `values` are `kafka_timestamp`, `schema_id` and
the envelope columns. Each frame is decoded with the writer schema its id names, fetched from the
registry by id, so a writer schema with a field added still reads; each column is written by name
from the decoded record, and one the record lacks, or holds as a type that does not read as the
column's (equal, or Avro's `int` to `bigint` and `float` to `double`), is written null and fails the
batch in the audit's `parses`, which reads each staged frame again from the landing and names the
column. `schema_id` and the envelope columns are never `required`: a frame unframed, of an id that
is no `RawMessage`, or whose body does not read, is staged with them null and fails `parses`.
k2gen's `connectors.kafka-bronze-shape` and `pipeline.schema.json` hold this shape.

2026-11-28 (review finding D3): an id is unresolvable only when the registry answers 404 for it;
any other registry error fails the task, exit 1, before the stage writes or the audit records
anything. `parses` also compares each staged row with the frame's decode from the landing: a frame
whose bronze columns are not what its decode projects (null where the decode is not, as when the
registry answered 404 at the stage and serves the id since) fails the batch, naming partition,
offset and the columns.

2026-11-28 (review finding D2): a kill between the stage and the audit leaves no stuck batch either.
A stage that finds another run's batch unpublished on `audit` resets `audit` to `main` and stages
the range again from `main`'s through-offsets, with whatever landed since, when that batch has no
`audit_checks` row at its snapshot (never audited) or its newest audit passed every check (never
published); it is refused, naming the failed checks and the `REPLACE BRANCH` (no `main`: `DROP
BRANCH`) that clears it, when its newest audit failed or lacks a check, or no Kafka stage wrote the
head. A batch that failed its audit is never reset. The file kinds keep their rule: any other
batch blocks.

**The envelope contract.** The capture's `RawMessage` (`schemas/avro/raw-message.avsc`, subject
`market.crypto.v3.raw.<exchange>-value`) is declared by `market-capture` as the table contract
`contracts/market-capture/kraken-trades/raw_message.odcs.yaml`, id
`market-capture.kraken-trades.raw_message`, which the connector's `envelope.contract` names. Its
seven fields are the Avro schema's, by name; the Avro file stays the schema the registry serves.
W2-1 writes it. Two things are not settled today: nothing in k2gen checks that `envelope.contract`
resolves, and `k2-v2.schema.json#/$defs/build` has no kind for a contract that is no lake table but
the paused hot tier's `serving`.

**Accepting data loss.** The Airflow trigger `conf` of the product's own DAG, so per product by
construction:

```json
{"acceptDataLoss": true, "reason": "<why the operator accepts the loss>"}
```

Both keys or neither: `acceptDataLoss` the JSON boolean `true`, and `reason` a non-empty string,
carried verbatim into `offsetGapDetail.reason`. No `conf`, or `{}`, is a normal run. The factory
refuses, before `load`, a `conf` with any other key, a flag that is not `true`, a flag without a
reason or a reason without the flag, so a misspelt key never runs as a normal run. It passes
`--accept-data-loss` to `connector.py load` and to no other task; the reason never reaches the
connector.

The `offset_gap` run record (I-3): one row, task `load`, `table_name` the landing, `detail` the JSON
text of `run-record.schema.json#/$defs/offsetGapDetail`, one `partitions` entry per element of
load's result `offsetGaps` (`{topic, partition, committed, logStart, lost}`): `partition`,
`fromOffset` its `committed`, `toOffset` its `logStart - 1`. It is written when the landing commit
carrying `k2.kafka-gaps` was made, which load's result shows as exit 0, or as a result carrying
bronze's `table` (the stage runs only after that commit, so a stage refused after it still lost
the range). A run whose plan finds nothing below the log start is a normal run and writes no
`offset_gap`. The summary is the durable record: a load that dies after its landing commit and
before printing its result leaves the gap there alone, and nothing yet reconciles the two. A gap
whose resumed range is empty commits a landing snapshot of no rows; W0-4b proves Spark makes that
commit.

**Below the log start, and a paused product.** A start below the broker's log start is refused at
plan time, before Spark reads: load exits 2, nothing lands, and the message names every such
partition with its committed offset, the log start and the records gone. Only an accept-data-loss
run moves past it: those partitions resume at the log start, the gap committed in the landing's
summary and reported as `offset_gap`. A paused product lands and stages nothing (load exits 0, and
an accept-data-loss run on it records nothing). Resumed, its first run plans from its committed end
offsets like any run: still in the log, it continues with no loss; fallen below the log start
during the pause, it is the case above and fails loudly until an accept-data-loss run. This
replaces plan 004's "A paused product lands nothing and resumes at the log start": a silent jump
to the log start is the unrecorded hole ADR-022 exists to prevent. The header of `kafka.py` says
the first run after a resume "is an accept-data-loss run"; the code refuses it unless the run is
given the flag, and the code is what is frozen.

**The watermark a derived product reads from a Kafka input** is the bronze commit's
through-offsets: `k2.kafka-offsets` of the newest connector snapshot in the lineage of the snapshot
the build read, per partition, end exclusive; the build selects rows by `(kafka_partition,
kafka_offset)` against it and keeps the offsets themselves, never a snapshot id. Offsets only
advance (`offsets.merge_committed`), a compaction or expiry commit carries no `k2.job` of
`connector` and moves no row's offset, and the value needs no old snapshot to be evaluated, so it is
monotonic across compaction and survives expiry. Landing time is neither: `landed_at` is a driver's
wall clock, which can step back between runs, and a snapshot's commit time moves forward on every
compaction. For the same reason a Kafka input's `lagMinutes` (I-3) is taken from that connector
snapshot's commit time, its audited commit, never from a compaction snapshot after it.

**Retention.** A Kafka product's landing is never expired (owner, 2026-11-28): `maintain.py`'s
`LANDING_DAYS` is the file landings' rule alone. Snapshot expiry runs on the landing and on bronze
by `compiled/lake/retention.json` and never removes the newest connector snapshot of either: it is
the landing's resume point and bronze's staged-through point, and without it the next run lands
again from the log start, or stages again from offset 0, duplicating both. W1-9 builds it and W0-4c
proves the resume after a compaction and an expiry.

2026-11-28 (W0-4c, `bash scripts/verify/kafka-path.sh <release> c`, on the throwaway, each pass
`maintain.py` as the factory's task runs it): `--compact` is skipped, its reason in the result,
while bronze's `audit` holds an unpublished batch, which then publishes; with 53 small files on each
table (seeded by 50 runs, `COMPACT_MIN_FILES` unchanged) it writes one `replace` snapshot per table
carrying `k2.job` `maintenance` and no `k2.kafka-offsets`, every row as before. The default pass's
continuity check, expiry and `remove_orphan_files` run, deleting no live file: the listing the
maintenance key makes serves `s3://`, so Iceberg 1.8.1's own listing through Hadoop's FileSystem is
never needed. Expiry with every snapshot past retention keeps, on each table, main's head and the
newest connector snapshot under it (`retain_last` 2); the next run starts at that snapshot's end
offsets and lands and stages each record once. Iceberg's `remove_orphan_files` itself refuses an
`older_than` under 24 hours before now, the same floor as `ORPHAN_FLOOR`.

**What k2gen compiles for a Kafka product (W1-2).** In `pipeline.json`: `connector` as the product
file declares it (`kind` `kafka`, `brokers`, `registry`, `topic`, `envelope` `{format, contract}`,
`filter` `{field, in}` when it filters, `payload`, `startFrom`, `maxOffsetsPerPartition`);
`landing` `{table: lake.<fence>.landing}` (compiled today); `bronze`, exactly one entry: `table`
`lake.<fence>.bronze_<name>`, `key` `["kafka_partition", "kafka_offset"]`, `values`
`["kafka_timestamp", "record_key", "record_value"]` (today's `_bronze` leaves out only
`source_file_sha256`, so it would list the four lineage columns as values), `decimal` `[]`,
`patterns` `{}`, `audits` the contract's `k2-connector` checks, `branch` `audit`, `checks`
`lake.<fence>.audit_checks`; and the DAG's tasks with no `fetch` (compiled today). k2gen refuses a
Kafka product with more than one connector table, or one whose columns are not the landing's with
that key, and `pipeline.schema.json` gains the matching rule for `kind` `kafka` with its test
(its descriptions state it now; a rule there today would fail the emitter test that compiles a
Kafka connector over a fetch-kind fixture's bronze). The landing goes in the backup set as
`restore`, with no row expiry. The accept-data-loss `conf` is run time and is never compiled.

## Holds, 2026-11-28 (phases 004 and 005, step I-7)

Additive: the run record, its rules and its file are unchanged. The `holds` table is the platform's
second Trino table, `governance_build.run_records.holds`, in the run record's namespace, its DDL
frozen in `platform/runs/holds.sql` (`model.HOLDS_SQL`). `model.PLATFORM_SQL` lists both files; the
lake emitter copies each byte for byte to `compiled/lake/ddl/trino/governance.run_records.<table>.sql`
when the `governance` domain is declared, and a contract whose build is `platform` is still refused,
since the platform's tables come from those files alone. `tests/test_frozen_interfaces.py` holds the
columns, their descriptions and `k2runs.HOLD_COLUMNS` to each other. The namespace `run_records` was
reserved already (`model.RESERVED_PRODUCT_NAMES`), so no name is newly reserved.

| Column | Type | Meaning |
|---|---|---|
| `product_id` | varchar | the product held, `<domain>.<product>` |
| `kind` | varchar | `operator` (`make hold`), `rebuild` (`make rebuild`'s lock) or `restore` (`make restore`'s) |
| `reason` | varchar | the holder's reason, at most 1000 characters |
| `held_by` | varchar | who took it: the operator's name, or the make target for a lock |
| `held_at` | timestamp(6) with time zone | when it was taken; with `product_id` and `kind`, the hold's key |
| `released_at` | timestamp(6) with time zone | null on the hold row; set on the release row |
| `released_by` | varchar | null on the hold row; who ended it |

**Append-only: a release is a second row, never an update.** The writer holds SELECT and INSERT and
nothing else, as it does on the run record, so no row of either table can change or go; an UPDATE
would need the UPDATE privilege on the table the page reads, and an Iceberg row update writes
delete files a reader then merges. A hold is the row with `released_at` null; its release copies
that row's `product_id`, `kind`, `reason`, `held_by` and `held_at` and sets `released_at` and
`released_by`. A hold is open while no release row carries its `(product_id, kind, held_at)`. One
open hold per product and kind, so an operator hold and a restore's lock are apart: the end of a
restore never ends an operator's hold, and `make unhold` never ends a lock.

**Rules** (`emit/trino_rules.py`), default deny kept, three rules per platform table and no other:
svc.platform SELECT and OWNERSHIP through `governance_build` (it creates the table at deploy, and
deploy reads it, below); svc.runs SELECT and INSERT there (`make hold` and the locks write, a DAG's
`resolve` reads); svc.catalog SELECT through `governance`, for the page. No principal holds DELETE or
UPDATE on it, and no reader group reaches it.

2026-11-28 (review A4): this replaces the writer above. svc.runs's password is in every dbt-runner
one-shot and the scheduler, and Trino enforces only who may INSERT, so its holder could forge or end
a hold; and SELECT through `governance_build` is the right to roll the table back (spike (e)), which
ends a hold with no row written. The holds' one writer is now `svc.operator` (`model.HOLDS_WRITER`,
declared in `contracts/access/principals.yaml`), the operator's own login from the host: INSERT
through `governance_build` and nothing else there. Every read of the holds goes through the reader
catalog, read-only at the connector (`k2runs.HOLDS_READ`, `governance.run_records.holds`), the
writes' own `NOT EXISTS` conditions included: SELECT there for svc.operator, svc.runs (`resolve`),
svc.platform (deploy's resume) and svc.catalog. svc.platform keeps SELECT and OWNERSHIP through
`governance_build` as the table's creator; OWNERSHIP lets it drop and recreate the table, and
SELECT there lets it roll it back, so a hold is as safe as svc.platform's password, which only the
host holds. `scripts/hold.py` connects as svc.operator from
`${K2_SECRETS}/principals/svc.operator.password`, which the operator makes once with
`make password PRINCIPAL=svc.operator TO_FILE=1`, and refuses without it; no compose service and no
one-shot kind is given it (`tests/test_hold.py`). The one container that sees it is deploy's own
live access one-shot, which the operator starts from the host and which mounts `principals/`
read-only whole, svc.platform's included, for the live rows; those rows log in as svc.operator, so
a deploy whose live suite runs needs the file, though its preflight does not ask for it (deploy
writes no hold). The run record's rules are unchanged.

**Backup and retention.** In the backup set as `restore` at `main`, and in `retention.json` at 0
days of snapshots (2026-11-29; until then the floor's 7, and nothing expired them): every hour
`governance.quality-results`' maintain, its pipeline listing both tables as `maintain.platform`,
expires them down to `maintain.IN_FLIGHT`, an hour, since nothing reads a past snapshot of either and
their list, about 300 commits an hour, is what Lakekeeper loads on every load and commit. No row is
ever expired.

**The client** (`platform/runs/k2runs.py`, as svc.runs): `hold(conn, product, reason, by,
kind="operator")` inserts the hold row only while no hold of that kind is open (one statement,
`INSERT ... SELECT ... WHERE NOT EXISTS`), else `HoldError`; `release(conn, product, by,
kind="operator")` inserts the release row copied from the open hold of that kind, else `HoldError`;
`held(conn, product)` returns the newest open hold of any kind as a dict, or None. The conditional
insert is not a mutex: two writers in one instant can both pass it, since Iceberg appends do not
conflict; one operator per host is assumed.

**What honours a hold.**

- `resolve` has no Trino identity of its own: it runs inside the Airflow task and reads only the
  pointer. Having pinned the release, it loads `k2runs` from it, as `record` does, connects as
  svc.runs (whose password Airflow mounts for `record`) and calls `held(product)`. A hold fails the
  run in `resolve` with `AirflowFailException`, naming the kind, reason, holder and time; a read that
  fails fails `resolve` too, so a hold is never skipped because the table was unreachable. `record`
  then skips, as it does after any failed `resolve`.
- `make hold` also pauses the DAG (W1-11), so a held product normally starts no run; `resolve` is
  the guard for a manual trigger, a run already queued and the locks.
- No deploy unpauses or overrides a hold. Deploy unpauses only the DAGs it paused itself
  (`deploy-paused.json`), and from W1-12 skips any whose product `held` returns, read as
  svc.platform; deploy holds no INSERT, so it cannot end one.
- `make rebuild PRODUCT=` takes a `rebuild` hold on its product before it restages bronze and
  releases it after `k2-dbt build --full-refresh`; the product's own runs fail in `resolve` meanwhile.
- `make restore` holds every DAG of the live release's `dags.json` with a `restore` hold, and pauses
  each, before it touches a table, and releases each only after the tags equal the run records. The
  holds table is itself in the backup set, so the holds are written after it is put back.

**W1-6's trigger: a degraded build of `kraken-trades` starts a `kraken-instruments` run.** The
factory adds one task, `refresh`, downstream of `build` (all_success: a degraded build publishes,
so `build` succeeds), to a DAG whose `pipeline.json` names a refresh target. It is Airflow's own
`TriggerDagRunOperator` (the standard provider in the Airflow 3 image), whose `execute` raises
`AirflowSkipException` unless `build`'s XCom `result` carries `"degraded": true` (W1-7's wrapper
result). Bounded so it cannot loop: `trigger_run_id` is `refresh__<this run's run_id>`, with
`skip_when_already_exists`, `retries=0` and no `wait_for_completion`, so one degraded run starts at
most one target run; the target is one of the product's own input ports' products, and k2gen
refuses a refresh target that itself declares one, so the chain is one hop. A held or paused target
gets the run queued, and `resolve` fails it while held. Where `pipeline.json` gets the target, and
the contract field it comes from, is W1-6's, with `make test-airflow`.

2026-11-28, the field: the product property `refresh`, value a product id, compiles to
`pipeline.json`'s top-level `"refresh"` (optional in `pipeline.schema.json`). `k2gen check
refresh.*` (`platform/k2gen/k2gen/checks/refresh.py`) holds it: the target is a product of the set,
not retired, not the product itself, scheduled, upstream of the product through its input ports
directly or through other products (`kraken-instruments` feeds `kraken-trades` through the security
master, so a target is never a product the build does not read), naming no refresh of its own; and
the product has a warn-severity dbt test, the only thing that makes a build degraded.
`kraken-trades` declares `refresh: market-capture.kraken-instruments`.

2026-11-28, bounded: the value is `{product, rules}`, the target and the warn-severity rules of the
product whose failure the target's run can cure; `kraken-trades` declares `{product:
market-capture.kraken-instruments, rules: [unresolved_rows_zero]}`, not `rejected_frames_zero`,
since a new listing cannot make a malformed frame typeable. `pipeline.json`'s `refresh` is the same
object. `refresh.never-degraded` became `refresh.rule-not-warn`: each name is a warn-severity rule
of the product. The factory triggers only when `build`'s `warned` (`test.<project>.<rule>.<hash>`,
each test named by its rule) names one of them, and `trigger_run_id` is `refresh__<YYYYMMDDTHH>`,
the triggering run's hour in UTC (`run_after`), so a target starts at most once an hour whatever
the cadence: the target fetches a public API whose owner allows a few calls an hour.

## The role order, 2026-11-28 (phases 004 and 005)

A10 gains one optional field, additively: a role in `contracts/access/roles.yaml` may list the roles
it is `within` (roles whose holders see no less), schema `k2-v2.schema.json#/$defs/roles`. The
repository declares one pair, `delayed_reader` within `full_reader`. `access.inherit-role` then lets
an output offer a role over an input that offers, instead, a role it is declared within, and holds
the output to that role's policy on the input (delay, mask, row scope, as for the role itself). No
chain is followed, a role within none is comparable only to itself (`public_reader`), and an input
offering no role still blocks every role. Why: `silver_trade` of `kraken-trades` offers
`delayed_reader` (plan 004) over `security-master`, reference data with no event time to delay,
which offers `full_reader` alone (ADR-056 part 8: an enriched product is never less restricted
than its inputs).

## Per-product alerts, 2026-11-28 (phases 004 and 005, step I-5)

Additive: one compiled file, one rule glob. Built by W1-17 in `platform/k2gen/k2gen/emit/alerts.py`.

- **The file.** `compiled/prometheus/product-alerts.yml`, from the model alone: one group
  `product:<product id>` per product with a schedule, none for a product without one. Prometheus
  reads it through its pointer, `/k2/releases/pointers/prometheus/compiled/prometheus/*.yml`
  (`docker/prometheus/prometheus.yml` `rule_files`, between the run code's rules and the
  pre-phase-002 glob), reread on the SIGHUP deploy sends at each swap; `need_of` gives it nothing.
- **The rules,** each labelled `product`, `dag_id`, `domain` and `severity`, annotated with a
  summary, a description and `runbook: docs/runbooks/airflow-scheduling.md`:
  `ProductRunFailed_<dag>`, a run of the DAG ended failed in the last 15 minutes (a pulse, as
  `AirflowTaskFailed`); `ProductStale_<dag>`, no successful run within the stale window, for 2
  minutes; `ProductRunSlow_<dag>`, a run that succeeded within the last schedule interval took
  more than 80% of `timeoutMinutes` (of the interval when the schedule has no timeout),
  always `warning`. Severity of the other two: `critical` when one of the product's tables is
  `gold` or `mart` (what readers query), else `warning`.
- **The interval** is the largest gap between two firings of the cron over a week: `*/5` gives 5,
  hourly 60, daily 1440, `30 15 * * 1-5` 4320 (Friday to Monday). A cron with a day-of-month or
  month field is refused at compile. The stale window is three intervals, and never less than
  one interval plus `timeoutMinutes`.
- **What Prometheus reads,** Airflow's statsd through the airflow-statsd exporter, the only per-DAG
  series today: `airflow_dagrun_duration_{success,failed}`, Airflow's run-end timer as a summary,
  labels `dag_id` and `run_type` (`dag_id` alone on a run failed by its `dagrun_timeout`), in
  seconds (ADR-034 measured its quantiles live); and `airflow_ti_running{dag_id,task_id,queue}`, the
  scheduler's gauge of running tries, the one name `docker/airflow/statsd-mapping.yml` maps.
  `ProductRunFailed` reads the failed `_count`, with a series new within its window, as
  `airflow-alerts.yml` does. `ProductStale` and `ProductRunSlow` read the success summary's
  `quantile="0.99"` series, which holds each run's duration for 10 minutes and is NaN otherwise: a
  success is a number within the window, a duration is its value, and a window with none is stale (a
  DAG still paused since its creation, or no success since the exporter started). They read no
  counter because an exporter restart starts `_sum` and `_count` again from the next run under the
  same labels: on the live stack on 2026-12-01 and 2026-12-02, `_count` read 1 -> 1 across a restart,
  so the earlier rules took a success for none (stale) and a mean for x/0 (slow, `+Inf`).
- **Freshness skips a product while it maintains** two ways. `maintain`, and `compact` after it in
  a Kafka product's DAG, run inside the product's own run, which `dagrun_timeout` bounds: a stale
  window of at least one interval plus the timeout outlasts any pass that does not fail the run.
  And `ProductStale` is muted while `airflow_ti_running{task_id=~"maintain|compact"} > 0`, which also
  covers a product with no timeout; its 2-minute `for` spans the end of the pass to the success.
- **Not alertable from Prometheus today, so not built:** a product's `degraded` and `partial:
  <inputs>` states and an audit's unresolved rows (plan 004: "unresolved rows = 0 alerts, marks the
  page degraded"). They live in the run records (`k2runs.state`), which the catalog page reads as
  `svc.catalog`; no Prometheus series carries them. The cheapest honest path, a later step: the
  `record` task, which runs on every outcome and already holds the run's state, sends one statsd
  gauge per product and state through the same exporter (a mapping with a ttl), and this emitter
  adds a rule on it. Plan 004's alert for a degraded product stays an open item of the phase's
  exit mapping, and so do the per-product dashboards.
- **Ceilings.** A held product's runs fail at `resolve`, so its `ProductRunFailed` fires at each
  run while held (silence it in Alertmanager). A success counts up to 10 minutes past the stale
  window (the summary's max age), so `ProductStale` fires up to that much late, never early; a
  success Prometheus never scraped in its 10 minutes (Prometheus down that long) is not seen. One
  N for every product: a weekly one is stale after three weeks.
- **Deploy.** `prometheus.yml` is a file bind mount from the checkout, and deploy recreates only
  the services whose compose definition or image differs (`release.changed_services`), so the
  release that brings this glob needs `docker compose up -d --force-recreate --no-deps prometheus`
  once by hand; a SIGHUP rereads the file the container started with.
- **Proof** (a container job): `platform/k2gen/tests/promtool/product-alerts_test.yml`, for
  `kraken_trades`, runs beside a scratch release's compiled file with `promtool check rules` and
  `promtool test rules` (the commands are in its header).

## The access review's fixes, 2026-11-28 (phases 004 and 005)

2026-11-28, what an output derives from (finding A1): the inputs every `access.inherit-*` rule runs
over are the output port's `inputContracts`, as before, plus every `k2_input` target its model
reads, a sibling's through the product's own `ref()` chain included
(`k2gen.checks.sql.model_reads`). A model expression the lint cannot name (a variable, a macro,
`api.Relation.create`, a `k2_input` with arguments that are not literals) stands for every input
port of the product, all that Trino lets its builder read. An input read and not declared for that
output is `access.input-undeclared`, on the product file, naming the model, the input and the
chain; one declared and never read stays no finding.

2026-11-28, a Kafka topic's one reader (finding A2): a domain in `contracts/domains.yaml` may list
the Kafka `topics` its capture writes (additive, `k2-v2.schema.json#/$defs/domains`);
`market-capture` lists the nine `market.crypto.v3.{raw,trades,book}.<venue>` topics
`docker/redpanda/init.sh` creates. A kafka product's topic must be one its own domain lists
(`connectors.topic-not-owned`), a topic is read by one product of the set and listed by one domain
(`connectors.topic-claimed-twice`, naming both). Nothing already declared could carry it: the
envelope contract is the reading product's own bronze, and the compose file names no domain. The
declaration sits in the file the platform team owns (`.github/CODEOWNERS`), not in a product's
directory. Redpanda has no ACLs and every load shares the Spark key and network, so this is a
compile-time rule; what stops a product the documents do not describe is the review of its
contract.

2026-11-28, terms upstream (finding A3): `docs.terms-missing` now holds a grant outside the owning
team to terms on the product and on every product upstream of it through input ports, directly or
through others, since a derived product passes its inputs' data on. An upstream product is exempt
only when everything it holds was written on the platform: no connector, no input port, every table
built by dbt (from seeds the schema records synthetic, or SQL alone). The calendars product is one,
so `ecb-fx-rates`'s grant passes over it; the exemption on the product itself is unchanged (a grant
within the owning team needs no terms). No phase 004 product grants anyone yet; a grant on
`candles` outside its team would be refused until `canonical-trades`, `kraken-trades`,
`security-master`, `kraken-instruments`, `currency-master` and `candles` record terms.

2026-11-28, the role order checked (finding A6): each `within` entry of
`contracts/access/roles.yaml` names a declared role, never the role itself, with no cycle, and
`public_reader` is within none (`access.role-within-invalid`). The forbidden direction is the one
that leaks: `public_reader` within `full_reader` would let an output offer data to holders who may
take it off the platform over an input that offered it only inside. An internal role within
`public_reader` is allowed: the output is held to that role's policy on the public input, and
nothing leaves.

2026-11-28, principal kind `partner` (owner's decision): `contracts/access/principals.yaml` may
declare `kind: partner` (additive, `k2-v2.schema.json#/$defs/principals`, `model.PrincipalKind`),
another organisation's service under a `svc.` id, whose credential the platform never holds.
`svc.partner-dashboard` is one, its id kept. A partner's id matches none of the platform's patterns
(`access.principal-collides`; `emit/trino_rules.py` refuses it too), so it holds only the reader
roles its grants give; a grant to it is outside every team, so `docs.terms-missing` applies, upstream
included; the live access suite skips its rows by kind (`access_verify.partners`), so deploy's
preflight asks no password file for it; `make password TO_FILE=1` refuses it. The compiled rules and
groups do not change: a partner is a reader by its grants, as a person is.

2026-11-28, the terms' value read: `docs.terms-forbid-redistribution` refuses a grant to a partner
when the product's terms, or those of any product upstream of it through input ports, say
`redistribution: forbidden`; a recorded `forbidden` holds on an upstream product the terms rule
exempts too. A partner passes the data on to another organisation, which `forbidden` excludes
(`k2-v2.schema.json`, `terms.redistribution`: "whether the data may be passed on beyond the
platform's readers"). A grant to another team of the organisation keeps the data among the
platform's readers, so `forbidden` does not refuse it; the owner may decide otherwise. No product of
the repository records `forbidden`, so the compiled rules and groups do not change.

## Point in time, 2026-11-28 (phases 004 and 005, step I-6)

Frozen as the owner decided on 2026-11-28, before phase 005 builds; step W3-1 built the macro in
[`dbt/macros/k2_as_of.sql`](../../dbt/macros/k2_as_of.sql), whose header is the contract.

- **The signature.** `k2_as_of(fact_time, target_alias, mode)` renders a join predicate and nothing
  else, over an alias the model has already bound: the model reads the history with `k2_input`
  and aliases it, so the history is pinned at its tested snapshot and the macro reads no relation.
  The arguments are string literals: `fact_time` a column, `<alias>.<column>` or `<column>`,
  unquoted (a time computed from others is a column of a CTE first); `target_alias` an unquoted
  identifier; `mode` `'valid'` or `'known'`. Anything else is a compiler error at parse, and
  `sql.as-of` in `k2gen check`.
- **History** is half-open, `[valid_from, valid_to)` (ADR-030): the open row's `valid_to` is
  `9999-12-31 23:59:59 UTC`, a first version opens at `1970-01-01 00:00:00 UTC`, and neither is
  ever null. Exactly one version holds at any instant, and a fact exactly on `valid_from` picks
  the new version.
- **`mode='valid'`** renders `(<alias>.valid_from <= <fact_time> and <fact_time> < <alias>.valid_to)`:
  the version true at the fact's time, as the history now states it.
- **`mode='known'`** renders `(<alias>.recorded_at <= <fact_time> and <fact_time> < <alias>.known_to)`:
  the newest version known at the fact's time, so nothing recorded later is looked ahead to.
  `[recorded_at, known_to)` is each version's interval in knowledge time. `known_to` is no
  contract's column: `k2_known_to(keys)`, the second macro of the same file, renders it as
  `coalesce(lead(recorded_at) over (partition by <keys> order by recorded_at, valid_from), timestamp '9999-12-31 23:59:59 UTC')`,
  selected beside the history's columns in a CTE that the alias then names; `keys` is the
  history's key without `valid_from`. Two versions recorded the same instant are ordered by
  `valid_from`, so the earlier one's interval is empty and the later one is known. An alias without
  `known_to` fails the build at Trino; the predicate never matches two versions of one key.
- **Rejected for `known`**, each in a way the chosen form is not: the predicate
  `recorded_at <= fact_time` with a newest-per-key window after the join (each fact joins every row
  known before it, every earlier fixing of its currency on a daily table, and a model that forgets
  the window fans out into duplicate rows with no error); a correlated `NOT EXISTS` for a newer
  known row (the relation and the key columns as two more arguments, the history read twice, and a
  correlated subquery with an inequality whose plan on Trino nobody here has measured); a stored
  `known_to` in each history contract (a schema change of every history product for what one
  window computes). The chosen form keeps the three arguments, computes one window over the small
  history, and joins it by range on the key.
- **A daily fixing read as a history** (step W3-6): `ecb-fx-rates.gold_eur_rates_daily` has no
  `valid_from`, so `candles-eur` maps it in a CTE, `valid_from` the start of `rate_date` in UTC,
  `valid_to` the next `rate_date`'s, `recorded_at` its `rate_available_at`; the pattern is
  [`dbt/tests/k2_as_of/models/rate_as_of.sql`](../../dbt/tests/k2_as_of/models/rate_as_of.sql). A
  10:00 UTC candle then gets that day's fixing by valid time and the previous day's by knowledge
  time, since the day's is published at 16:00 Frankfurt time.
- **The lint.** `checks/sql.py` folds a `k2_as_of` or `k2_known_to` with valid arguments as
  rendering no relation, so `sql.model_reads` does not count it opaque and `checks.access` does not
  widen the model's reads to every input port. It refuses (`sql.as-of`) bad arguments, an alias the
  model's SQL binds nowhere (after FROM, JOIN or a comma, as a CTE name or a subquery's alias), and
  an alias bound straight to a `k2_input` whose contract lacks `valid_from` and `valid_to` (mode
  valid) or at all (mode known). An alias bound to a CTE, a subquery or the product's own table is
  accepted: the lint does not follow a CTE's columns, and Trino refuses a missing one at build.
  Following them would need the lint to resolve each CTE's select list, which it does not parse.
- **The cases.** [`dbt/tests/k2_as_of/`](../../dbt/tests/k2_as_of/) is a project of its own beside
  `k2_input`'s, with symlinks to both macros. `scripts/dbt-test.sh` step 4 compiles it with no
  warehouse and compares each mode's predicate and the window line by line, then makes each bad
  argument fail at parse. Its unit tests, on invented rows, hold every boundary: exactly on
  `valid_from` the new version, the instant before the old, a fact before the first fetch in the
  `1970-01-01` version and known to nobody, the open row to `9999-12-31 23:59:59` and nothing at
  that instant itself, two versions recorded the same instant, and the 10:00 UTC candle whose valid
  and known rates differ. They run where a warehouse listens.
- **Relationships** (step W3-2's check, the section below): a relationship's target is a declared input port
  of the referring product, its table's contract among the product's `inputPorts`, so every
  relationship test runs through `k2_input` and a reference the build never reads is refused; a
  target table with `valid_from` requires `asOf`, `valid` or `known`, the mode the model's
  `k2_as_of` uses for it, and `asOfColumn`, the column its `fact_time` names (the section below).
- **Inheritance** (step W3-3's check, the section below), as plan 005 states it: no output policy is weaker
  than an input's; a `delay` column is never earlier than the input's, a masked input column stays
  masked or is dropped, a registered transform is as strict as any input's.
- **An optional input that is absent.** On `candles-eur` only the `ecb-fx-rates` port declares
  `whenAbsent: empty`, so a paused ECB gives `rate_missing` rows and a `partial` product; its other
  input ports keep the default, `fail`.

## Relationships and inheritance, 2026-11-28 (phases 004 and 005, steps W3-2 and W3-3)

2026-11-28, a relationship's rules (owner's decisions): a column's `relationships` entry is valid
only when its target product is in the set (`docs.reference-unresolved`) and not retired
(`docs.relationship-retired`), the target table and column exist
(`docs.relationship-column-unknown`), both columns have one physical type
(`docs.relationship-type-mismatch`), and the target table is an input port of the referring
product, whatever its build (`docs.foreign-key-not-read`; before, a dbt table only, and its own
tables passed too): the key's test then runs in the product's own build through `k2_input` at the
tested snapshot, and the `access.inherit-*` rules run over the target. A target that keeps history
(a `valid_from` column, ADR-030) needs the relationship's point in time, two custom properties
(additive, `k2-v2.schema.json#/$defs/relationshipProperty`): `asOf`, `valid` or `known`, and
`asOfColumn`, the referring table's column the join is as of
(`docs.relationship-as-of-missing` without either). That column is a
`timestamp(6) with time zone`, `valid_from`'s type, since any other compares in a time zone the
reader sets (`docs.relationship-as-of-column`). A target without history takes neither
(`docs.relationship-as-of-unexpected`). The form, on `candles-eur`'s `instrument_id`:

```yaml
relationships:
  - type: foreignKey
    to: reference-data/security-master/instrument.odcs.yaml#/schema/instrument/properties/instrument_id
    customProperties:
      - {property: asOf, value: valid}
      - {property: asOfColumn, value: window_end}
```

The compiled catalog document carries each key as a column's `references` and the product's
`joinKeys`, with `asOf`; `asOfColumn` is not in it yet (`catalog-product.schema.json`).

2026-11-28, inheritance over an enriched product (W3-3): the `access.inherit-*` rules are
unchanged. `platform/k2gen/tests/fixtures/v2/enriched/` is plan 005's exit fixture, a product over
three domains shaped as `candles-eur`, laid over the repository's documents: `k2gen check` passes
it, fails it with `access.inherit-delay` when its `delayed_reader` delay is 10 minutes over
candles' 20, and with `access.inherit-role` when it also reads `security-master.asset`, which
offers no role (`tests/test_checks_access.py`, `test_the_enriched_fixture_*`).

2026-11-29, three sentences above overtaken by the build (an amendment, appended; the text above
stays as frozen):

- **The catalog document.** "`asOfColumn` is not in it yet" no longer holds for `joinKeys`: since
  W3-8 (`f3a2520`) each key carries `asOfColumn` beside `asOf` (`dependentRequired` in
  `catalog-product.schema.json`, so never one without the mode) and `product`, the target's product
  id, absent in a release compiled before phase 005. A column's `references` still carry
  `relation`, `column` and `asOf` alone. The page's "Joinable to" reads `joinKeys`
  (`platform/catalog-site/k2site.py`, `_sec_joinable`).
- **The enriched fixture's role finding.** `security-master.asset` offers `full_reader` since
  2026-11-28, so reading it is no longer a finding: `test_the_enriched_fixture_over_an_input_offering_no_role_fails`
  removes asset's `roles` first, and then finds `access.inherit-role` for both roles on the fixture
  and on `candles-eur` itself, which reads asset too.
- **A daily fixing read as a history** (the section above, step W3-6): `candles-eur` maps
  `valid_from` and `recorded_at` only, since it reads the rates by known time alone; `valid_to` is
  `rate_as_of.sql`'s, which tests both modes. A row the ECB product no longer carries (rate null,
  no `rate_available_at`) is recorded at 16:00 Frankfurt time of its `rate_date`, so the currency
  is `rate_missing` from then on (`contracts/market-analytics/candles-eur/models/ohlcv_1d_eur.sql`).

The relationship rule stands as frozen: a target is a declared input port of the referring product
(`docs.foreign-key-not-read`).

2026-11-29, the delay and row scope carriers (finding A-H1 of the phase 005 review, `991467b`;
appended): "the `access.inherit-*` rules are unchanged" above no longer holds for two of them. A
column derived from the input's delay or scope column no longer carries its policy: a window's start
derives from its trades as its end does, and a delay on the start shows a day's candle while its trades
are seconds old. `access.inherit-delay` and `access.inherit-row-scope` now accept the input's column
passed through (one `transformSourceObjects` entry, of its own name, followed through the product's own
tables, no `transformLogic` or `transformDescription`), and `access.inherit-delay` also a column of a
dbt table declaring `neverEarlierThan: {input: <contract id>.<column>, latest: <column>}`, additive in
`k2-v2.schema.json#/$defs/columnProperty`: `model.never_earlier_proof` compiles it into a sql quality
rule, emitted as a `k2_quality` test of the column at or after `latest` on every row, which fails the
build before publish (`docs.column-unknown` for a `latest` that is no column, `docs.quality-unsupported`
on a table dbt does not build). A row scope has no proof, so only a pass-through carries one. Candles'
four tables declare it on `window_end` through `last_trade_at` (candles 1.0.2); `candles-eur`'s
`window_end` passes candles' through.

## The data path as code, 2026-11-30 (phases 006 and 007, step I-1)

Frozen for B1-T1a and B1-T1b (`scripts/verify/soak_diff.py`, `make soak-diff`) from the "Data path"
section of [the 006 and 007 breakdown](../research/2026-11-29-phases-006-007-build-breakdown.md),
against the release compiler as it is. Where this differs from the breakdown it says so. The table
is the soak's definition: a path, image, service, one-shot key or rule this section cannot classify
is UNCLASSIFIED and fails closed, and a new kind of path joins a table here, through the
orchestrator, before soak-diff learns it.

**Three classes.** `dp` (the data path: a change restarts the 48 hours), `serving` (k2-api and the
catalog: a change restarts the 12 hours only), `other` (neither). Every item of every layer below
takes exactly one.

**Six layers, compared between two releases.** A release is the sealed directory
`<releases root>/<id>` (`k2gen.release.read`, `platform/k2gen/k2gen/release.py:229-246`, which
verifies every file against its manifest first; a release that fails that is an input error).

| Layer | Items | Equal when |
|---|---|---|
| `file` | every path of `manifest.json` `files` (every release file but the manifest; `release.py:154-156`, `:183`), by the release-path table below | the sha256 in both manifests is the same, or the path's normalisation (below) gives equal text |
| `image` | every key of `manifest.json` `images` (compose service to image ref; `scripts/deploy.py:1985-2033` names every service with an image, profiled ones included), by the service table below | the ref is the same string |
| `compose` | each service of `compose/docker-compose.yml` (`model.RELEASE_COMPOSE`), parsed with `yaml.safe_load` so anchors and merge keys are resolved, as `release.changed_services` compares them (`release.py:94-100`); each entry of its top-level `networks` and `volumes` | the parsed values are equal; a top-level key other than `services`, `networks`, `volumes` and `x-*` (anchors, already resolved into the services) is UNCLASSIFIED |
| `oneshot` | each key of `compiled/oneshots.json` `oneshots` (`platform/k2gen/k2gen/emit/pipeline.py:201-208`) | the key's object is equal |
| `rules` | `compiled/trino/rules.json` and `compiled/trino/groups.txt` | equal after the canary normalisation (below) |
| `repo` | every path of `git diff --name-only -z <FROM commit> <RELEASE commit>` (each manifest's `commit`), run in the repository, by the repository-path table below | (a path listed is a change) |

Why the `repo` layer, beyond the breakdown's "every path of both releases' manifests": six inputs of
data-path services reach the running stack from the live checkout, in neither a release nor an image
(compose bind mounts): `./docker/redpanda` and `./schemas/avro` in `redpanda-init`
(`docker-compose.yml:1267-1268`), `./config` in the three captures (`:1330`, `:1376`, `:1424`) and
`./config/*.yaml` in `spark-iceberg` (`:959-960`), `./docker/lake` in `spark-iceberg` (`:955`),
`./dbt` in `airflow-scheduler` and `airflow-dag-processor` (`:795`, `:861`), and
`./docker/postgres/ddl` in `prefect-db` (`:627`). A manifest cannot see them; the two tags' trees
can. A commit the repository lacks is an input error.

**The repository-path table.** Ordered; the first row that matches wins; `**` is any depth, `*` one
segment. A release path `documents/<p>` or `platform/<p>` takes the class of `<p>` here
(`release.py:154-156`, `run_code` at `:56-62`).

| Pattern | Class |
|---|---|
| `services/capture-rust/tests/**`, `**/README.md` (any README under any row of this table) | other |
| `services/capture-rust/**`, `config/**` | dp |
| `docker/redpanda/**`, `schemas/avro/**`, `docker/postgres/**` | dp |
| `docker/lake/**`, `docker/spark/**`, `docker/fetch/**` | dp |
| `domains/*/tests/**` | other |
| `domains/**` | dp |
| `docker/airflow/dags/**`, `docker/airflow/Dockerfile`, `docker/airflow/init-db.sh` | dp |
| `docker/airflow/statsd-mapping.yml`, `docker/airflow/tests/**` | other |
| `docker/dbt-runner/test_k2_dbt.py` | other |
| `docker/dbt-runner/**` | dp |
| `dbt/tests/**` | other |
| `dbt/**` | dp |
| `platform/runs/k2runs.py`, `platform/runs/run_record.sql`, `platform/runs/holds.sql` | dp |
| `platform/runs/test_*.py` | other |
| `platform/k2gen/tests/**` | other |
| `platform/k2gen/**`, `contracts/**`, `scripts/verify/catalog_drift.py`, `scripts/deploy.py`, `tests/access/expectations.yaml` | dp |
| `services/k2-api/**`, `platform/catalog-site/**` | serving |
| `docker-compose.yml` | compared by the `compose` layer, not here |
| `scripts/**`, `mk/**`, `Makefile`, `tests/**`, `docs/**`, `legacy/**`, `.github/**`, `.claude/**` | other |
| `docker/prometheus/**`, `docker/grafana/**`, `docker/alertmanager/**`, `docker/tools/**`, `docker/clickhouse/**`, `docker/trino/**`, `docker/README.md` | other |
| top-level `*.md`, `LICENSE`, `NOTICE`, `ruff.toml`, `.gitignore`, `.env.example`, `.trivyignore.yaml`, `schemas/README.md` | other |
| anything else, `platform/runs/` and `services/` paths no row names included | UNCLASSIFIED |

Beyond the breakdown's list: `docker/postgres/**` and the whole of `config/**` are dp (the bind
mounts above), and a README anywhere is other; an image that copies one (the dbt-runner image
copies `contracts/schema/` whole, `docker/dbt-runner/Dockerfile:35`) still shows as an `image`
change.

**The release-path table** (the `file` layer, after `documents/` and `platform/` above). Ordered,
first match wins; a release path no row matches is UNCLASSIFIED (as `model.need_of` refuses a path
`NEEDS_BY_PREFIX` lacks, `platform/k2gen/k2gen/model.py:148-166`).

| Release path | Class | Normalisation before comparing |
|---|---|---|
| `manifest.json` | not an item: not in `files` | |
| `provenance.json`, `documents/provenance.json` | other (tag, commit, tagger and each document's last commit, so always different) | |
| `compose/docker-compose.yml`, `documents/docker-compose.yml` | the `compose` layer | |
| `compiled/oneshots.json` | the `oneshot` layer | |
| `compiled/trino/rules.json`, `compiled/trino/groups.txt` | the `rules` layer | |
| `compiled/lake/backup-set.json` | dp | the top-level `tag` removed (`platform/k2gen/k2gen/emit/lake.py:328`: it is the release tag, always different) |
| `compiled/products/**`, `compiled/airflow/**`, `compiled/dbt/**`, `compiled/lake/**`, `compiled/trino/etc/**`, `compiled/trino/views.json`, `compiled/trino/views/**` | dp | |
| `compiled/catalog/**` | serving | the top-level `tag` and `issued` removed (`emit/catalog.py:161`, `:173`, `:192`) |
| `compiled/api/**` | serving | |
| `compiled/prometheus/**` | other | |

`compiled/trino/views/**` is beyond the breakdown's list: deploy's views step compares each view's
SQL file (`scripts/deploy.py:520-522`). Without the two normalisations no two releases of two tags
could be SAME on either line.

**The canary normalisation.** Each release's rules name its own canary,
`k2_release_<setSha256[:12]>` (`model.canary_user`, `model.py:576-580`), in the `queries` rule's user
pattern; every match of `k2_release_[0-9a-f]{12}` in either file is replaced by
`k2_release_CANARY`, then the two files are compared byte for byte. No other part of a rule is
exempt: the wrapper's drift check reads every table rule (`scripts/verify/catalog_drift.py:288-306`, `rule_reach`).

**The service table** (the `image` and `compose` layers; a service no row names is UNCLASSIFIED).

| Service, network or volume | Class |
|---|---|
| services `redpanda`, `redpanda-init`, `capture-*`, `minio`, `prefect-db`, `lakekeeper-migrate`, `lakekeeper`, `lake-init`, `spark-iceberg`, `trino`, `airflow-migrate`, `airflow-api-server`, `airflow-scheduler`, `airflow-dag-processor`, `fetch`, `dbt-runner` | dp |
| service `k2-api`; volume `k2-site` | serving |
| services `prometheus`, `grafana`, `cadvisor`, `alertmanager`, `airflow-statsd`, `redpanda-console`, `tools`, `clickhouse` | other |
| networks `k2-net`, `k2-catalog`, `k2-egress`; volumes `redpanda-data`, `minio-data`, `postgres-data`, `k2-spool`, `k2-openlineage` | dp |
| volumes `clickhouse-data`, `clickhouse-logs`, `prometheus-data`, `grafana-data`, `alertmanager-data` | other |

**The one-shot keys:** `fetch` and `dbt-runner` dp; `tools` other (no DAG task runs it, the factory
runs `fetch` and `dbt-runner` only, `docker/airflow/dags/factory.py:480-484`). A key no row names is
UNCLASSIFIED.

**The command.**

```text
make soak-diff RELEASE=<id> [FROM=<id>]
python3 scripts/verify/soak_diff.py <release dir> <from dir> [--repo <git directory>]
```

`FROM` defaults to the release id held in `${K2_RELEASES}/soak-from`, one line, which B1-D1 writes
once (`make soak-from RELEASE=<id>`, a `tools` one-shot, as `make demo-baseline` writes its record:
the releases root is written inside `tools`); with neither, an input error. `--repo` defaults to
the checkout holding the script. Read-only: it writes nothing and reaches no container.

**Its lines**, on stdout, in this order, nothing else:

```text
soak-diff: from <FROM id> to <RELEASE id>
soak-diff: UNCLASSIFIED <layer> <item>              one per item no table classifies
soak-diff: ERROR <message>                          one per input error (a release unreadable or failing its manifest, a commit missing, no FROM)
soak-diff: DP <layer> <item> added|removed|changed      one per data-path difference
soak-diff: SERVING <layer> <item> added|removed|changed one per serving difference
soak-diff: data path SAME|CHANGED
soak-diff: serving SAME|CHANGED
```

`<item>` is the path (`file`, `rules`, `repo`), the service name (`image`), `service:<name>`,
`network:<name>` or `volume:<name>` (`compose`), or the key (`oneshot`). An `other` difference
prints nothing. The two verdict lines print only when there is no UNCLASSIFIED and no ERROR line.

**Its exits:** 0, both verdicts printed and `data path SAME` (serving may be CHANGED: during the 48
hours every serving deploy is expected); 1, `data path CHANGED`; 2, any UNCLASSIFIED or ERROR line,
no verdict. **SAME** is exit 0 with `soak-diff: data path SAME`; the 12 hours' check is the
`serving` line, read by the operator (W5-7, W5-8).

**What restarts the 48 hours:** a deploy whose `make soak-diff RELEASE=<it> FROM=<B1's>` exits 1 or
2; any live operation of the breakdown's list (its "Data path" (a), last row) or of a data-path
service or volume above.

**What restarts the 12 hours** (on W5-2's release, from W5-3's reset): `make soak-diff
RELEASE=<live> FROM=<W5-2's id>` printing `serving CHANGED` or exiting non-zero; any other release
deployed (`make release-status` names another); the `k2-api` container stopped or recreated; any
restart of the 48 hours. A rerun of the catalog site from the same release (deploy's site step, the
daily timer) is not a change; nor are `docs/**`, operator scripts, or tests but
`tests/access/expectations.yaml`.

**Tests (B1-T1a, B1-T1b):** two releases compiled from one tree under two tags are SAME on both
lines; then one change per class of every table (a dp file, a serving file, an other file, an image
of each class, a service, a network, a volume, a one-shot key, a rule line, the canary's name alone,
a repository path of each class) gives the line and exit above, and one unclassified item of each
layer gives exit 2.

## Usage, 2026-11-30 (phases 006 and 007, step I-2)

Frozen for B1-U1 to B1-U6, W2-5b, I-7 and B1-R2, from D5 and the breakdown's defaults. The event's
shape is from the Kafka event listener's source (trinodb/trino, `plugin/trino-kafka-event-listener`,
read at `master`, not at the 484 tag): W0-1 checks every path below against an event Trino 484
writes, and a path that differs is amended here, through the orchestrator, before B1-U5 merges.

**The topic.** `k2.governance.query-usage`: one partition, `retention.ms=172800000` (48 hours),
`retention.bytes=1073741824` (1 GiB per partition), created by `docker/redpanda/init.sh` beside the
market topics (create, then alter, as the v3 topics' loop does, `:186-219`) and listed under the `governance` domain's
`topics` in `contracts/domains.yaml` (`connectors.topic-not-owned`,
`platform/k2gen/k2gen/checks/connectors.py:97-105`). Redpanda has no ACLs: any container on
`k2-net` can read or write it for those 48 hours (breakdown, sitting item 9).

**The listener** (B1-U2), `compiled/trino/etc/event-listener.properties`, so a change restarts
Trino (`model.NEEDS_BY_PREFIX`). Its content properties, frozen here:

```properties
event-listener.name=kafka
kafka-event-listener.broker-endpoints=redpanda:9092
kafka-event-listener.publish-created-event=false
kafka-event-listener.publish-completed-event=true
kafka-event-listener.completed-event.topic=k2.governance.query-usage
kafka-event-listener.excluded-fields=query,preparedQuery,plan,jsonPlan,payload,tables,routines,uri,remoteClientAddress,userAgent,clientInfo,clientTags,traceToken,sessionProperties,serverAddress,failureMessage,failuresJson,failureHost,failureTask,warnings,statistics,selectColumnsLineageInfo,output,connectorInfo,connectorMetrics,originalRoles,timezone,fatal
```

Completed events only (one per query, finished or failed). No `env-var-prefix`, so `eventMetadata`
is `{}`. Its failure settings (`terminate-on-initialization-failure`, `request-timeout`, a
`config.resources` file for the client's `max.block.ms`) are B1-U2's, held to two constraints W0-1
proves: Trino starts and serves with no broker (every throwaway lake but the run stage's has none),
and no query waits on a down broker. With the listener's own default, a failed start check stops
Trino; with `false`, the listener is a no-op until Trino's next start, so B1-T2's daily
measurement fails on a usage landing that did not grow.

**How the listener drops a field.** Jackson's property filter, applied to every object at every
depth, by a property's simple name (`KafkaRecordBuilder`); a dotted path is not supported, and the
property is omitted, not written null. So the list above names properties, and none of them is the
name of a property kept below. D5's three are `query` and `preparedQuery` (the query text),
`remoteClientAddress` and `userAgent`; the rest can carry query text, literal values, view or
filter text, client-supplied strings or a host address: `plan`, `jsonPlan`, `payload`, `tables`
(each table's view text and row filters), `routines`, `uri`, `clientInfo`, `clientTags`, `traceToken`,
`sessionProperties`, `serverAddress`, `failureMessage`, `failuresJson`, `failureHost`,
`failureTask`, `warnings`, `statistics` (its dynamic filter domains hold values),
`selectColumnsLineageInfo`, `output`, `connectorInfo`, `connectorMetrics`.

**The record** (from the listener's source): no key; the value UTF-8 JSON text,
`{"eventPayload": <QueryCompletedEvent>, "eventMetadata": {}}`. What may leave Trino, every other
leaf path failing W0-1's claim 3: under `eventPayload`, `metadata.{queryId, transactionId,
updateType, queryState}`, `context.{user, originalUser, principal, enabledRoles, groups,
clientCapabilities, source, catalog, schema, resourceGroupId, resourceEstimates, serverVersion,
environment, queryType, retryPolicy}`, `ioMetadata.inputs[].{connectorName, catalogName,
catalogVersion, schema, table, columns, physicalInputBytes, physicalInputRows}`,
`failureInfo.{errorCode.{code, name, type}, failureType}`, `createTime`, `executionStartTime`,
`endTime`; and `eventMetadata`. A further path in a real event is dropped by adding its name to the
list, or allowed by amending this paragraph, never silently.

**Bronze** is I-3's JSON shape: `lake.query_usage.bronze_query_event`, its `payload` the record value
as text. The landing (`lake.query_usage.landing`) and bronze are kept whole, as every Kafka landing
is (owner, 2026-11-28), readable by the platform's Spark and the product's builder only.

**Silver**, `query_usage` (a dbt `table` model, rebuilt each run; reader relation
`governance.query_usage.query_usage`, base `governance.query_usage__base.query_usage`): one row per
query and input table, over the bronze rows whose `createTime` is within the 90 days before the
build started. The key is (`query_id`, `input_ordinal`); a query whose event lists no input has one
row, `input_ordinal` 0 and the five input columns null. A query listed twice in bronze (the
producer's retry) keeps the row of its lowest (`kafka_partition`, `kafka_offset`). A payload with no
`eventPayload.metadata.queryId` string is not in silver.

| Column | Type | Null | From, under `eventPayload` |
|---|---|---|---|
| `query_id` | varchar | no | `metadata.queryId` |
| `input_ordinal` | integer | no | the input's position in `ioMetadata.inputs`, from 0 |
| `query_state` | varchar | no | `metadata.queryState`: `FINISHED` or `FAILED` |
| `session_user` | varchar | no | `context.user`: the session user, the caller for a k2-api read |
| `principal` | varchar | yes | `context.principal`: the authenticated identity, `svc.api` for a k2-api read |
| `source` | varchar | yes | `context.source` (`k2-api`, `services/k2-api/k2api/db.py:68`; `k2site`, `platform/catalog-site/k2site.py:83`) |
| `error_code` | integer | yes | `failureInfo.errorCode.code`; null for `FINISHED` |
| `error_name` | varchar | yes | `failureInfo.errorCode.name` (`PERMISSION_DENIED`) |
| `error_type` | varchar | yes | `failureInfo.errorCode.type` (`USER_ERROR`) |
| `created_at` | timestamp(6) with time zone | no | `createTime` |
| `started_at` | timestamp(6) with time zone | yes | `executionStartTime` |
| `ended_at` | timestamp(6) with time zone | no | `endTime` |
| `catalog_name` | varchar | yes | `ioMetadata.inputs[i].catalogName` |
| `schema_name` | varchar | yes | `ioMetadata.inputs[i].schema` |
| `table_name` | varchar | yes | `ioMetadata.inputs[i].table`, as written (`gold_x`, `gold_x$refs`) |
| `columns` | array(varchar) | yes | the input's column names, in the event's order (W0-1 records whether Trino 484 lists strings or objects; B1-U5's unit tests use that shape) |
| `product` | varchar | yes | the product's name, below |
| `kafka_partition` | integer | no | bronze's, the row's lineage |
| `kafka_offset` | bigint | no | bronze's |

The three times are UTC text, as Airlift's mapper writes an `Instant` (W0-1 confirms the form).

**The product an input belongs to,** `product`: product names are unique platform-wide
(`platform/k2gen/k2gen/model.py:351`) and a reader namespace is the product's fence, so: when
`catalog_name` is `lake`, a domain's reader catalog (`<domain fence>`) or its build catalog
(`<domain fence>_build`), `product` is `schema_name` with a trailing `__base` removed and every `_`
made `-`; otherwise null. A read of a view shows as its base and the base's `$refs` among the inputs
(the guard, `platform/k2gen/k2gen/emit/lake.py:92-114`), and a slot view (I-9) as the same base, so
every read of a product's reader relation, slot view or base carries its name. A name no product of
the release has (`run-records`) is no product's; the readers ignore it.

**A query of a product** is a distinct `query_id` with a row whose `product` is the product's name,
in any `query_state`, by a counted principal: a `session_user` that is not the platform's own. The
platform's own are `dbt_*`, `pub_*`, `k2_release_` and 12 hex digits, and every principal the
release's `contracts/access/principals.yaml` declares `kind: service`. A person and a partner
(`svc.partner-dashboard` is `kind: partner`) are counted: this replaces the breakdown's "`svc.*`",
since a partner is a reader by its grants. Every row stays in silver, the platform's included
(they mark when capture began, I-7); the two readers apply the rule.

**The readers** (sitting item 2): `svc.catalog` (counts on the site, never an identity, W2-5b) and
`svc.platform` (deploy's preflight, I-7) SELECT on `governance.query_usage.query_usage` and on nothing
else of the product; every other principal is denied the view, the base, bronze and the landing. No
grant.

**The DAG,** `query_usage`, `cron: "13 * * * *"`, the Kafka connector's tasks (I-1 of 2026-11-28),
`maxOffsetsPerPartition` B1-U4's. Its builder and publisher are `dbt_query_usage` and
`pub_query_usage` (`model.builder`, `model.publisher`).

**Amended 2026-11-30, from W0-1's run** (`scripts/verify/usage-listener.sh` on a release of
`phase/006-007-b1`, claims 1 to 4). Trino 484 sent three leaf paths the list above did not name
and the paragraph above did not keep: `context.originalRoles` and `context.timezone` (about the
user and the session) and `failureInfo.errorCode.fatal`. All three are now excluded at the
listener (the block above), so less leaves Trino and silver, which reads none of them, is
unchanged. The run also settled what this section left open: an excluded field is omitted, not
written null; `inputs[].columns` are `{"name", "type"}` objects; the three times are ISO 8601 UTC
text with nine fraction digits and `Z`; and after a start that could not reach the broker the
listener stays off until Trino's next start, as the source reads.

## The Kafka JSON payload, 2026-11-30 (phases 006 and 007, step I-3)

Frozen for B1-J1 to B1-J3, B1-U4 and B1-L8. A second framing beside the capture's: the two
governance topics carry JSON text with no framing and no schema registry (Trino's listener, I-2;
the OpenLineage post, I-4). The Avro path, `avro-confluent`, is unchanged byte for byte in what it
compiles, lands, stages and audits; W0-2's groups a to c hold it.

**The product file** (`k2-v2.schema.json#/$defs/kafkaConnector`, B1-J1):

| Field | `avro-confluent` (as today) | `json` |
|---|---|---|
| `envelope.format` | `avro-confluent` | `json`: each record value is one JSON document as UTF-8 text |
| `envelope.contract` | required (`connectors.envelope-unresolved`) | absent: the bronze contract is the one schema |
| `registry` | required, a stack host (`connectors.host-outside-stack`) | absent, refused by the schema |
| `filter` | optional | absent, refused by the schema: every record of the range is staged |
| `brokers`, `topic`, `payload` (`json`, the value's format), `startFrom`, `maxOffsetsPerPartition` | as today | as today |

The rules are schema conditionals on `envelope.format`, so no new check code;
`connectors.host-outside-stack` checks the brokers alone for `json`
(`platform/k2gen/k2gen/checks/connectors.py:134-141`), and `connectors.topic-*` are unchanged.

**The landing is unchanged**: every record of the planned range in `lake.<fence>.landing`,
`record_key` and `record_value` the bytes as read (I-1 of 2026-11-28; `docker/lake/kafka.py:76-80`),
the same snapshot summary keys (`tests/test_frozen_interfaces.py:222-229` holds them; JSON adds
none), the same plan, resume point, accept-data-loss and race rules.

**Bronze** (`connectors.kafka-bronze-shape` gains the `json` shape): one connector table,
`lake.<fence>.bronze_<name>`, keyed (`kafka_partition`, `kafka_offset`), primary key positions 1 and
2, columns exactly these in this order, by name and type:

| Column | Type | Required | Value |
|---|---|---|---|
| `kafka_partition` | integer | yes | the landing's |
| `kafka_offset` | bigint | yes | the landing's |
| `kafka_timestamp` | timestamp(6) with time zone | yes | the landing's |
| `payload` | varchar | no | the record value's bytes as text, when they are valid UTF-8; null otherwise, and for a null value |
| `batch_id`, `landed_at`, `run_id`, `release_id` | varchar, timestamp(6) with time zone, varchar, varchar | yes | the landing batch's lineage (`KAFKA_LINEAGE`, `connectors.py:62`) |

No `schema_id` and no decoded column: silver reads `payload` with Trino's JSON functions. Compiled
`pipeline.json` bronze `values` are `["kafka_timestamp", "payload"]` (`emit/pipeline.py:131-137`
already leaves out the key and the lineage).

**Staging** (`kafka.py`, B1-J2), by offset exactly as today (`stage`, `kafka.py:485-538`): per
partition the landing rows after bronze's through-offset to the landing's end offset, at one landing
snapshot, never from the topic; kept equals rows read and skipped is 0 (no filter); the bronze commit
carries `k2.kafka-offsets`, `k2.src-snapshot-id` and `k2.kafka-skipped` (all zero). The branch is
chosen by the compiled `connector.envelope.format`; the registry is never asked.

**The audit**, the same three checks under the same names (`CHECKS`, `kafka.py:87`), so publish is
unchanged: `accounting` and `keys_unique` as today; `parses` passes a staged row when its `payload`
is not null, parses as JSON (RFC 8259) whose top-level value is an object, and equals the UTF-8
decode of the landing row it came from, read again at the snapshot the stage read. A failure names
partition and offset, at most `LISTED` (10) rows, and never a byte or a character of the payload,
since a payload can carry what I-2 and I-4 drop elsewhere. A batch that staged nothing passes each,
as today.

**Proofs:** the fixture product of a new set (`platform/k2gen/tests/fixtures/kafka-json-fixture/`,
B1-J1) compiles with the Avro goldens unchanged; `tests/test_lake_kafka.py` (B1-J2) stages and
audits JSON values, a non-UTF-8 value, a JSON array, a scalar and a null value, each of the last four
failing `parses`; `kafka-path.sh` group `j` (B1-J3, W0-2) lands, stages, audits and publishes once,
killed before and after the landing commit.

**Note of 2026-11-30: set aside, not failed (B1-J4, the owner's decision).** For the two governance
telemetry products alone. Anything on the internal network can write their topics (Redpanda has no
ACLs) and the topics keep 48 hours, so under `parses` above one record that is not a JSON object
blocks every later load until an operator clears it, and the topic drops what waited behind it.

- **The contract:** `onMalformed` on the kafka connector (`k2-v2.schema.json#/$defs/kafkaConnector`),
  copied into `pipeline.json` as declared. `fail`, the default when absent, is everything above.
  `set-aside` is refused on `avro-confluent` by the schema (`const: fail` there) and outside domain
  `governance` by `connectors.set-aside-outside-governance`.
- **Malformed** is `kafka.malformed(value)`: a null value, bytes that are not UTF-8, text that is not
  RFC 8259 JSON, or JSON that is not an object. Nothing else is ever set aside: a payload bronze
  holds other than its value, a hole, a repeat and a well-formed record left out all fail as above.
- **Land:** unchanged. The landing holds every record, malformed ones included: the evidence.
- **Stage:** the driver reads the range's values at the stage's landing snapshot and names each
  malformed record by the same Python check `parses` uses. Those are left out of bronze and counted
  as skipped (`k2.kafka-skipped`), so the through-offsets move past them as past a filtered frame:
  no hole, no reread, and the same resume after a kill before or after the landing commit. The
  load's result gains `setAside`, the count (absent for every other product), which `record`
  writes into the load row's `detail` as it writes the whole result.
- **Audit:** the same three checks under the same names. `accounting` and `keys_unique` as above.
  `parses` reads every landing record of the range left-joined to bronze: a staged one passes as
  above; one not staged passes only when malformed, else `a well-formed record was not staged`.
  A passed row then reads `<n> frames parse; <k> set aside, landed and not staged:
  <topic>/<partition> offset <offset>: <reason>; ...`, at most `LISTED` named, then a count, facts
  only: the batch's `audit_checks` rows are the durable record.
- **The alert:** no per-product series carries a load's result ("Per-product alerts" above).
  `record`, after its rows and the lineage, fails as a task when load's result has `setAside`
  above 0, so `AirflowTaskFailed` fires on `<dag>.record`; `record` is a teardown, so the run's
  state is unchanged, as with I-4's undelivered lineage.
- **Silver** is unchanged: a set-aside record never reaches bronze, and before this note it never
  published either (it blocked). So `run_event`'s `unlisted_events_zero` and
  `conflicting_events_zero` still count bronze's JSON objects only.
- **Proofs:** `tests/test_lake_kafka.py`'s set-aside tests, the Avro pin unchanged;
  `test_checks_connectors.py` and `test_emit_pipeline.py` (`make test-k2gen`);
  `docker/airflow/tests/test_factory.py`'s `SetAside` (`make test-airflow`); `kafka-path.sh` group
  `j` claims 7 to 10, on `governance.lineage-events` (a container job).

## Lineage, 2026-11-30 (phases 006 and 007, step I-4)

Frozen for B1-C1 to B1-C3, B1-L1 to B1-L10, B1-O1 and B1-O2, W2-1, W2-2 and W2-5b, from D4 and the
breakdown's defaults. This step also changed the two frozen files it names:
`contracts/schema/catalog-product.schema.json` (the closures) and `services/k2-api/openapi.yaml`
(the route), with `tests/test_frozen_interfaces.py` holding both and
`services/k2-api/tests/test_skeleton.py` serving every route but one marked `x-k2-unbuilt`.

**The catalog document's additions** (`lineage`, additive; the existing `nodes` and `edges` keep
their meaning, this product's declared edges, `platform/k2gen/k2gen/emit/catalog.py:146-151`):

- `modelEdges`: `compiled` when `k2gen release` was given `--dbt-manifest <manifest.json>`,
  `notCompiled` when not (CI, the spine's `release` stage); then the closures hold no `model` edge.
- `up`, `down`: each `{nodes, edges}` (`#/$defs/closure`). `modelEdges`, `up` and `down` are all
  present or all absent (`dependentRequired`); a release compiled before B1-C1 has none.
- A node (`#/$defs/lineageNode`), every field required: `id` (contract id), `product`, `domain`,
  `relation` (reader name, null for a build serving table), `layer` (`bronze`, `silver`, `gold`,
  `mart`), `build` (`connector`, `dbt`, `platform`, `code`, `serving`), each as `outputs[]` states it.
- An edge (`#/$defs/lineageEdge`), every field required: `from`, `to` (contract ids), `kind`:
  `declared`, an output port's `inputContracts` entry to the port's table (today's edges);
  `read`, each `k2_input` target a table's model reads, from the input's contract id to the table, as
  `k2gen.checks.sql.model_reads` gives them (`platform/k2gen/k2gen/checks/sql.py:276`; an opaque
  model reads every input port, as `checks/access.py` reads it); `model`, an edge of the dbt
  manifest's `parent_map` whose parent and child are both models of contract tables
  (`model.k2.<fence>__<table>`, `model.dbt_model`), seeds, tests, sources and macros left out.
- **The graph and the closures.** The release's lineage graph is every product's edges of all three
  kinds. `up` of product P is every edge whose `to` is one of P's tables or upstream of one (reaches
  one along edges); `down`, every edge whose `from` is one of P's tables or downstream of one. Its
  nodes are those edges' endpoints and P's own tables. Nodes sorted by `id`; edges sorted by
  (`from`, `to`, `kind`), each triple once, so a declared edge also read appears twice, once per kind.
- The manifest's edges only are kept, never the manifest (B1-C3: `make release` runs `dbt parse` in
  the tag's dbt-runner image with `--network none`, as deploy's docs step does,
  `scripts/deploy.py:1620-1626`), so one tag and one image set still compile to one release.

**The route** (`openapi.yaml`, operation `getLineage`, built by W2-1):

```text
GET /v1/lineage/{product}?direction=up|down
```

`{product}` is the product's name alone (names are unique platform-wide, `model.py:351`), the
`Product` parameter's pattern. No key; a key changes nothing. `direction` is required.

| Status | `error` | When |
|---|---|---|
| 200 | | the closure, `Lineage` below |
| 400 | `bad_direction` | `direction` absent, given twice, or not `up` or `down` |
| 400 | `unknown_parameter` | any other query parameter |
| 404 | `not_found` | no product of that name in the release, or the release's document has no closure (compiled before B1-C1) |
| 410 | `retired` | the product is retired in the release (I-5; W3-1) |

The 200 body, `components.schemas.Lineage`: `release` (the release id), `product` (its id),
`direction`, `modelEdges`, `nodes` and `edges` (the document's `lineage.up` or `lineage.down` as
compiled), and `facts`: null when the run-facts file below is absent, unreadable, not of its shape
or `available` false; else `{"release", "generatedAt", "products"}`, the file's release and time and
its `products` entries for the products among the nodes, as the file holds them. Facts from an
earlier release (the window between a deploy and the site's rerun) are served with that release
named, never hidden. Header `K2-Product-State` (I-5).

**The run-facts file,** written by the catalog site (`k2site.py`, as `svc.catalog`, W2-5b) into each
generated tree beside the pages, so at `/site/catalog/<tree>/run-facts.json`, served at
`/catalog/run-facts.json`, read by k2-api from `/srv/k2-site/catalog/current/run-facts.json` through
the same resolution `Site.tree` uses (`services/k2-api/k2api/app.py:71-76`, a `current` outside the
site refused):

```json
{"schema": 1, "release": "<release id>", "generatedAt": "<UTC, Z>", "available": true,
 "products": {"<product id>": {
   "lastRun": {"runId": "<dag_id>/<run_id>", "at": "<UTC>", "ok": true, "failedTasks": "", "lastOkAt": "<UTC>"},
   "inputsRead": [{"contractId": "<id>", "snapshot": "<decimal>", "state": "<state>", "lagMinutes": 0.5}],
   "jobs": [{"namespace": "k2", "name": "<job name>", "runId": "<uuid>", "eventType": "COMPLETE", "eventTime": "<UTC>"}]}}}
```

`lastRun` is `read_facts`' (`platform/catalog-site/k2site.py:142-153`), null for a product with no run
in its window. `inputsRead` is the newest build run's `started` rows' `inputs` (`k2_dbt.py:833-837`),
each snapshot a decimal string or null, `lagMinutes` a number or null; null for a product with no
build. `jobs` is, for the run `lastRun` names, the newest event of each (namespace, name) among the
`run_event` rows (below) whose `run_id` or `parent_run_id` is an `openlineage_run_id` of that run's
run records; `[]` when none. With `--no-facts` or Trino unreachable the file says `"available":
false` and `"products": {}`. Times are UTC with `Z`; no principal, query or base name is in it.

**The OpenLineage path.** One job namespace, `k2`. An event's identity is (`job.namespace`,
`job.name`, `run.runId`, `eventType`, `eventTime`). Datasets use Trino's naming: namespace
`trino://trino:8443`, name `<catalog>.<schema>.<table>`; the fetch task's input is namespace
`https://<host>`, name the URL's path without its query.

- **Airflow** (B1-L1, B1-L2, B1-L3). `apache-airflow-providers-openlineage` in the Airflow image under
  Airflow 3.3.2's constraints file. The four Airflow services get `AIRFLOW__OPENLINEAGE__NAMESPACE=k2`
  and `AIRFLOW__OPENLINEAGE__TRANSPORT={"type": "file", "log_file_path":
  "/var/lib/k2/openlineage/events/airflow", "append": false}`; only `airflow-scheduler` mounts the
  volume `k2-openlineage` at `/var/lib/k2/openlineage`, read-write, since LocalExecutor runs every
  task there. With `append` false the client writes each event to a file of its own beside that
  path (W0-3a records the names); every regular file directly under `events/` whose name does not
  start with `.` is an event. `SparkTask` and `PinnedOneShot` give `get_openlineage_facets_on_complete`
  and `get_openlineage_facets_on_failure` an `OperatorLineage` built from the task's XCom `result`
  (the tables it names, by the naming above); the method catches everything and returns an empty
  one, so a facet never fails a task. `Refresh` keeps `openlineage_inject_parent_info=False`
  (`docker/airflow/dags/factory.py:230`).
- **dbt** (B1-L5, B1-L6a, B1-L6b, B1-L7). `openlineage-dbt` in `dbt/uv.lock`. The wrapper gains one
  option:

  ```text
  k2-dbt build --release <id> --product <domain>.<product> --run-id <dag_id>/<run_id> [--full-refresh] [--openlineage-parent k2/<dag_id>.build/<uuid>]
  ```

  The value must match `^k2/[a-z][a-z0-9_]*\.build/<lower-case UUID>$` and name the run's own DAG,
  else exit 3, the usage refusal. The build task passes the provider's run id of its own task
  instance (`lineage_run_id`); when the provider does not import, the factory passes no option. The
  wrapper runs `dbt-ol build` (C2: the same package's processor in process) instead of `dbt build`,
  with the dbt subprocess's environment (`k2_dbt.py:564-570`) gaining exactly
  `OPENLINEAGE_CONFIG=/tmp/k2-dbt/openlineage.yml`, `OPENLINEAGE_NAMESPACE=k2` and, with the option,
  `OPENLINEAGE_PARENT_ID=<its value>`; none is a credential. `openlineage.yml` is `transport:
  {type: file, log_file_path: /tmp/k2-dbt/openlineage/events, append: false}`. Exit codes are
  unchanged by any emitter outcome (W0-3b).
- **The wrapper's result line** gains one key, `openlineage`, on every run that reached step 4: the
  JSON array of every event file dbt-ol wrote, each object as written, in file-name order, when that
  array's compact JSON is at most 524288 bytes; otherwise `{"dropped": <events>, "bytes": <the
  array's size>}`; `[]` when none was written. The run's own rows that dbt-ol's run precedes
  (`audited`, `rolled_back` and every row after step 4) carry `openlineage_run_id`, the `run.runId`
  of the event whose `run.facets.parent.run.runId` is the option's UUID (the dbt command's run);
  `started` rows, and every row of a run with no option or no such event, carry null.
- **`record`** (B1-L4a, B1-L4b), in this order (today it writes the rows alone,
  `factory.py:402-426`):
  1. it writes the run's rows as today, each task row carrying `openlineage_run_id`, the `run.runId`
     of that task instance's events in the spool (job `<dag_id>.<task_id>`, their parent run the DAG
     run's OpenLineage run id as the provider gives it; W0-3a names the call), null when none is
     there;
  2. each event of build's XCom `openlineage` array is written into `events/` as
     `dbt-<sha256 of its compact JSON>.json`, so a retried `record` writes the same names;
  3. it claims, by `os.rename` into `claimed/<dag_id>__<run_id>/`, every event file of `events/` whose
     job name is the DAG's (`<dag_id>` or `<dag_id>.*`) or whose parent job's is, and every file of
     `events/` or of another `claimed/*/` last modified more than an hour ago (a DAG that runs no
     more, a `record` that died); a rename that finds no file lost to another `record` and moves on;
  4. it posts each claimed file alone to Redpanda's HTTP proxy, `POST
     http://redpanda:8082/topics/k2.governance.openlineage` (`docker-compose.yml:204-205`), with
     `Content-Type: application/vnd.kafka.json.v2+json` and body `{"records": [{"value": <the event>}]}`,
     standard library only, a 10 s timeout, and deletes the file on a 2xx;
  5. it fails as a task, after the rows are written, when a post failed (the file stays claimed for
     a later `record`), a task row of this run has a null `openlineage_run_id`, or build's
     `openlineage` is `{"dropped": ...}`. `record` is a teardown, so the run's state is unchanged and
     `AirflowTaskFailed` fires (`docker/prometheus/rules/airflow-alerts.yml:59`).

**The product** `governance.lineage-events` (B1-L8, B1-L9; R1): topic `k2.governance.openlineage`,
created and declared as I-2's topic is, with the same retention; DAG `lineage_events`, `cron: "43 * * *
*"`; bronze `lake.lineage_events.bronze_run_event` in I-3's JSON shape, its `payload` one event;
silver `run_event` (reader relation `governance.lineage_events.run_event`), a dbt `table` model over
the bronze rows whose `eventTime` is within the 90 days before the build, one row per identity (the
lowest `kafka_partition`, `kafka_offset` kept), so a repost adds nothing:

| Column | Type | Null | From the event |
|---|---|---|---|
| `event_type` | varchar | no | `eventType` |
| `event_time` | timestamp(6) with time zone | no | `eventTime` |
| `job_namespace` | varchar | no | `job.namespace` |
| `job_name` | varchar | no | `job.name` |
| `run_id` | varchar | no | `run.runId` |
| `parent_job_name` | varchar | yes | `run.facets.parent.job.name` |
| `parent_run_id` | varchar | yes | `run.facets.parent.run.runId` |
| `inputs` | array(varchar) | no | each `inputs[]` as `<namespace>/<name>`, in order; `[]` for none |
| `outputs` | array(varchar) | no | each `outputs[]` likewise |
| `producer` | varchar | no | `producer` |
| `kafka_partition` | integer | no | bronze's |
| `kafka_offset` | bigint | no | bronze's |

The key is the identity's five columns. An event that does not validate against the vendored
`contracts/schema/openlineage-2-0-2.json` (B1-L10) is not in silver. Readers (sitting item 3):
`svc.catalog` alone SELECT on the reader view; everyone else, `svc.platform` included, is denied
it, its base, bronze and the landing. Dataset names here may be base names (`<fence>__base`), which
is why the product is platform-only and the route serves none of them.

## REST complete, 2026-11-30 (phases 006 and 007, step I-5)

Frozen for W3-1 to W3-6c and W4-12b, from plan 007, R2 and the breakdown's defaults; `as_of`'s
slots are I-9's, below. `services/k2-api/openapi.yaml` moved with this section (the cursor,
`as_of`, `asOf`, the three headers, 410 `retired`, `snapshot_moved`), and
`tests/test_frozen_interfaces.py` holds it. Until each step builds its part, k2-api answers as
phase 003 left it (`services/k2-api/k2api/app.py:330-333`, `:435-436`).

**The state headers** (W3-1), read from the release's catalog document (`status`, `lifecycleChange`;
`platform/k2gen/k2gen/emit/catalog.py:154-155`), the breakdown's reading of plan 007's "lifecycle
table":

| Header | On | Value |
|---|---|---|
| `K2-Product-State` | every answer of the product, contract, data and lineage routes, a 410 included | `active`, `paused`, `deprecated` or `retired` |
| `Deprecation` | a `deprecated` product's answers | `@<seconds since the epoch>` of `lifecycleChange.since` at 00:00:00 UTC (RFC 9745) |
| `Sunset` | a `deprecated` product whose `lifecycleChange` has `sunset` | that day at 00:00:00 GMT as an HTTP-date, `Sun, 01 Aug 2027 00:00:00 GMT` (RFC 8594) |

**410 `retired`** on those four routes while the product is `retired` in the release, body
`{"error": "retired", "message": "<product id> is retired since <since>"}`; 404 `not_found` once its
documents leave the release.

**The keyset cursor** (W3-2a, W3-2b). Offered on an output whose declared key (`primary_key`,
`app.py:216-221`) is not empty, has every column `required` in the catalog document, and holds only
types an equality filter takes (`FILTERABLE`, `app.py:39-40`); any other output keeps 422
`result_too_large` over `limit` (a null in a key would be skipped by the predicate, and a type the
filter cannot bind cannot be one). The page is ordered by the key ascending, as today
(`app.py:409-413`), and read `limit + 1` rows deep: `next` is null when at most `limit` rows came
back, else the cursor of the page's last row, the extra row dropped. The key columns are read even
when `fields` leaves them out, and returned only as `fields` asks.

`next` is base64url without padding of the compact JSON
`{"v": 1, "snapshot": "<decimal>", "slot": <0 to 7> | null, "asOf": "<YYYY-MM-DD>" | null, "key": [<value>, ...]}`:
the tested snapshot (or the slot's) the page was read at, the slot and day with `as_of`, and the
last row's key values in key order, each as that row's JSON holds it. The next page's request
carries `cursor` and the first page's `fields`, `limit`, `filter.*` and `as_of`. It is refused 400
`bad_cursor` when it does not decode, `v` is not 1, `key` does not hold one value per key column of
the column's type (`typed`, `app.py:287-318`), its `asOf` is not the request's `as_of` (both absent,
or equal), or the output offers no cursor. The next page adds, ANDed with the filters, the expanded
lexicographic predicate over key `(k1, ..., kn)` and values `(v1, ..., vn)`:
`(k1 > ?) OR (k1 = ? AND k2 > ?) OR ... OR (k1 = ? AND ... AND kn > ?)`, every value bound, never
spliced. Before it reads, the tested ref (or the slot tag) is read from `$refs` as today: a snapshot
other than the cursor's is 422 `snapshot_moved`, and a client walks again from the first page
(a view cannot be read at an older snapshot, ADR-061). A walk with no publish across it repeats and
skips no row (W3-2b, W3-6b).

**`as_of`** (W3-3a, W3-3b). `as_of=<YYYY-MM-DD>`, a UTC day. Not a real day: 400 `bad_as_of`. Then,
with `today` k2-api's UTC date at the request:

1. the output's tested ref is `main` (a connector or platform table): 422 `as_of_unavailable`;
2. the day is before `today - 7` or after `today - 1`: 422 `as_of_unavailable`;
3. the base's `$refs` (`views.json`, as `tested_snapshot` reads them, `app.py:357-376`) as svc.api:
   of the markers `asof_<i>_<yyyymmdd>` (I-9) dated at or before the day, the newest; none, or one
   dated before `today - 8`, or the slot tag `asof_<i>` absent or on another snapshot than the
   marker: 422 `as_of_unavailable`. (A marker older than `today - 8` may stand where a later day's
   publish was overwritten, so it is never trusted; one at `today - 8` or later cannot be.)
4. the slot view `<relation>__asof_<i>` is read as the caller, probed first as the reader view is
   (`app.py:415-423`), the slot tag read before and after as the tested ref is, so a slot moved
   under the read is read again once, then 503 `snapshot_moving`;
5. the page's `snapshot` is the slot's, and it gains `asOf: {"requested": "<the day>", "published":
   "<the marker's day>"}`; without `as_of` the key is absent.

A slot moves only in a publish's tag commit, so a day's answer never shows a build that failed its
tests (W3-6c). k2-api computes the names (`asof_<i>`, the marker, `__asof_<i>`) with I-9's rules
itself: its image holds no k2gen (`services/k2-api/Dockerfile:21-23`).

**A key's revocation alone** (W3-4a). `make api-key-revoke PRINCIPAL=<id>` (in `mk/api.mk`, new),
`principal-secret.py api-key --revoke --principal <id>`: under `api/keys.json`'s flock it removes
every hash that maps to the principal, and removes `api-keys/<id>.key` if it is there; the password,
its line in `trino/password.db` and the principal's other files are untouched. Exit 0 with
`principal-secret: <id>: revoked <n> key(s)` on stderr; exit 1, nothing changed, when the principal
has no key and no key file. `make api-key PRINCIPAL=<id> ROTATE=1` (`mk/principals.mk:15-17`) stays
the rotation.

**The key record (R2)** (W3-4b), `<releases root>/key-log.jsonl` (`${K2_RELEASES:-$HOME/k2-releases}`,
on the host, as deploy appends `deploy-log.jsonl`, `scripts/deploy.py:268-279`), one JSON line per
change, keys sorted, fields exactly:

| Field | Type | Value |
|---|---|---|
| `at` | string | UTC, `YYYY-MM-DDTHH:MM:SS.ffffffZ`, when the change was written |
| `principal` | string | the principal id |
| `kind` | string | `api-key` or `password` |
| `action` | string | `issue` (none before), `rotate` (`ROTATE=1` over one), `revoke` (`api-key --revoke`), `remove` (`make principal-remove`, one line per kind it removed) |
| `operator` | string | the host user, `getpass.getuser()`, as deploy records it (`scripts/deploy.py:215`) |
| `toFile` | boolean | issue, rotate: `TO_FILE=1` given; revoke, remove: a file of that kind was removed |

Never a key, a password or a hash of either, nor a file's content; no schema file (the breakdown's
default), the test holds the fields. The order, inside the secret file's flock: the secret change is
written; the line is appended under an exclusive flock on `key-log.jsonl` and fsynced; if the append
fails, the secret file is written back to what it held and the command exits 1, `secret change
refused: the key record could not be written`, so no change goes unrecorded.

**The rotation bound (R2)**: 10 s from `make api-key ... ROTATE=1`'s exit to the old key's 401 and
the new key's 200, and from `make api-key-revoke`'s exit to the key's 401. k2-api stats
`keys.json` on every authenticated request (`services/k2-api/k2api/keys.py:27-49`); the bound is the
file share's lag. `scripts/verify/key-rotation.sh` (W3-5a) polls every 0.25 s and prints each delay.

## The catalog site's additions, 2026-11-30 (phases 006 and 007, step I-6)

Frozen for W2-2 to W2-7 and W2-6b, from D5, D6 and plan 006; the generator's docstring states it
(`platform/catalog-site/k2site.py`). The site stays generated, read-only and static, rendered by
`render` (pure: one release, one facts dict and one time give one set of bytes) and written by
`publish` as one tree (`k2site.py:608-641`).

**Files `render` adds**, beside `index.html` and each `<domain>/<product>/index.html`:

| Path in the tree | What | Built by |
|---|---|---|
| `search.html` | every product, every output table (its reader relation), every column (`<relation>.<column>`, its type and description) and every join key (`from` to `to`), each an `<li>` linking to its product page (a column to `#<table>`), carrying `data-k2-search`: its words, lower case, space separated; an `<input id="k2-search" type="search">` outside any form. Whole and usable with script off | W2-3, `platform/catalog-site/search.py` |
| `search.js` | the site's one script, from a string constant in `search.py` (a release ships only `.py` of `platform/catalog-site/`, `platform/k2gen/k2gen/model.py:80-87`): on the input's `input` event it hides each `<li>` whose `data-k2-search` lacks a typed word; no `eval`, no inline code or handler, no network, no storage, no URL read | W2-4 |
| `run-facts.json` | I-4's file, from the same facts | W2-5b |

`search.html` loads it with `<script src="search.js" defer></script>`; no other page loads a script.
Every page's nav links to `search.html` beside "All products".

**Sections each product page gains** (W2-6a), each one `_sec_*` function, in this order after the
tables: lineage, quality, usage.

- **Lineage:** one inline SVG per closure (`up`, then `down`) from `lineage_svg.svg(closure,
  product_id) -> str` (W2-2): nodes layered by their distance from the product's tables, each
  labelled by contract id and linked to its product's page; `declared` edges solid, `read` dashed,
  `model` dotted, with a legend; every text through `html.escape`; no script, style attribute or
  external reference. A document without closures says "lineage not compiled for this release".
- **Quality:** the newest build invocation's tests by name (`test_name`, `status`, `failures`, from
  `governance.quality_results.test_results`, `platform/k2gen/k2gen/model.py:1300-1312`), and the
  last five build runs' outcomes (`runId`, `at`, `ok` and failed tasks, from the run records). A
  test's `message` is never shown (a unit test's diff holds rows).
- **Usage:** queries of the product over the 30 days before generation, I-2's count (counted
  principals, distinct `query_id`), in total and per output table. A count only: no principal, no
  source, no query time.
- **The snapshots the newest build read:** each input's contract id, snapshot, state and lag, as
  the run-facts file's `inputsRead` (W2-5b), in the status section.

**The facts `read_facts` adds** (W2-5a, W2-5b), all read as `svc.catalog` with bound values, each
under `facts["products"][<product id>]` beside today's keys (`k2site.py:125`):

| Key | Value |
|---|---|
| `testsByName` | `[{"name", "status", "failures"}]` of the newest invocation, sorted by name; `[]` without tests |
| `builds` | the newest five build runs, newest first: `[{"runId", "at", "ok", "failedTasks"}]` |
| `inputsRead` | as in I-4's file, or null |
| `usage` | `{"queries30d": <n>, "byTable": {"<contract id>": <n>}}`, or null when `governance.query_usage.query_usage` is not readable yet (`NOT_YET`) |
| `jobs` | as in I-4's file |

`svc.catalog`'s reads gain exactly two relations, each SELECT on the reader view and nothing else
(the rules of B1-U6): `governance.query_usage.query_usage` and `governance.lineage_events.run_event`.

**The CSP** (W2-6b), on `/catalog/` only: `default-src 'none'; script-src 'self'; style-src
'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'`
(`services/k2-api/k2api/app.py:47` today, without `script-src`). `/dbt-docs/` unchanged (`:51-53`).

**The check** (W2-7), `scripts/verify/catalog-site.sh`: every product and every column of the
release in `search.html`; each product page with its lineage, quality and readers sections;
exactly one `.js` file in the tree, `search.js`, byte for byte `search.py`'s string; no `<script`
in any page but `search.html`'s one tag; `run-facts.json` valid JSON of I-4's shape with no
principal id, base name or query text in it.

## The retirement input, 2026-11-30 (phases 006 and 007, step I-7)

Frozen for B1-R1 and B1-R2, from plan 006 ("no declared reader, and no query in 30 days") and the
breakdown's defaults; `platform/k2gen/INTERFACES.md` lists it. The checks stay pure functions of
documents (ADR-056 part 1): usage enters as a file, read from Trino by deploy, never by k2gen.

**A retirement** is a product whose status is `deprecated` in the previous release's set and
`retired` in this one, the one transition into `retired` (`platform/k2gen/k2gen/checks/versions.py:41-48`).
Today it also needs the sunset passed (`versions.retired-before-sunset`, `:128-136`) and no live input
port on it (`versions.retired-while-input`, `:170-174`).

**The usage file**, UTF-8 JSON, every key required:

```json
{"windowDays": 30, "readAt": "<UTC>", "historyStart": "<UTC>" | null,
 "products": {"<product id>": {"newestQuery": "<UTC>" | null}}}
```

`windowDays` an integer of at least 1 (deploy writes 30); every time RFC 3339 in UTC with `Z`;
`readAt` when the writer read it, added to the breakdown's shape so the check compares against the
file and never its own clock; `historyStart` the oldest `created_at` in
`governance.query_usage.query_usage` (I-2: every row, the platform's included, so it marks when
capture began), null while the view is empty or not yet built; `newestQuery` the newest
`created_at` of a query of the product by a counted principal (I-2), null for none in the 90 days
silver holds.

**The codes**, each an error but the last, each on the retiring product's `product.odps.yaml`:

| Code | Needs the file | Fails when |
|---|---|---|
| `versions.retired-with-readers` | no: every `k2gen check` and `k2gen release` | the retiring product's `grants.yaml` grants any role to anyone; the message names each grant |
| `versions.retired-while-queried` | yes | its `newestQuery` is at or after `readAt` minus `windowDays` days |
| `versions.usage-history-short` | yes | `historyStart` is null or after `readAt` minus `windowDays` days, or the product is missing from `products`: fail closed, so no product can retire until 30 days after B1's deploy |
| `versions.usage-not-evaluated` (warning) | no; only without it | a retirement was checked with no file: the message says the 30-day rule was not evaluated |

**The command:** `k2gen check --set <dir> --previous <dir|none> [--usage <file>]`. With `--usage`,
the two file codes run and the warning does not; a file that is not of the shape above prints
`k2gen check: --usage <file>: <problem>` on stderr and exits 2. `k2gen release` takes no `--usage`
(it has no network and compiles in CI): it runs the first and the last code, so `make release`
against the live release prints `warning versions.usage-not-evaluated <path>: ...` for a set that
retires a product. **CI's line:** CI checks and compiles with `--previous none`
(`scripts/verify/ci-validate.sh:23-30`), so no transition, and no retirement rule, is ever evaluated
there; `ci-validate.sh` adds one line to its summary, `retirement rules not evaluated: CI compiles
with --previous none and reads no usage` (B1-R1 takes that file, which no B1 row lists). The module
shape stays `check(docs, previous)` (A3); the file codes are `versions.retirement(docs, previous,
usage) -> list[Finding]`, which `cli.py` and deploy call.

**Who writes it** (B1-R2): deploy's preflight, for a target release with at least one retirement
against the live one, reads `governance.query_usage.query_usage` as `svc.platform` over TLS (its one
read of the product, I-2), writes the file to its own temporary directory (never into a release or
the releases root), runs `versions.retirement` and refuses the deploy on any error finding, naming
it. A target that retires nothing reads no usage.

**Proofs:** a failing fixture per code under `platform/k2gen/tests/fixtures/v2/bad/versions/`
(B1-R1), each with its own usage file; `tests/test_deploy.py` (B1-R2) for the preflight's read and
refusal over a fake Trino.

## The demo, 2026-11-30 (phases 006 and 007, step I-8)

Frozen for W4-6a to W4-8, W4-12a, W5-2 and W5-3, from D3, D7, D8, D9 and R4. No demo-only code:
`make demo` reads the live platform and runs two chaos scripts on throwaway lakes; `make demo-reset`
is drops and a deploy of a recorded release, each an existing operation. New files:
`scripts/demo.py`, `mk/demo.mk`, `tests/test_demo.py` (the shared-file order of the breakdown).

**The baseline record,** `make demo-baseline RELEASE=<id> [ONBOARDED=<product id>]` (W4-7a):
refused, exit 2, unless `RELEASE` is the release every pointer names (`scripts/deploy.py:140`, the
live one) and `ONBOARDED`, when given, is a product of it. Written in a `tools` one-shot (the
releases root is written only there, ADR-058) as `${K2_RELEASES}/demo-baseline`, one JSON line,
replacing any earlier one by a rename:

```json
{"release": "<release id>", "onboarded": "<product id>" | null, "recordedAt": "<UTC>", "operator": "<host user>"}
```

`onboarded` names the product moment (a) shows when the live release holds nothing beyond the
baseline (W5-2 records `macro-economy.world-gdp`): a field, since no document says which product
was onboarded last. Prints `demo-baseline: <release id>`; exit 0.

**`make demo`** (W4-6a, W4-6b) on whatever release is live, changing nothing live: its reads go to
Trino at `127.0.0.1:${K2_TRINO_PORT:-8443}` over TLS (CA `${K2_SECRETS}/tls/ca.pem`) and to k2-api at
`127.0.0.1:${K2_API_PORT:-8095}`, as `svc.catalog` (run records, the drift lines' catalogs,
`SHOW CATALOGS`) and as `p.canary-full` (moment b), each from its platform-held file under
`${K2_SECRETS}` (`principals/<id>.password`, `api-keys/<id>.key`); the two chaos scripts are
throwaway lakes, so `make demo` holds the container slot. Its stdout, in order:

```text
demo: release <live id>; baseline <baseline id> | no baseline recorded
demo: (a) PASS <product id>: run <dag_id>/<run_id> audited snapshot <id> under <release id>; /catalog/<domain>/<product>/ 200
demo: (a) PASS no onboarded product yet
demo: (b) PASS governance.access-canary: page 200; <n> rows by SQL and by REST as p.canary-full, difference empty
demo: (c) PASS <n> canary rows of the live access suite, 0 FAIL
demo: (d) PASS fx-bad-file <its PASS line>; dbt-failing-test <its PASS line>; lineage candles-eur up: fx-reference, market-analytics, reference-data
demo: PASS 4 of 4 moments in <s> s
```

Each moment prints one line, `PASS` or `FAIL <reason>`. (a): the products of the live release that
the baseline's lacks (by `manifest.json` `products`), each its newest `audited` run record whose
`release_id` is the live release, and its page's HTTP status; with none, the record's `onboarded`
product's newest `audited` row under any release; with neither, the vacuous line (W4-8). (b): the
canary's catalog page is 200, and its reader view's rows read by SQL and by
`GET /v1/data/governance/access-canary/events` as `p.canary-full`, ordered by the key, are equal.
(c): `make access-verify LIVE=1`'s canary rows (D7), each PASS. (d): `scripts/chaos/fx-bad-file.sh`
and `scripts/chaos/dbt-failing-test.sh` on throwaway lakes of the live release (D8), each its own
`0 FAIL` line, and `GET /v1/lineage/candles-eur?direction=up` naming at least those three domains
among its nodes (metadata only, D9). The last line is `demo: PASS 4 of 4 moments in <s> s` or
`demo: FAIL <the moments that failed>`. Exits: 0, all four hold; 1, a moment failed; 2, it cannot
run (no live release, or a file it needs absent, named, never its content). It prints no row of any
product but the canary.

**`make demo-reset [PROJECT=<compose project>]`** (W4-7b to W4-7d, W4-7f). Scope: the products of
the live release that the baseline release lacks, and for each of them nothing else. With `<f>`
the product's fence (its DAG id), `<w>` its domain's warehouse (`model.warehouse`), in this order,
each step printing `demo-reset: <step>: ok | skipped <why> | FAILED <why>`:

| Step | What |
|---|---|
| refuse | exit 2, nothing changed: no baseline record, or its release not under the root; the live release lacks a product the baseline holds (the reset only removes); `PROJECT` names a project whose containers the reset would touch are not all labelled with it and named `<PROJECT>-*` (W4-7f; without `PROJECT`, the live project and its `k2-*` containers). Nothing beyond the baseline and live is the baseline: `nothing to reset`, exit 0 |
| backup | `make backup` (with `PROJECT`, against its MinIO, `K2_MINIO_CONTAINER`) |
| pause | `airflow dags pause <f> -y` through deploy's Airflow command path (`scripts/deploy.py:619-632`), then wait until `dags list-runs <f> --state running` is empty, at most the schedule's `timeoutMinutes` or 30 minutes |
| drop | `make drop TARGET=<w>.<f>`, `TARGET=<w>.<f>__base`, `TARGET=k2.<f>` (landing, bronze, the platform tables) and, for a fetch kind, `TARGET=landing:<domain>/<product>` (W4-7e), each with its own copy and backup (`scripts/drop.sh:17-18`); a target the catalog or MinIO no longer holds is `skipped absent`, so a rerun goes on |
| deploy | `make deploy RELEASE=<baseline>`, only now: deploy refuses a release whose backup set drops storage still held (`scripts/deploy.py:908-929`, `:957-959`) |
| dag | `airflow dags delete <f> -y`, the same path |
| spool | `/spool/<f>` removed from the project's `k2-spool` volume by a `docker run --rm --network none` of the live release's `fetch` image (`compiled/oneshots.json`) with the volume at `/spool`, so the next showing's first fetch is not `unchanged` (exit 10) |
| principals | `make principal-remove PRINCIPAL=dbt_<f>`, then `pub_<f>`, with `FORCE=1` only when the checkout still declares the product, the reset having checked the baseline does not; the key record gains their `remove` lines (I-5) |
| verify | `make release-verify` exits 0, and no `DRIFT` or `LEFT` line of it (`scripts/verify/catalog_drift.py:343-358`) names a namespace `<f>` or `<f>__base` of any warehouse, or `k2.<f>`; then `SHOW CATALOGS` as `svc.catalog` over TLS, printed (R3) |

The last line: `demo-reset: PASS baseline <id> live; removed <product ids>` or `demo-reset: FAIL at
<step>`. Exits: 0, reset and verified; 1, a step failed (it stops there; what was done is printed);
2, refused before any change. Lab mode only: production mode is the to-release plan's.

**The rehearsal** (W4-7g, B1-T5a, W0-4): section 7c of `scripts/verify/deploy_rehearsal.py` deploys
a product of a new domain onto the rehearsal project (the merge path) and records it as the
baseline; 7d deploys a second product of that domain from its own release, asserts the baseline's
deploy refused while that product's storage is held, then runs `make demo-reset
PROJECT=k2-rehearsal` and its verify; twice. The stand-in scheduler gains `dags delete`.

## The day slots, data side, 2026-11-30 (phases 006 and 007, step I-9)

Frozen for B1-S1 to B1-S8 and W0-6, from D1 and the breakdown's defaults; k2-api's read of them is
I-5's. A reader still reaches a dbt or code output only through a guarded view over a tag
(ADR-061): a past day is a view of its own over a tag of its own, never `FOR VERSION AS OF` on a
view, which Trino 484 refuses and the access suite holds (`tests/access/expectations.yaml:80-82`).
Two choices here depart from the breakdown, each to keep today's data path byte for byte until its
step lands: the slot views sit under a new key of `views.json`, and the tag comes from the view.

**Names** (`model.py`, B1-S1), every time a UTC date:

| Name | Value |
|---|---|
| `ASOF_SLOTS` | 8: the publish day and the seven before it are held |
| `slot_of(day)` | `(day - date(1970, 1, 1)).days % 8` |
| `slot_tag(i)` | `asof_<i>`, a tag on the base |
| `slot_marker(i, day)` | `asof_<i>_<yyyymmdd>`, a tag on the same snapshot, saying which day the slot holds |
| `slot_view_relation(relation, i)` | `<reader relation>__asof_<i>`, in the reader namespace beside the reader view (a table name holds no `__`, so it is never a table's, `model.py:301`) |

Every ref of a base whose name starts with `asof_` is one of these two forms or drift. The outputs
with slots are exactly those with a reader view: every dbt or code output of a product not retired
(`platform/k2gen/k2gen/emit/lake.py:298-299`). The lake emitter refuses an output whose slot view's
name would pass `model.MAX_IDENTIFIER` (63): a table name of at most 55 characters (the repository's
longest is well under).

**`views.json` and the view files** (B1-S1): `{"views": [<unchanged>], "slots": [<entry>, ...]}`, the
`slots` entries sorted by `relation`, eight per view: `{"relation": <slot view>, "base": <the view's
base>, "columns": <the view's C>, "owner": <its publisher>, "slotOf": <the reader view>, "slot":
<0 to 7>}`. A release without the key has no slots (`[]`). Every reader of `views` keeps reading
it unchanged; that is why the slots are not in that list: the wrapper maps `views` by base
(`docker/dbt-runner/k2_dbt.py:248`) and would find eight views per base, and the access suite's
stage creates every entry of `views` as an `audited` view (`scripts/access_verify.py:908-910`). Each
slot view's SQL file is emitted too, `compiled/trino/views/<slot view>.sql` (`model.view_sql_path`),
so deploy's changed-view test covers slots as it covers views (`scripts/deploy.py:520-522`).

**The SQL and its owner.** `model.View` gains `slot: int | None = None` and `slot_of: str | None =
None`; `lake.view_sql(view, columns)` keeps its signature and writes `slot_tag(view.slot)` where it
writes `'audited'` when `slot` is set, in both places: `SELECT <columns> FROM <base> FOR VERSION AS
OF 'asof_<i>' WHERE EXISTS (SELECT 1 FROM "<base>$refs" WHERE "name" = 'asof_<i>' AND "type" =
'TAG')`. `create_view` and `view_update` are unchanged, so a slot view is the publisher's definer
view through the build catalog, as a reader view is. The breakdown's "`view_sql` takes the tag" is
replaced: with the tag on the view, the drift check's signature branch
(`scripts/verify/catalog_drift.py:243-252`) is never reached, and B1-S1 need not merge with B1-S6a.

**The tag commit** (B1-S4a, in `publish`, `k2_dbt.py:723-809`, `tag_change` at `:633-641`). With `D`
the UTC date of the wrapper's clock read once, just before the commit, and `i = slot_of(D)`, each
output's table change in the one commit per warehouse gains, beside the `audited` move it has:

- requirements: `assert-ref-snapshot-id` of `asof_<i>` at the snapshot this run found it on (null
  for none), and of each marker `asof_<i>_*` the run found, at its snapshot;
- updates: `set-snapshot-ref` `asof_<i>`, type tag, to the tested snapshot; `set-snapshot-ref`
  `asof_<i>_<D>`, type tag, to it; `remove-snapshot-ref` of every other `asof_<i>_*` found.

So `audited`, the day's slot and its marker move in one catalog commit or not at all; a 409 is
today's exit 3, nothing moved. The refs are read with the heads before the build (`run`,
`k2_dbt.py:829-832`). A second publish the same day moves the same slot again; a day with no publish
leaves the slot of eight days before in place, under its old marker. Rollback and reconcile move no
slot.

**The day's slot view** (B1-S4b): narrowed before the commit and widened after it with the main
view (ADR-061 part 5, `lake.view_update(slot view, old, new)`), `old` the columns of the snapshot
the slot held before (None when it held none: created after the commit), `new` the tested one's.
The other seven slot views are not touched.

**Deploy's views step** (B1-S5): for each `slots` entry of the target release whose base holds the
tag `asof_<i>`, `create_view(slot view, columns)` as the publisher, `columns` C's columns that the
slot's snapshot holds by name; an entry whose tag is absent gets no view, since Trino resolves the
version when it creates the view. As views are, only entries new or changed against the source
release, or whose snapshot lacks a column the view selects.

**The drift rules** (B1-S6a, B1-S6b), per output, beside today's view and tag rules:

| Line | When |
|---|---|
| `DRIFT` | a slot view whose SQL is not `view_sql(slot view, C's columns its slot's snapshot holds)` or whose owner is not the publisher; a ref named `asof_*` of neither form; a slot tag on a snapshot no `audited` run record of the base names (`k2runs.audited_snapshots(conn, table) -> set[int]`, new, beside `newest_audited`, `platform/runs/k2runs.py:86`); a marker with no slot tag, or on another snapshot than its slot tag, or a second marker in one slot; a marker's date not a real day, not of its slot (`slot_of(date) != i`), or after today |
| `PENDING` | a slot view whose slot tag is absent (it fails closed at its guard: a base recreated by a full refresh or a restore loses its slots, and `as_of` answers 422 for those days, I-5); a slot tag with no marker (k2-api never picks it) |
| `SKIP` | the slot-against-record rule, when the check runs without run records (`newest_audited` None), as for the `audited` tag today |
| `LEFT` | a slot view of a release in `--left-by`, as for a reader view (`left_by` reads `slots` too) |

A PENDING line never fails the wrapper's reconcile, so a recreated base never blocks a build.

**Maintain is unchanged:** Iceberg never expires a tagged snapshot, and `maintain` fails the run if
any ref vanishes in expiry (`docker/lake/maintain.py:269-273`); W0-6 proves a slot survives a 1-day
retention.

**Rules and coverage** (B1-S2, B1-S3): each slot view gets a copy of every table rule its reader view
gets (readers' privileges, row filter, column masks; the publisher's), adjacent after it, in slot
order, so Trino's first match gives a slot view its main view's policy; the rules emitter's test
compares the two for each policy kind (mask, row scope, delay). `access.expectation-missing` asks no
row for a slot view: its main view's rows cover it. The canary's slot rows (B1-S8, sitting item 4)
prove it live: each role's read of one slot view of `governance.access_canary.events` under the main
view's policy, the slot's base denied, `FOR VERSION AS OF` on a slot view an error.

**Not owned by any B1 row:** the access suite's stage (`scripts/access_verify.py:892-911`) commits
only `audited` and creates only `views`; for B1-S8's rows to run on a throwaway it must also set each
canary output's slot tag and marker in that commit and create its slot views. B1-S8 takes that file.

**A slot's life, added 2026-11-30 (B1-S9, the owner's sitting).** A slot whose marker is dated
before `today - 8` (UTC days; one dated exactly `today - 8` still stands) is past its life, the
same bound I-5's refusal uses, so SQL and REST agree. The one definition is
`model.ASOF_MAX_AGE_DAYS` and `model.slot_stale`; `docker/lake/maintain.py`, whose image holds no
k2gen, copies both and `tests/test_lake_maintain.py` holds the copy equal.

- **Who drops it:** `maintain.py`, before its snapshot expiry: the slot's view first, through
  Lakekeeper's view endpoint (as deploy's views steps drop slot views; maintenance has no Trino
  login and needs no rule), then its tag and markers in one commit asserting each where it found
  it, so a publish moving the slot meanwhile makes it 409 and the slot is left, fresh. Today's
  slot keeps its refs (today's publish moves them, and a removal under it would fail that
  publish's commit); its view is dropped. The slot's snapshot then expires by the table's own
  retention.
- **Whose slots:** a product's maintain ages its own outputs' slots (`views.json`'s `slots` of the
  pinned release). The run records' host (`governance.quality-results`, whose maintain lists
  `platform` and runs hourly) ages every product's: a paused DAG runs no maintain, and the host
  covers it within the hour. A held product's slots age too: a hold stops builds, not retention.
  A retired product has no views or rules; deploy drops its slot views as views the target does
  not declare, and its tags stay with its tables until `make drop`.
- **Nothing makes its view again:** deploy's views-widen drops a stale slot's view and makes none;
  the wrapper's reconcile makes none. The drift check calls a stale slot's view PENDING, standing
  or absent (a standing one still held to its owner and SQL), never a missing view.
- **Until it is dropped:** a slot crosses the bound at 00:00 UTC; its view stands until the host's
  next hourly maintain, at most an hour, or a product's own daily one while the host is paused.

**The access suite's slots, added 2026-11-30 (B1-S8).** The stage now commits, beside `audited`,
today's slot tag and marker, and each slot a row names by number on that slot's newest day. This
is the wrapper's `tag_change` for a first publish, and `docker/dbt-runner/test_k2_dbt.py` holds the
two equal. It then makes those slots' views. A row may name `<view>__asof_newest`, or
`'asof_newest'` as a version of the base (`model.SLOT_NEWEST`). `access-verify` resolves it at
each run to the newest marker within the slot's life, read from `<base>$refs` as `svc.platform`.
The canary's slot rows then hold on any day, live included. The coverage check treats the
stand-in as a slot view's name. The deploy's live suite no longer waits for slots not yet
published (`deploy.live_waits`). It waits only while no slot of a canary view stands.

## The paged public API, 2026-11-30 (phases 006 and 007, step I-10)

Frozen for B1-P1, B1-P2, W0-5b and W4-1a, from D2 and contradictions 20 and 21 of the breakdown.
`fetch.py` already runs `page` (`docker/fetch/fetch.py:294-337`) but k2gen refuses it
(`connectors.pagination-unsupported`, `platform/k2gen/k2gen/checks/connectors.py:144-145`), and its
stop test reads a top-level member only (`has_records`, `fetch.py:286-291`), which the World Bank's
`[metadata, records]` page has none of. `none`, the only mode a product uses today
(`kraken-instruments`, `records: result`), is unchanged byte for byte in what it compiles and fetches.

**`pagination: page` compiles** (B1-P1): the request for page `n` is the connector's `url` with
`{{ds}}` rendered and its `params` added, then `page=<n>`, `n` from 1 (`numbered`, `fetch.py:304-306`);
the parameter's name is `page` and its first value 1, fixed, so no new field. `maxPages` stays
required for it (the schema's `if`, `k2-v2.schema.json#/$defs/publicApiConnector`).
`connectors.pagination-unsupported` now refuses `next-link` alone, its message unchanged in
substance (no field says where a next link sits in a body).

**`records`** is a member name or a JSON pointer: a value beginning with `/` is a pointer (RFC 6901,
`~0` and `~1` escapes), `/1` the second element of an array page; any other value names a member of
an object page, as today. Its schema stays `plain`; k2gen refuses a pointer that is not RFC 6901
(`connectors.records-pointer-invalid`, new).

**Where `page` stops** (B1-P2), page by page, after the page is fetched and recorded:

| The value at `records` | Then |
|---|---|
| a non-empty array or object | the next page is asked for, `minIntervalS` later |
| `[]`, `{}` or `null`; or absent, the pointer's last token naming a member or an index its container (which every earlier token reached) does not have | the run stops: this page is its last, listed in `fetch.json` and kept or dropped by the change test as every page is |
| unreachable: the page not JSON, or an earlier token of the pointer not resolving | exit 1, `a page is not JSON with records at <pointer>`, as today's missing member (`fetch.py:38-39`, `:286-291`) |

Whether the World Bank answers past its last page with an empty, a null or an absent second
element is W0-5b's to read, from one real fetch; each of the three stops. Page `maxPages + 1` is never asked for: when page `maxPages`
does not stop the run, it fails, exit 1, `more pages than maxPages` (`fetch.py:313-314`), so a
product's `maxPages` must exceed its real page count by one. The parser runs on every kept page in
order, the stop page included; it must take a page with no records.

**What the stop cannot tell apart:** an error body that lacks the pointer's last member (a
publisher's message instead of records) on page 2 or later also stops the run, and the pages before
it would land as the whole. So a paged product's parser declares a completeness audit that compares
its rows with the count the publisher's first page states, where it states one (W0-5b reads the
World Bank's metadata for it), and fails the batch at bronze on a shortfall (W4-2). The change test and `volatileFields` are unchanged.

**Unchanged:** `next-link` stays refused; `authHeaderEnv` stays refused; every request is
`download()`'s under the guard, all pages sharing the 64 MiB cap; exit codes 0, 10, 20, 30 and 1 keep
their meaning; ECB's https-file path is untouched (B1-P2's tests hold it).

**Note of 2026-11-30: a `page` run lands (B1-P3).** Until this note the Spark connector refused any
public-api run listing more than one page (`connector.one_page`), and a `page` run lists at least
two, the stop page among them; it now lands one.

- **The spool:** fetch still calls the parser once per kept page, in order, the stop page included,
  and still writes `rows.jsonl`, every row. A `page` run also writes `rows.<n>.jsonl`, page `n`'s
  own rows, for each kept page, before `rows.jsonl`; so `rows.jsonl` still means the whole parse was
  written, and a failed parse writes none of them.
- **Land:** each kept page (`raw` not null) but the last listed, the stop page, is landed as its
  own object, `<prefix><its fetch day>/<its sha256>.json`, with its own `landing_files` row at its
  own `fetchedAt`. The stop page holds no records: it is listed in `fetch.json` and in the load's
  result, `{"pages": [<the landed page numbers>], "stopPage": <n>, ...}`, which `record` writes
  into the load row's `detail`, and it is never landed. Refused, nothing landed, unless
  `rows.jsonl` is exactly the landed pages' `rows.<n>.jsonl` in order, so the stop page holds no
  row and every staged row is a landed page's.
- **Stage:** every landed page's rows in one commit on `audit`, each row's `source_file_sha256`
  and `fetched_at` its own page's, so a killed load stages all of the batch or none of it. A
  retry, or a load after the publish, stages nothing (any page's observation published).
- **Audit:** the same checks over the batch's rows, which are each landed page's `(sha256,
  fetchedAt)` ORed, values bound (`connector.pages_sql`); `values_unchanged` compares them with the
  rows outside that set. `row_count` is `rows.jsonl`'s count. The parser's audits run in fetch on
  every kept page's rows, as before.
- **Unchanged:** a rerun of an unchanged run lands nothing (fetch's change test, per page: an
  unchanged page is listed with `raw` null and not landed again, every page unchanged is exit 10);
  `none` (ECB, the calendars, the currency master, kraken-instruments) lands and stages exactly as
  before, held call for call by `tests/test_lake_connector.py`'s pin; the parser's contract.

## I-1, aligned with soak_diff.py, 2026-11-30 (phases 006 and 007, steps B1-T1a, B1-T1b, B1-N1)

"The data path as code" above stands; `scripts/verify/soak_diff.py` implements its six layers, tables,
normalisations, lines and exits as written. Where the code goes further or reads a line one way, these
sentences are the interface, in the order of that section:

- The tables are data at the top of `scripts/verify/soak_diff.py` (`REPO_PATHS`, `RELEASE_PATHS`,
  `NORMALISE`, `SERVICES`, `NETWORKS`, `VOLUMES`, `ONESHOT_KEYS`, `CANARY`), one row per row above; a
  change to a table here is a change to those, in one pull request, and `tests/test_soak_diff.py` holds
  every row.
- A release is checked as `k2gen.release.read` checks its files: every file on disk and no other,
  each at its manifest's sha256. soak-diff does not import k2gen, so it needs only PyYAML; `make
  soak-diff` runs it in `platform/k2gen`'s locked environment, whose PyYAML is pinned.
- The `compose` layer reads both `compose/docker-compose.yml` and `documents/docker-compose.yml`; a
  difference in both prints once.
- The `repo` layer runs `git diff --name-status --no-renames -z <FROM commit> <RELEASE commit>`, so
  each path prints added, removed or changed, and a rename is a removal and an addition. A
  `docker-compose.yml` path prints nothing there: it is the `compose` layer's, from each release's own
  copy.
- Every tracked path of the repository is classified by the repository-path table
  (`test_every_tracked_path_of_this_repository_is_classified`): a new kind of path fails that test in
  its own pull request, before any tag carries it to a soak-diff.
- B1-N1's files are data path by the rows that already hold them: `docker/lake/init-lake.sh` under
  `docker/lake/**` (so `platform/docker/lake/init-lake.sh` in a release), and the `lake-init` service's
  `K2_LAKE_INIT_SCOPE` through `compose` `service:lake-init`.
- `make soak-diff RELEASE=<id> [FROM=<id>]` and `make soak-from RELEASE=<id>` are in `mk/soak.mk`. Each
  id must be a release id, never a path: an empty one, one starting with `.` or one holding `/` prints
  `<target>: ERROR <RELEASE|FROM> is not a release id: '<id>'` and exits 2, as does no FROM (`soak-diff:
  ERROR no FROM: ...`). `make soak-from` refuses an id with no release under the root, then writes
  `soak-from` by a rename inside a `tools` one-shot of the live release, as `make product-verify` runs
  one.
- `soak-diff: from <FROM id> to <RELEASE id>` names each directory after its pointer resolves.
