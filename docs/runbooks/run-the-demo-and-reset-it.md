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
changes the live stack (drops, a deploy); lab mode only.

| # | Task | MTTR target | Measured |
|---|------|-------------|----------|
| 1 | Run the four moments | <10 min | `demo: PASS 4 of 4 moments in 314 s` (2026-11-30, live) |
| 2 | Record the baseline | <1 min | on the rehearsal only (`make deploy-rehearsal`, section 7d); **not yet run on the live stack** |
| 3 | Reset to the baseline | <15 min | on the rehearsal only, twice per run of section 7d, inside `make spine-e2e` on the serving branch (2026-11-30); **not yet run on the live stack** |
| 4 | A moment failed | <15 min | not yet seen |

---

## 1. Run the four moments

**Symptom**, before a showing, or as the release's smoke test after a deploy.

**Detection**, manual.

**Expected behaviour**, `make demo` reads the live release and changes nothing live: Trino over TLS as
`svc.catalog` (the run records) and as `p.canary-full` (moment b), k2-api on `127.0.0.1:${K2_API_PORT:-8095}`
with `p.canary-full`'s key file. It refuses (exit 2) when there is no live release or one of these is
missing under `${K2_SECRETS}`: `principals/svc.catalog.password`, `principals/p.canary-full.password`,
`api-keys/p.canary-full.key`, `tls/ca.pem`. It prints no row of any product but the access canary.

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

**Expected behaviour**, `make demo-reset` removes, for each product the live release holds beyond the
baseline and nothing else, in this order, one `demo-reset: <step>: ok | skipped <why> | FAILED <why>` line
each:

| Step | What |
|---|---|
| refuse | exit 2, nothing changed: no baseline record, its release not under the root, a product of the baseline missing from the live release, or a `PROJECT` whose containers are not all its own; nothing beyond the baseline prints `nothing to reset`, exit 0 |
| backup | `make backup` |
| pause | the product's DAG paused, its running tasks waited for (at most its timeout or 30 minutes) |
| drop | `make drop` of its namespaces in its domain's warehouse (reader and base), of `k2.<fence>`, and of its landing prefix for a fetch kind, each with its own copy; one already gone is `skipped absent` |
| deploy | `make deploy RELEASE=<baseline>`, only now, since deploy refuses a release whose backup set drops storage still held |
| dag | the DAG deleted |
| spool | its fetch spool directory removed, so the next showing's first fetch is not `unchanged` |
| principals | `make principal-remove` of its builder and publisher, each a `remove` line in the key record |
| verify | `make release-verify` exits 0 with no `DRIFT` or `LEFT` line naming the product, then `SHOW CATALOGS` as `svc.catalog` printed |

Destructive: every drop takes a backup first and a copy of its own, and nothing the baseline holds is
touched.

**Recovery**

```bash
make release-status                 # reconcile: the live release, and the baseline it will return to
cat "${K2_RELEASES:-$HOME/k2-releases}/demo-baseline"
make demo-reset
# ...
# demo-reset: PASS baseline <id> live; removed <product ids>
make demo                           # moment (a): no product beyond the baseline
```

Exit 1 stops at the failed step and prints what was done; rerun it after fixing the cause: a step already
done is `skipped` or does nothing again. `PROJECT=<compose project>` runs it against a rehearsal's
containers and refuses one whose containers do not carry that project's label and name.

**Measured**, on the rehearsal only: section 7d of `make deploy-rehearsal` deploys a second product of 7c's
domain, checks the baseline's deploy is refused while its storage is held, then runs `make demo-reset
PROJECT=k2-rehearsal` and its verify, twice; it is in `FAST=1` too, so it passed inside `make spine-e2e`
on the serving branch (nine stages PASS, 2026-11-30). **Not yet run on the live stack**, and not timed.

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

**Measured**, not yet seen.

---

## Failure modes / incidents

- None yet.

---

**Last verified:** 2026-11-30, section 1 on the live stack; sections 2
and 3 on the rehearsal project only, inside `make spine-e2e` on `phase/006-007-serving`; section 4's
commands written from `scripts/demo.py`, not run as a recovery.
