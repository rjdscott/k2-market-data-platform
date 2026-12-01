# Runbook: Verify access after a release

Use this to prove that a release's access rules do what the product owners promised, before the
release serves anyone and on the running stack after it does, and to act when the proof fails.
`make access-verify` runs every hand-written row of
[`tests/access/expectations.yaml`](../../tests/access/expectations.yaml) as the principal the row
names. The catalog drift check and the tested-data marker check prove that readers reach only
tested data ([ADR-061](../adr/ADR-061-readers-see-dbt-outputs-through-a-view-over-the-tested-tag.md)).
How a row is written, and why the rows are never generated, is in
[`tests/access/README.md`](../../tests/access/README.md). The rules themselves are
[ADR-059](../adr/ADR-059-access-rules-compiled-default-deny-over-two-catalogs-per-domain.md).
Not covered: deploying or rolling back a release (step S19's `make deploy`, `make release-verify`,
`make rollback`), and the network fence probes (step S22's `scripts/verify/catalog-fence.sh`; what
its structure line admits, the platform's own labelled one-shots included, is in
[deploy-a-release.md](./deploy-a-release.md) section 3).

**Run every command from the repo root with `set -a && . ./.env && set +a` loaded.**

> **Where these commands ran.** On 2026-11-26, on throwaway lakes
> (`scripts/lib/throwaway-lake.sh`: Trino 484, Lakekeeper, Postgres and MinIO at the stack's pins,
> HTTPS, a generated password per run), started from a release compiled from this repository's
> documents at commit `eed362d`. Since the first live deploy (2026-11-27, 00:28 to 00:31 UTC, release
> `v3.0.0-alpha.3-rc.1-490b0533ff56`, [first-cutover-to-releases.md](./first-cutover-to-releases.md))
> the live Trino answers HTTPS on 8443 with passwords and reads the release through its pointer.
> Granting or revoking a role: [grant-and-revoke-access.md](./grant-and-revoke-access.md).
>
> **Phases 002 and 003 changed section 2, and it ran live on 2026-11-27.** `make access-verify LIVE=1`
> runs in a tools one-shot now, the expectations gained storage-key rows (21, one per engine key and
> target) and rows held again through k2-api (`via: [sql, rest]`), and the file has 112 rows at this
> commit. After the deploy of `v3.0.0-alpha.4-rc.3-48ad71fba732` and the products' first runs,
> `make release-verify` ran the live suite: 82 rows PASS, 0 FAIL, 30 SKIP (section 2). The other
> sections remain the throwaway lakes' outputs.

| # | Task | MTTR target | Measured |
|---|------|-------------|----------|
| 1 | Verify a release before it serves anyone | <2 min | 27 s, 63 of 63 rows PASS (2026-11-26, throwaway lake) |
| 2 | Verify the running stack | <2 min | live, 2026-11-27, release rc.3: 82 PASS, 0 FAIL, 30 SKIP inside `make release-verify`, exit 0; the suite alone not timed |
| 3 | A row fails | <10 min to a verdict | the negative control: one loosened rule, live after 0.1 s, failed exactly its role's row (2026-11-26) |
| 4 | The drift check names a difference | <10 min to a verdict | 6 plants each named, each clean once undone (2026-11-26) |
| 5 | The tested-data marker fails | <10 min to a verdict | a wider view, an aliased mask and a base turned view each failed it (2026-11-26) |
| 6 | Prove the checks can fail | <5 min | 1 min 58 s for every proof (2026-11-26) |

---

## 1. Verify a release before it serves anyone

**Symptom**, none: run this on every release, before or as deploy moves the pointers to it.
Step S19's deploy runs `make access-verify` and `scripts/verify/catalog_drift.py`, both with the
exit codes below.

**Detection**, manual only: no alert covers this. The exit code is the verdict: 0 every row passed
or was skipped with a reason, 1 a row failed, 2 a usage error, or Trino or the lake could not be
reached.

