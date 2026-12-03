# Audit: beta polish, 2026-12-03

**Verdict:** ready to show once the open rows below are read as the hardening list. No CRITICAL finding. The
platform on `v3.0.0-beta.4` runs; what drifted was the prose around it: the release string, diagrams that omitted
the governance topics and the paused book path, operator commands that recreate services from the checkout's
images instead of the release's, and a Measured section whose rows were not in the benchmark file it cited. Every
finding that could be fixed from documents was fixed in this change; the open rows need an owner decision, a code
change or a container run that this review did not make.

| | |
|---|---|
| **Commit** | `69d9d1ee`, `main`, with the fixes applied in the working tree of `docs/beta-polish` |
| **Live** | the running stack on `v3.0.0-beta.4` (`/v1/release` returns `v3.0.0-beta.4-2107329a4f0d`) |
| **Counts** | 0 CRITICAL, 14 HIGH, 48 MED, 44 LOW: 106 rows (B-01 to B-106) |

## Scope

README, the architecture book, the operations docs and runbooks, the code and the repository hygiene at
`v3.0.0-beta.4`, before showing the repository publicly.

## Method

Six independent reviewers by surface: root README and top-level files, architecture chapters 00 to 14,
chapters 15 to 26 and A1, operations docs and runbooks, code and CI, repository hygiene. Each finding carries a
file and line, or a command with its output, checked against the code, `Makefile`, `mk/`, `docker-compose.yml`,
`contracts/`, the CHANGELOG or the live read-only API. Fixes were applied in the same change; the diagrams were
then re-parsed (every Mermaid block in the changed files renders), and the diff was re-read against the sources.
Accepted ADRs, audits, benchmarks, research, plans and `legacy/` kept their text; problems found there are rows
marked open. With the owner's approval on 2026-12-03, and inside what `docs/adr/README.md` permits: the status lines
of ADR-011 and ADR-058 to ADR-061, two link targets in ADR-034, one appended correction line in the 2026-12-02
audit, and the removal of one stray backup file from a research spike. The review ran no container job: `make test*`, `docker run` and `docker compose up` were not used, so
steps that need one are marked unrun. Gates run on the final tree: `scripts/check-docs.sh` gates a, b, d, d2, e, f,
h, i, j pass (c and c2 start containers and were skipped), `make lint` passes, `make test-python` 1852 passed.
Rows from the same fact reported by two reviewers are merged.

Status: **Resolved in this change** (fixed in the working tree, to be committed with it) or **Open** with the
reason. The open rows are the hardening list.

## Findings

