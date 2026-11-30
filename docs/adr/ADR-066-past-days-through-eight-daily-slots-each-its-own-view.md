# ADR-066: Readers reach past days through eight daily slots, each its own guarded view

**Status:** Accepted
**Date:** 2026-11-30
**Author:** Platform
**Category:** Access / Storage
**Decided by:** the owner, decision D1 of the
[phases 006 and 007 build breakdown](../research/2026-11-29-phases-006-007-build-breakdown.md)
(2026-11-29 and 2026-11-30), its mechanism the breakdown's defaults and interface I-9, with the slot's
life added at the owner's access sitting of 2026-11-30 (B1-S9).
**Extends:** [ADR-061](ADR-061-readers-see-dbt-outputs-through-a-view-over-the-tested-tag.md), which
stays as written: one generated definer view per output over its `audited` tag. This ADR adds eight
more views of the same shape per output, each over a tag of its own, and answers the question ADR-061
left to phase 007 (its Consequences: REST `as_of` "not offered until the owner decides").
**Evidence:** `scripts/verify/as-of-slots.sh` (W0-6) on the B1 branch; the access suite's slot rows on
the canary (`tests/access/expectations.yaml`); `make api-verify` inside `make spine-e2e` on the serving
branch, `api-verify: 22 PASS, 0 FAIL, 0 SKIP`; the day slots live from release
`v3.0.0-alpha.8-rc.2-904066994831` (2026-11-30 09:47 UTC), REST `as_of` from
`v3.0.0-alpha.8-rc.3-bc4b050ec46c` (11:47 UTC).

---

## In plain words

**Each dbt output keeps its tested version of each of the last eight days under a named marker, and
a reader asks for a past day through a view of that day's slot, never by time travel.** Plan 007 asks
the REST API for `as_of`, a past day's data, but readers reach built tables only through a view over
the tested marker, and Trino refuses time travel on a view. So every publish also moves the day's
slot, one of eight that rotate by date, in the same commit that moves the tested marker, and each slot
has its own view, under the same access rules as the main view. `as_of` picks the slot published on
or most recently before the asked day, within the last seven. The costs: eight more views and their
rules per output, day granularity only, and a slot lost when a table is rebuilt from nothing. Nothing
to decide; the owner decided it.

---

## Context

### Terms, for a reader new to them

