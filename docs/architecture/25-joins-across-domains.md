# 25. Joins across domains

> **You will learn** how a product joins tables other domains own and stays correct: the contract
> declares each key, k2gen checks the key resolves to an input the build reads, every join to a
> history states the time it is as of, and the enriched product is never less restricted than its
> inputs. Then the two phase 005 products built that way, `candles-eur` and `fx-crosses`, what a
> reader sees of them, and what happens when an input is paused.
> **Read this if** you will write a product that reads another domain's reference data, or read one.
> **Before this** chapter 18 (domains and contracts), chapter 22 (roles and policies) and chapter 23
> (the candles and the security master). [Lab 6](../development/dbt-labs/lab-6-point-in-time-joins.md)
> walks the same SQL line by line.

The decision is [ADR-056](../adr/ADR-056-unified-data-product-platform.md) part 8, "Conformed
reference products and point-in-time joins": a contract declares its keys as ODCS relationships, a
check fails on an unresolved reference, an enriched product is never less restricted than its
inputs, and a join to history states its point in time, with
[ADR-030](../adr/ADR-030-scd2-security-master.md)'s half-open intervals. The plan is
[005](../plans/2026-11-26-unified-product-platform/005-the-enriched-product.md); the frozen
interfaces are [`phase-001-interfaces.md`](../development/phase-001-interfaces.md)'s sections
"Point in time" and "Relationships and inheritance", both of 2026-11-28.

## The two products

```mermaid
flowchart TB
  subgraph MA["market-analytics"]
    C["candles<br/>ohlcv_1d"]
    CE["candles-eur<br/>ohlcv_1d_eur"]
  end
  subgraph RD["reference-data"]
    I["security-master<br/>instrument, type-2"]
    A["security-master<br/>asset"]
    CM["currency-master<br/>currency"]
  end
  subgraph FX["fx-reference"]
    G["ecb-fx-rates<br/>gold_eur_rates_daily"]
    X["fx-crosses<br/>fx_rates_daily"]
  end
  C -->|"optional"| CE
  I -->|"optional; valid time at window_end"| CE
  A -->|"optional; kind fiat or not"| CE
  G -->|"optional, read empty when absent;<br/>known time at window_end"| CE
  CM -->|"asset's kind"| A
  G -->|"required"| X
```

*Reading guide.* Each box is one table of a product; each solid arrow into `candles-eur` and
`fx-crosses` is an input port, read through `k2_input` at the input's tested snapshot. The arrow from
the currency master is the security master's own input, shown because it is where "fiat" comes from.

| Product | Domain | Inputs | Schedule | Table and key | Model |
|---|---|---|---|---|---|
| `candles-eur` | `market-analytics` | `candles.ohlcv_1d`, `security-master.instrument` and `.asset`, `ecb-fx-rates.gold_eur_rates_daily`, all `required: false` | daily, 00:40 UTC | `ohlcv_1d_eur`, `(venue, instrument_id, window_start)`, partitioned by `year(window_start)` | incremental: each build rewrites seven days, every candle not yet held and every `rate_missing` row of a currency |
| `fx-crosses` | `fx-reference` | `ecb-fx-rates.gold_eur_rates_daily`, `required: true` | weekdays, 15:50 UTC | `fx_rates_daily`, `(rate_date, base_currency, quote_currency)` | a table rebuilt whole |

The schedules are the product files' `cron`, each with its reason beside it: `candles-eur` runs once
the previous day's candle has had eight candles runs past its end and its fixing is published;
`fx-crosses` twenty minutes after the ECB product's run. Both are dbt products, built by a
`dbt-runner` one-shot as their own builder and publisher logins (`dbt_<fence>`, `pub_<fence>`), as
every dbt product is (chapter 23, "Where each engine and key acts").

`candles-eur` does not read the currency master. The security master's `asset` model does: a code is
`fiat` "when the currency master ... lists the code as a circulating currency"
(`contracts/reference-data/security-master/models/asset.sql`), and `candles-eur` takes a fiat code as
an ISO 4217 currency. `fx-crosses` joins the ECB table to itself: both legs are fixings of one day,
neither is a history, so a plain equality on `rate_date` is right there.

