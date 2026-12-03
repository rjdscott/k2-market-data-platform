# 21. Releases and deploy

> **Describes the platform from release `v3.0.0-alpha.5`.**

> **You will learn** how a product's documents become what the platform runs: the document set of a
> tag, the checks, the compiler and its emitters, the sealed release and its manifest, the pointer
> swap and the pointers each service reads, the run code a release carries, recreating only what
> changed, the drain, verification and rollback, and one product's whole path from a publisher's file to
> a reader.
> **Read this if** you will change a product, a grant or the compose file, or you operate the stack.
> **Before this** chapter 20 (the target this phase builds toward); chapter 22 covers who may see what.

The decisions are [ADR-055](../adr/ADR-055-products-defined-once-in-odps-and-odcs-documents.md) (a
product is defined once, in documents) and
[ADR-058](../adr/ADR-058-deploy-sealed-releases-by-pointer-swap.md) (deploy by pointer swap). The
frozen shapes are in [`platform/k2gen/INTERFACES.md`](../../platform/k2gen/INTERFACES.md) and
[`docs/development/phase-001-interfaces.md`](../development/phase-001-interfaces.md). The procedures
are the runbooks [deploy a release](../runbooks/deploy-a-release.md) and
[roll back a release](../runbooks/roll-back-a-release.md).

## The picture

Nothing the platform runs is read from a git checkout. An approved, annotated tag is compiled into a
**release**: a read-only directory holding the tag's documents, everything compiled from them, the
tag's compose file and every image by digest. Services read their configuration through a
**pointer**, a symbolic link per service, and a deploy moves the pointers.

```mermaid
flowchart TB
  SET["document set<br/>contracts, expectations,<br/>compose, run code"]
  TAG["annotated tag v*"] -->|"git ls-tree, cat-file"| SET
  SET --> CHK["k2gen checks<br/>docs, versions, access, sql,<br/>connectors, refresh"]
  CHK -->|"no error finding"| EMIT["k2gen emitters<br/>pure: emit(model)"]
  EMIT --> REL[("sealed release<br/>tag-sha12, read-only")]
  IMG["images: registry by digest,<br/>local builds reproducible"] --> REL
  REL -->|"make deploy"| PTR["pointers/svc to ../id<br/>moved inside tools"]
  PTR --> SVC["trino, airflow, spark,<br/>prometheus, k2-api"]
  SVC -->|"make release-verify"| VER{"every part<br/>reports the id?"}
  VER -->|"no"| RB["rollback to R-1, exit 1"]
```

*Reading guide.* Top to bottom is one change's path. The checks refuse before anything is made; the
release is made whole or not at all; only the pointers move at deploy, and verification decides
whether the release stays.

## The document set of a tag

A **document set** is what a tag holds under its roots (`model.DOCUMENT_ROOTS`): `contracts/` (every
product's ODPS file, its ODCS contracts, SQL, tests and `grants.yaml`, plus `contracts/access/` for
principals and roles), `tests/access/expectations.yaml`, `docker-compose.yml`, and the run code's six
roots (below), so the tag approves the code that runs as well as the documents. k2gen
reads each blob as the tag holds it (`git ls-tree`, `git cat-file`), never the working tree and never
through `git archive`, whose output can follow the checkout's line-ending settings. Its
`provenance.json` records the tag, its commit and `taggedAt`, and `setSha256`, the hash of the set.
Every document is parsed by one strict loader, `model.parse`: one document per file, no duplicate
key, no anchor or alias, so a second `mask:` cannot silently win.

No document holds a credential or a hash of one. Passwords and keys are generated on the host into
`${K2_SECRETS}` (chapter 22).

## The checks

`k2gen check` runs six modules as pure functions of the set and, when given, the previous release's
set. Each finding has a code (`<module>.<kebab-case>`) and a pointer into the document.