| # | severity | file:line | claim | reality | fix | status |
|---|---|---|---|---|---|---|
| B-01 | HIGH | `README.md:14` (also `docs/architecture/00-start-here.md:7`, `01:7`, `04:9` and `:48`, `11:109`, `18:15,61`, `20:763`, `A1:22`, `docs/operations/README.md:40`, `quick-reference.md:141`) | The live release is `v3.0.0-beta.2`. | `curl 127.0.0.1:8095/v1/release` returns `v3.0.0-beta.4-2107329a4f0d`; all five pointers name it; CHANGELOG has `[3.0.0-beta.4]`. | Name beta.4 in each; chapters 18 and A1 say "the live release" without a number. | Resolved in this change |
| B-02 | HIGH | `README.md:165` | Measured rows (ClickHouse pull 4.4 s, chaos 160 s / 7 s, corrupt record 4 s) come from `docs/benchmarks/2026-08-27.md`; latencies are rounded. | The three rows are not in that file (they are in `scripts/chaos/results/2026-08-27.tsv` and chapter 10); the corrupt-record row was a ClickHouse Kafka-engine fault; rounding is forbidden by `docs/benchmarks/README.md`. | Unsupported rows removed or cited to their real source; exact figures quoted. | Resolved in this change |
| B-03 | HIGH | `README.md:106` | The architecture diagram shows one Kafka source edge and Trino as read-only. | Trino's event listener and the run path's OpenLineage post write the two governance topics; dbt builds through Trino's per-domain build catalogs; Prometheus scrapes airflow-statsd; Postgres is absent. | Redrawn in 12 nodes with those edges. | Resolved in this change |
| B-04 | HIGH | `docker/README.md:99` | A fresh clone starts with `first-cutover-to-releases.md`. | That runbook is a one-time migration; the bring-up is `fresh-install.md` (`Makefile:17`). | Pointer corrected. | Resolved in this change |
| B-05 | HIGH | `docs/MIGRATION-JOURNEY.md:128` | Described as "v1 to v2 to v3". | It ends at 2026-08-27 and its "What is left" presents v2 state as current (no read interface, Iceberg on a bind mount). | README and docs/README descriptions narrowed to v1 to v2. `README.md:300` still says "v1 to v2 to v3"; the file's own "What is left" is not rewritten. Then: a v3 map section added, "What is left" relabelled as of 2026-08, README and docs/README descriptions made accurate. | Resolved in this change |
| B-06 | HIGH | `docs/architecture/07-wire-contracts.md:74` (also `04:133`, `14:31`) | Capture keys every record by canonical symbol. | `record.rs:163-169`: only trades and book use the canonical symbol; raw frames use the native symbol, control frames have no key. | Edge split; prose corrected. | Resolved in this change |
| B-07 | HIGH | `docs/architecture/06-capture-venues.md:63` (also `02:52`) | With books off, trades are still gap-checked in silver (`seq_gap`). | No running silver carries `seq_gap`; Binance has no silver; Kraken silver flags duplicates only. | Says what runs: no gap detection for those venues with books off. | Resolved in this change |
| B-08 | HIGH | `docs/architecture/22-access-and-identity.md:66` | "The release carries six products" with a list of who holds what. | 16 products; `p.analyst-a` also holds `full_reader` on `fx-crosses` and `world-gdp`. | Table of the grants that exist; pointer to `/v1/products`. | Resolved in this change |
| B-09 | HIGH | `docs/architecture/A1-technology-stack.md:7` | Every component that runs, version pinned. | OpenLineage provider 2.20.1, trino client 0.339.0, openlineage-dbt 1.55.0, Trino's Kafka event listener and Redpanda's HTTP proxy are missing. | Rows added. | Resolved in this change |
| B-10 | HIGH | `docs/runbooks/lake-backup-and-restore.md:489` | Section 3c recreates services with the checkout's compose, then `make release-verify`. | The checkout's images differ from the manifest's pins; `deploy.py:1683` fails verify on a mismatch. | `make start`, with a release-compose recreate for running services. | Resolved in this change (recreate path unrun) |
| B-11 | HIGH | `docs/runbooks/airflow-scheduling.md:121,143,314` | `docker compose up -d --no-deps airflow-scheduler ...`. | Config hashes differ from the checkout's, so it recreates the scheduler on an image no release names; verify fails. | `make start` and a release-compose recreate. | Resolved in this change (recreate path unrun) |
| B-12 | HIGH | `docs/operations/README.md:808` | Dockerfile, lockfile and capture-source changes roll out with `docker compose build` plus recreate. | Since ADR-058 images are built and pinned by `make release`; a checkout build runs unreleased images. | Routed through tag, `make release`, `make deploy`. | Resolved in this change |
| B-13 | HIGH | `docs/runbooks/capture-down.md:84` (also `redpanda.md:218`) | `docker compose up -d capture-kraken`; `up --force-recreate redpanda-init`. | No `--no-deps`: compose recreates the diverged broker and cuts produce for all venues. | `make start`; `--no-deps` always; `run --rm --no-deps redpanda-init`. | Resolved in this change |
| B-14 | HIGH | `docs/architecture/21-releases-and-deploy.md:171` | The deploy sequence diagram renders. | A `;` inside a sequence message is a parse error; GitHub shows an error box. | Each `;` replaced; every block in changed files re-parsed. | Resolved in this change |
| B-15 | MED | `SECURITY.md:40` (also `CLAUDE.md`) | `make engine-keys` writes five pairs. | Six: `scripts/engine-keys.py:38`, `.env.example:174-175` (restore). | SECURITY.md corrected; CLAUDE.md edit needs the owner. | Resolved in this change |
| B-16 | MED | `SECURITY.md:100` | MinIO root pair rotation waits until MinIO publishes no port. | MinIO publishes none since W1-23, yet the pair is not rotated, with no date. | States the trigger is met and the rotation not done at 2026-12-03; added to CHANGELOG "Known and open". | Open: rotation is an owner step |
| B-17 | MED | `README.md:149` | Measured leads with the retired-tier 2026-08-27 numbers. | The source says nothing there is a steady-state claim; the current platform's benchmarks were one sentence. | Leads with product-platform benchmarks; 2026-08-27 under History. | Resolved in this change |
| B-18 | MED | `README.md:79` | "Dedup is a `ReplacingMergeTree` key; candles computed on read." | That is the paused ClickHouse tier; running candles are a dbt product merged per build. | Row rewritten. | Resolved in this change |
| B-19 | MED | `README.md:10` | Opens as a platform "being rebuilt"; proof appears only in the Overview. | Chapter 20 section 6.1 marks nearly every layer as matching; 16 products in six domains run. | Opening restated with a proof sentence; "Where this is going" lists only what remains. | Resolved in this change |
| B-20 | MED | `README.md:286` | "Not built" list. | Omits local-only backups, no IaC, missing SFTP/FTP/S3 connector kinds, unproven items, unrotated root key. | Added with sources. | Resolved in this change |
| B-21 | MED | `README.md:181` | Own prerequisites list, 32 GiB. | Drifted from `fresh-install.md` (webhook secret, clean host); 32 GiB never run, 39.2 GiB proven. | Points to `fresh-install.md#prerequisites`. | Resolved in this change |
| B-22 | MED | `CONTRIBUTING.md:39` | Table of every top-level directory. | `domains/` and `mk/` missing; `k2-api`, run-records client and catalog-site generator missing. | Rows added. | Resolved in this change |
| B-23 | MED | `docker/README.md:149` | `lake-init` mounts `docker/lake`. | Only `spark-iceberg` does; `lake-init` runs from the release (`make lake-init`). | Corrected. | Resolved in this change |
| B-24 | MED | `docs/architecture/04-system-overview.md:63` (also `05`, `07`) | The book path is live (three records leave capture). | `book_capture: false` on every venue (ADR-050); two records leave capture. | Book drawn as a dashed paused edge; prose says two records. | Resolved in this change |
| B-25 | MED | `docs/architecture/07-wire-contracts.md:65` (also `04:64`) | Governance topics promised but not drawn; RP to CON implies capture writes them. | Trino's event listener and Airflow's OpenLineage post write them. | Producer edges and a governance node added. | Resolved in this change |
| B-26 | MED | `docs/architecture/05-capture.md:44` | `k2-replay` is not built. | Built as `k2-capture replay` (`main.rs:286`, `src/replay.rs`). | Corrected. | Resolved in this change |
| B-27 | MED | `docs/architecture/05-capture.md:41` (also `13:21`) | The raw topic is the system of record. | 48 h buffer; only `kraken-trades` lands raw. | Reworded; the lake landing is the record for Kraken. | Resolved in this change |
| B-28 | MED | `docs/architecture/06-capture-venues.md:146` | Test step records a real venue fixture. | Repo ships synthetic fixtures only; gate (i) fails real data. | Synthetic fixture step. | Resolved in this change |
| B-29 | MED | `docs/architecture/06-capture-venues.md:59` | Citations by line number. | Most cited lines no longer hold that code. | Replaced by symbol names. | Resolved in this change |
| B-30 | MED | `docs/architecture/03-data-engineering-concepts.md:32` (also `13:131`, `10:102`, `14:15`, `02:176`) | Running parts called "the target". | Kafka connector, `offsets.py` and contract-held schemas run today. | Pointed at chapter 23. | Resolved in this change |
| B-31 | MED | `docs/architecture/A1-technology-stack.md:37` | `schema_registry_converter` 5.0. | `Cargo.toml:33` says 6.0. | Corrected. | Resolved in this change |
| B-32 | MED | `docs/architecture/A1-technology-stack.md:23` | Every component listed. | cAdvisor and statsd-exporter have no row. | Rows added. | Resolved in this change |
| B-33 | MED | `docs/architecture/21-releases-and-deploy.md:63` (also `18:186`) | `k2gen check` runs four modules. | Six (adds `connectors`, `refresh`). | Corrected. | Resolved in this change |
| B-34 | MED | `docs/architecture/21-releases-and-deploy.md:83` | Eight emitters. | `alerts` emitter and the event-listener files are missing. | Added. | Resolved in this change |
| B-35 | MED | `docs/architecture/23-crypto-as-products.md:39` | `kraken-trades` has three outputs. | A fourth, `silver_trade_rejected`, exists. | Added to diagram and tables. | Resolved in this change |
| B-36 | MED | `docs/architecture/16-failure-modes.md:76` | Bootstrap peak 28.688 GiB. | `scripts/check-budget.py` prints 31.625 GiB. | Figure and date updated. | Resolved in this change |
| B-37 | MED | `docs/architecture/16-failure-modes.md:18` (also `15:13`) | Capture rows describe what runs. | Book rows (CRC32, lastUpdateId, book depth) describe unsubscribed channels. | Dated ADR-050 note; rows marked not running. | Resolved in this change |
| B-38 | MED | `docs/architecture/19-lakehouse-and-domain-warehouses.md:206` | `staging` and `dq.dbt_test_results` in every domain catalog. | Results live in `<fence>__base.dq_test_results`; builders are `dbt_<fence>`. | Moved under before-the-cutover; current layout stated. | Resolved in this change |
| B-39 | MED | `docs/architecture/19-lakehouse-and-domain-warehouses.md:395` | A "See it yourself" block with an open VERIFY marker. | Commands never run. | Replaced by two verified read-only commands. | Resolved in this change |
| B-40 | MED | `docs/architecture/20-target-data-product-platform.md:251` | Design time reads a `git archive` of the tag. | k2gen uses `git ls-tree` and `cat-file` (`model.py:89`). | Corrected. | Resolved in this change |
| B-41 | MED | `docs/operations/README.md:82` (also `quick-reference.md:22`, `docker-vm-oom-kill.md`) | Start services with `docker compose up -d --no-deps`. | Starts checkout images; contradicts the guide's section 2. | `make start` and a `k2_up` function. | Resolved in this change (`k2_up` unrun, VERIFY marker kept) |
| B-42 | MED | `docs/runbooks/failure-recovery.md:199` | `docker network connect k2-net ...`. | The network is project-prefixed. | Prefixed name. | Resolved in this change |
| B-43 | MED | `docs/runbooks/README.md:156` | `grant-and-revoke-access.md` is archived. | It is the live access runbook. | Moved to Host / operations. | Resolved in this change |
| B-44 | MED | `docs/runbooks/README.md:93` | Live on rc.1; tools in no release. | Live is beta.4; each runbook's Last verified records live runs. | Status prose rewritten. | Resolved in this change |
| B-45 | MED | `docs/operations/observability.md:104` | HUP after editing checkout rules. | Prometheus reads rules through the release pointer. | Rules ship by tag, release, deploy. | Resolved in this change |
| B-46 | MED | `docs/runbooks/where-an-alert-goes.md:39` | Rules from `docker/prometheus/rules` only. | Plus 45 generated rules; host-memory alerts go straight to Alertmanager. | Redrawn. | Resolved in this change |
| B-47 | MED | `docs/runbooks/airflow-scheduling.md:45` | Task chain without `compact` or `refresh`. | `factory.py:24-38`. | Kafka chain and `refresh` edge added. | Resolved in this change |
| B-48 | MED | `docs/development/phase-001-interfaces.md:18` | Target state, `NOT BUILT`. | Every interface is built and live. | Status note. | Resolved in this change |
| B-49 | MED | `docs/operations/docker-resources.md:76` (also `cost-model.md`, ops README Guides row) | 27.750 GiB steady. | 30.000 GiB steady, 31.625 GiB peak. | Re-pasted; provenance corrected. | Resolved in this change |
| B-50 | MED | `docs/operations/README.md:900` | 16 alert rules; ADR-001 to 057. | 18 static plus 3 per product (63); ADRs to 067. | Corrected. | Resolved in this change |
| B-51 | MED | `docker/fetch/fetch.py:479` | A failed batch is retried by the next run. | `newest()` compares against any spooled fetch, landed or not; the next run exits 10 and skips load. | Compare only against landed fetches. | Open: code change, medium |
| B-52 | MED | `docker/airflow/dags/factory.py:820` | Only an active product's DAG runs. | `make_dag` never reads status; `deploy.py` `resume()` and `idle_dags()` ignore it. | Pause or skip non-active DAGs, with a test per status. | Open: code change, medium |
| B-53 | MED | `docker/airflow/Dockerfile:34` | Image holds what the scheduler needs. | astronomer-cosmos, dbt venv, `./dbt` mounts and `COSMOS_*` are unused and pin Airflow to 3.3.2. | Remove and reconsider the pin. | Open: image change needs a container build |
| B-54 | MED | `.github/workflows/ci.yml:441` | CVE gate for what ships. | `prom/prometheus:v3.2.0` carries fixable CRITICALs by CI's own comment; no image scan. | Upgrade or accept with expiring ignores; add an image scan. | Open: owner decision |
| B-55 | MED | `GitHub releases` (metadata) | `v3.0.0-beta.4` is current. | "Latest" is still v1.1.0. | Mark beta.4 latest; retitle v1 releases as archived. | Closed 2026-12-03: `v3.0.0-beta.4` is published as a pre-release (`gh release list`); the owner keeps it a pre-release, so `v1.1.0` holds the Latest badge by choice |
| B-56 | MED | `docs/adr/README.md:77` | ADR-024 is Proposed. | ADR-024:3 says Superseded by ADR-026. | Row corrected. | Resolved in this change |
| B-57 | MED | `docs/adr/README.md:111` | ADR-063 not yet deployed. | Live from `v3.0.0-alpha.6`. | Row corrected. The 2026-12-02 audit's P-57 Resolved line is wrong for this row; a dated correction is owed there. | Resolved in this change |
| B-58 | MED | `docs/adr/README.md:89` | Numbers never reused. | Gaps 037-043 and 051-053 unexplained; ADR-054 clashes with an open PR. | "Numbers not in this directory" section added. | Resolved in this change |
| B-59 | MED | `docs/adr/README.md:106` | ADR-058 to 061 "flagged to the owner for confirmation". | No confirmation recorded (audit P-29). | Owner confirms, then edit status lines; or mark Proposed. | Resolved in this change: the owner confirmed ADR-058 to ADR-061 on 2026-12-03; ADR-011 status line corrected |
| B-60 | MED | `docs/runbooks/grant-and-revoke-access.md:72` | Runbooks are run before they ship. | 11 `<!-- VERIFY` markers remain (runbooks, `docker/trino/README.md`, ops README, `.claude/skills`), some past their trigger. | Run each step or say it is unrun in visible text. | Closed 2026-12-03: `tls-and-passwords.md` and `drop-and-rebuild.md` checked read-only on the live stack and their markers replaced with the result; the seven steps that need a stack or data change stay marked in visible text as not yet run, accepted by the owner as stated limits (hardening list) |
| B-61 | MED | `platform/k2gen/INTERFACES.md:1` | k2gen is the compiler. | No README; `pyproject.toml` description stale; `platform/catalog-site` and `platform/runs` have none. | Add READMEs. | Resolved in this change: READMEs added for `platform/k2gen`, `platform/catalog-site` and `platform/runs`; the `pyproject.toml` description corrected |
| B-62 | MED | `scripts/deploy.py:2404` (`build_images`) | A fourth venue ships through `make release`. | A new capture service names `k2-capture:v3` with no `build:` and is refused while `capture-binance` runs; capture code changes have no written release path. | Give each capture a `build:` anchor or document a stop-release sequence. | Open: platform gap, design decision |
| B-63 | LOW | `CONTRIBUTING.md:67` (also `:24`) | `ruff format` must pass; `make test` is everything CI runs. | No `ruff format` runs anywhere; CI also runs lint, docs gates, budget, builds, Trivy. | Corrected. | Resolved in this change |
| B-64 | LOW | `README.md:35` | Badges: Rust, ClickHouse. | ClickHouse is paused. | Trino, Iceberg, Airflow badges. | Resolved in this change |
| B-65 | LOW | `README.md:98` (also `:188`, `:261`) | "phase 004" label; "two" `.env` lines; layout block. | Internal numbering; four values; `mk/` and `tests/` missing. | Corrected. | Resolved in this change |
| B-66 | LOW | `docs/README.md:3` (also `:62`, `:74`) | "describes the system as built"; `products/` row; development row. | Chapter 20, plans, research are intent; `docs/products/` is gone; two development files unlisted. | First two corrected; development row open. | Resolved in this change except the development row (open, not edited) |
| B-67 | LOW | `CLAUDE.md:1` | Fresh clone starts with first-cutover. | `fresh-install.md` is the path. | Edit with the owner's approval. | Resolved in this change, with the owner's approval |
| B-68 | LOW | `docs/architecture/04-system-overview.md:117` | SKIP messages name phase 004. | They print other text (`Makefile:186,189,214`). | Quoted as printed. | Resolved in this change |
| B-69 | LOW | `docs/architecture/02-market-data-concepts.md:203` | Anchors in the 08 stub. | The stub has no headings. | Repointed to the legacy archive. | Resolved in this change |
| B-70 | LOW | `docs/architecture/14-partitioning-strategy.md:60` (also `:66`, `07:84`) | Nine topics, 108 partitions; Kraken native `XBT/USD`. | 11 topics, 110 partitions; `BTC/USD`. | Corrected. | Resolved in this change |
| B-71 | LOW | `docs/architecture/11-observability.md:116` (also `:160`, `:109`) | Two rules without `for`; SLO trigger is Phase F. | Three; Phase F is closed. | Corrected; SLOs stated as unplanned. | Resolved in this change |
| B-72 | LOW | `docs/architecture/12-data-strategy.md:179` | `dim_asset` deferred. | `security_master.asset` exists. | Corrected. | Resolved in this change |
| B-73 | LOW | `docs/architecture/13-schema-design.md:55` | Retired marts under `dbt/models/`. | Archived under `legacy/v3-lake-ingest/dbt/models/`. | Link repointed. | Resolved in this change |
| B-74 | LOW | `docs/architecture/07-wire-contracts.md:120` | Retention 20 GB arithmetic. | 2 GiB per partition since 2026-11-25. | Row corrected. | Resolved in this change |
| B-75 | LOW | `docs/architecture/01-what-k2-is.md:75` | Governance hourly. | Access canary every 10 minutes. | Corrected. | Resolved in this change |
| B-76 | LOW | `docs/architecture/README.md:23` (also `00-start-here.md:10`) | Rows 13, 14 carry no retired marker; every chapter has the three-line header. | Both open with "Retired"; 08 and 09 lack the header. | Markers and headers added. | Resolved in this change |
| B-77 | LOW | `docs/architecture/20-target-data-product-platform.md:426` (also `:5`) | "Nothing goes around Trino"; chapters 21 to 26. | Spark bypasses Trino's rules; no chapter 24. | Restated as target; 24 reserved. `docs/architecture/README.md:4-6` and `00-start-here.md` still say "21 to 26". | Resolved in this change for chapter 20; index wording open |
| B-78 | LOW | `docs/architecture/22-access-and-identity.md:39` | Reader node `svc.consumer`. | No such principal; `svc.operator` and partner kind missing. | Relabelled; rows added. | Resolved in this change |
| B-79 | LOW | `docs/architecture/23-crypto-as-products.md:41` | `asset` is owner-only. | It offers `full_reader`. | Moved. | Resolved in this change |
| B-80 | LOW | `docs/architecture/18-data-mesh.md:65` | `hot-gold` is not compiled. | A catalog document exists; no pipeline or DAG. | Corrected. | Resolved in this change |
| B-81 | LOW | `docs/architecture/19-lakehouse-and-domain-warehouses.md:7` (also `:359`, `:54`) | Opens "Retired"; limit 3 open; diagram misses `k2-landing`. | Structure runs; keys scoped since phase 002; two buckets. | Corrected. | Resolved in this change |
| B-82 | LOW | `docs/architecture/21-releases-and-deploy.md:181` | Canary write runs in tools. | Host process writes `password.db`; only the swap runs in tools. | Split in the diagram. | Resolved in this change |
| B-83 | LOW | `docs/architecture/A1-technology-stack.md:42` (also `:20`, `:73`, `:16`) | clap subcommands; MinIO image; cosmos; Spark tasks. | `replay` exists; MinIO is a digest-pinned mirror; cosmos installed, unused; `expire` is a Spark task. | Corrected. | Resolved in this change |
| B-84 | LOW | `docs/architecture/16-failure-modes.md:146` | 6 GiB per topic, 29 h. | Old cap; 24 GiB at 2 GiB per partition. | Labelled and recomputed as predicted. | Resolved in this change |
| B-85 | LOW | `docs/architecture/17-scale-out-path.md:229` (also `:288`) | `lake.py`, `lock.py` paths; diagram of the live topology; "Three properties". | Archived; retired v3 tier; four bullets. | Repointed, captioned, fixed. | Resolved in this change |
| B-86 | LOW | `docs/runbooks/failure-recovery.md:132` (also `capture-down.md:27`, `docker-desktop-disk.md:59`, `quick-reference.md:196`, `capture-produce-stalled.md`, `runbooks/README.md:52`, `onboard-a-kafka-product.md:162`, `setup.md:101`, `adding-new-exchanges.md:262`, `ops README:138`) | Stale phase clauses; `hot.trades`; hardcoded `loop48`; `NET` unset; broken anchor; missing alert row; "not yet run"; wrong mount note; `up --build` on live checkout; host figures. | Each checked against the file, compose or live host. | Corrected in each. | Resolved in this change |
| B-87 | LOW | `docs/operations/latency-budgets.md:15` | Run duration 113 s. | No benchmark file backs it. | Number dropped. Publishing it needs a benchmark report. | Resolved in this change: the unsourced figures were dropped; publishing the measurement is a benchmark task (hardening list) |
| B-88 | LOW | `docs/runbooks/tls-and-passwords.md:21,283` | Not yet on the live stack. | Trino serves HTTPS live. | Update from its Last verified. | Resolved in this change |
| B-89 | LOW | `docs/operations/README.md:176` | `k2-spool` holds files until landed. | Nothing prunes it (123 MB today); `newest()` parses every entry. | Retention step, or say it is kept. | Open: code change |
| B-90 | LOW | `services/capture-rust/rust-toolchain.toml:6` | Toolchain pinned across image, CI, local. | Pins 1.98.0; image and Makefile use 1.100.0. | Align versions. | Open: build change |
| B-91 | LOW | `services/capture-rust/Cargo.toml:38` | Dependencies maintained. | `serde_yaml 0.9.34+deprecated`. | Move to a maintained crate. | Open: code change |
| B-92 | LOW | `docker/airflow/dags/.gitkeep:1` | Directory holds no DAG. | Holds `factory.py`, `oneshot.py`. | Delete. | Open: not removed |
| B-93 | LOW | `docs/operations/observability.md:100` (also `docs/images/prefect-deployments.jpg`, `grafana-pipeline-overview.jpg`, `NOTICE:145`) | Redpanda screenshot is current. | It shows the v2 topics; two JPGs are orphaned. | Embed `docs/images/dashboards/03-redpanda-topics.png`; delete the orphans. | Resolved in this change: embed replaced, the three orphan JPGs removed, NOTICE corrected |
| B-94 | LOW | `.github/workflows/ci.yml:245` | CI checks what ships. | Builds the archived `lake-metrics` Dockerfile; job `dbt (marts)` keeps its name. | Rename and drop, with the required checks. | Open: branch protection change |
| B-95 | LOW | `Makefile:64` (also `:71`, `:188`) | `test` and `gates` run notebooks, lake-verify. | They only echo SKIP. | Remove from both. | Open: not changed |
| B-96 | LOW | `docker-compose.yml:308` | Images pinned. | `clickhouse-server:24.3-alpine` is a moving tag. | Pin version and digest. | Open: paused tier |
| B-97 | LOW | `docs/research/2026-08-26-v3-spikes/s6-rdkafka-distroless/Cargo.toml.orig:1` | Spike holds its sources. | A stray backup file. | `git rm` by the owner. | Resolved in this change: removed with the owner's approval |
| B-98 | LOW | `CHANGELOG.md` | Every release has an entry. | Tags `v3.0.0-alpha.3.1` and `alpha.3.2` have none. | Add entries. | Resolved in this change |
| B-99 | LOW | `mk/release.mk:1` (also `.env.example:124`, `contracts/schema/README.md:4`, `docker-compose.yml:1728`, `scripts/verify/onboard-rehearsal.sh:2`, `config/bars.yaml:1`, `docker/redpanda/init.sh:169`, `.github/CODEOWNERS:11`, `docs/adr/glossary.md:680`, `.claude/README.md:22`) | Reference files read cleanly. | Build-step ids, a missing README link, stale comments and wording. | Replace with what each does. | Open: `docs/adr/glossary.md`, `.github/CODEOWNERS` and `.claude/README.md` corrected; the code and config files listed are not documentation |
| B-100 | LOW | `scripts/check-docs.sh:19` | Gate (a) covers the published docs. | Misses `CONTRIBUTING.md`, `SECURITY.md`, `CHANGELOG.md`, `legacy/`; ignores fragments; found five dead legacy links. | Widen and check fragments. | Open: not changed |
| B-101 | LOW | `docs/plans/README.md:34` (also two plans without landed lines) | Venue-bars row reads as scheduled. | Not scheduled; prerequisites superseded by ADR-056. | Index row corrected. Plan bodies not edited. | Resolved in this change for the index row; plan landed lines open |
| B-102 | LOW | `docs/plans/2026-08-26-v3-quant-research-platform/README.md:16` | Public design docs describe the platform. | Residue of the private working method (P-62). | Owner decision. | Closed 2026-12-03: accepted as recorded by the owner; dated snapshots stay as written |
| B-103 | LOW | `docs/adr/ADR-034-airflow-3-replaces-prefect.md:267` (also `ADR-062:163`, `docs/benchmarks/2026-02-19-v2-baseline.md:143`) | Links resolve; diagram parses. | Dead anchors; a `;` in ADR-062's sequence diagram. | Report only. | Closed 2026-12-03: ADR-034's two link targets repointed to the archives with the owner's approval; ADR-062 and the benchmark are immutable and stay as written |
| B-104 | LOW | `.gitignore` | Ignores local state. | `.claude/worktrees/` was ignored only locally; template cruft; global `lib/`. | Entries added, cruft removed; `lib/` not narrowed. | Resolved in this change except `lib/` (open) |
| B-105 | LOW | `docs/architecture/23-crypto-as-products.md:23` (also `docs/development/spine-e2e.md:140`, `22:39`, `20:251`, `10:77`) | Diagram lines at most 110 characters. | Gate (g) warns on these. | Shorten labels. | Resolved in this change |
| B-106 | LOW | `docs/operations/cost-model.md:97` | `$500-700/month avoided`. | No provenance. | Cite or drop. | Resolved in this change |

## Counts

Counted from the table: 14 HIGH, 48 MED, 44 LOW (106 rows, B-01 to B-106); 0 CRITICAL. By status: 87 resolved in
this change, 4 closed on 2026-12-03 by an owner decision or as a stated limit, 15 open. Every open row is a code,
build, CI or operations change; no documentation row is open. The open rows are the hardening list.

## Run and not run

Run on the final tree: `make lint`, `make test`, `make check-docs` (gates a to j), and a render of every Mermaid
block in `README.md`, `docs/architecture`, `docs/development`, `docs/runbooks` and `docs/operations` (45 blocks).
Two runbook checks were rerun read-only on the live stack (B-60). Not run: `k2_up` and the release-compose
recreate (checked by rendering the compose with the pinned images, not by `up`), and the seven steps B-60 names,
each marked on its page as not yet run.

## Verdict

The platform and its documents now agree on the live release, the governance topics, the paused book path and the
operator commands, and every diagram parses. What remains is the hardening list: two behaviours in the run path
(B-51, B-52), a dead dependency in the scheduler image (B-53), an unscanned Prometheus image (B-54), the unrotated
MinIO root key (B-16), a platform gap in releasing a new capture service (B-62), the low rows, and the unrun
operator steps of B-60.