## How a candle is valued

```mermaid
flowchart TB
  C["a daily candle of candles.ohlcv_1d"] --> I["its instrument: the version valid at window_end"]
  I --> K{"quote asset's kind<br/>in security-master.asset"}
  K -->|"stablecoin or crypto"| M["rate_missing"]
  K -->|"fiat"| E{"the euro?"}
  E -->|"yes"| ONE["eur_rate 1"]
  E -->|"no"| R{"newest rate of the currency<br/>known at window_end"}
  R -->|"none, or a rate no longer carried"| M
  R -->|"found"| V["each price divided by eur_rate"]
  ONE --> V
```

In `contracts/market-analytics/candles-eur/models/ohlcv_1d_eur.sql`, in its CTEs' order:

1. **`recent`** reads the candles. On an incremental build, three sets, each against the rows this
   table already holds: those whose `window_start` is after the newest one minus seven days, the
   newest being the older of the candles' newest day and this table's, so failed builds or late
   candles widen the days rather than skip some; every candle the table does not hold, however
   old; and every row it holds `rate_missing` whose quote is a currency, which a rate that has
   since arrived values (the header's `ponytail:` note gives the cost: a row no rate can value
   yet is merged unchanged on every build).
2. **`quoted`** left-joins the instrument by valid time, `k2_as_of('r.window_end', 'i', 'valid')`,
   then the asset on its code; `quote_currency` is the asset code when its kind is `fiat`, else null.
3. **`rates`** and **`known`** read the ECB table as a history (below) and compute each row's
   `known_to` with `k2_known_to(['currency'])`.
4. **`valued`** left-joins the rate by known time, `k2_as_of('q.window_end', 'k', 'known')`, and only
   while its `rate_date` is less than seven days before the candle's day: over the longest TARGET
   closure, Easter, a Monday candle takes Thursday's fixing, four days before, so a week is margin,
   and rates that stop arriving without a pause leave later candles `rate_missing` rather than on
   the last fixing for good. The euro is its own currency at rate 1, with no fixing.
5. The final select divides each price by `eur_rate`, each price first cast to `decimal(28,18)` so
   the quotient is `decimal(38,18)` and not rounded to 8 digits (the header measured both on Trino
   484), and `rate_missing` is `eur_rate is null`.