| Check | Refuses, for example |
|---|---|
| `docs` | a document its schema rejects (`docs.schema-invalid`); an output port named twice; an incremental key without the partition column; a quality rule no dbt test expresses (`docs.quality-unsupported`) |
| `versions` | a lifecycle move ADR-055 does not allow (`versions.transition-not-allowed`); a breaking change without a major version (`versions.major-bump-missing`), against the previous release |
| `access` | a role with a policy and no expectation row; two roles for one principal on one product; a delay on a column that is not `timestamp(6) with time zone`; a role on a bronze table; a row scope on a column that is not an identity partition field |
| `connectors` | a Kafka topic claimed twice (`connectors.topic-claimed-twice`) or not owned by the product's domain (`connectors.topic-not-owned`); a fetch URL whose host is not allowed (`connectors.url-host-not-allowed`); an unsupported pagination or authentication |
| `refresh` | a refresh target that is not upstream of the product (`refresh.target-not-upstream`), that chains to another (`refresh.target-chains`), or is unscheduled |
| `sql` | a product's own definer or materialized view; `env_var`; a read of another product outside its declared inputs; `incremental_predicates`; time travel in model SQL |

`k2gen release` runs the same checks first and refuses on any error, so a release never depends on
someone having run `k2gen check`. `make test-k2gen`, a CI job, holds every check to a passing fixture
set and one failing fixture per finding.

## The compiler and its emitters

An **emitter** is one module in `platform/k2gen/k2gen/emit/` with one signature,
`emit(model) -> {path: text}`, every path under `compiled/`. It reads no clock, git, network, secret
or previous release, so one set compiles to one tree on any machine.

| Emitter | Writes | Read by |
|---|---|---|
| `trino_etc` | `compiled/trino/etc/`: HTTPS only, the Web UI off, a read-only reader catalog without statistics and a writable `<domain>_build` per domain; `event-listener.properties` and `kafka-event-listener-client.properties`, the usage path of chapter 26 | Trino, at start |
| `trino_rules` | `compiled/trino/rules.json`, `groups.txt`: default deny, exact names (chapter 22) | Trino, every 5 s |
| `trino_identity` | `password-authenticator.properties`, pointing at the password file | Trino, at start |
| `api` | `compiled/api/principals.json`, the principals k2-api may act as | k2-api, at every request |
| `lake` | DDL per table, each reader view's SQL, retention, the storage plan, the backup set | deploy; `lake-init`; the dbt wrapper; `make backup` |
| `pipeline` | one `pipeline.json` per product, the DAG list, the one-shot kinds | the DAG factory and the one-shot operator in Airflow |
| `dbt` | one compiled dbt project of every dbt product, a selector per product | the dbt wrapper (ADR-062) |
| `alerts` | `compiled/prometheus/product-alerts.yml`, three rules per scheduled product | Prometheus, through its pointer, reread on the SIGHUP deploy sends after the swap |
| `catalog` | one catalog JSON per product and an index | k2-api's metadata routes and the catalog site (chapter 22) |

## The sealed release and its manifest

The compiler builds every file in memory, validates each against its schema, writes
`<root>/.<id>.tmp/`, makes it read-only and renames it to `<root>/<id>/` in one step. Deploy seals it
on the host as well, because a `chmod` made inside a container is not seen on the host under Docker
Desktop, and refuses a release that is not sealed.

- The **id** is `<tag>-<sha12>`, the first twelve hex digits of the hash of its files and image
  references (`model.release_id`): one tag and one image set give one id, and compiling a tag twice
  writes nothing the second time.
