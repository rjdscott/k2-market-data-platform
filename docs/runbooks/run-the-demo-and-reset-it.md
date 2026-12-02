# Runbook: Run the demo and reset it

Use this to show plan 007's four moments on the live stack with `make demo`, to record the release a
reset returns to (`make demo-baseline`), and to take the stack back to it after a showing onboarded a
product (`make demo-reset`). It does not cover onboarding the product itself
([onboard-a-public-api-product.md](./onboard-a-public-api-product.md)) or a deploy's own failures
([deploy-a-release.md](./deploy-a-release.md)). What the moments show and why:
[chapter 26](../architecture/26-metadata-usage-and-lineage.md), "The demo"; the frozen contract is
[`phase-001-interfaces.md`](../development/phase-001-interfaces.md), "The demo" (I-8).

**Run every command from the repo root with `set -a && . ./.env && set +a` loaded.** `make demo` holds
the one container slot: moment (d) starts two throwaway lakes beside the stack. `make demo-reset`
changes the live stack (drops, a deploy); lab mode only. Which checkout runs each step of a showing:
section 3's first table.

| # | Task | MTTR target | Measured |
|---|------|-------------|----------|
| 1 | Run the four moments | <10 min | `demo: PASS 4 of 4 moments in 314 s` (2026-11-30, live); 293 s with the showing release live, then 304 s and 306 s on the baseline (2026-12-01, live) |
| 2 | Record the baseline | <1 min | on the rehearsal only (`make deploy-rehearsal`, section 7d); **not yet run on the live stack** |
| 3 | Reset to the baseline | <15 min | `demo-reset: PASS` in 109 s, 91 s after its `k2` namespace was dropped by hand, 60 s run again after it passed (`make deploy-rehearsal FAST=1`, section 7d, a connector product with a landed object, 2026-12-02); 280 s on the live stack, exit 0 (2026-12-01, below) |
| 4 | A moment failed | <15 min | not yet seen |

---

## 1. Run the four moments

**Symptom**, before a showing, or as the release's smoke test after a deploy.

**Detection**, manual.