**Expected behaviour**, the target starts a throwaway lake from the release's own compiled Trino
configuration, rules and groups. It gives every principal of the release a generated password. It
stages the release's products as their build would: seeds and models built by the builder, the
`audited` tag moved, the view created by the publisher. Then one untested write follows, which no
reader may see. Every row runs, and the lake is removed. Rows run in file order. The
planted-view row plants its view through the catalog API and removes it after.

**Recovery**

```bash
make access-verify RELEASE=$HOME/k2-releases/<release id>
# throwaway-lake: up in 7 s: https://trino:8443 and http://lakekeeper:8181 inside access-verify-net; ...
# stage: <release id>: 1 output(s) built, tagged and viewed, each with one untested write after its tag; 1 platform table(s)
# PASS 01 p.canary-full reads governance.access_canary.events: columns ['event_ts', 'id', 'note', 'region']; ...
# ...
# access-verify: 63 rows: 63 PASS, 0 FAIL, 0 SKIP; exit 0
# access-verify: result /home/<you>/k2-releases/verify/<release id>.access-release.json
```

With no `RELEASE`, since phase 006, the target runs the live release (`${K2_RELEASES}/pointers/trino`) on
the throwaway lake, every row of it: plan 006's `make access-verify` "over every expectation of every
product". Since phase 006 the stage also moves each output's day slot and marker beside `audited` and
makes the slot views, and a row may name `<view>__asof_newest` (or `'asof_newest'` as a version of a
base), resolved at each run to the newest slot within its life, so the canary's slot rows hold on any day
([ADR-066](../adr/ADR-066-past-days-through-eight-daily-slots-each-its-own-view.md)). The REST side of
the same promises, every route and a cursor walk and `as_of` beside the `via: rest` rows, is `make
api-verify` (same arguments, `RELEASE=` or `LIVE=1`; [chapter 26](../architecture/26-metadata-usage-and-lineage.md)).

```bash
make access-verify                  # the live release, every row, on a throwaway lake (a container job)
make api-verify                     # the live release's k2-api routes against SQL, on a throwaway lake
```

No run of either no-argument form on the live release is recorded here; `make api-verify` on a
release of the serving branch, in `make spine-e2e`, printed `api-verify: 22 PASS, 0 FAIL, 0 SKIP`
(2026-11-30). `make api-verify LIVE=1` fails on the live stack today: every data row skips there, as in
the live access suite, so its check that every served path was asked fails on the data route; `make
demo`'s moment (b) proves the data route live ([run-the-demo-and-reset-it.md](./run-the-demo-and-reset-it.md)).

The JSON result is `{release, setSha256, scope, trino, at, exit, counts, rows}`, with each row as
written and its verdict and reason. `OUT=<file>` writes it elsewhere, and `PREFIX=<name>` names the
lake (default `access-verify`). The target needs 6 GiB of memory free.

**Measured**, 27 s on 2026-11-26, 63 of 63 rows PASS. A run near the canary's limits fails rather
than passes: its delayed rows need a build less than 19 minutes old, and the lake is built at
the start of the run. After the identity step changed the lake's env.json (a password file per
user, read by `scripts/lib/lake_env.py` on both sides), a release compiled the same day from a
scratch tag of this repository's documents gave 63 of 63 PASS in 26 s, and `make test-access`
on it passed every proof in 1 min 49 s.

---

## 2. Verify the running stack

**Symptom**, none: run after a deploy, and whenever the access rules or the catalog are in doubt.

**Detection**, manual only, as in section 1.

