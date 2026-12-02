# Runbook: Bring the stack up from a fresh clone

No K2 volumes and no stack, to a running stack: the captures writing to Redpanda, a lake catalog
holding the tables a deploy creates, Airflow with one DAG per product of the release, each created
paused until you unpause it, every product with a first successful run, and k2-api on
`127.0.0.1:8095`. This is the one bring-up sequence of the repository; the [README](../../README.md),
[CONTRIBUTING](../../CONTRIBUTING.md) and [setup.md](../development/setup.md) point here. Use it for
a first install or after a Docker wipe. It does not cover upgrading a stack that already holds data
([deploy-a-release.md](./deploy-a-release.md)), bringing back a deployed stack whose containers are
gone (`make start`, [operator guide](../operations/README.md#2-start-a-machine-that-already-holds-data)),
nor restoring from the host copy ([lake-backup-and-restore.md](./lake-backup-and-restore.md)).

> **Proven as documented: run as written on 2026-12-02 at tag `v3.0.0-beta.4`, with zero
> workarounds.** Every command below ran as it is written here, from `git clone` to `make health`
> printing `health: PASS` in 19 min 13 s, on one host whose Docker engine held no container, volume
> or network of the run, and no releases root, secrets or backup directory of it. The host's live
> stack was taken down for the run (`make down`, its volumes kept), the run used a directory name and
> paths of its own (prerequisites, below), and the live stack was brought back with `make start`. The
> timeline is [below](#the-2026-12-02-runs).
>
> - **Proven by that run:** every step, each with its time; the stateful services and captures
>   healthy 66 s after the clone started; the first deploy verified at 9 min 04 s, on its first try;
>   every one of the 15 products with a successful first run by 18 min 10 s; `make health` PASS at
>   19 min 13 s with no Airflow restart; `make release-verify` exit 0 with the live access suite (115
>   PASS, 0 FAIL, 141 SKIP); the catalog site, the dbt docs and k2-api answering 200; `make demo` PASS 4
>   of 4, moment (d) included; SECURITY.md's binding checks 1 and 2.
> - **Not proven:** a cold image cache. Every image was already on the host: 0 pulls, and every local
>   build a cache hit that reproduced the image ids of the release the host ran, so pull and build
>   times from nothing are not measured (the last ones measured, 2026-08-28, are in the history
>   below). `make site-install`, which writes a systemd unit for the whole host, was not run.
>   SECURITY.md's check 3, from a second machine, was not run. Nor has the sequence run on a host
>   with truly no K2 state: the host held a live stack's volumes and directories, and the run was
>   kept apart from them by its directory name and the five paths alone.
> - **The first run, on `v3.0.0-beta.3` earlier the same day,** found three defects, fixed in
>   [#290](https://github.com/rjdscott/k2-market-data-platform/pull/290) before `v3.0.0-beta.4`
>   ([below](#the-2026-12-02-runs)).

**Why a first deploy needs a step a running stack does not.** Deploy recreates only the services
`recreatable()` allows, never Redpanda, MinIO, Postgres (`prefect-db`), Lakekeeper or a capture, and
its own first-deploy path expects those to run already from the checkout's compose (`make_plan` in
`scripts/deploy.py`). `make release` names the image each of them runs (`build_images`), so they must
run before the release is cut: a capture started after it runs an image the release does not name,
which the first deploy refuses. `make up` refuses (exit 2) and points here: a bare
`docker compose up -d` does not bring a fresh clone up, since the releases root it mounts is never
created by compose (`create_host_path: false`), and Trino and `lake-init` read through a pointer only a
deploy sets. Nothing runs `scripts/check-env.py` for you, so step 2 does.

**Run every command from the repo root with `set -a && . ./.env && set +a` loaded.**

| # | Failure | MTTR target | Measured |
|---|---------|-------------|----------|
| 1 | Capture image build race aborts `docker compose up` | < 5 min | ~1 min re-run, 2026-08-28 (fixed in tree) |
| 2 | `make health` (3) still names the last product right after its first success | < 2 min | 40 s until the alert cleared and a rerun printed `health: PASS`, 2026-12-02 |

---

## Prerequisites

- **No K2 state on the host.** No container named `k2-*`
  (`docker ps -a --filter name=k2- --format '{{.Names}}'` prints nothing), no volume
  `k2-market-data-platform_*` (`docker volume ls -q --filter name=k2-market-data-platform_` prints
  nothing), and no `~/k2-releases`, `~/k2-secrets` or `~/k2-backup`. Every container has a fixed name
  (`container_name: k2-redpanda` and the rest in `docker-compose.yml`), so a second stack cannot run
  beside one. A clone in a directory called `k2-market-data-platform` takes that directory's name as
  its compose project, so its volumes **are** the other stack's, and every path defaults under
  `$HOME`. On a host that holds a stack you mean to keep: stop it from its own checkout (`make down`,
  which keeps its volumes), clone into a directory of another name (the project name is the only
  thing between the two stacks' volumes), and set the five paths in step 2 to a directory of the run's
  own. That is how both runs of 2026-12-02 ran; bring the other stack back with `make start` from its
  checkout once this one is down. If you only want the running stack back, use the
  [operator guide](../operations/README.md#2-start-a-machine-that-already-holds-data) instead.
- **Host tools**: Docker with Compose v2, `git`, `python3`, `openssl` and
  [`uv`](https://docs.astral.sh/uv/): `make release`, `make deploy`, `make release-verify` and
  `make rollback` run in k2gen's locked environment through `uv` (`mk/release.mk`).
- **A webhook URL for Alertmanager.** Deploy refuses while
  `${K2_SECRETS}/alertmanager/slack-webhook-url` is missing. `make alerts-install-webhook` installs any
  `http://` or `https://` URL and prints a note when it is not `hooks.slack.com` (`scripts/alerts.sh`),
  so a host with no Slack workspace can install a placeholder; its alerts then reach no channel, and
  `AlertmanagerNotificationsFailing` fires (below).
- A Docker engine with **at least 32 GiB of memory**, so every declared limit is honoured at the
  bootstrap peak, 31.625 GiB while the four one-shot init containers run beside the 19 long-running
  services; 34 GiB to run a dbt build (profile `build`, 33.125 GiB) or the `tools` one-shot (33.625 GiB)
  beside that peak; 40 GiB with the paused ClickHouse (`hot-gold`, 39.625 GiB). Those are the sums
  `python3 scripts/check-budget.py` printed on 2026-12-02
  ([docker-resources.md](../operations/docker-resources.md) says how they are computed). A deploy of a
  new release also starts a throwaway lake of about 4 GiB beside the stack for its release-time suites
  ([deploy-a-release.md](./deploy-a-release.md)). Both runs of 2026-12-02 ran on a 39.2 GiB Docker
  Desktop VM.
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
- **Roughly 6 GB of image space** for the images built on this host. The live release
  `v3.0.0-beta.2` names, by `docker images` on 2026-12-02: `k2-spark-iceberg` 2.06 GB, `k2-airflow`
  1.78 GB, `dbt-runner` 672 MB, `tools` 652 MB, `k2-api` 271 MB, `fetch` 185 MB and `k2-capture`
  54.2 MB. On top of that, the upstream pulls: ~5.3 GB on 2026-08-28, before Airflow, cAdvisor and
  Trino joined, not measured since.

## Command sequence

As run on 2026-12-02 at `v3.0.0-beta.4`, word for word. The time after each step is what it took then
(warm image cache).

```bash
# 1. the checkout, at the release tag (7 s). On a host that keeps another stack: clone into
#    a directory of another name (git clone <url> <dir>), never k2-market-data-platform
git clone https://github.com/rjdscott/k2-market-data-platform.git
cd k2-market-data-platform
git checkout <tag>              # deploy does not check it, and this tree is what every relative bind
                                # mount and every script deploy calls reads
# 2. .env (under 1 s): every change-me value but the engine pairs filled with a fresh random value,
#    K2_HOME set to this checkout; it prints the names it fills, never a value
cp .env.example .env && chmod 600 .env
python3 - <<'EOF'
import base64, re, secrets
from pathlib import Path
env = Path(".env")
gen = {"LAKEKEEPER_ENCRYPTION_KEY": lambda: base64.b64encode(secrets.token_bytes(32)).decode(),
       "K2_TRINO_SHARED_SECRET": lambda: secrets.token_hex(32)}
def fill(m):
    if m[1].endswith("_S3_SECRET_KEY"):
        return m[0]  # make engine-keys writes each engine's pair
    print(f"filled {m[1]}")
    return f"{m[1]}={gen.get(m[1], lambda: secrets.token_hex(24))()}"
text = re.sub(r"^([A-Z0-9_]+)=change-me-in-production$", fill, env.read_text(), flags=re.M)
env.write_text(re.sub(r"^K2_HOME=$", f"K2_HOME={Path.cwd()}", text, flags=re.M))
EOF
#    only on a host that keeps another stack: the other four paths, under a directory of this run's
#    own (K2_HOME is set above; K2_COMPOSE_PROJECT stays unset)
D=<a directory of this run's own>
printf 'K2_RELEASES=%s/releases\nK2_SECRETS=%s/secrets\nK2_BACKUP_DIR=%s/backup\nK2_THROWAWAY_ROOT=%s/throwaway\n' "$D" "$D" "$D" "$D" >> .env
make engine-keys                # every engine's MinIO pair and K2_RUN_UID/GID into .env, mode 600;
                                # prints names, never a value (14 names)
set -a && . ./.env && set +a    # deploy passes the storage-key names to the live access suite from here
python3 scripts/check-env.py    # before any container starts; stop at any FAIL (0.4 s, PASS)
# 3. the local CA and Trino's certificate, outside the checkout (tls-and-passwords.md) (0.4 s)
make tls
# 4. what deploy never starts, from this checkout's compose and before the release, so the release
#    names the images they run; compose makes their networks and runs redpanda-init and
#    lakekeeper-migrate as their dependencies
make build-capture              # the capture image once; kraken and coinbase reuse its tag (BUG 1) (14.1 s, cached)
docker compose up -d --wait redpanda minio prefect-db lakekeeper capture-binance capture-kraken capture-coinbase
                                # 29.1 s, every one healthy: the first healthy stack, 66 s after the clone
# 5. the release (25.4 s, every local image a cache hit)
make release TAG=<tag>          # prints the release id; the first run builds the local images from the tag
# 6. the secret files
make alerts-install-webhook     # Alertmanager's webhook URL, on stdin (where-an-alert-goes.md); a placeholder
                                # is accepted: printf '%s\n' 'https://example.invalid/k2' | make alerts-install-webhook
for p in p.canary-full p.canary-delayed p.canary-scoped; do make api-key PRINCIPAL=$p TO_FILE=1; done
                                # k2-api's keys.json, each key to ${K2_SECRETS}/api-keys/<id>.key: the access
                                # suite's REST rows and make demo read all three (1.7 s)
make deploy RELEASE=<release id> PLAN=1   # refused, naming each missing file (3.0 s; 38 password files and
                                          # trino/password.db); then each password it names:
for p in $(make deploy RELEASE=<release id> PLAN=1 2>&1 | grep -oE 'PRINCIPAL=[^ ]+ TO_FILE' | sed 's/PRINCIPAL=//; s/ TO_FILE//' | sort -u); do
  make password PRINCIPAL=$p TO_FILE=1; done   # 23.7 s for the 38
make deploy RELEASE=<release id> PLAN=1   # now prints the plan; its preflight runs the release-time access
                                          # suite on a throwaway lake (129.5 s: 249 PASS, 0 FAIL, 7 SKIP)
# 7. the first deploy, then its checks
make deploy RELEASE=<release id>          # 270.2 s: ddl 82.7 s, recreate 104.9 s, verify 12.9 s, site 20.3 s
make release-verify                       # exit 0, 44.4 s; identity.sh 18 PASS
make health                     # every service healthy, every venue delivering to Redpanda in the last 2 min;
                                # (3) FAILs, naming each product, until its DAG has a successful run, and
                                # (5) where the backup timer is installed, until a backup succeeds (below)
timeout 60 docker exec k2-redpanda rpk topic consume market.crypto.v3.trades.binance --num 1 >/dev/null && echo consumed
```

What the first deploy printed that a first deploy alone prints: at its backup step `SKIP dump of
database airflow: a first deploy, and airflow does not exist yet (airflow-migrate creates it), so no
migration can lose anything`, and the lakekeeper database dumped; its plan `recreate, one at a time:
trino, airflow-statsd, airflow-api-server, airflow-dag-processor, airflow-scheduler, alertmanager,
cadvisor, k2-api, prometheus, grafana, redpanda-console, spark-iceberg` (each service after what it
depends on in compose, so the scheduler finds its StatsD sink); and last `catalog-fence: 10 PASS, 0
FAIL`, `images and health checked for 23 container(s)`, `deploy: <release id> is live and verified`.

Step 4's service list is the deploy rehearsal's own start (`deploy_rehearsal.py`, `rehearse()`), less
`spark-iceberg`, which mounts the releases root and which a first deploy recreates (its tables are then
created at the deploy's `ddl-late` step). `make site-install` (optional, Linux only: it writes a
systemd user timer under `~/.config/systemd/user`) rebuilds the catalog site and dbt docs daily at
05:15 UTC; every deploy writes them too. It has not been run on a fresh install.

What steps 2 and 6 printed (host paths as `~`): `make engine-keys` one `engine-keys: wrote K2_<...>`
line per name, then `engine-keys: 14 names written to .env (mode 600); the old file is
.env.bak-<UTC>`; each `make api-key ... TO_FILE=1`
`principal-secret: p.canary-full: sha256 in ~/<secrets>/api/keys.json, key in ~/<secrets>/api-keys/p.canary-full.key (mode 600)`;
each `make password ... TO_FILE=1` a `bcrypt line in .../trino/password.db, password in
.../principals/<id>.password (mode 600)` line.

### Then unpause the DAGs, inputs first

A first deploy creates every DAG paused, whatever its product's status, and nothing runs until the
operator unpauses it (`is_paused_upon_creation=True` in `docker/airflow/dags/factory.py`).
`scripts/dbt_order.py` prints the order from each product's input ports; on `v3.0.0-beta.4` the 15
names it prints are the 15 DAG ids:

```bash
python3 scripts/dbt_order.py "${K2_RELEASES:-$HOME/k2-releases}/<release id>"
docker exec k2-airflow-scheduler airflow dags unpause <dag id> -y   # in that order, each once its inputs have run
docker exec k2-airflow-scheduler airflow dags list-runs <dag id> -o json   # its runs, newest first, as JSON on the last
                                # line (stderr carries a graphviz warning): state success?
make backup                     # where make backup-install ran on this host (scripts/health.sh step 5)
make health                     # health: PASS once every product has had a successful run; right after the last
                                # one, allow about a minute (the scrape and the rule's evaluation), then rerun
```

Two rules, both seen on 2026-12-02:

- **Unpausing starts a run at once,** for the newest slot the schedule has passed (the factory's
  `catchup=False`), whatever the schedule: the daily `calendars` and the weekly `currency_master`
  ran within 3 minutes of their unpause, with no manual trigger.
- **Never unpause a product together with one of its inputs.** Unpause it once each DAG it reads
  from has had a successful run ([onboard-a-kafka-product.md](./onboard-a-kafka-product.md)
  section 4). On `v3.0.0-beta.3`, `candles_eur`, unpaused with `candles`, ran before `candles` had
  published and failed (`k2_inputs is set but has no entry candles/ohlcv_1d`); on `v3.0.0-beta.4`,
  unpaused alone after `candles`, it passed on its first run.

The waves of the run on `v3.0.0-beta.4` (UTC; each wave unpaused once the one before had succeeded;
every product passed on its first run):

| Unpaused | DAGs, each with its first successful run |
|---|---|
| 07:58:25 | `query_usage` 08:00:26, `lineage_events` 08:00:27, `currency_master` 08:00:45, `calendars` 08:00:53, `world_gdp` 08:01:08, `kraken_instruments` 08:01:10, `access_canary` 08:01:10, `quality_results` 08:01:22 |
| 08:02:02 | `security_master` 08:02:32, `ecb_fx_rates` 08:03:06 |
| 08:03:17 | `fx_crosses` 08:03:59, `kraken_trades` 08:04:14 |
| 08:04:29 | `canonical_trades` 08:04:51 |
| 08:05:00 | `candles` 08:05:34 |
| 08:05:47 | `candles_eur` 08:06:17 |

`make backup` took 1.8 s. `make health` at 08:06:40, 23 s after `candles_eur`'s success, still printed
`(3) lake: FAIL (... ProductStale firing: market-analytics.candles-eur ...)`; the alert cleared at
08:07:16, and the same command at 08:07:20 printed `health: PASS`.

The v3 lake's own check, `lake-verify.sh`, retired with it (archived in
[`legacy/v3-lake-ingest/scripts/`](../../legacy/v3-lake-ingest/scripts/)): `make lake-verify` prints a
SKIP line.

### Then the checks a viewer sees

```bash
make release-verify             # exit 0; with products published, access-verify LIVE=1 115 PASS, 0 FAIL, 141 SKIP
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8095/catalog/   # 200, as /dbt-docs/ and /v1/release
make demo                       # needs the three canary keys of step 6 (run-the-demo-and-reset-it.md)
```

`make demo` printed on 2026-12-02 at `v3.0.0-beta.4`, under a compose project named `k2fresh2`:
`(a) PASS no onboarded product yet`, `(b) PASS governance.access-canary: page 200; ... difference empty`,
`(c) PASS 65 canary rows of the live access suite, 0 FAIL, 1 SKIP`, `(d) PASS fx-bad-file: 3 PASS, 0 FAIL in
132 s; dbt-failing-test: 6 PASS, 0 FAIL in 169 s; lineage candles-eur up: fx-reference, market-analytics,
reference-data`, and `demo: PASS 4 of 4 moments in 311 s`.

Then the two binding checks in [SECURITY.md](../../SECURITY.md#check-the-binding): check 1 printed
`PASS` (no compose port on `*:` or `0.0.0.0:`) and check 2 `loopback 000`, `lan 000` on 2026-12-02.
Check 3, from another machine on the network, was not run.

## What healthy looks like

`make health` prints `health: PASS` (`scripts/health.sh`: container health, each venue's
capture and what Redpanda acknowledged from it in the last 2 minutes, every scheduled product
fresh, the order-book switch, the backup timer; the
[operator guide](../operations/README.md#3-check-it-is-healthy) has every line).

Underneath it, `docker compose ps -a` shows **23 containers: 19 long-running and 4 one-shots**
(plain `docker compose ps` hides the exited one-shots). Only 18 of the 19 ever report `healthy`;
`spark-iceberg` has no healthcheck defined and stays at plain `Up`, which is correct and not a
degraded state. Read from `docker ps -a` on the live stack on 2026-12-02 and on both fresh installs of
the same day: the same 23. The one-shots `tools`, `fetch` and `dbt-runner` start per job (deploy, a
DAG task) and are removed after it, so they are not in the table.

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
- **`AlertmanagerNotificationsFailing` firing** on a host whose webhook is a placeholder (step 6):
  Alertmanager cannot deliver to it. Harmless there; on a host with Slack it is a real alert.

## The 2026-12-02 runs

**The run that proves it, at `v3.0.0-beta.4`.** A Docker Desktop VM of 39.2 GiB on a 28-core host,
every image already present; UTC; elapsed from the start of `git clone`. Every command is the one above,
as written; nothing else was typed that changed the run.

| Elapsed | UTC | What happened | Took |
|---|---|---|---|
| 0 s | 07:48:07 | `git clone` into a directory of another name, `git checkout v3.0.0-beta.4` | 7 s |
| +15 s | 07:48:22 | `.env` filled, the four paths appended, `make engine-keys` (14 names); `check-env.py` PASS; `make tls` | under 1 s each |
| +37 s | 07:48:44 | `make build-capture`, a cache hit | 14.1 s |
| +66 s | 07:49:13 | `docker compose up -d --wait` of the seven services: all healthy, 0 images pulled | 29.1 s |
| +1 m 37 s | 07:49:44 | `make release`: every local build a cache hit, no new image id | 25.4 s |
| +1 m 47 s | 07:49:54 | the webhook and the three canary keys; `PLAN=1` refused: 38 password files and `trino/password.db` missing | 3.0 s |
| +2 m 15 s | 07:50:22 | the 38 `make password ... TO_FILE=1` | 23.7 s |
| +4 m 28 s | 07:52:35 | `PLAN=1` prints the plan; release-time suite 249 PASS, 0 FAIL, 7 SKIP | 129.5 s |
| +9 m 04 s | 07:57:11 | `make deploy` exit 0 on its first try: the SKIP line for `airflow`, `airflow-statsd` recreated before the Airflow services, 23 containers | 270.2 s |
| +9 m 58 s | 07:58:05 | `make release-verify` exit 0 | 44.4 s |
| +10 m 18 s | 07:58:25 | the first wave unpaused (table above) | |
| +16 m 07 s | 08:04:14 | `kraken_trades`' first successful run | |
| +18 m 10 s | 08:06:17 | the last product's first successful run (`candles_eur`) | |
| +18 m 31 s | 08:06:38 | `make backup` | 1.8 s |
| +19 m 13 s | 08:07:20 | `make health`: `health: PASS`, a minute after the last success (failure 2) | 3.4 s |
| +20 m 04 s | 08:08:11 | `make release-verify` exit 0, access-verify LIVE=1 115 PASS, 0 FAIL, 141 SKIP | 46.5 s |
| +25 m 18 s | 08:13:25 | `make demo`: PASS 4 of 4 | 310.9 s |

Prometheus held `airflow_dagrun_duration_success` for the first wave's eight DAGs at 08:02, and the
scheduler's log has no `Could not configure StatsClient` line: the sink resolved at the scheduler's
start, with no restart. The run was isolated from the host's live stack by its directory name and
paths alone, and checked four times: no mount of any of its containers named a live volume or path,
its scheduler's `K2_RELEASES`, `K2_SECRETS` and `K2_COMPOSE_PROJECT` were its own, nothing under the
live releases root, secrets, backup or `.env` changed after the live stack went down, and the live
volumes kept their creation times. It was torn down with `docker compose -p <project> down` and its
named volumes removed by name. The live stack came back with `make start` in 54 s
([operator guide](../operations/README.md#2-start-a-machine-that-already-holds-data)).

**The first run, at `v3.0.0-beta.3`,** about five hours earlier on the same host, reached `health:
PASS` in 32 min 03 s, after three defects that #290 fixed: the first deploy refused at its backup
step (`FATAL: database "airflow" does not exist`), and the `airflow` database was created by hand;
`airflow-statsd` was recreated after the Airflow services, so no run reached Prometheus until the
three Airflow services were restarted and each product run again; and `make demo` moment (d) was
refused by the slot guard, k2-api being the one container not named `k2-*`. The run above needed none
of those steps.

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

This is not the timeline of today's sequence, which is [the 2026-12-02 runs](#the-2026-12-02-runs). It is the last fresh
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
- **2026-12-02**, the first run from an empty host at `v3.0.0-beta.3`. The first deploy refused at its
  backup step, `make health` (3) could not pass after it, and `make demo` (d) was refused by the slot
  guard; all three fixed in #290 (`migration_dumps` and `by_dependency` in `scripts/deploy.py`,
  `container_name: k2-api`).
- **2026-12-02**, the rerun at `v3.0.0-beta.4`: no workaround. `make health` right after the last
  product's first success still named it (failure 2): Prometheus had not yet scraped the success and
  evaluated the rule.

**Revisit when** the sequence is run with a cold image cache (record the pulls and builds), or on a
host with no K2 state at all, a service is added to or removed from `docker-compose.yml` (the counts
in "what healthy looks like" become wrong), or `NEVER_RECREATED` in `platform/k2gen/k2gen/release.py`
changes (step 4's list follows it).

**Last verified:** 2026-12-02, the whole sequence as written at `v3.0.0-beta.4`, from an empty host
state, with zero workarounds ([the run](#the-2026-12-02-runs)), after a first run at `v3.0.0-beta.3`
that found three defects. Not yet: a cold image cache, `make site-install`, SECURITY.md's check 3, and
a host with truly no K2 state.