Every join is a left join: a candle is never dropped, and one with no euro value says so. A
stablecoin quote is `rate_missing` "rather than priced as if a stablecoin were a dollar" (the
product's `limitations`).

## Point in time

A history row has two times. **Valid time** is the span the version was true, `[valid_from,
valid_to)`. **Known time** is the span it was the newest version the platform had recorded,
`[recorded_at, known_to)`. ADR-056 calls them the row "that applied when the fact happened" and the
row "knowable then". The macro `k2_as_of(fact_time, target_alias, mode)` in
[`dbt/macros/k2_as_of.sql`](../../dbt/macros/k2_as_of.sql) renders one join predicate per mode, over
an alias the model has already bound to a `k2_input` read, so it reads no relation and the history
stays the tested snapshot:

| Mode | Renders | Answers | On `candles-eur` |
|---|---|---|---|
| `valid` | `(<alias>.valid_from <= <t> and <t> < <alias>.valid_to)` | the version that held at `t`, as the history now states it | the instrument: a candle older than the first listing fetch still finds the 1970 version |
| `known` | `(<alias>.recorded_at <= <t> and <t> < <alias>.known_to)` | the newest version recorded by `t`, so nothing recorded later is looked ahead to | the rate: never a fixing published after the candle closed |

`known_to` is stored nowhere: `k2_known_to(keys)` computes it as the next version's `recorded_at`
within the key, or `9999-12-31 23:59:59 UTC` on the newest, in a CTE the alias then names. The two
modes give different answers when a version was recorded after it became valid. The unit test
`rate_as_of_valid_and_known_differ` holds the plan's example on an invented currency: a candle ending
at 10:00 UTC gets that day's fixing by valid time and the previous day's by known time, since the
day's is published at 15:00 UTC.

The boundaries are each a unit test in [`dbt/tests/k2_as_of/`](../../dbt/tests/k2_as_of/), on
invented rows: a fact exactly on `valid_from` takes the new version, the instant before takes the
old, a fact before the first fetch is in the 1970 version and known to nobody, the open row holds up
to `9999-12-31 23:59:59` and not at that instant, and of two versions recorded the same instant the
later `valid_from` is the one known. `make test-dbt` runs them on a throwaway Trino, after the
products it builds.

**A daily fixing read as a history.** The ECB table has no `valid_from`: one row per TARGET day and
currency, with `rate_available_at`. `candles-eur` maps it in its `rates` CTE: `valid_from` the start
of `rate_date` in UTC, `recorded_at` its `rate_available_at`, which is 16:00 Frankfurt time on
`rate_date`, the ECB's usual publication time, a convention the ECB product derives from the date.
So a rate is known from the hour the ECB usually publishes it, not from when the platform landed the
file: a build that reads a fixing landed late values the candles it rewrites as a build on time would
have. A row the ECB product stopped carrying
(its rate null, the last fixing more than five TARGET days old) has no publication time, so it is
recorded at 16:00 Frankfurt time of its day, and from then on the currency is `rate_missing` rather
than on its last carried rate for good. `valid_to` is not mapped, since only known time is read on
the rates.

## What a contract declares, and what k2gen checks

```mermaid
flowchart TB
  D["ohlcv_1d_eur.odcs.yaml<br/>relationships: to, asOf, asOfColumn"]
  D --> CK["k2gen check<br/>docs.relationship-*, access.inherit-*"]
  CK -->|"a finding: no release"| STOP["refused"]
  CK --> T["compiled dbt test<br/>k2_input_relationships"]
  CK --> J["catalog document<br/>joinKeys"]
  J --> P["the product's page<br/>Joinable to"]
```

A key into another product's table is a column's ODCS `relationships` entry, its target in the form
`<domain>/<product>/<table>.odcs.yaml#/schema/<table>/properties/<column>`. `candles-eur` declares
two: `instrument_id` into the security master's `instrument`, as of `window_end` in valid time, and
`quote_asset` into its `asset`, with no time. The rules, in
`platform/k2gen/k2gen/checks/docs.py`, each with a failing fixture in
`platform/k2gen/tests/fixtures/v2/bad/docs/cases.yaml`:

| Rule | Code when broken |
|---|---|
| the target product is in the document set, and not retired | `docs.reference-unresolved`, `docs.relationship-retired` |
| its table and column exist, with the referring column's physical type | `docs.relationship-column-unknown`, `docs.relationship-type-mismatch` |
| the target table is a declared input port of the referring product | `docs.foreign-key-not-read` |
| a target with `valid_from` states `asOf` (`valid` or `known`) and `asOfColumn` | `docs.relationship-as-of-missing` |
| `asOfColumn` is a `timestamp(6) with time zone` of the referring table, `valid_from`'s type | `docs.relationship-as-of-column` |
| a target without history states neither | `docs.relationship-as-of-unexpected` |

The input-port rule is the owner's decision of 2026-11-28: the key's test is compiled into the
product's own dbt tests as `k2_input_relationships`, which reads the target through `k2_input` at
its tested snapshot, as the build does, and the inheritance rules below run over input ports.

**Never less restricted than its inputs.** `platform/k2gen/k2gen/checks/access.py` holds every role an
output offers to a policy at least as strict as each input's: a role the input offers, or one it is
declared `within` in `contracts/access/roles.yaml` (`access.inherit-role`); a delay at least as long,
on a column never earlier than the input's delay column (`access.inherit-delay`); every column derived
from a masked one masked (`access.inherit-mask`); a row scope a subset, on the input's scope column
passed through (`access.inherit-row-scope`); and where a policy needs a derivation the documents do not
declare, a finding rather than a guess (`access.inherit-undeclared`). A registered transform, code
k2gen does not read, is held to every input port of its product.

Derived is not enough for a delay or a row scope: a candle's `window_start` derives from `trade_ts` as
truly as its `window_end`, and a delay on `window_start` would show a day's candle while its trades are
seconds old. So either rule holds on a column that passes the input's through (one
`transformSourceObjects` entry, of its own name, nothing saying it is transformed), and a delay also on
a column of a dbt table that declares `neverEarlierThan: {input: <the input's column>, latest: <a
column>}`, `latest` holding each row's latest input value: k2gen compiles the declaration into a dbt
test, the column at or after `latest` on every row, which fails the build before it publishes. A row
scope has no such proof, so only a pass-through carries one. On `candles-eur`:

- `delayed_reader` sees a candle once its `window_end` is 20 minutes old, as `candles` delays it:
  `ohlcv_1d_eur.window_end` passes `candles.ohlcv_1d.window_end` through, and candles' `window_end`
  declares `neverEarlierThan` `trade_ts` through `last_trade_at` (candles 1.0.2), the test
  `window_end_never_earlier_than_last_trade_at`. A 10-minute delay fails `access.inherit-delay`
  (`test_the_enriched_fixture_delayed_10_minutes_over_candles_20_fails`), and so does candles' delay
  moved to `window_start` (`test_candles_delayed_on_window_start_is_refused`).
- `candles` masks `through_load_seq` for that role; no column of `ohlcv_1d_eur` derives from it, and
  every column declares what it derives from (`transformSourceObjects`).
- The security master's two tables and the ECB table offer `full_reader` only. `delayed_reader` is
  declared within `full_reader`, so `full_reader`'s policy on them, none, stands in. An input offering
  no role at all would block both roles (`test_the_enriched_fixture_over_an_input_offering_no_role_fails`).

**What is not checked.** The relationship test is dbt's relationships test: each key exists in the
target, in any version. The time is the model's `k2_as_of`, and nothing compares its `mode` and
`fact_time` with the contract's `asOf` and `asOfColumn`; the lint `sql.as-of` checks only the
macro's arguments and the alias it names ([lab 6](../development/dbt-labs/lab-6-point-in-time-joins.md),
step 3). A reviewer reads the two side by side. That a `neverEarlierThan`'s `latest` is each row's
latest input value is the author's claim too (for candles `max(trade_ts)`, which its unit tests hold):
the compiled test proves only the column at or after `latest`.

## What a reader sees

The compiled catalog document of `candles-eur` lists its inputs and their reader relations, and its
`joinKeys` carry each key with the target's product and, where the contract states them, `asOf`
and `asOfColumn`. From a trial release of
the branch compiled on 2026-11-29 (`bash scripts/verify/ci-validate.sh <dir>`), the plan's own
one-liner over `compiled/catalog/products/market-analytics.candles-eur.json` printed
`['fx-reference', 'market-analytics', 'reference-data']`, and the page `k2site.py --no-facts`
generated from it has a "Joinable to" section:

```text
Table instrument of reference-data.security-master, read as reference_data.security_master.instrument: join on ohlcv_1d_eur.instrument_id = instrument.instrument_id, as of window_end in valid time: the version whose valid_from is at or before window_end and whose valid_to is after it.
Table asset of reference-data.security-master, read as reference_data.security_master.asset: join on ohlcv_1d_eur.quote_asset = asset.asset_code.
```

(Tags stripped.) The ECB rates are not listed: no column declares a key into them, whose key is a day
and a currency; the product's `usage` says how to join them.

On the live stack, after release candidate `v3.0.0-alpha.7-rc.1` was deployed on 2026-11-29, the same
one-liner over k2-api's answer, `curl -s 127.0.0.1:8095/v1/products/market-analytics/candles-eur`
(HTTP 200), printed the same list, and the served page `/catalog/market-analytics/candles-eur/index.html`
has the "Joinable to" section.

