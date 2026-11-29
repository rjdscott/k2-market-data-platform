# Audit: phase 005, the enriched product, 2026-11-29

**Verdict:** not yet, for the tag `v3.0.0-alpha.7`. Both HIGH findings of the two adversarial reviews are
fixed on the branch before any release carries them: A-H1 (a delay moved to a column merely derived from
the input's passed `k2gen check`) in `991467b`, B-H1 (`candles-eur` never healed a row an absent ECB input
left `rate_missing` once it left the seven days) in `6764e53`, both merged at `35ded27`. The exit clauses
that need no stack are proven at `35ded27` by this audit's own runs (`make test-k2gen`, the plan's
one-liner over the compiled catalog document); the rest are proven on throwaway lakes, but by runs made
before `991467b` was merged.
What is unproven, plainly: **CI is red at the pull request's head** (`233691c`): the required job `Docker
build (airflow)` fails because `docker/airflow/tests/test_factory.py` still lists the release's DAGs
without `candles_eur` and `fx_crosses` (E1, this audit's own), nothing on the branch fixes it, and the
fixed head `35ded27` is not pushed, so it has no CI run at all. `make spine-e2e` and `make test-dbt
SELECTOR=candles` (which runs the new `window_end_never_earlier_than_last_trade_at` test on Trino) have
not been recorded after the fixes; no release of phase 005 has been deployed, so nothing of it has run on
the live stack; the access rows for the two products are denials decided by the catalog rule (A-M1, the
owner's to answer).
Before the tag: E1 fixed and CI green at a pushed head, `make spine-e2e` after the merge, the owner's
answer on A-M1, a release candidate deployed with the first runs of both DAGs and the plan's `curl`, then
W3-16's `FULL=1 make spine-e2e`.

| | |
|---|---|
| **Commit** | `35ded27`, the head of `phase/005-enriched-product` (local; `origin` holds `233691c`, the head of pull request #260, open). 31 commits past `origin/main` at `22bba29`, which is `v3.0.0-alpha.6` (`git log --oneline origin/main..35ded27`) |
| **Live** | No release of this branch: `git merge-base --is-ancestor b88c82e v3.0.0-alpha.6` exits 1, as for every commit of `origin/main..35ded27`. Three phase 005 steps merged with phase 004 and are in `v3.0.0-alpha.6`: `k2_as_of` and `k2_known_to` (W3-1, `5666063`), the relationship checks and the enriched exit fixture (W3-2, `fa68954`), `make test-dbt SELECTOR=` (W3-4) |
| **Scope** | Plan `005-the-enriched-product.md`: its Exit clause by clause and every Verification line. The branch: `candles-eur`, `fx-crosses`, the policy checks (W3-3), "Joinable to" (W3-8), the run-path claims 19 to 22, `pause-input.sh ecb-fx-rates`, lab 6, chapter 25. The two reviews' findings by id, and what fixed each; the branch's CI |
| **Out of scope** | Re-reviewing what the two reviews found sound: the compiled rules (no members in the new groups, builders reading exactly their input bases), the catalog and site escaping, CI's workflow (pinned actions, read-only permissions), the scripts' confinement to throwaway labels and networks, no compose or image change, the deploy path. The reviews read `origin/main...233691c`, so the three steps already in `v3.0.0-alpha.6` are checked here only as far as an exit clause needs them. Open rows of earlier audits |
| **Method** | No container started and no `docker` command run; the live stack, its checkout, `.env`, `~/k2-secrets` and `~/k2-releases` untouched. Read at `35ded27`: the plan, the build breakdown's rows W3-1 to W3-16 (`docs/research/2026-11-28-phases-004-005-build-breakdown.md`), `platform/k2gen/k2gen/checks/access.py`, `checks/docs.py`, `checks/sql.py`, `emit/alerts.py`, `model.py`'s `never_earlier_proof`, the two products' documents and models, `scripts/verify/run-path.sh`, `scripts/chaos/pause-input.sh`, `scripts/dbt-test.sh`, the compiled goldens. `git show 991467b`, `git show 6764e53`, `git show 233691c:<path>` for each reviewed line; `gh run view 46207778094` and its failed job's log for CI. The reviews: two independent adversarial reviews of `origin/main...233691c` on 2026-11-29 (UTC, about 00:40 to 01:00), ids A (access, identity, secrets, deploy, CI) and B (data correctness). File lines of A and B findings are at `233691c`, of E findings at `35ded27`. Results this audit did not run are the orchestrator's runs on throwaway lakes, named as such; where none is recorded, the line says pending |
| **Severities** | As the 2026-11-27 and 2026-11-29 audits: CRITICAL (the README's BLOCKER): a false claim about access, safety or data loss, or a defect that loses data. HIGH: a defect an operator would meet in normal operation, a false claim an operator would act on, a required gate that fails. MED: a defect with a stated or recoverable consequence, a check weaker than its text. LOW: stated limits, cosmetics |
| **Findings** | 0 CRITICAL · 3 HIGH · 4 MED · 9 LOW (16); 8 resolved, 8 open: E1, A-M1 (the owner's), A-L1, A-L2, A-L3 (a stated replacement), A-L4, B-L1, E3 |

---

## Plan 005's Exit, clause by clause

| Clause | Proven by | Where | Status |
|---|---|---|---|
| `candles_eur` builds on fixtures with its unit tests | `make test-dbt SELECTOR=candles_eur` PASS on 2026-11-29 after `6764e53`, before `991467b` was merged (the orchestrator's run; no line of it kept in the tree): `candles_eur` and the eight products its inputs reach, each with its tests, then `dbt/tests/k2_as_of/`'s unit tests, without which the script prints no PASS (`scripts/dbt-test.sh:251-262`) | throwaway | proven before `991467b`; after it, `make test-dbt SELECTOR=candles` with candles 1.0.2's compiled test: pending |
| a fixture with a weaker output policy than its input fails `k2gen check` | `test_the_enriched_fixture_delayed_10_minutes_over_candles_20_fails` (`platform/k2gen/tests/test_checks_access.py:424`), `test_candles_delayed_on_window_start_is_refused` (`:463`), the bad cases `access.inherit-delay` and `access.inherit-row-scope` (`tests/fixtures/v2/bad/access/cases.yaml:119-217`); `make test-k2gen` in this audit's worktree at `35ded27`: `1556 passed, 4 skipped in 74.97s` | unit | proven |
| and so does a reference to a retired product | `docs.relationship-retired` (`tests/fixtures/v2/bad/docs/cases.yaml:170`), the same run | unit | proven |
| a fact exactly on `valid_from` picks the new version | `instrument_as_of_each_boundary`, row `fact_id: 1` (`dbt/tests/k2_as_of/models/_models.yml:51`, `:89`), on Trino in every `make test-dbt` since `b88c82e` | throwaway | proven by the `make test-dbt SELECTOR=candles_eur` PASS above |
| pausing `ecb-fx-rates` gives `rate_missing` rows and a `partial` badge | `bash scripts/chaos/pause-input.sh ecb-fx-rates <release dir>`, claims 7 and 8: `pause-input: 8 PASS, 0 FAIL in 676 s` (2026-11-29, recorded in `docs/architecture/25-joins-across-domains.md:266`); `run-path.sh` claims 21 and 22: `run-path: 22 PASS, 0 FAIL in 1594 s` (the orchestrator's run on `step/eur-window`, not kept in the tree). The badge is `k2runs.state`, which the page prints (`platform/catalog-site/test_k2site.py:254-257`) | throwaway | proven before `991467b` |
| the product's catalog document lists inputs from three domains | the plan's one-liner over `platform/k2gen/tests/golden/catalog/repository/compiled/catalog/products/market-analytics.candles-eur.json`, which `make test-k2gen` holds equal to the compile of `contracts/`, run by this audit at `35ded27`: `['fx-reference', 'market-analytics', 'reference-data']` | unit | proven offline; the live `curl`: not yet run |
| tag `v3.0.0-alpha.7` | | | not cut |

## The Verification block, line by line

| Line | Status |
|---|---|
| 66 `make test-dbt SELECTOR=candles_eur` | PASS, throwaway, 2026-11-29, after `6764e53` and before the merge of `991467b` (the orchestrator's run). At `35ded27`: pending |
| 67 `make test-k2gen` | this audit, at `35ded27`, no container: `1556 passed, 4 skipped in 74.97s` |
| 68 `pause-input.sh ecb-fx-rates` | `pause-input: 8 PASS, 0 FAIL in 676 s`, throwaway, 2026-11-29, on `step/eur-window` (chapter 25:266). An earlier run, before claim 8 existed, printed `7 PASS` (merge `233691c`'s message) |
| 69-70 `docker exec k2-trino trino --execute ...` as a `full_reader` | not run. As written it cannot run (Trino serves HTTPS with password logins only, ADR-060, as plan 004's line 121 in the 2026-11-29 audit), and no principal holds `full_reader` on `candles-eur` (`contracts/market-analytics/candles-eur/grants.yaml`: `grants: []`, the owner's ruling on Kraken-derived products), so there is no reader to run it as; W3-9's `full_reader` read row is not written for the same reason |
| 71 `make access-verify` (`delayed_reader`) | A-L3: cannot be met with no holder. The stated replacement, as phase 004's (owner's decision of 2026-11-28): the compiled filter in the rules golden, `("window_end" < current_timestamp - INTERVAL '20' MINUTE)` for `candles_eur__delayed_reader` (`platform/k2gen/tests/golden/trino_rules/repository/compiled/trino/rules.json`), and the canary's `p.canary-delayed` rows of the same shape on `event_ts`, run in every live `make release-verify` |
| 72-73 `curl -s 127.0.0.1:8095/v1/products/market-analytics/candles-eur ...` | not yet run: no release carrying phase 005 is deployed. Offline, the same one-liner over the compiled document printed the expected list (Exit, above) |
| 74 `make parity-fx` | not applicable: option (b) only, and the owner chose option (a) (the breakdown's "FX content at 3.0" row; chapter 25:277-278) |
| 75 `make test` | not run here (containers). Run here with no container: `make test-k2gen` (line 67) and `make test-python` (this file's gates). CI at the pull request's head `233691c` (run `46207778094`, 2026-11-29 00:43 UTC): every job success but `Docker build (airflow)`, failure (E1). At `35ded27`: not pushed, no CI run |
| 76 `make check-docs` | this file's gates, below |
| 79 the `curl` prints `['fx-reference', 'market-analytics', 'reference-data']` | as lines 72-73 |

`make spine-e2e` at the merge points (`CLAUDE.md`): on the branch before the fixes, a fast run of
2026-11-29 printed `PASS run 1375s  run-path: 21 PASS, 0 FAIL in 1374 s` and `spine-e2e: PASS in 3613 s`
(`docs/development/spine-e2e.md:72-73`). After the merges of `6764e53` and `991467b` (`35ded27`): pending.

---

## Findings

A and B: the two reviews of `origin/main...233691c`. E: found by this audit. Lines are at the reviewed
commit, `233691c`, for A and B, and at `35ded27` for E.

| # | Severity | File | Claim | Reality | Fix | Resolved in |
|---|---|---|---|---|---|---|
| A-H1 | HIGH | `platform/k2gen/k2gen/checks/access.py:470-485` (`_carrier`) | "a `delay` column never earlier than the input's" (plan 005, Scope, Checks) | a carrier held whenever the input's delay column was anywhere in the output column's lineage: candles' `window_start` derives from `trade_ts` as truly as `window_end`, so moving `ohlcv_1d`'s `delayed_reader` delay to `window_start` passed, and a delayed reader would see a day's candle holding trades seconds old. The row scope rule had the same root. No exposure: no principal holds `delayed_reader` on any product but the access canary | a delay or a row scope holds on the input's column passed through (one `transformSourceObjects` entry of its own name, followed through the product's own tables, no `transformLogic` or `transformDescription`); a delay also on a column declaring `neverEarlierThan: {input, latest}` on a dbt table, which `model.never_earlier_proof` compiles into a `k2_quality` test (column at or after `latest` on every row, default severity, so it fails the build before publish). Candles' four tables declare it on `window_end` through `last_trade_at` (candles 1.0.2); `candles-eur`'s `window_end` passes candles' through. Failing fixtures for both rules; `test_candles_delayed_on_window_start_is_refused` | `991467b` (merge `35ded27`); `make test-k2gen` `1556 passed, 4 skipped` (this audit); the compiled test on Trino, `make test-dbt SELECTOR=candles`: pending |
| B-H1 | HIGH | `contracts/market-analytics/candles-eur/models/ohlcv_1d_eur.sql:43-45` (`recent`) | "A later build with the rates back rewrites them" (the ECB port's `whenAbsent` comment) | an incremental build rewrote only the seven days to the candles' newest: rows a build wrote `rate_missing` while the ECB input was paused or never audited stayed so once they slid out of those days; the same after a first build, or `make rebuild`, while ECB was absent | `recent` also reads every candle the table does not hold and every row it holds `rate_missing` whose quote is a currency, so the first build with a rate values them however old; the unit test `ohlcv_1d_eur_values_held_rate_missing_rows_and_counts_back_from_the_older_newest_day`; `run-path.sh` claim 22, `pause-input.sh` claim 8 | `6764e53` (merge `e5b362f`); `make test-dbt SELECTOR=candles_eur` PASS, `run-path: 22 PASS, 0 FAIL in 1594 s`, `pause-input: 8 PASS, 0 FAIL in 676 s` (2026-11-29, throwaway) |
| E1 | HIGH | `docker/airflow/tests/test_factory.py:137-138` | (the pull request's required checks pass) | the test lists the repository's compiled DAGs as ten; the compiled `dags.json` has twelve, `candles_eur` and `fx_crosses` added (`platform/k2gen/tests/golden/pipeline/repository/compiled/airflow/dags.json`). CI at `233691c`: `FAIL: test_one_dag_per_entry_with_the_entry_tasks_schedule_and_limits`, `AssertionError: Lists differ`, job `Docker build (airflow)`, a required check on `main`, so #260 cannot merge. No commit of `origin/main..35ded27` touches `docker/airflow/` | the two DAG ids in the expected list, or the list read from the compiled `dags.json` | **open** |
| A-M1 | MED | `tests/access/expectations.yaml:186-189` | `candles-eur` and `fx-crosses` "are denied to p.canary-full, views and bases" (`666597a`) | `p.canary-full` holds a role on the access canary alone, so its groups have no catalog rule for `market_analytics` or `fx_reference` (rules golden, `catalogs`): the four denials are decided by the catalog rule, never by the tables' own rules, and would pass with those rules loosened | rows by principals with catalog access: `p.analyst-a` (an `ecb-fx-rates` reader) denied on `fx_reference.fx_crosses.fx_rates_daily` and its `__base`; `dbt_candles` denied on `market_analytics.candles_eur.ohlcv_1d_eur` and its `__base`; `dbt_candles_eur` denied on `market_analytics.canonical_trades__base.trades` and `reference_data.currency_master__base.currency`, and one ok row on an input base. The owner reviews every row of the file; asked 2026-11-29 | **open**, the owner's |
| B-M1 | MED | `contracts/market-analytics/candles-eur/models/ohlcv_1d_eur.sql:102` (`valued`) | the rate is the newest fixing known at `window_end` | a fixing of any age valued every later candle: rates that stopped arriving without a pause priced candles on the last fixing for good | the rate is taken only while its `rate_date` is less than seven days before the candle's day (over Easter, the longest TARGET closure, an Easter Monday candle takes Thursday's fixing, four days before); unit test 2 | `6764e53` |
| B-M2 | MED | `ohlcv_1d_eur.sql:45` | the build rewrites the newest day and the six before it | the days counted back from the candles' newest alone: builds that failed, or candles that arrived late, left days between the table's newest row and the window never written | the window counts back from the older of the candles' newest day and this table's | `6764e53` |
| B-M3 | MED | `scripts/verify/run-path.sh:81-99` (claims 20 and 21) | the claims prove the seven-day window | no claim held a valued row older than the window or a build with the rates back, so a window that rewrote every row, or none, passed | claim 21's fixture has dollar candles valued eight and more days before the newest, which a window regression leaves `rate_missing`; claim 22 resumes the rates; `pause-input.sh` the same as claims 7 and 8 | `6764e53` |
| A-L1 | LOW | `platform/k2gen/k2gen/checks/access.py:399` (`_lineage`), `:512` | a column computed from a masked one is masked or refused (`access.inherit-mask`) | `transformSourceObjects: []` reads as derived from nothing, an empty set rather than None, so `inherit-mask` and `inherit-undeclared` both pass it whatever the model computes; `[]` is legitimate for a constant (`contracts/market-analytics/canonical-trades/trades.odcs.yaml:28`, `venue`) | (hardening) an empty lineage proven constant, or allowed only where the model's column is a literal | **open** |
| A-L2 | LOW | `platform/k2gen/k2gen/checks/docs.py:342` | the owner grants nothing on a Kraken-derived product until Kraken's terms are ruled on | nothing enforces it: `docs.terms-missing` skips a grantee of the owning team that is not a partner, so an in-team grant on `candles` or `candles-eur` passes every check | (hardening) a check of the owner's ruling, or the ruling recorded where `docs.terms-missing` reads it | **open** |
| A-L3 | LOW | plan 005 line 71 | `make access-verify` proves the `delayed_reader` filter | no principal holds `delayed_reader` on `candles-eur`, so no row can exercise it | the stated replacement (Verification line 71): the rules golden's compiled filter and the canary's rows of the same shape, as phase 004's A7 | **open**: a stated replacement until a grant |
| A-L4 | LOW | `platform/k2gen/k2gen/emit/alerts.py:136`; `docs/runbooks/airflow-scheduling.md:206` | "No alert covers a DAG that never runs" (the runbook) | `ProductStale_<dag>` has an `absent_over_time` leg over its stale window (`for: 2m`, severity by layer: `critical` for `candles_eur` in the compiled rules), so it fires for a DAG a release adds, created paused, from the deploy until its first success; the runbook says the opposite | the runbook's section 3 names the alert; the rc deploy's real alert output recorded with it | **open**: the live output is the orchestrator's to record at the rc deploy |
| B-L1 | LOW | `contracts/market-analytics/candles-eur/ohlcv_1d_eur.odcs.yaml:34-39`; `platform/k2gen/k2gen/checks/sql.py:625` (`_as_of`); `ohlcv_1d_eur.sql:63` | the contract states each join's point in time and k2gen checks it | nothing compares the model's `k2_as_of` mode and fact time with the relationship's `asOf` and `asOfColumn` (`_as_of` checks the macro's arguments and alias only; stated in chapter 25, "What is not checked"); the rate join's point in time is declared nowhere a check reads (no relationship into the ECB table); the declared key is `instrument_id` alone while the model joins on `(venue, instrument_id)`, the instrument's key with `valid_from` | (hardening) the mode checked against `asOf`, a composite key declared | **open** |
| B-L2 | LOW | `ohlcv_1d_eur.sql` header (the rates' mapping) | a rate is "known" from its `rate_available_at` | unstated that `rate_available_at` is a convention the ECB product derives from `rate_date` (16:00 Frankfurt time), not when the platform landed the file, so a late landing values candles as an on-time one would have | said in the model header, the product's `purpose`, chapter 25 ("A daily fixing read as a history") | `6764e53` |
| B-L3 | LOW | `ohlcv_1d_eur.sql` header; `docs/architecture/25-joins-across-domains.md`, "Known limits" | (two stale statements) | the header said a price of ten integer digits or more fails the cast to `decimal(28,18)`, which holds ten; chapter 25 said `pause-input.sh ecb-fx-rates` was not built, after `b145566` built it | eleven integer digits; the chaos line's command and its recorded result | `6764e53` (the result line updated in `7f94779`) |
| E2 | LOW | `docs/architecture/25-joins-across-domains.md:190-191`; `docs/development/phase-001-interfaces.md:807`; `platform/k2gen/INTERFACES.md` | chapter 25: a delay "on a column declared to derive from the input's"; the interface note: "the `access.inherit-*` rules are unchanged" | A-H1's fix changed both rules, and added a schema property (`neverEarlierThan`, `k2-v2.schema.json#/$defs/columnProperty`) and two `model.py` names (`NEVER_EARLIER`, `never_earlier_proof`) that `INTERFACES.md`, whose rule is that such a change goes through the orchestrator to every dependent step, did not record | chapter 25 states the rule as `checks/access.py` holds it; a dated note appended to the interface note's 2026-11-29 section; `INTERFACES.md` records the addition | the commit that adds this file |
| E3 | LOW | `scripts/chaos/README.md:174` | `pause-input.sh`: "phase 005 adds `ecb-fx-rates`", with `kraken-trades`' result alone | the ECB case is built (`b145566`, claims 7 and 8 since `6764e53`) and its recorded result is in chapter 25:266 only | the row gains the ECB case, what it proves and `pause-input: 8 PASS, 0 FAIL in 676 s` | **open** |