**Expected behaviour**, the target checks `.env`'s mode (`scripts/check-env.py --mode-only`, exit 2 if
it is open to others), reads the release Trino runs (`$K2_RELEASES/pointers/trino`) and runs the suite
in a one-shot of that release's tools image (`scripts/deploy.py access-live`), because MinIO and
Lakekeeper have no host port and a storage-key row must reach MinIO: the container is on `k2-net` and
`k2-catalog`, runs as you, logs in to `https://trino:8443` with `${K2_SECRETS}/tls/ca.pem`, and mounts
read-only only the checkout's `scripts/`, `${K2_SECRETS}/principals/`, the CA and each
`${K2_SECRETS}/api-keys/*.key` file. Each principal uses its own `${K2_SECRETS}/principals/<id>.password`.
The ten storage-key names (`K2_SPARK_S3_*`, `K2_TRINO_S3_*`, `K2_MAINTENANCE_S3_*`, `K2_BACKUP_S3_*`,
`K2_TOOLS_S3_*`) reach it by name from your environment, so load `.env` first; a storage-key row whose
pair is unset fails. Each such row signs one operation with one engine's key and expects MinIO to allow
or refuse it (Spark writes `k2-lake/warehouse/k2`, never a domain warehouse); a probe it puts is
deleted, by its own key or else by the maintenance key. A row with `rest` in its `via` is held again
through k2-api at `http://k2-api:8095` with that principal's key from `${K2_SECRETS}/api-keys/<principal>.key`:
a denial must be 403 and nothing else. Today's two REST rows are `p.analyst-a`'s on the ECB product,
which name a real product, so on live they SKIP like any such row.
No row impersonates anyone. Only rows whose principal's password the platform holds run: the
services (`svc.*`, `dbt_*`, `pub_*`) and the access canary's readers. They run only when the
row names nothing but the canary, so a loosened rule can damage nothing real. Every other row
prints a SKIP naming the release-time run (section 1) where it did run. So do the
planted-view row (it would write the live catalog) and the drift row: the catalog answers only
from inside `k2-catalog`, so run section 4 there. A principal that should run with no password
file fails its rows.

**Recovery**

```bash
make access-verify LIVE=1     # alone; make release-verify runs the same suite among its checks
```

On the live stack, 2026-11-27, release `v3.0.0-alpha.4-rc.3-48ad71fba732`, inside `make release-verify`
(exit 0), with the fence's line beside it:

```text
  access-verify LIVE=1 passed: {'PASS': 82, 'FAIL': 0, 'SKIP': 30}
  catalog-fence: 10 PASS, 0 FAIL
```

While a product the drift check finds unpublished remains, the suite is a visible SKIP instead, as in the
deploys of rc.2 and rc.3 before every product had run: `SKIP access-verify LIVE=1: not yet published, so no
live row can read it: PENDING view governance.quality_results.test_results: its product has not published
yet, ...; every row ran on a throwaway lake at release time (preflight); phase 002 publishes them`.

The canary's readers (`p.canary-*`) are test principals: granted on the access canary and on
no other product, so their passwords are the platform's. Give each its file once, as a service's
([create-or-rotate-a-principal.md](./create-or-rotate-a-principal.md) section 2); without it,
its live rows fail with `no password for p.canary-...`. A person with a grant on any other
product is refused `TO_FILE=1`, and their rows SKIP here.

```bash
for p in p.canary-full p.canary-delayed p.canary-scoped; do make -s password PRINCIPAL=$p TO_FILE=1; done
```

A REST row whose principal has no key file fails on a lake and SKIPs on live with the fix in its reason,
`no /run/k2-secrets/api-keys/<principal>.key: make api-key PRINCIPAL=<principal> TO_FILE=1 (ROTATE=1 too
when it has a key already) runs it` (`scripts/access_verify.py`; the path is the one-shot's mount of
`${K2_SECRETS}/api-keys/`). `TO_FILE=1` writes the key to that
file, mode 600, and prints it nowhere, so the file is the only copy; a redirect of the printed key is
refused, since stdout must be a terminal. The file is under `api-keys/`, never `api/`, which k2-api
mounts ([create-or-rotate-a-principal.md](./create-or-rotate-a-principal.md)). On the live stack it was
made on 2026-11-27:

```text
principal-secret: p.analyst-a: sha256 in ~/k2-secrets/api/keys.json, key in ~/k2-secrets/api-keys/p.analyst-a.key (mode 600)
```