Only `fx-crosses` has a reader outside its team. `candles-eur` is derived from Kraken's trades, whose
terms of reuse are not recorded, and k2gen refuses a grant outside the owning team until they are, on
the product and every product upstream of it (`docs.terms-missing`), and the owner has ruled that no
Kraken-derived product, this one included, takes a grant for now. `fx-crosses` records the ECB's terms
since version 1.0.1 (released with phase 006's data-path batch, live from
`v3.0.0-alpha.8-rc.2-904066994831` on 2026-11-30): free reuse with the source cited and any
modification stated, its modification (every rate a quotient of two ECB rates, rounded) stated in its
`terms` and its limitations. `p.analyst-a`, a reader of the ECB input, holds `full_reader` on it, every
row and column through the reader view and through k2-api, and is still denied its base. The access
suite says so (`tests/access/expectations.yaml`): `p.canary-full` is denied both products' reader views
and base tables, denials its catalog rules decide, since it holds a role on the access canary alone; so
rows by principals those rules let in hold the tables' own rules too: `dbt_candles` is denied
`candles-eur`'s, and `dbt_candles_eur` reads its input port `candles__base.ohlcv_1d` and is denied
`canonical_trades__base.trades` and `currency_master__base.currency`, its inputs' inputs. What a grant
on `candles-eur` would give is compiled already: `full_reader` every row and column, `delayed_reader`
only rows whose `window_end` is at least 20 minutes old.

## An absent input

Each of `candles-eur`'s ports is optional, and each says what an absent input means
(`whenAbsent`, interface I-4):

| Port | `whenAbsent` | Paused | Never audited |
|---|---|---|---|
| `gold_eur_rates_daily` | `empty` | read as zero rows: the seven days the build rewrites are `rate_missing`, a euro quote still valued; older rows kept | the same |
| `ohlcv_1d`, `instrument`, `asset` | `fail` | read at its last audited snapshot | no build: zero rows of them would leave nothing to value |

Either way the run record lists the input as paused or with a null snapshot, and `k2runs.state`
(`platform/runs/k2runs.py`) shows the product `partial: <contract ids>` on its catalog page. The
first build with the rates back values every row of a currency left `rate_missing`, those the seven
days have since moved past too, since `recent` reads each such row again. A first build, or
`make rebuild`, while the rates are absent leaves every currency row `rate_missing` and heals the
same way, so the wrapper refuses neither: a refusal would also block the rebuild that recovers a
lost table, for as long as the input stays paused. The unit tests
`ohlcv_1d_eur_rewrites_seven_days_and_absent_rates_are_missing` and
`ohlcv_1d_eur_values_held_rate_missing_rows_and_counts_back_from_the_older_newest_day` hold the empty
case and the healing on invented rows.
`fx-crosses` has one required port: with no audited rates it does not build (wrapper exit 4).

## Known limits

- Both products are on the live stack from release candidate `v3.0.0-alpha.7-rc.1`, deployed
  2026-11-29 at 03:27 UTC. A DAG a release adds is created paused, so each was unpaused and triggered
  by hand: both first runs succeeded, the build task 03:32:57 to 03:33:30 UTC for `fx_crosses` and
  03:33:27 to 03:33:57 UTC for `candles_eur`. Until then `ProductStale_fx_crosses` and
  `ProductStale_candles_eur` fired, critical
  ([airflow-scheduling.md](../runbooks/airflow-scheduling.md) section 3). On throwaway lakes,
  `scripts/verify/run-path.sh` claims 19 to 22 build both from the synthetic fixtures, claim 21 with
  the ECB product paused and claim 22 with it back ([spine-e2e.md](../development/spine-e2e.md));
  plan 005's chaos line
  `bash scripts/chaos/pause-input.sh ecb-fx-rates <release dir>` runs the same pause and resume on a
  lake of its own; a run of 2026-11-29 printed `pause-input: 8 PASS, 0 FAIL in 676 s`. One live run
  of each is the only measure of their run times, and neither has a timeout yet.
- A valued candle before a build's seven days keeps the instrument and rate it was built with: one
  valued on an older fixing while newer ones were late keeps it (`rate_date` names it) until
  `make rebuild` runs. A `rate_missing` row of a currency is valued by the first build with a rate
  for it, and a candle not yet held is written however old.
- The rate is a reference fixing, not a market rate at the close; a weekend's candles use Friday's.
- No check compares the model's `k2_as_of` mode with the relationship's `asOf` (above).
- `k2runs.state` does not compare an input's lag with its `maxLagMinutes`: an ECB input that is late
  but not paused leaves the product `complete` (its docstring's `ponytail:` note).
- Kraken is the only venue, as for the candles.
- The FX content of the earlier plan (returns, volatility, bars in reporting currencies, the
  stablecoin basis) is not built: the owner chose plan 005's option (a), capability only.