---

## Decided, not findings

- The wrapper does not refuse `--full-refresh`, or a first build, while an optional input is absent:
  healing (B-H1's fix) values the rows the first build with a rate reads, and a refusal would block the
  rebuild that recovers a lost table for as long as the input stays paused (`6764e53`'s message;
  chapter 25, "An absent input").
- `k2runs.state` does not compare an input's lag with its `maxLagMinutes`, so an ECB input that is late
  but not paused leaves `candles-eur` `complete` (`platform/runs/k2runs.py:192`, its `ponytail:` note;
  chapter 25, "Known limits"); the to-release plan's freshness work.
- The FX content is plan 005's option (a), capability only (the owner's decision recorded in the
  breakdown's "FX content at 3.0" row): no returns, volatility, reporting-currency bars or stablecoin
  basis, and no `make parity-fx`.

## Live

Nothing of phase 005 has run on the live stack. Not yet run there, each the orchestrator's to append
below with its real output: a release candidate of `v3.0.0-alpha.7` deployed and verified; the first
runs of `candles_eur` (daily, 00:40 UTC) and `fx_crosses` (weekdays, 15:50 UTC); the plan's `curl` of
the catalog document; the `ProductStale_<dag>` alerts of the two new DAGs between the deploy and their
first success (A-L4).

## Open items

- **E1**: CI red at the pull request's head on a required check; the fixed head `35ded27` not pushed.
- **A-M1**: the four denial rows wait for the owner's review of the proposed rows.
- **A-L3**: no grant on `candles-eur` or `fx-crosses` (Kraken's terms, sections 8 and 9, not yet ruled
  on; the ECB's terms not recorded on `fx-crosses`); the compiled filter and the canary's rows stand in.
- **The proofs after the fixes**: `make spine-e2e` and `make test-dbt SELECTOR=candles` (the compiled
  never-earlier test on Trino) at or after `35ded27`. The runs of `run-path.sh` (22 claims) and
  `pause-input.sh ecb-fx-rates` (8 claims) predate `991467b`'s merge, and no PASS line of the 22-claim
  run is kept in the tree.
- **Hardening, open**: A-L1, A-L2, B-L1 and E3.
- **Unmeasured**: both products' run times, so neither has a timeout (chapter 25, "Known limits").

## This file's own gates

Run on this file's branch, `step/audit-005`, with no container (Docker hidden from `PATH`, so gates (c)
and (c2), the Prometheus rules this change does not touch, print their skip note): `bash
scripts/check-docs.sh`, gates (a), (b), (d), (d2), (e), (f), (h), (i) and (j) PASS, (g) WARN only on
Mermaid lines that predate this change, exit 0; `make test-python`, `1517 passed, 7 skipped in
196.39s`; `make test-k2gen` again after the documents changed, `1556 passed, 4 skipped in 73.73s`.

## Resolutions

Appended after the audit; the findings above stand as written.

- E1 (the airflow factory test's DAG list): resolved in `3a532ae`; CI on the pushed head is its proof.
- E3 (the chaos README's ECB row): resolved in `db810cd`.
- Pending lines of the tables above, run at `35ded27` on throwaway lakes, 2026-11-29: `make test-dbt SELECTOR=candles`
  printed `dbt-test: PASS`, exit 0 (candles 1.0.2 with the compiled never-earlier test, A-H1); then `make spine-e2e`:
  `PASS run 1765s  run-path: 22 PASS, 0 FAIL in 1762 s`, `spine-e2e: PASS in 3926 s (fast rehearsal; FULL=1 before a tag)`.