Today's REST rows still SKIP on live: their principal, `p.analyst-a`, is granted on a real product, so its
password is its owner's (`scripts/access_verify.py`, `live_skip`); they ran on the throwaway lake at release
time. The same day the operator held their denials by hand through k2-api with that key file: no key 401,
`bronze_daily` with the key 403.

**Measured**, live, 2026-11-27: 82 PASS, 0 FAIL, 30 SKIP, inside a `make release-verify` that exited 0;
the suite alone not timed. On a throwaway lake with `${K2_SECRETS}` laid out from
its passwords: exit 0, the planted-view row (51) and the drift row (63) skipped and nothing else.
With one canary reader's file gone, exactly that reader's six rows failed (2026-11-26).

---

## 3. A row fails

**Symptom**, a `FAIL <n>` line and exit 1. Each line names the row, the principal and what the
row asserts, then what Trino did instead:

```text
FAIL 02 p.canary-delayed reads governance.access_canary.events: 5 row(s) show masked note; 2 row(s) younger than 20 minutes by event_ts; 2 row(s) match mustNotAppear (id NOT IN (1, 2, 4))
FAIL 10 p.canary-delayed is denied governance.access_canary__base.events$snapshots: expected an access denial, got TABLE_NOT_FOUND: line 1:22: Table 'governance.access_canary__base."events$snapshots"' does not exist
FAIL 03 p.canary-scoped reads governance.access_canary.events: no password for p.canary-scoped: no /work/live-secrets/principals/p.canary-scoped.password
```

**Detection**, manual only.

**Expected behaviour**, nothing heals itself: a failed row means the release does not keep a
promise a person wrote down. Read the reason:

| The reason says | What it means |
|---|---|
| rows show a masked column, rows younger than the delay, rows match `mustNotAppear` | the reader saw more than its policy allows: the rule is wrong, or the view serves more than the tag (the first line above is one loosened rule, induced) |
| `0 row(s) match mustAppear` | the reader saw too little: no tested build, a canary older than its schedule, or a view over something else |
| `expected an access denial, got TABLE_NOT_FOUND` (or `SCHEMA_NOT_FOUND`, `COLUMN_NOT_FOUND`, `SYNTAX_ERROR`, `NOT_SUPPORTED`) | the row names something the lake does not hold, so it proves nothing. The second line above came after a base was replaced by a view (section 5) |
| `names something that does not exist` | the row names a principal or relation the running release lacks: the row or the release is wrong |
| `coverage (access.expectation-...)` | a product, role, base or seed has no row; write it ([`tests/access/README.md`](../../tests/access/README.md)) |
| `no password for` | live only: the principal's password file is missing (section 2) |

**Recovery**

1. If the release is not live yet, do not deploy it. The fix is a pull request to the documents
   (the policy, the grant) or to the row, reviewed by the product's owner.
2. If it is live and a reader sees more than the row allows, roll back to the previous release:
   `make rollback` (step S19, built in parallel with this runbook and not run here). Then run
   `make access-verify LIVE=1` again, which reruns the canary's, the platform's and the storage-key
   rows; a row naming another product SKIPs live, so reproduce it on a throwaway lake (step 3).
3. To reproduce a row, bring up and stage a throwaway lake as section 4, step 1 does (it sets
   `RELEASE` and `ID`), then run the suite on it:

```bash
bash scripts/lib/throwaway-lake.sh py av-debug scripts/access_verify.py run --scope release --release "/work/releases/$ID" --env /work/env.json
# access-verify: 63 rows: 63 PASS, 0 FAIL, 0 SKIP; exit 0
```

**Measured**, the negative control (section 6) loosened the delayed reader's rule in the running
copy. It was live after 0.1 s, and access-verify failed row 2 and no other (2026-11-26).

---

## 4. The drift check names a difference

**Symptom**, `scripts/verify/catalog_drift.py` exits 1 with one `DRIFT` line per difference, or
access-verify's drift row fails with the same lines.

**Detection**, manual only. Step S19's `release-verify` runs the check, and the dbt wrapper's
reconcile imports the same check (`docker/dbt-runner/k2_dbt.py`). Run records are written on every DAG outcome.

