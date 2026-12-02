# Runbook: Bring the stack up from a fresh clone

Zero images, zero volumes, to a running stack: the captures writing to Redpanda, a lake catalog
holding the tables a deploy creates and no rows, Airflow with one DAG per product of the release,
each created paused, and k2-api on `127.0.0.1:8095`. This is the one bring-up sequence of the
repository; the [README](../../README.md), [CONTRIBUTING](../../CONTRIBUTING.md) and
[setup.md](../development/setup.md) point here. Use it for a first install or after a Docker wipe.
It does not cover upgrading a stack that already holds data ([deploy-a-release.md](./deploy-a-release.md)),
nor restoring from the host copy ([lake-backup-and-restore.md](./lake-backup-and-restore.md)).

> **Not yet run end to end from an empty host (as of 2026-12-02).** The sequence below is written
> from the code (`scripts/deploy.py`, `recreatable()` in `platform/k2gen/k2gen/release.py`, the
> Makefile) and from runs on a stack that already existed. What has been proven:
>
> - **A first deploy onto a running stack**: the live cutover to releases on 2026-11-27, 144 s from
>   the command to verified, after the same procedure ran on the rehearsal
>   ([first-cutover-to-releases.md](./first-cutover-to-releases.md)).
> - **A first deploy onto a compose project whose stateful services compose started first**, as step
>   4 below does: the deploy rehearsal ([`scripts/verify/deploy_rehearsal.py`](../../scripts/verify/deploy_rehearsal.py),
>   section 1: a first deploy that fails verification, then one that converges), the last stage of
>   `make spine-e2e`, which runs from a scratch clone of the tree on throwaway containers and never
>   touches the live stack ([spine-e2e.md](../development/spine-e2e.md) lists its nine stages). Its full
>   rehearsal last passed at tag `v3.0.0-alpha.8`; before tag `v3.0.0-beta.2` the
>   [CHANGELOG](../../CHANGELOG.md) records "every stage but the full rehearsal, passed: eight stages
>   in 3006 s" (3.0.0-beta.2, "Proved").
>
> What has not: the sequence on a host with no images, no volumes and no stack, from `git clone` to
> `make health`. The rehearsal runs a reduced compose file of its own, with stand-ins for the captures
> and Redpanda, on a host that already holds the images. Nor has the sequence's time been measured,
> nor `make site-install` and the binding checks run on a fresh clone. Stop at the first surprise and read
> [deploy-a-release.md](./deploy-a-release.md) sections 5 to 7.

**Why a first deploy needs a step a running stack does not.** Deploy recreates only the services
`recreatable()` allows, never Redpanda, MinIO, Postgres (`prefect-db`), Lakekeeper or a capture, and
its own first-deploy path expects those to run already from the checkout's compose (`make_plan` in
`scripts/deploy.py`). `make release` names the image each of them runs (`build_images`), so they must
run before the release is cut: a capture started after it runs an image the release does not name,
which the first deploy refuses. `make up` refuses (exit 2) and points here: a bare
`docker compose up -d` does not bring a fresh clone up, since the releases root it mounts is never
created by compose (`create_host_path: false`), and Trino and `lake-init` read through a pointer only a
deploy sets. `make up` also ran `scripts/check-env.py` first; nothing runs it for you now, so step 2 does.

**Run every command from the repo root with `set -a && . ./.env && set +a` loaded.**

| # | Failure | MTTR target | Measured |
|---|---------|-------------|----------|
| 1 | Capture image build race aborts `docker compose up` | < 5 min | ~1 min re-run, 2026-08-28 (fixed in tree) |

---

## Prerequisites