- `manifest.json` lists every file's sha256, every service's image (a registry image as
  `repo@sha256:<digest>`, a local build as `<name>:<image id 12>`) and the release's **needs** against
  the release live when it was compiled: `recreate` (the compose services whose definition differs),
  `trinoRestart` (a change under Trino's `etc`), `dagShapeChange` and `ddl` (tables to create).
  `model.NEEDS_BY_PREFIX` classifies every path; a path it does not know is an error, so a new kind of
  file is classified before it ships.
- `compose/docker-compose.yml` is the tag's compose file byte for byte: a release runs the compose its
  tag approved.
- Local images are built from the tag's tree with file times set to 0, `SOURCE_DATE_EPOCH=0` and no
  build provenance, so one tree gives one image id and an unchanged service is not recreated.

## The run code a release carries

A release also holds the code its runs execute, copied from the tag under `platform/<repository path>`
(`model.PLATFORM_CODE`, only the listed suffixes, never a test or a cache), so a deploy moves code and
configuration together and a run never reads the checkout.

| Root, in the release under `platform/` | What it is | Read by | A change needs |
|---|---|---|---|
| `docker/airflow/dags/` (`.py`) | the DAG factory and the one-shot operator | Airflow's DAG folder, through the `airflow` pointer, reread every 30 s | a drain (`dagShapeChange`) |
| `docker/lake/` (`.py`, `.sh`, `.json`) | the Spark scripts of each run; `lake-init`'s `init-lake.sh` and the MinIO policies | each Spark task, from the release its run pinned; `lake-init`, from the release deploy names | nothing at deploy |
| `docker/prometheus/rules/` (`.yml`) | alert rules | Prometheus, through its pointer, on the `SIGHUP` deploy sends at the swap | nothing |
| `domains/` (`.py`) | each product's parser and its audits | the fetch one-shot, from its run's release | nothing |
| `platform/runs/` (`.py`) | `k2runs`, the run-records client | the DAG's `record` task and the dbt wrapper | nothing |
| `platform/catalog-site/` (`.py`) | `k2site`, the catalog site generator | deploy's `site` step, in `tools` | nothing |

## The releases root and the pointer swap

```mermaid
flowchart TB
  subgraph ROOT["releases root on the host, created once, never recreated"]
    R1[("v3.0.0-beta.3-...<br/>R-1, kept")]
    R2[("v3.0.0-beta.4-...<br/>R, sealed")]
    P["pointers/trino, airflow, spark, prometheus, k2-api"]
    LOG["deploy-log.jsonl, one record per step"]
  end
  P -->|"relative link ../id"| R2
  TOOLS["tools one-shot<br/>the only read-write mount"] -->|"ln -s to a temp name, then rename"| P
  SVC["each service<br/>/k2/releases, read-only"] -->|"resolves its pointer"| P
```

*Reading guide.* The whole root is one mount in every container, read-only except in `tools`.
Moving a pointer changes what a service reads without touching the service.

The root is `${K2_RELEASES:-$HOME/k2-releases}`, mounted at `/k2/releases`. A pointer moved on the host
is never seen inside a container on this host (experiment (c) of the release spine spikes: 5 of 5,
still unseen after 600 s); moved from inside a container that mounts the root read-write, with a fresh
temporary name and a relative target, it is seen in 0.1 to 0.2 s. So the swap runs inside the `tools`
one-shot, and a reader resolves its pointer once per run.

| Pointer | Who reads through it, and when |
|---|---|
| `trino` | Trino's `--etc-dir` at start, and its rules, groups and password file every 5 s; `lake-init` by default; `make backup`, for the live release's backup set |
| `airflow` | the DAG folder (`AIRFLOW__CORE__DAGS_FOLDER`); each DAG run's `resolve` task takes the pointer's target once and every later task reads that release, so a deploy mid-run leaves the run where it started |
| `spark` | moved and verified with the others; no process resolves it, since each Spark task runs the scripts of the release its run pinned |
| `prometheus` | the `rule_files` glob, reread on the `SIGHUP` deploy sends after the swap |
| `k2-api` | every request: the catalog, the principals and the views of whatever release it names at that moment, so a deploy needs no restart |

## The deploy

`make deploy RELEASE=<id or tag>` is one sequence, each step idempotent and recorded as one line of
`deploy-log.jsonl` (who, what, from where, and each secret file by presence, mode and size, never by content or digest). A lock on the root
refuses a second deploy at once.

```mermaid
sequenceDiagram
  participant D as make deploy
  participant A as Airflow
  participant T as tools one-shot
  participant S as services
  participant Q as Trino
  D->>D: preflight: sealed, hashes, secrets named, lock, access suite on a throwaway lake
  D->>D: images by digest, plan from k2gen needs, dump a database a migration touches
  D->>A: drain: pause the affected DAGs, wait for their running tasks (300 s)
  D->>S: one-shots: lake-init from the release's own script and policies
  D->>Q: DDL: compare every table, create Spark's missing ones
  D->>Q: views lose the columns the new contracts drop
  D->>D: canary line in password.db, on the host
  D->>T: move every pointer to R
  D->>S: remove what R puts behind a profile, recreate only what changed
  Q-->>D: canary admitted: the new rules are loaded
  D->>Q: late DDL, views gain the new columns, verify every part
  D->>T: done, then site: the catalog site and dbt docs of R
  D->>A: unpause what the drain paused
  alt any failure from the views step on
    D->>T: the same steps toward R-1, images included, then exit 1, or 3
  end
```

*Reading guide.* Top to bottom is the order of `scripts/deploy.py`, whose docstring lists every step.
Exit 2 is a refusal before anything changed.

**Only what changed is recreated.** The plan is k2gen's own `needs`, the same function CI's
`k2gen diff` prints, so the plan reviewed in a pull request is the plan deployed (`PLAN=1` prints it
and stops). Each service named is recreated alone with `docker compose up -d --no-deps --force-recreate`
on the release's compose file, with an override pinning every image to the manifest's digest, and the
step fails unless compose made a new container: compose recreates only what its config hash sees change,
and it hashes no `depends_on`, so the `v3.0.0-beta.4` deploy printed three Airflow services recreated that
compose had left in place (fixed in #294). A capture,
Redpanda, MinIO, Postgres or Lakekeeper is never recreated unless the release changes it and
`ALLOW_STATEFUL` names it; a service whose profile is off is never started. A release that changes
only rules or grants recreates nothing: Trino rereads its rules every 5 s.

**The drain.** A deploy that restarts Trino or changes a DAG's tasks or code (`drain_need`) first
pauses the DAGs it affects, writing their names to `<releases root>/deploy-paused.json` before the
first pause, and waits for their running tasks, polling every 10 s for up to 300 s (`DRAIN_WAIT_S`).
Still running then refuses the deploy and unpauses them, unless `ALLOW_RUNNING=1`, which is recorded.
Deploy unpauses exactly what it paused once one release runs again. `make rollback` does not drain:
it is the way out of a bad release, and waiting on that release's runs would hold it there.

**One-shots run the release's own code.** `lake-init` runs `init-lake.sh` and the MinIO policies from
the target release (`K2_LAKE_INIT_RELEASE`), not the checkout's, and reads the target's storage plan;
compose creates a network only for a service it starts, so deploy creates any network the release
declares that is missing (`k2-egress`, whose only member Airflow starts with `docker run`). A running
service that the target declares only behind a profile is stopped and removed (`remove-<service>`), as a
rollback to a release before `k2-api` joined the default set needs.

**Preflight names every missing secret file** the target's services mount, the build principals' and
publishers' password files and those the deploy logs in with, each with the `make` command that writes
it, before anything changes.

**Tables are only added.** A table is created when missing, accepted when its columns and partitioning
equal the DDL, and refused, naming the difference, when they differ. A column drop or retype is a
major version, never an `ALTER` at deploy.

**Views move around the rules.** A reader policy is a Trino rule on a view's name (chapter 22), so a
release that drops a masked column changes both the view and the rule, and the rules reload on their
own timer. Deploy therefore narrows views before the swap and widens them only after the canary proves
the new rules loaded and one more refresh has passed: at no instant does a view show a column its rule
no longer masks. A view the release being moved from does not declare is not narrowed: the old rules name
no reader of it and its publisher has not created it, so it is left to widen once the target's rules are
loaded, and the plan lists it as `views new in this release`.

**The release canary** is a Trino user, `k2_release_<setSha256[:12]>`, that only this release's rules
admit, to run `SELECT 1`. Logging in as it is the one question Trino answers only with the rules it has
loaded. Its password is written per release into the password file and kept, never mounted, under
`${K2_SECRETS}/canary/`.

## Verification and rollback

`make release-verify` asks every part which release it runs: the pointers as the Docker VM and each
mounting container see them, the files under each pointer against the manifest, this release's canary
admitted and the previous one refused, each container's image id against the manifest, each health
check, `k2-api`'s own answer (`GET /v1/release`), then the catalog drift check, the hand-written access
suite on the live stack (its storage-key rows signing from `tools` with each engine's key, by name, for
that run) and the catalog fence's probes (chapter 22). It runs at the end of every deploy and on demand.
`make health` judges the stack's long-running services against the live release's compose, read through
`pointers/trino`, not the checkout's.

A release's DDL is additive and never undone, so after a rollback across a release that added a product its
namespaces, tables and views remain. The drift check is given each release deployed or attempted since the
live one (`--left-by`, or `K2_DRIFT_LEFT_BY`) and reports what those declare as `LEFT` lines, which do not
fail verify; anything undeclared in a namespace of the live release is still `DRIFT`. A rollback whose only
differences are `LEFT` lines exits 1 (the deploy failed and was undone), not 3, and `make release-verify`
afterwards exits 0. Leftovers stay until a release that declares them is deployed or `make drop` removes them.

**After done, the sites.** The release's catalog site and dbt docs are written into the `k2-site` volume
that `k2-api` serves (chapter 22). A failure there is recorded as step `site` and never fails or rolls back
the deploy; it runs after a rollback too, so the site describes what is live. `make site` reruns it;
`make site-install` schedules it daily at 05:15 UTC as a systemd user timer.

Before a release is deployed, `make spine-e2e` proves the compile, the rules and the deploy chain together on throwaway containers ([how and when](../development/spine-e2e.md)).

A rollback is not a second mechanism: it is a deploy of the previous good release from the failed one,
through the same steps, recorded as `rollback-<step>`, images included. `make rollback` runs it on
purpose. The rehearsal (`make deploy-rehearsal`, a throwaway compose project, 2026-11-27) measured it:
a forced verification failure put a service back on its previous image in 19.0 s and exited 1; a deploy
killed after each of its 13 steps and rerun always converged; a reader polling every 50 ms through a
release that dropped a masked column never saw the value. A first deploy has nothing to go back to and
exits 3.

## One product's path: ECB reference rates

`fx-reference.ecb-fx-rates` is the first product to cross the whole run path. Its documents are
`contracts/fx-reference/ecb-fx-rates/`, its parser `domains/fx-reference/parsers/ecb_fx.py`; its DAG,
`ecb_fx_rates`, is one entry of the release's `compiled/airflow/dags.json`, built by the factory, and
runs `resolve`, `fetch`, `load`, `audit`, `publish`, `build`, `expire`, `record` and a daily `maintain`.
`maintain` expires old snapshots and landings past their window (`docker/lake/maintain.py`). Before the
product's first good build its dbt outputs do not exist: each is skipped as `not built yet` and named in
the result's `notBuilt`, while a missing bronze, checks or landing table, which deploy makes, still fails
the task.

```mermaid
flowchart TB
  SRC["ECB 90-day file<br/>www.ecb.europa.eu, weekdays 15:30 UTC"]
  F["fetch one-shot<br/>k2-egress only, no key<br/>allow-list, 64 MiB, 300 s"]
  SP[("spool /spool/ecb_fx_rates/run/<br/>raw.xml, fetch.json, rows.jsonl, audits.json")]
  LD["load, Spark<br/>sha256 again, conditional write"]
  LAND[("k2-landing, by content hash<br/>expired after 14 days")]
  AB[("bronze_daily, branch audit")]
  AU{"audit, Spark<br/>rows, parse errors, checks,<br/>parser audits"}
  BM[("bronze_daily main")]
  W["dbt wrapper<br/>silver_rates, gold_eur_rates_daily;<br/>calendars.target_days at its tag"]
  TAG[("gold base, tag audited")]
  V["view fx_reference.ecb_fx_rates.gold_eur_rates_daily"]
  R["p.analyst-a<br/>Trino SQL or k2-api REST"]
  SRC --> F --> SP --> LD
  LD --> LAND
  LD --> AB --> AU
  AU -->|"pass: publish, fast-forward"| BM --> W
  AU -.->|"fail: main unmoved, later files wait"| AB
  W -->|"tests pass: one tag commit"| TAG
  V -->|"FOR VERSION AS OF 'audited'"| TAG
  R --> V
```

*Reading guide.* Top to bottom is one run. Bytes are kept before anything parses them; bronze `main`
moves only after its audit; readers follow the gold tag, which moves only after every test passed.

Its limits, as built:

- **A 10-minute timeout from one long run.** `timeoutMinutes: 10` stops a whole run and its fetch at
  10 minutes: factor 5 on the largest run measured, a new file end to end at 121.7 s, n = 1; 20
  runs on an unchanged file took 31.2 to 34.8 s ([benchmark](../benchmarks/2026-11-27-ecb-fx-run-times.md)).
- **A failed batch holds later ones.** A file that fails its audit stays on the `audit` branch and the
  next file waits behind it until an operator acts; its landing is kept past 14 days while unpublished.
- **One slot each.** Every product shares one fetch slot, one Spark slot and two dbt slots, so this
  product's run can wait behind another's.
- **Gold only, and for information.** `p.analyst-a` holds `full_reader` on `gold_eur_rates_daily` alone;
  bronze and silver offer no role. The ECB publishes its reference rates "for information purposes
  only"; they are a fixing about 16:00 Frankfurt time, not a market close, and the terms (free reuse, the
  ECB cited as the source, modifications stated) were read on 2026-11-27 before that grant.
- **The parser is reviewed code with internet access.** The allow-list guards the download, not the
  parser (ADR-036's Outcome).
- **The repository holds no ECB data.** Its tests use synthetic files in the ECB's format.

## The limits, today

- One host: the pointers and the lock are this host's. A second host, or a Linux engine without
  Docker Desktop's file sharing, is a revisit trigger of ADR-058.
- `make rollback` does not drain, so a run of the release being rolled back can be cut off; its next
  run's reconcile repairs what it left (ADR-062).
- A release that changes only a MinIO policy does not apply it: `lake-init` runs only when the plan names
  it, so the policy waits for a release that reruns `lake-init`.
- CI compiles each pull request with `--previous none`, so a breaking change without a major version is
  refused only at `make release`.
- Images that kept releases name are never pruned, and no pruning exists yet; the releases root is in
  the backup set and must never be recreated.
- Every change, one line included, goes through a tag and `make release`.

## See it yourself

```bash
set -a && . ./.env && set +a
make release-status                 # the good release, pointers, canary names, the last records
make release-diff RELEASE=<id>      # k2gen's diff from the good release, as Markdown
make deploy RELEASE=<id> PLAN=1     # preflight, images and plan, then stop
make release-verify                 # every part, the access suite and the drift check
make site                           # the live release's catalog site and dbt docs, again
```

## Key points

- A release is compiled from one tag's documents, checked first, sealed read-only, and named by the
  hash of its files and images.
- A release carries its run code under `platform/`; a DAG run pins its release once, so a deploy
  mid-run leaves it where it started.
- A deploy drains the DAGs it affects, moves one pointer per service from inside `tools`, recreates
  only what k2gen's needs name, and a rules-only change restarts nothing.
- Views narrow before and widen after the rules change, so no masked value shows in between; a view the
  source release does not declare is left to widen, and what a rollback leaves behind is `LEFT`, not drift.
- Verification asks every part; any failure from the views step on rolls everything back, images
  included, by the same steps.