**Expected behaviour**, `make demo` reads the live release and changes nothing live: Trino over TLS as
`svc.catalog` (the run records) and as `p.canary-full` (moment b), k2-api on `127.0.0.1:${K2_API_PORT:-8095}`
with `p.canary-full`'s key file. It refuses (exit 2) when there is no live release or one of these is
missing under `${K2_SECRETS}`: `principals/svc.catalog.password`, `principals/p.canary-full.password`,
`api-keys/p.canary-full.key`, `tls/ca.pem`. Moment (c) also needs `api-keys/p.canary-delayed.key`: the
live suite skips a REST row whose principal has no key file, and (c) fails unless the delayed reader's
row passes (`make api-key PRINCIPAL=p.canary-delayed TO_FILE=1`; `p.canary-scoped`'s key for the
suite's own row, as [fresh-install.md](./fresh-install.md) step 6 makes all three). It prints no row of
any product but the access canary.

**Recovery**

```bash
make demo
```

The lines it prints (`scripts/demo.py`; the values in angle brackets vary):

```text
demo: release <live id>; baseline <baseline id> | no baseline recorded
demo: (a) PASS no onboarded product yet          # or each product beyond the baseline: its audited run and its page's 200
demo: (b) PASS governance.access-canary: page 200; <n> rows by SQL and <n> by REST as p.canary-full, difference empty
demo: (c) PASS <n> canary rows of the live access suite, 0 FAIL
demo: (d) PASS fx-bad-file: <its line>; dbt-failing-test: <its line>; lineage candles-eur up: fx-reference, market-analytics, reference-data
demo: PASS 4 of 4 moments in <s> s
```

Exit 0 when all four hold, 1 when a moment failed, 2 when it cannot run.

**Measured**, live, 2026-11-30, the day `v3.0.0-alpha.8-rc.2` and `rc.3` were deployed: `demo: PASS 4 of 4
moments in 314 s`.

---

## 2. Record the baseline

**Symptom**, the release a later reset must return to is live (for the beta showing, the release of
`main` at the tag), and no product beyond it is.

**Detection**, manual: `make demo` prints `no baseline recorded`, or a baseline that is not the one wanted.

**Expected behaviour**, refused (exit 2) unless `RELEASE` is the release every pointer names, and
`ONBOARDED`, when given, is a product of it. The record is one JSON line,
`${K2_RELEASES}/demo-baseline` (`release`, `onboarded`, `recordedAt`, `operator`), written by a rename
inside a `tools` one-shot, the only place the releases root is written
([ADR-058](../adr/ADR-058-deploy-sealed-releases-by-pointer-swap.md)). `ONBOARDED` names the product
moment (a) shows when the live release holds nothing beyond the baseline.

**Recovery**

```bash
make release-status                                   # the live release id
make demo-baseline RELEASE=<live release id> [ONBOARDED=<domain>.<product>]
# demo-baseline: <release id>
cat "${K2_RELEASES:-$HOME/k2-releases}/demo-baseline"
```

**Measured**, on the rehearsal project `k2-rehearsal` only (`scripts/verify/deploy_rehearsal.py` section 7d
records 7c's release this way). **Not yet run on the live stack.**

---

## 3. Reset to the baseline

**Symptom**, a showing deployed a release candidate that onboarded a product the baseline lacks, and the
next showing must start from the baseline.

**Detection**, manual: `make demo`'s moment (a) names the product beyond the baseline.

**Which checkout runs each step.** Deploy's preflight runs `make principals-status` in the checkout it is
run from, and that judges a password line by the checkout's own documents: a line of a principal they do
not declare is `STALE` and refuses the deploy. Deploy also runs compose with the checkout as its project
directory, so it runs from the live checkout, never a worktree. So the showing release is deployed from the
live checkout at its tag (from `main` it was refused, `STALE dbt_world_population`, 2026-12-02), and the
reset, which removes those passwords before its own deploy, from `main`:

| Step | Checkout | Command |
|---|---|---|
| 1 | live, at `main` | `make backup`; `make demo-baseline RELEASE=<baseline id> ONBOARDED=macro-economy.world-gdp` once, if `cat "${K2_RELEASES:-$HOME/k2-releases}/demo-baseline"` names another |
| 2 | a worktree of the showing tag | `make -C <worktree> password PRINCIPAL=dbt_world_population TO_FILE=1`, the same for `pub_world_population` (no `.env` needed; only a checkout that declares them issues them) |
| 3 | any | `make release TAG=<showing tag>` (compiled from the tag, not the tree) |
| 4 | live, at the showing tag | `git checkout <showing tag>`; `make deploy RELEASE=<showing release id>`; the DAG unpaused and triggered; `make demo` |
| 5 | live, at `main` (or the baseline tag), after the pre-reset `make backup` | `git checkout main`; wait for zero running one-shots; `make demo-reset`; `make demo` |

`make health` step (3) reads the per-product `ProductStale_<dag>` alerts, and a product the release has just
onboarded has no successful run yet: the rule's `absent_over_time` branch reads a DAG with no success in its window
as stale (`platform/k2gen/k2gen/emit/alerts.py`, `stale_expr`), so step (3) FAILs after the rule's 2 minute `for`
until that DAG's first successful run. In a showing, trigger the DAG at step 4 and wait for the run to succeed
before `make health`.

Two things seen on the live showing of 2026-12-01 (`v3.0.0-beta.2-rc.1` over `v3.0.0-beta.2`):

- **Unpausing the product DAG starts a catch-up scheduled run by itself**, before any manual trigger
  (`scheduled__2026-12-01T06:34:00+00:00` beside the manual run, both `success`). Expect two runs; trigger
  the manual one anyway, since moment (a) names the run it audited.
- **The deploy's site step printed `catalog site: k2site: wrote /site/catalog/current; facts Trino did
  not answer (TrinoQueryError)`** and still finished `ok`, and every page showed its run-time facts as
  `unknown`. Trino had answered: the site's read of the run records ran past its 30 s limit
  (`EXCEEDED_TIME_LIMIT`), because each run-record row was its own data file and nothing compacted
  them. Since pull request #281 the site step first compacts the run records (`run records compacted
  (<n> s)`), and the line says which facts were not read and why, by Trino's error name:
  `facts read but runs: a query failed in Trino (EXCEEDED_TIME_LIMIT); ...`. The pages show the facts
  that were read and `unknown: <why>` for the rest. Any `facts` other than `read` is the cue to run
  `make site`, which fails on a missing fact, before the showing.

Before step 5, wait for zero running one-shots, since a reset deploys and drops under them:

```bash
docker ps --filter label=com.k2.oneshot -q | wc -l     # 0
```

The live checkout must hold `scripts/k2-hostmem.py` at every step: the `k2-hostmem` timer runs it from the
live checkout's path, and `v3.0.0-beta.1-rc.3` was cut before it was. Tag the showing release from
`demo/world-population` after merging `main` into it, so the tag carries it and this reset; or, at a tag
without it, `systemctl --user stop k2-hostmem.timer` before step 4 and `systemctl --user start
k2-hostmem.timer` after step 5, with no host memory alert in between. No file or directory `docker-compose.yml`
mounts from the checkout differs between `main` (`08df7193`) and `v3.0.0-beta.1-rc.3` (`git diff --name-only`,
2026-12-02), so neither checkout leaves a container a stale mount to recreate.

**Expected behaviour**, `make demo-reset` removes, for each product the live release holds beyond the
baseline and nothing else, in this order, one `demo-reset: <step>: ok | skipped <why> | FAILED <why>` line
each:

| Step | What |
|---|---|
| refuse | exit 2, nothing changed: no baseline record, its release not under the root, a product of the baseline missing from the live release, or a `PROJECT` whose containers are not all its own; nothing beyond the baseline prints `nothing to reset`, exit 0 |
| backup | `make backup` of the baseline's backup set (`K2_BACKUP_RELEASE=<baseline>`), `ok: the backup set of <baseline>` |
| pause | the product's DAG paused, its running tasks waited for (at most its timeout or 30 minutes) |
| drop | `make drop` of its namespaces in its domain's warehouse (reader and base), of `k2.<fence>`, and of its landing prefix for a fetch kind, each with its own copy and its own backup of the baseline's set; one already gone is `skipped absent` |
| principals | `make principal-remove` of its builder and publisher, each a `remove` line in the key record; before the deploy, whose preflight refuses their lines from `main` as `STALE` |
| deploy | `make deploy RELEASE=<baseline>`, only now, since deploy refuses a release whose backup set drops storage still held |
| dag | the DAG deleted; one Airflow no longer holds is `skipped absent` |
| spool | its fetch spool directory removed, so the next showing's first fetch is not `unchanged` |
| verify | `make release-verify` exits 0 with no `DRIFT` or `LEFT` line naming the product, then `SHOW CATALOGS` as `svc.catalog` printed |

Why the baseline's backup set: the showing release's names the product's restore tables in `k2.<fence>`,
so once the reset has dropped them a backup of it fails, and with it every drop after (each drop backs up
first). The baseline's set holds everything the baseline will hold; the product's own objects are in each
drop's copy, `${K2_BACKUP_DIR}/drop/<UTC date>/<target>/` with its manifest
([drop-and-rebuild.md](./drop-and-rebuild.md)). The restore point in `STATUS.json` then names the baseline.

Destructive: every drop takes a backup first and a copy of its own, and nothing the baseline holds is
touched. **`make rollback` is never used after a reset, nor while one is unfinished**: it returns to the
showing release, whose storage the reset dropped. To show the product again, deploy its release forward
(step 4 above).

**Recovery**

```bash
make release-status                 # reconcile: the live release, and the baseline it will return to
cat "${K2_RELEASES:-$HOME/k2-releases}/demo-baseline"
make demo-reset
# ...
# demo-reset: PASS baseline <id> live; removed <product ids>
make demo                           # moment (a): no product beyond the baseline
```

Exit 1 stops at the failed step; fix the cause and run `make demo-reset` again, which finishes the steps
left. Once the baseline is live it takes the products to remove from the release before the baseline in
the deploy log (the one `make rollback` would return to), skips the pause and the deploy, and runs the steps
after them. A rerun after a reset that passed passes again and changes nothing.

| Stopped at | What is left | Recovery |
|---|---|---|
| refuse, exit 2 | nothing changed | fix what the line names; `make demo-reset` |
| backup | nothing changed | `make backup` names the cause; `make demo-reset` |
| pause | the DAG paused, a task still running | let it finish (`airflow-scheduling.md`); `make demo-reset` |
| a drop | the targets before it dropped, each copied; the showing release live; the nightly `make backup` fails while it is live, since its set names tables now gone | fix what drop.sh names; `make demo-reset` |
| principals | the storage dropped, a password maybe removed | `make demo-reset` |
| deploy, exit 2 (refused) | the showing release live, its storage and passwords gone | `make release-status`; fix what the refusal names; `make demo-reset` |
| deploy, exit 1 or 3 | deploy rolled back towards the showing release, whose storage is gone, so its verify fails: `DRIFT` lines, exit 3 | the reset prints `demo-reset: recover: never make rollback, ...`: `make release-status`; fix what the deploy names; `make demo-reset`, which deploys the baseline again |
| dag, spool or verify | the baseline live and verified | fix the cause; `make demo-reset` (deploy skipped, a DAG already deleted `skipped absent`) |

`PROJECT=<compose project>` runs it against a rehearsal's containers and refuses one whose containers do not
carry that project's label and name.

**Measured**, on the rehearsal only: section 7d of `make deploy-rehearsal FAST=1` deploys a public-API
product beside `world-gdp` (its restore tables made in `k2` by the deploy) and lands an object under its
prefix, checks the baseline's deploy is refused while its tables and landing are held, then runs `make
demo-reset PROJECT=k2-rehearsal` and its verify; the second time after dropping its `k2` namespace by hand
first (a reset that stopped past that drop), and once more after it passed. On 2026-12-02 every 7d check
passed: `demo-reset: PASS` in 109 s (the landing dropped after `k2.trial_gdp`), in 91 s with `drop
TARGET=k2.trial_gdp: skipped absent`, and in 60 s run again (every drop `skipped absent`, the deploy
skipped, `dag trial_gdp: skipped absent`). The rehearsal has no spool volume, so the spool step there is
`skipped no volume`.

**Measured**, live, 2026-12-01 (first live showing cycle; logs in `~/k2-logs/showing-2/`): candidate
`v3.0.0-beta.2-rc.1` (`macro-economy.world-population`) over baseline `v3.0.0-beta.2`, images identical,
release-diff 23 files added, no recreate, no Trino restart. `make release` 26 s; `make deploy PLAN=1`
118 s; `make deploy` 129 s; `make demo` 293 s, PASS 4 of 4; `make demo-reset` 280 s, exit 0, ending
`demo-reset: PASS baseline v3.0.0-beta.2-af26df3c98c7 live; removed macro-economy.world-population`; `make demo`
after it twice, 304 s and 306 s, PASS 4 of 4 each.

---

## 4. A moment failed

**Symptom**, `demo: (<x>) FAIL <what it saw>` and a last line `demo: FAIL (<x>)`, exit 1.

**Detection**, the command's output.

**Expected behaviour**, the other moments still ran; nothing live was changed. Rerun the failed moment's
own command to read it whole.

**Recovery**

```bash
# (a) a product beyond the baseline with no audited run under the live release: its DAG
#     (airflow-scheduling.md section 4); or its page not 200: make site
# (b) the canary's page, or SQL and REST disagreeing: the canary's reader view and its REST route
make access-verify LIVE=1                                   # (c), and (b)'s principal
bash scripts/chaos/fx-bad-file.sh "$(readlink -f "${K2_RELEASES:-$HOME/k2-releases}/pointers/trino")"
bash scripts/chaos/dbt-failing-test.sh "$(readlink -f "${K2_RELEASES:-$HOME/k2-releases}/pointers/trino")"
curl -s '127.0.0.1:8095/v1/lineage/candles-eur?direction=up'   # (d)'s lineage: nodes in three domains
```

**Measured**, 2026-12-02 on the fresh install (`v3.0.0-beta.3`, a stack whose compose project was not
`k2-*`): (c) failed with `the delayed and full readers' rows did not both pass`, since only
`p.canary-full` had a key file; after `make api-key PRINCIPAL=p.canary-delayed TO_FILE=1` (and
`p.canary-scoped`) the next `make demo` printed `(c) PASS 65 canary rows of the live access suite, 0 FAIL,
1 SKIP` in under 8 s. (d) printed `another container job is running (k2fresh-k2-api-1): not starting`
for both chaos scripts (the next entry).

---

## Failure modes / incidents

- **2026-12-02**, fresh install at `v3.0.0-beta.3`: moment (d) refused on a stack whose compose project
  was not `k2-*`. The chaos scripts' one-container-job guard counts every running container not named
  `k2-*` as another job, and k2-api was the one service compose named after the project
  (`<project>-k2-api-1`). Fixed in [#290](https://github.com/rjdscott/k2-market-data-platform/pull/290):
  `container_name: k2-api`. Moment (c)'s missing key file is section 1's prerequisite.

---

**Last verified:** 2026-12-01, sections 1 and 3 on the live stack (a showing cycle: deploy, `make demo`,
`make demo-reset`, `make demo` twice, all passing); 2026-12-02, sections 2 and 3 also on the
rehearsal project (`make deploy-rehearsal FAST=1`, every 7d check PASS); section 2 not run live; section 3's checkout table
and failure table and section 4's commands written from `scripts/demo.py` and `scripts/deploy.py`, not run
as a recovery; 2026-12-02, section 1 on the fresh install of `v3.0.0-beta.3` (moments a to c PASS once the
three canary keys existed, d refused by the guard #290 fixes) and on the live stack after its restore
(`demo: PASS 4 of 4 moments in 302 s`).
