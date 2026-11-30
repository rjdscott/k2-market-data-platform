# Runbook: Soak a data-path release, and deploy beside it

Use this to run the 48-hour soak of a release that changes the data path (capture, connectors, landing,
bronze, the dbt builds, maintain, the catalog and storage, and every file and image they run), and to
deploy releases during it that must leave the data path as it is. It covers starting the clock, the daily
measurement, and the check before each deploy in the window. What the data path is, file by file:
[`phase-001-interfaces.md`](../development/phase-001-interfaces.md), "The data path as code" (I-1) and its
alignment note; the soak's place in the plan: the
[phases 006 and 007 breakdown](../research/2026-11-29-phases-006-007-build-breakdown.md), "Data path".

**Run every command from the repo root with `set -a && . ./.env && set +a` loaded.** `make soak-diff` and
`soak-measure.sh` only read; `make soak-from` writes one file in the releases root, inside a `tools`
one-shot ([ADR-058](../adr/ADR-058-deploy-sealed-releases-by-pointer-swap.md)).

| # | Task | MTTR target | Measured |
|---|------|-------------|----------|
| 1 | Start the clock | <5 min after the deploy | the deploy of `v3.0.0-alpha.8-rc.2-904066994831` at 09:47 UTC, the clock at 09:50 (2026-11-30, live) |
| 2 | Deploy a serving release during the soak | <5 min | `soak-diff: data path SAME`, then the deploy of `v3.0.0-alpha.8-rc.3-bc4b050ec46c` at 11:47 UTC (2026-11-30, live) |
| 3 | The daily measurement | <5 min | **not yet run on the live stack** as written here |
| 4 | A data-path change in the window | n/a | not yet seen |

---

## 1. Start the clock

**Symptom**, the data-path release (phases 006 and 007's: B1) has been deployed and verified.

**Detection**, manual.

**Expected behaviour**, the clock starts at the release's `make release-verify` (exit 0). `make soak-from`
records that release's id as `soak-from` in the releases root, the default `FROM` of every later `make
soak-diff`; it refuses an id that is not a release under the root (exit 2).

**Recovery**

```bash
make release-verify                                         # exit 0: the clock starts here; note the UTC time
make soak-from RELEASE=<data-path release id>
# soak-from: <id>, in <releases root>/soak-from
bash scripts/verify/soak-measure.sh <the clock's start, e.g. 2026-11-30T09:50:00Z>   # day 0
```

**Measured**, live, 2026-11-30: `v3.0.0-alpha.8-rc.2-904066994831` deployed at 09:47 UTC, the clock started
at 09:50 UTC. Whether `make soak-from` or an explicit `FROM=` named it for section 2 is not recorded here.

---

## 2. Deploy a serving release during the soak

**Symptom**, a release that should change only serving (k2-api, the catalog site, its compiled catalog
and API files) or nothing on the data path is ready to deploy.

**Detection**, manual: before every deploy in the window.

**Expected behaviour**, `make soak-diff` compares the two sealed releases in six layers: their files,
images, compose services, networks and volumes, one-shots, rules (the release canary's entries
excepted) and the repository paths between their commits. It prints `soak-diff: from <FROM> to
<RELEASE>`, one `DP` or `SERVING` line per difference, then `soak-diff: data path SAME|CHANGED` and
`soak-diff: serving SAME|CHANGED`. Exit 0 when the data path is the same (serving may differ), 1 when it
changed, 2 on an item no row of its tables classifies or an input error, which it never reads as a pass.
Both ids are release ids, never paths.

**Recovery**

```bash
make release TAG=<annotated tag>
make soak-diff RELEASE=<new release id>                     # FROM defaults to <releases root>/soak-from
make soak-diff RELEASE=<new release id> FROM=<data-path release id>   # the same, FROM explicit
# exit 0, "soak-diff: data path SAME": deploy
make deploy RELEASE=<new release id>
make release-verify
# exit 1, "data path CHANGED": do not deploy inside the window; section 4
# exit 2, "UNCLASSIFIED <layer> <item>": classify it in scripts/verify/soak_diff.py's tables, in a pull request
```

**Measured**, live, 2026-11-30: against `v3.0.0-alpha.8-rc.2-904066994831`, `make soak-diff` printed
`soak-diff: data path SAME` and `soak-diff: serving CHANGED` for `v3.0.0-alpha.8-rc.3-bc4b050ec46c`, which
was then deployed at 11:47 UTC.

---

## 3. The daily measurement

**Symptom**, once a day during the soak, and at its end.

**Detection**, manual. `soak-measure.sh` ends `soak-measure: <n> ACTION, <m> REFUSED`; exit 1 on any
ACTION, 2 on any reading it could not take.

**Expected behaviour**, every reading is a read: each table's snapshot count (ACTION over the longest
retention plus a day of five-minute commits, 2304 today <!-- counts-ok: a configured threshold of soak-measure.sh -->), each Kafka landing's size and daily growth (ACTION
over 2 GiB a month), the run record's data files (ACTION over 14000 a day <!-- counts-ok: a configured threshold of soak-measure.sh -->), Lakekeeper's memory, restarts
and start time (ACTION at 80% of its limit, on an out-of-memory kill, or a start after the clock), and
Airflow's failed tasks per hour since the clock (ACTION on any). It takes no secret: Lakekeeper is read
from a `tools` one-shot on `k2-catalog`, Postgres by `docker exec` in a read-only session.

**Recovery**

```bash
bash scripts/verify/soak-measure.sh <the clock's start>
```

An ACTION is a fact for the soak's report, not a recovery by itself: a failed task has its runbook
([airflow-scheduling.md](./airflow-scheduling.md) section 2); a Kafka landing over its line is a question
for the owner (every Kafka landing is kept until the 3.0 gate); a Lakekeeper start after the clock is a
data-path event (section 4). The chain's run times, p50 and p90 per step and run against plan 004's 200 s
line, come from `scripts/verify/chain_times.py --since <UTC>`, clean runs apart from those that overlapped
a job beside the stack (`--overlaps`, one `<start> <end> <job>` line per job); its docstring gives its
lines and exits.

**Measured**, not yet recorded in the repository for the live soak.

---

## 4. A data-path change in the window

**Symptom**, `make soak-diff` printed `data path CHANGED`, or a live operation that changes what runs
happened: a restore, a rebuild or drop of a live product, an accept-data-loss run, a hold of a soaked
product, a key or builder password rotation, `make lake-init`, a stopped or recreated data-path container,
a `.env` change to a data-path variable, or a Docker build-cache prune (the full list: the breakdown,
"Data path" (a)).

**Detection**, `make soak-diff` exit 1; `soak-measure.sh`'s Lakekeeper line; the deploy log.

**Expected behaviour**, the soak's clock restarts at that change's own `make release-verify`. Fixes are
batched into one release, deployed once, with `make soak-diff` showing only their files.

**Recovery**

```bash
make soak-diff RELEASE=<fix release id>       # only the fix's DP lines
make deploy RELEASE=<fix release id>
make release-verify                           # the clock restarts here
make soak-from RELEASE=<fix release id>       # the new FROM
```

**Measured**, not yet seen.

---

## Failure modes / incidents

- None yet.

---

**Last verified:** 2026-11-30 on the live stack: sections 1 and 2 (the clock's start and one serving
deploy, as measured above). Sections 3 and 4 written from `scripts/verify/soak-measure.sh`,
`scripts/verify/soak_diff.py`, `scripts/verify/chain_times.py` and `mk/soak.mk`; **not yet verified on
live**.