**Expected behaviour**, the catalog must hold exactly what the release generates. That means the
storage plan's namespaces, `retention.json`'s tables and the seeds, as Iceberg tables. It also
means each view of `views.json`, with one `trino` representation and SQL equal by token to what
the lake emitter generates over the tagged columns. Each view's owner must be the product's
publisher, and its base's `audited` tag must be a tag on a snapshot that was once the table's
main and whose files are its own. A product that has not published yet prints `PENDING`, not
drift. Each tag prints a `SKIP` for the run-record comparison when the check is run without a run-records reader, as on a throwaway lake, which has no records; run records themselves are written on every DAG outcome.

| Line | Meaning |
|---|---|
| `DRIFT view <w>.<ns>.<v>: the release declares no such view (it claims owner ...)` | a view planted by the catalog API; its owner property can name anyone |
| `DRIFT table <w>.<ns>.<t>: in a reader namespace, which holds views only` | a table planted where readers look |
| `DRIFT view <relation>: SQL '...', the release says '...'` | the view was replaced: wider (over `main`), a column aliased past its mask, or edited |
| `DRIFT view <relation>: trino.run-as-owner ...` | the owner was changed, or the view is an invoker view |
| `DRIFT tag <w>.<ns>.<t>: 'audited' names snapshot ..., never this table's main` and `... manifest list is outside the table's location` | the tag was moved or a snapshot grafted from another table |
| `DRIFT base <w>.<ns>.<t>: a VIEW where the release's TABLE must be` | the builder dropped its base and created a view at its name; readers are served the view's rows |
| `DRIFT namespace ...`, `... missing` | the storage plan was not applied, or something was dropped |
| `LEFT <kind> <name>: declared by <release id>, a release deployed or attempted since the one that is live; nothing reads it under the live rules: ...` | not a difference, exit 0: a namespace, table or view a release deployed or attempted since the live one created, and nothing undoes (its DDL is additive); it stays until a release that declares it is deployed or `make drop` removes it |

**Recovery**

1. Keep the evidence. The `--out` file is it:

```bash
RELEASE=$HOME/k2-releases/<release id>; ID=$(basename "$RELEASE")
bash scripts/lib/throwaway-lake.sh up av-debug "$RELEASE"
bash scripts/lib/throwaway-lake.sh py av-debug scripts/access_verify.py stage --release "/work/releases/$ID" --env /work/env.json
bash scripts/lib/throwaway-lake.sh py av-debug scripts/verify/catalog_drift.py --release "/work/releases/$ID" --out /work/drift.json
# SKIP tag governance.access_canary__base.events audited = <id> against its newest audited run record: run records are written from phase 002
# catalog_drift: <release id>: clean, the catalog equals the release; 0 pending, 1 skipped, 0 left
```

   This is the throwaway form, with the result in `~/.k2-throwaway/av-debug/drift.json`. On the
   stack the same script runs in the `tools` one-shot, the one place inside `k2-catalog`, as
   `scripts/verify/catalog_drift.py --release /k2/releases/pointers/trino --out <file>`, with
   `--left-by /k2/releases/<id>` (repeatable) or `K2_DRIFT_LEFT_BY=<dir>,<dir>` for each release deployed or
   attempted since the live one, as deploy's verify gives it from the deploy log; without it, what such a
   release created is `DRIFT`. That is step S19's wiring, not run here.
2. A planted object, a moved or grafted tag, or a base turned view means something wrote to the
   catalog or to a base that should not have. Escalate it as a security incident to the platform
   owner, with the JSON, before changing anything.
3. Roll back to the previous release with `make rollback` (step S19), which does not repair the
   catalog. A view or tag stays wrong until its publisher recreates it from the release, which is
   the wrapper's reconcile. Then run the drift check again.
4. Remove the throwaway lake: `bash scripts/lib/throwaway-lake.sh down av-debug`.

**Measured**, on 2026-11-26 the check named each plant of section 6 and was clean once each was
undone. The grafted tag drew two lines, the base turned view two (the base, and the view with no
tag to read).