- **No K2 stack on the host.** Every container has a fixed name (`container_name: k2-redpanda` and the
  rest in `docker-compose.yml`), so a second clone collides with a running stack.
  `docker ps -a --filter name=k2- --format '{{.Names}}'` must print nothing; if it prints anything,
  use the [operator guide](../operations/README.md#2-start-a-machine-that-already-holds-data) from the
  directory that stack was started in.
- **Host tools**: Docker with Compose v2, `git`, `python3`, `openssl` and
  [`uv`](https://docs.astral.sh/uv/): `make release`, `make deploy`, `make release-verify` and
  `make rollback` run in k2gen's locked environment through `uv` (`mk/release.mk`).
- **A webhook URL for Alertmanager.** Deploy refuses while
  `${K2_SECRETS}/alertmanager/slack-webhook-url` is missing. `make alerts-install-webhook` installs any
  `http://` or `https://` URL and prints a note when it is not `hooks.slack.com` (`scripts/alerts.sh`),
  so a host with no Slack workspace can install a placeholder; its alerts then reach no channel.
- A Docker engine with **at least 32 GiB of memory**, so every declared limit is honoured at the
  bootstrap peak, 31.625 GiB while the four one-shot init containers run beside the 19 long-running
  services; 34 GiB to run a dbt build (profile `build`, 33.125 GiB) or the `tools` one-shot (33.625 GiB)
  beside that peak; 40 GiB with the paused ClickHouse (`hot-gold`, 39.625 GiB). Those are the sums
  `python3 scripts/check-budget.py` printed on 2026-12-02
  ([docker-resources.md](../operations/docker-resources.md) says how they are computed). A deploy of a
  new release also starts a throwaway lake of about 4 GiB beside the stack for its release-time suites
  ([deploy-a-release.md](./deploy-a-release.md)).
- **Any core count.** `.env.example` ships `K2_CAPTURE_CPUSET=` and `K2_HEAVY_CPUSET=`
  empty, which is no CPU pinning and starts on every host. The 15-core layout (capture on
  `12-14`, the heavy tier ClickHouse/Spark/Trino on `0-11`) is commented out beside
  them; uncomment it only on a host that has those cores, because a cpuset naming a core
  the host does not have fails the container at start with `invalid argument`. The compose
  default uses `-` and not `:-`, so an explicit empty value wins over `12-14`.
  See [`.env.example`](../../.env.example) for the full note.
- **The published ports free on `127.0.0.1`**: 3000, 4040, 8080, 8081, 8090, 8095, 8123, 8443,
  9002, 9090, 9092, 9093, 9363, 9644, 15432, 18080 and 19092 (the `ports:` of
  `docker-compose.yml`; 8123, 9002 and 9363 only under `hot-gold`). Lakekeeper and MinIO publish none:
  the catalog and the object store answer only inside the containers' networks
  ([ADR-059](../adr/ADR-059-access-rules-compiled-default-deny-over-two-catalogs-per-domain.md) part 7).
  `K2_AIRFLOW_PORT` (8090), `K2_API_PORT` (8095, k2-api) and `K2_TRINO_PORT` (8443, HTTPS) in `.env`
  move three of them; `K2_AIRFLOW_PORT` also moves the base URL Airflow's UI builds its links from,
  so change the variable, not the mapping alone.
- **On Docker Desktop, a host with RAM to spare beyond the VM.** The VM grows to its whole
  memory setting within hours, so host RAM must exceed that setting plus everything else the
  host runs; on 2026-11-25 the host killed a 51,712 MiB VM on a desktop with 62.6 GiB of usable RAM
  ([docker-vm-oom-kill.md](./docker-vm-oom-kill.md#2-size-the-vm-so-the-host-keeps-enough-memory)).
- **Every `change-me-in-production` value in `.env` replaced**, and `MINIO_ROOT_PASSWORD`
  different from `MINIO_ROOT_USER`. `python3 scripts/check-env.py` prints a
  `check-env: FAIL .env: <NAME> is unset, empty or still the .env.example placeholder` line for each
  one left, never its value, and refuses a `.env` open to its group or others
  ([SECURITY.md](../../SECURITY.md)). The [operator guide](../operations/README.md#1-start-from-a-fresh-clone)
  has a command that fills every one.
- **Roughly 6 GB of image space** for the images built on this host. The live release
  `v3.0.0-beta.2` names, by `docker images` on 2026-12-02: `k2-spark-iceberg` 2.06 GB, `k2-airflow`
  1.78 GB, `dbt-runner` 672 MB, `tools` 652 MB, `k2-api` 271 MB, `fetch` 185 MB and `k2-capture`
  54.2 MB. On top of that, the upstream pulls: ~5.3 GB on 2026-08-28, before Airflow, cAdvisor and
  Trino joined, not measured since.

## Command sequence

Unproven end to end from an empty host (see the note at the top).

```bash
# 1. the checkout, at the release tag
git clone https://github.com/rjdscott/k2-market-data-platform.git
cd k2-market-data-platform
git checkout <tag>              # deploy does not check it, and this tree is what every relative bind
                                # mount and every script deploy calls reads
# 2. .env
cp .env.example .env && chmod 600 .env
#   set every change-me value: openssl rand -hex 24 each; LAKEKEEPER_ENCRYPTION_KEY: openssl rand -base64 32;
#   K2_TRINO_SHARED_SECRET: openssl rand -hex 32; K2_HOME=<this checkout's absolute path>;
#   K2_COMPOSE_PROJECT unset, which is this directory's name
make engine-keys                # every engine's MinIO pair and K2_RUN_UID/GID into .env, mode 600;
                                # prints names, never a value
set -a && . ./.env && set +a    # deploy passes the storage-key names to the live access suite from here
python3 scripts/check-env.py    # before any container starts; stop at any FAIL. It refuses a credential
                                # left empty or at its placeholder, equal to its user, a known default or
                                # under 16 characters; an engine's MinIO pair equal to the root's or shared
                                # with another engine; a .env open to its group or others. It names each
                                # variable, never its value. make deploy checks only the file's mode
# 3. the local CA and Trino's certificate, outside the checkout (tls-and-passwords.md)
make tls
# 4. what deploy never starts, from this checkout's compose and before the release, so the release
#    names the images they run; compose makes their networks and runs redpanda-init and
#    lakekeeper-migrate as their dependencies
make build-capture              # the capture image once; kraken and coinbase reuse its tag (BUG 1)
docker compose up -d --wait redpanda minio prefect-db lakekeeper capture-binance capture-kraken capture-coinbase
# 5. the release
make release TAG=<tag>          # prints the release id; the first run builds the local images from the tag
# 6. the secret files: PLAN=1 stops after the plan, and its preflight refuses naming each missing
#    file with the command that writes it (make password PRINCIPAL=<id> TO_FILE=1 for each principal)
make alerts-install-webhook     # Alertmanager's webhook URL, on stdin (where-an-alert-goes.md)
make api-key PRINCIPAL=<a reader> TO_FILE=1  # k2-api's keys.json; the key to ${K2_SECRETS}/api-keys/<id>.key
make deploy RELEASE=<release id> PLAN=1      # repeat, writing each file it names, until it prints the plan
# 7. the first deploy, then its checks
make deploy RELEASE=<release id>
make release-verify
make health                     # every service healthy, every venue delivering to Redpanda in the last 2 min;
                                # step (3) FAILs, naming each product, until its DAG has a successful run
                                # (every DAG starts paused: unpause them, below)
docker exec k2-redpanda rpk topic consume market.crypto.v3.trades.binance --num 1
```

Step 4's service list is the deploy rehearsal's own start (`deploy_rehearsal.py`, `rehearse()`), less
`spark-iceberg`, which mounts the releases root and which a first deploy recreates (its tables are then
created at the deploy's `ddl-late` step). `make site-install` (optional, Linux only: it writes a
systemd user timer under `~/.config/systemd/user`) rebuilds the catalog site and dbt docs daily at
05:15 UTC; every deploy writes them too.

What steps 2, 6 and 7 printed when they ran on the live stack, a running one, not an empty host, on
2026-11-27 ([first-cutover-to-releases.md](./first-cutover-to-releases.md) section 3 has the
blocks): `make engine-keys` twelve `engine-keys: wrote K2_<...>` lines (the five engines' pairs then,
`K2_RUN_UID`, `K2_RUN_GID`), then `engine-keys: 12 names written to ~/<checkout>/.env (mode 600);
the old file is ~/<checkout>/.env.bak-<UTC>`, and a second run `engine-keys: nothing to write,
every name in ~/<checkout>/.env is set`; `make password ... TO_FILE=1`, each exit 0 and its file
mode 600; `make api-key PRINCIPAL=p.analyst-a TO_FILE=1`
`principal-secret: p.analyst-a: sha256 in ~/k2-secrets/api/keys.json, key in ~/k2-secrets/api-keys/p.analyst-a.key (mode 600)`;
`make release-verify` exit 0 and `make health` `health: PASS` after
`v3.0.0-alpha.4-rc.3-48ad71fba732`, whose deploy printed `images and health checked for 23
container(s)`. A sixth engine, `restore`, has had a pair since (`docker/lake/minio/policies/`).

### Then unpause the DAGs, inputs first

A first deploy creates every DAG paused, whatever its product's status, and nothing runs until the
operator unpauses it (`is_paused_upon_creation=True` in `docker/airflow/dags/factory.py`). Unpause
each DAG after the DAGs it reads from have had a first run that succeeded
([onboard-a-kafka-product.md](./onboard-a-kafka-product.md) section 4). `scripts/dbt_order.py` prints
the order from each product's input ports; on `v3.0.0-beta.2` the 15 names it prints are the 15 DAG ids:

```bash
python3 scripts/dbt_order.py "${K2_RELEASES:-$HOME/k2-releases}/<release id>"
docker exec k2-airflow-scheduler airflow dags unpause <dag id> -y   # one at a time, in that order
```

The v3 lake's own check, `lake-verify.sh`, retired with it (archived in
[`legacy/v3-lake-ingest/scripts/`](../../legacy/v3-lake-ingest/scripts/)): `make lake-verify` prints a
SKIP line.

Then the two binding checks in [SECURITY.md](../../SECURITY.md#check-the-binding): check 1
prints `PASS` (no compose port on `*:` or `0.0.0.0:`) and check 2 prints `loopback 200`,
`lan 000`. Not yet run on a fresh clone.

## What healthy looks like

`make health` prints `health: PASS` (`scripts/health.sh`: container health, each venue's
capture and what Redpanda acknowledged from it in the last 2 minutes, a SKIP for the lake, the
order-book switch, the backup timer; the
[operator guide](../operations/README.md#3-check-it-is-healthy) has every line).

Underneath it, `docker compose ps -a` shows **23 containers: 19 long-running and 4 one-shots**
(plain `docker compose ps` hides the exited one-shots). Only 18 of the 19 ever report `healthy`;
`spark-iceberg` has no healthcheck defined and stays at plain `Up`, which is correct and not a
degraded state. Read from `docker ps -a` on the live stack on 2026-12-02, a running stack, not a
fresh install. The one-shots `tools`, `fetch` and `dbt-runner` start per job (deploy, a DAG task)
and are removed after it, so they are not in the table.

| State | Count | Containers |
|---|---|---|
| `Up (healthy)` | 18 | `redpanda`, `redpanda-console`, `minio`, `prometheus`, `alertmanager`, `grafana`, `cadvisor`, `prefect-db`, `lakekeeper`, `trino`, `capture-binance`, `capture-kraken`, `capture-coinbase`, `airflow-api-server`, `airflow-scheduler`, `airflow-dag-processor`, `airflow-statsd`, `k2-api` |
| `Up`, no healthcheck | 1 | `spark-iceberg` |
| `Exited (0)` | 4 | `lakekeeper-migrate`, `redpanda-init`, `lake-init`, `airflow-migrate` |

An `Exited (0)` one-shot is success. A one-shot at a non-zero exit code is not — read its
logs before anything else, because the services after it in the dependency chain will come
up empty.

## Known benign noise

- **jemalloc CPU message from `clickhouse-client`**, while the `hot-gold` profile runs.
  `<jemalloc>: Number of CPUs detected is not deterministic` on every client invocation, a
  side effect of the `cpuset` pin. Harmless.

## BUG 1 — capture image build race

**Symptom**, `docker compose up -d` runs for ~10 minutes, builds every image, then aborts
with **zero containers started**:

```
target capture-coinbase: failed to solve: image "docker.io/library/k2-capture:v3": already exists
```

**Detection**, manual only, no alert covers a failed install. Recognise it by the
combination: the error names `already exists` for `k2-capture:v3`, and `docker compose ps`
afterwards lists nothing. `docker images` shows the image was in fact built.

**Cause**, `capture-binance`, `capture-kraken` and `capture-coinbase` each carried a
`build:` block resolving to the same `image: k2-capture:v3`. BuildKit builds all three in
parallel and the exports race on the tag; whichever two lose abort the whole `up`.

**Fix**, already applied in this tree: only `capture-binance` carries `build:`; the other
two reference the tag. See `docker-compose.yml` around the `x-capture-build` anchor.
Adding a fourth exchange must **not** add a second `build:` block
([adding-new-exchanges.md](../operations/adding-new-exchanges.md)).

**Workaround on an older checkout**, build the image once, then bring the stack up:

```bash
docker compose build capture-binance
docker compose up -d
```

**Measured**, the re-run after the fix created all 19 containers in **14.39 s** from cached
images. The lost time is the ~10 min of the first attempt, not the recovery.

## History: the 2026-08-28 install of the retired stack

This is not the timeline of today's sequence, which has not been timed. It is the last fresh
install measured, on 2026-08-28, of a stack since retired: 19 containers, no Airflow, cAdvisor,
Trino or releases, the lake scheduled by the scheduler Airflow replaced
([`legacy/prefect/`](../../legacy/prefect/README.md)) and filled by the v3 lake ingest pipeline, archived in
[`legacy/v3-lake-ingest/`](../../legacy/v3-lake-ingest/) ([ADR-056](../adr/ADR-056-unified-data-product-platform.md)).
ClickHouse, in two rows below, is paused since (ADR-057). Measured on a 28-core host, 40 GB Docker
VM, 648 GB free, fast network; elapsed is from the start of the first `docker compose up -d`.

| Elapsed | What happens | Duration |
|---|---|---|
| 0 s | `docker compose up -d`, no output while it pulls and builds | n/a |
| +83 s | 9 upstream images pulled, ~5.3 GB | 83 s |
| +83 s → +10 m | Builds: `k2-capture`, the retired scheduler's worker image, `k2-spark-iceberg` | ~9.5 min, dominated by the 6.47 GB Spark image |
| +10 m | All 19 containers created from cached images | 14 s wall |
| +10 m 14 s | `lake-metrics` logs 15× `HTTP Error 404`: a benign start-up race, before `lake-ddl` made the tables | n/a |
| +11 m | `lake-ddl` one-shot: `✓ 64 statements applied to catalog lake` | n/a |
| +13 m 01 s | First scheduled ingest run starts (the retired scheduler's, for the v3 lake since retired too) | n/a |
| +13 m 16 s | `docker compose ps` reaches its steady state | n/a |
| +13 m 25 s | `rpk topic consume` returns an Avro record; 9 v3 topics + `_schemas`, 12 partitions each | n/a |
| +13 m 30 s | Prometheus 8/8 targets up, Grafana `/api/health` 200, ClickHouse `gold` has 17 tables | n/a |
| +14 m 21 s | First scheduled ingest run completes; raw/bronze/silver/gold all written | n/a |
| +15 m | `bash scripts/lake-verify.sh` (archived since) → `all checks passed` | 1 m 42 s |

That install took ≈15 min from zero to data in every layer (≈25 min counting the failed first
attempt described in BUG 1). Its `lake-verify.sh` at +15 min reported raw rows on 79 gapless
partitions, silver equal to bronze, and gold equal to silver first deliveries for all three venues.

---

## Failure modes / incidents

- **2026-08-28**, first fresh install after a Docker Desktop disk wipe (see
  [docker-desktop-disk.md](./docker-desktop-disk.md)). BUG 1 aborted the first attempt at
  +10 m 41 s. Fixed in `docker-compose.yml` and `docs/operations/adding-new-exchanges.md`;
  the re-run succeeded with no other intervention.

**Revisit when** the sequence is first run from an empty host (record its output and time here and
drop the note at the top), a service is added to or removed from `docker-compose.yml` (the counts in
"what healthy looks like" become wrong), or `NEVER_RECREATED` in `platform/k2gen/k2gen/release.py`
changes (step 4's list follows it).

**Last verified:** 2026-12-02: the service counts and states from `docker ps -a` on the live stack,
the budget sums from `python3 scripts/check-budget.py`, the image sizes from `docker images`, the
order from `scripts/dbt_order.py` on `v3.0.0-beta.2`, and the sequence read against `scripts/deploy.py`,
`platform/k2gen/k2gen/release.py` and the Makefile, not run. 2026-11-27, on the live stack, a running
one: `make engine-keys`, the password files, the webhook, `make api-key`, `make release-verify` and
`make health`. 2026-08-28: the install in the history section, of the retired stack. Not yet: the
whole sequence from an empty host, `make site-install`, and the binding checks on a fresh clone.