- **Snapshot, tag, `audited`.** Each Iceberg commit makes a [snapshot](glossary.md#snapshot); a
  [tag](glossary.md#tag) names one and keeps it from expiry. A dbt output's `audited` tag is moved by
  the dbt wrapper only after the build's tests pass, in one
  [compare-and-set commit](glossary.md#compare-and-set-commit) for all of a product's outputs
  ([tested-data marker](glossary.md#tested-data-marker)).
- **The reader view** ([ADR-061](ADR-061-readers-see-dbt-outputs-through-a-view-over-the-tested-tag.md)).
  Readers query `<domain>.<fence>.<table>`, a definer view owned by the product's publisher, whose SQL
  is `SELECT <columns> FROM <base> FOR VERSION AS OF 'audited' WHERE EXISTS (SELECT 1 FROM
  "<base>$refs" WHERE "name" = 'audited' AND "type" = 'TAG')`: the guard makes a read fail, not return
  `main`, when the base has no such tag. Every reader policy (a delay, a mask, a row scope) is a Trino
  [access rule](glossary.md#access-rules-and-the-file-group-provider) on the view's exact name.
- **Time travel.** `SELECT ... FOR VERSION AS OF <id or tag>` reads a table as it was at a snapshot.
- **The drift check** ([glossary](glossary.md#catalog-fence-and-drift-check)) compares every view,
  owner and tag in the catalog with what the release and the run records say, at every deploy's verify
  and every build's reconcile.

### What forced the decision

1. **Trino 484 refuses a version on a view.** A version by id or timestamp is an error and a string
   version is silently ignored (ADR-061's gate, rows h1.09 and h1.10), and readers have no privilege on
   the base. So "`as_of` resolves to audited snapshots" (plan 007) cannot be time travel through the
   reader view.
2. **k2-api must not decide which rows a caller sees.** It reads as the caller by impersonation; were
   it to read a base at an older snapshot as itself, it would bypass the caller's policies and decide
   which snapshots were tested, which ADR-061 named as the reason to wait.
3. **Only tested data, ever.** A past day must be a version that passed its tests, never a failed
   build's `main`.
4. **Expiry.** A product's snapshots are expired by its retention
   ([ADR-067](ADR-067-retention-declared-per-table-and-applied-per-product.md)), seven days at the
   floor; a past day held only by retention would vanish at the next maintain.

---

## Decision

**We will keep, per dbt or code output, eight day slots: tag `asof_<i>` and a marker tag
`asof_<i>_<yyyymmdd>` on the base, moved with `audited` in the publish's one commit to slot `i` = the
publish's UTC epoch day mod 8, each read through its own guarded view `<table>__asof_<i>` that carries
the main view's rules; and REST `as_of=<day>` reads the slot whose marker is the newest at or before
that day, because a tag per slot keeps tested versions past expiry and a view per slot keeps every
read behind the same rules.** Scope: dbt and code outputs, which have reader views; a connector or
platform table (tested ref `main`) has no slots and answers `as_of` with 422.

1. **Names** (`platform/k2gen/k2gen/model.py`): `ASOF_SLOTS = 8`; `slot_of(day)` = days since
   1970-01-01 mod 8; `slot_tag(i)` = `asof_<i>`; `slot_marker(i, day)` = `asof_<i>_<yyyymmdd>`, on the
   same snapshot, saying which day the slot holds; the slot view `<reader relation>__asof_<i>`, beside
   the reader view (a table name holds no `__`, so it is never a table's). Eight slots hold the
   publish day and the seven before it.
2. **The views and rules, compiled.** k2gen emits each slot view's SQL (the reader view's, over
   `asof_<i>` in place of `audited`, the same guard) under a new `slots` key of
   `compiled/trino/views.json`, apart from `views` so every existing reader of that list is unchanged.
   Each slot view gets a copy of every rule its reader view gets, placed right after it, so Trino's
   first matching rule gives it the same policy. The access coverage rule asks no row of its own for a
   slot view: its main view's rows cover it.
3. **The publish.** The wrapper's one compare-and-set commit per warehouse also sets `asof_<i>` and
   `asof_<i>_<D>` on the tested snapshot and removes the slot's older marker, asserting each where it
   found it, so `audited`, the slot and its marker move together or not at all. The day's slot view is
   narrowed and widened with the main view on a column change (ADR-061 part 5); the other seven are not
   touched. A rollback and a reconcile move no slot.
4. **REST `as_of`.** A UTC day from today minus 7 to yesterday; k2-api reads the base's refs as
   `svc.api` (the one base metadata it may read), takes the newest marker at or before the day, refuses
   one dated before today minus 8, and reads the slot view **as the caller**. The page gains `asOf:
   {requested, published}` and the cursor is pinned to the slot. Anything else is 422
   `as_of_unavailable`.
5. **A slot's life.** A slot whose marker is older than today minus 8 is stale: each product's
   `maintain` drops its view through the catalog and then its tags, in one asserted commit, and the
   run records' hourly maintain does the same for every product, so a paused product's slots age too.
   Its snapshot then expires by the table's retention.
6. **Deploy and drift.** Deploy creates each slot view whose tag exists; the drift check holds each
   slot view to its generated SQL and owner, each slot tag to an `audited` run record, each marker to its
   slot, and calls any other `asof_` ref drift. A slot whose tag is absent (a base rebuilt from nothing
   by a full refresh or a restore) is PENDING and fails closed at its guard.

---

## Rationale

- **Tags outlive retention.** Iceberg never expires a tagged snapshot, and `maintain` fails a run if
  any ref vanishes in expiry, so a slot holds its day whatever the table's retention, with no retention
  floor raised for it.
- **One view per slot keeps one enforcement point.** A past day is read exactly as today is: a definer
  view, its policies rules on its name, the caller's own identity. SQL readers get past days too, by
  querying the slot view.
- **One commit, no window.** The slot moves in the publish's own compare-and-set commit, so a day's
  answer never shows a build that failed its tests, and a failed build moves no slot.
- **Eight, by date.** Slot by epoch day keeps the arithmetic stateless; eight covers the seven days
  plan 007 names plus the publish day.

---

## Alternatives Considered

| Option | Why not |
|--------|---------|
| `FOR VERSION AS OF` on the reader view | Trino 484 refuses a version by id or timestamp on a view and ignores a string one (h1.09, h1.10); the access suite holds the refusal |
| k2-api reads the base at an older audited snapshot as `svc.api` | Bypasses the caller's policies and makes k2-api decide what was tested; ADR-061 waited on exactly this |
| Grant readers the base for time travel | Readers would reach `main`, untested rows included (ADR-061's invoker-view finding) |
| Keep `as_of` refused (ADR-061's state) | Plan 007's REST completion asks for it, and the owner chose day granularity (D1) |
| Hold past days by a longer retention, no tags | Retention keeps snapshots, not which of them were tested on which day; a failed build's `main` would be as old as a tested one |

---

## Consequences

**Easier:** a reader, by SQL or REST, reads the tested version of any of the last seven days under
its own policy; a cursor walk with `as_of` reads one slot throughout.

**Harder:** each output has eight more views and eight more copies of each of its rules in the
compiled rules file, and each publish commit carries three more ref updates. Day granularity only: a
product published several times a day keeps that day's last tested version. A day with no publish
leaves its slot on an older day's marker, so `as_of` answers with the newest earlier day and says so
in `asOf.published`.

**Committed to:** the names above (k2-api, whose image holds no k2gen, computes them itself), the
`slots` key of `views.json`, and the marker as the only evidence of a slot's day.

**Risks:** a base recreated by a full refresh or a restore holds no slot of the old table, so `as_of`
answers 422 for those days until each is published again; that is the guard failing closed, not a
wrong answer. A marker older than eight days may stand where a later publish was overwritten, so it
is never read.

**What is not yet verified:** a REST `as_of` on the live stack's own rows: `make api-verify LIVE=1`
skips every data row there, as the live access suite does, so its cursor walk and `as_of` checks are
SKIP lines on live (and its check that every served path was asked fails on the data route); the
throwaway run passes them, and `make demo`'s moment (b) reads the canary by REST live without
`as_of`. The slots' age-out by
`maintain` on the live stack, which first happens for a marker of 2026-11-30, the first publish day under
rc.2, on 2026-12-09 (UTC).

**Revisit when:** a reader needs finer than a day or more than seven days; Trino accepts a version on
a view in a pinned release; or the compiled rules file's size slows Trino's 5 s reload measurably.

---

## References

- Plan [`007-rest-complete-and-demo-tag.md`](../plans/2026-11-26-unified-product-platform/007-rest-complete-and-demo-tag.md),
  "REST complete"; the [build breakdown](../research/2026-11-29-phases-006-007-build-breakdown.md), D1,
  contradiction 8, the defaults' "Day slots".
- Frozen interfaces: [`phase-001-interfaces.md`](../development/phase-001-interfaces.md), "The day
  slots, data side" (with "A slot's life" and "The access suite's slots") and "REST complete".
- Code: `platform/k2gen/k2gen/model.py` and `emit/lake.py`, `emit/trino_rules.py`,
  `docker/dbt-runner/k2_dbt.py` (`tag_change`, `publish`), `docker/lake/maintain.py`,
  `scripts/verify/catalog_drift.py`, `scripts/deploy.py` (the views steps), `services/k2-api/k2api/app.py`.
- Chapter [26](../architecture/26-metadata-usage-and-lineage.md), "Past days".