---

## 5. The tested-data marker fails

**Symptom**, `scripts/verify/tested-data-marker.sh <prefix>` exits 1 with `FAIL` lines.

**Detection**, manual only.

**Expected behaviour**, for each dbt output, the base is an Iceberg table carrying `audited`, and
the stored view equals the generated one by token. The view is a definer view owned by the
publisher. With an untagged commit planted, the view serves exactly the tagged rows, and each
grantee reads tagged keys only. Unless `--no-schema-change` is given, one contract column is
dropped and added back, each published by the lake emitter's `view_update`, while a reader polls.
Every poll must answer with the same rows. That step empties the column, so it runs last, on a
throwaway lake only.

**Recovery**

```bash
bash scripts/verify/tested-data-marker.sh av-debug --no-schema-change
# PASS governance.access_canary.events base is a table: governance.access_canary__base.events is an Iceberg table
# PASS governance.access_canary.events tag: audited = <id>, once main, its own files
# ...
# SKIP schema change: --no-schema-change
# tested-data-marker: PASS
```

`base is a table: ... is a VIEW` means readers are served whatever that view returns: act as
section 4, step 2. `SQL` or `serves the tag` means the view was replaced: section 4, steps 2
and 3.

**Measured**, on 2026-11-26 a view over `main` failed the SQL, served-rows and grantee checks.
An aliased mask failed the SQL check. A base turned view failed `base is a table`. The schema
change step passed, with 25 polls answered and none in error.

---

## 6. Prove the checks can fail

**Symptom**, none: run after a change to these checks, the rules emitter or the expectations,
before trusting a PASS.

**Detection**, manual only.

**Expected behaviour**, `make test-access` stages a throwaway lake and runs
[`tests/access/prove.sh`](../../tests/access/prove.sh). First the suite passes. Then one loosened
rule fails exactly its row. The live scope's choices hold. The drift check names a view with a
forged owner, a grafted tag, a planted table, a wider view and an aliased mask, and is clean once
each is undone; the last two also fail the marker. The marker passes with its schema change. A
rules-only release takes effect without a restart. Each principal lands in its resource group.
Last, the base is replaced by a view of constants, and the drift check, the marker and
access-verify all fail.

**Recovery**

```bash
make test-access RELEASE=$HOME/k2-releases/<release id>
# prove: ok: 'py tests/access/prove.py negative' exited 0, as expected
# ...
# grant-refresh: grant removed, refused after (s, n=5): 5.1, 5.0, 5.1, 5.0, 5.1; median 5.1, max 5.1
# ...
# prove: PASS (<release id>)
```

A `prove: FAIL` line names the step and what it printed. The checks are not trustworthy until it
passes again. `K2_ACCESS_TEST_PREFIX` names the lake (default `access-test`).

**Measured**, 1 min 58 s on 2026-11-26. A removed grant was refused after 5.0 to 5.1 s and a
restored one answered after 5.0 to 5.1 s (n=5 each, Trino's refresh period 5 s, polled every
0.1 s), with no restart. Eleven principals landed in the groups interface A8 states.

---

## Failure modes / incidents

- **2026-11-26**, a chmod from the tools container on a release file the host copied into a
  read-only directory was refused by Docker Desktop's file sharing. `prove.sh` makes the running
  copy of `rules.json` writable from the host before the negative control writes it in place.

---

**Last verified:** section 1's `make api-verify` on 2026-11-30 inside `make spine-e2e` on `phase/006-007-serving` (throwaway); no run of its no-argument forms recorded. Section 2 on 2026-11-27, on the live stack, release `v3.0.0-alpha.4-rc.3-48ad71fba732`
(the live suite inside `make release-verify`: 82 PASS, 0 FAIL, 30 SKIP; the key file made with
`TO_FILE=1`). Sections 1 and 3 to 6 on 2026-11-26 against `eed362d`, on throwaway lakes. Not yet live: a
failing row, the drift check's `LEFT` lines on this stack, and a REST row run rather than skipped.
