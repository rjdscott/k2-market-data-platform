# Lab 6. Point-in-time joins

**Goal.** Read how `candles-eur` values a daily candle in euros from three domains: the candle
itself, the security master's instrument as it was at the candle's end, and the newest ECB rate
published by then. See why each of those joins is "as of" a time, which of two times it is, and
how the contract declares the join so that k2gen checks it and the catalog page shows it.

**You will learn**

- the two times a history row carries, **valid time** and **known time**, and the question each
  answers;
- three ways a plain join to a history goes wrong: too many rows, a number from the future, and a
  missing row;
- what `k2_as_of(fact_time, target_alias, mode)` renders, and why it is a predicate over an alias
  rather than a relation;
- why known time needs an end that no table stores, and how `k2_known_to` computes it;
- how a daily fixing with no `valid_from` is read as a history;
- every boundary, from the unit tests, worked by hand;
- how a relationship declares its point in time, what k2gen checks, and what it does not;
- what the product does when the ECB input is paused.

Labs 4 and 5 are assumed: lab 5 built the half-open span `[valid_from, valid_to)`, and lab 4, step 3,
used it in `silver_trade`'s join to `venue_symbol`. This lab is that join made a macro, and a second
kind of time.

## The files

| File | What it is |
|---|---|
| `dbt/macros/k2_as_of.sql` | the two macros, `k2_as_of` and `k2_known_to`; the header is the contract |
| `dbt/tests/k2_as_of/models/` | two small models over invented histories, `instrument_as_of.sql` and `rate_as_of.sql`, and `_models.yml` with their unit tests, one per boundary |
| `contracts/market-analytics/candles-eur/models/ohlcv_1d_eur.sql` | the model: an incremental table, one row per daily candle |
| `contracts/market-analytics/candles-eur/ohlcv_1d_eur.odcs.yaml` | its contract, with two `relationships` |
| `contracts/market-analytics/candles-eur/product.odps.yaml` | the four input ports, from three domains |
| `contracts/market-analytics/candles-eur/unit_tests.yml` | four unit tests; every code, price and rate invented (`AAA`, `i-aaa`), `EUR` the one real code |
| `contracts/fx-reference/fx-crosses/models/fx_rates_daily.sql` | a join that is right as a plain join, for contrast |

## Steps

### 1. Two clocks on one row

A type-2 row (lab 5) says over which span a version was true: `[valid_from, valid_to)`. That is
**valid time**, the time in the world the row describes. The platform also learns each version at
some moment, and keeps it: the security master's `recorded_at` is the fetch that stated the version
(lab 5, step 4). That is **known time**, ADR-056 part 8's *knowledge time*: "the row knowable then",
where valid time is "the row that applied when the fact happened".

The unit test `rate_as_of_valid_and_known_differ` (in `dbt/tests/k2_as_of/models/_models.yml`) has
an invented currency, `XTS`, fixed on 9 and 10 March 2026, each published at 15:00 UTC (16:00
Frankfurt time in winter). `rate_as_of.sql` reads it as a history:

| rate_id | valid_from | valid_to | recorded_at |
|---|---|---|---|
| 1 | 2026-03-09 00:00:00 UTC | 2026-03-10 00:00:00 UTC | 2026-03-09 15:00:00 UTC |
| 2 | 2026-03-10 00:00:00 UTC | 9999-12-31 23:59:59 UTC | 2026-03-10 15:00:00 UTC |

(Worked from the test's rows and the model's mapping, not output.) Take a candle that ends at
10:00 UTC on 10 March. By valid time its rate is 2: the fixing *for* that day. By known time it is 1:
at 10:00 the platform had not yet seen rate 2, which appears five hours later. The test expects
exactly that: `{candle_id: 1, valid_rate_id: 2, known_rate_id: 1}`.

Both answers are right; they answer different questions. Valid time asks "what was true for that
moment", the question of a report written after the fact. Known time asks "what could a reader have
used at that moment", the question of anything that must not use a number published later: a
valuation at the close, a backtest. A candle valued with rate 2 uses a number from its own future.
That is **look-ahead**, and it never raises an error: the row looks fine, and a strategy tested on
such rows trades on tomorrow's newspaper.

### 2. Why a plain join is wrong

Here are three joins someone might write for "the candle's rate". Each runs, and each is wrong on the
rows above (pseudo-SQL, not in the repository):

1. `on r.currency = c.currency`. Every fixing of the currency matches, so each candle comes back once
   per fixing day: a **fan-out**, with no error, and every sum over the result multiplied. A type-2
   table does the same: `on i.instrument_id = c.instrument_id` returns one row per version.
2. `on r.currency = c.currency and r.rate_date = date(c.window_end)`. One row now, but for the 10:00
   candle it is the day's rate, published at 15:00: look-ahead. For a daily candle it is worse:
   `window_end` is the next midnight, so `date(window_end)` is the *next* day, whose rate is published
   that afternoon, hours after the candle closed.
3. `on ... r.rate_date = date(c.window_start)`. Right on a weekday, and nothing on a Saturday or a
   Sunday: the ECB fixes only on TARGET days (the days the euro payment system is open, the calendars
   product's purpose), so the weekend has no row. An inner join drops the weekend's candles; a left
   join leaves them unpriced.

What every case needs is one predicate that, for one time, matches exactly one version of the key:
`valid_from <= t and t < valid_to` for valid time, `recorded_at <= t and t < known_to` for known time.
The second gives the Sunday candle Friday's fixing, the newest one known, as step 7 shows.

### 3. `k2_as_of`: a predicate, not a relation

Open `dbt/macros/k2_as_of.sql`. After checking its arguments, `k2_as_of` renders one of two lines:

```sql
  {%- if mode == 'valid' -%}
    ({{ target_alias }}.valid_from <= {{ fact_time }} and {{ fact_time }} < {{ target_alias }}.valid_to)
  {%- else -%}
    ({{ target_alias }}.recorded_at <= {{ fact_time }} and {{ fact_time }} < {{ target_alias }}.known_to)
  {%- endif -%}
```

Both are half-open, as lab 5's spans are: the start is included and the end is not, so an instant
falls in exactly one version, and the header's sentence "a fact exactly on valid_from picks the new
version" follows.

Notice what the macro does not take: a table. It renders a predicate "over an alias the model has
already bound: the model reads the history with k2_input and aliases it, so the history is pinned at
its tested snapshot and this macro reads no relation of its own". A macro that named the table
itself would be a second way to read another product, one the wrapper does not pin (lab 1, and
the lint `sql.foreign-read`, refuse any way but `k2_input`). So the model writes the join and the
macro writes only the condition:

```sql
  left join {{ k2_input('security_master', 'instrument') }} as i
    on i.venue = r.venue and i.instrument_id = r.instrument_id
    and {{ k2_as_of('r.window_end', 'i', 'valid') }}
```

The arguments are checked twice. At compile, `fact_time` must be a column (`r.window_end`), `mode`
must be `'valid'` or `'known'`, and anything else is a compiler error: "compute any other time as a
column of a CTE first". In `k2gen check`, the lint `sql.as-of` (`platform/k2gen/k2gen/checks/sql.py`)
also refuses an alias the model binds nowhere, and one bound straight to a `k2_input` whose contract
has no `valid_from` and `valid_to` (mode valid), or bound straight to any `k2_input` at all (mode
known, step 4 says why).

Compile it and look, as lab 4 did, with `--selector candles_eur` (no Trino; the first lines are lab
4's):

```bash
make dbt-dev K2_DBT_DEV=$PWD/build/lab
printf '%s\n' "{% macro is_incremental() %}{{ return(var('lab_incremental', false)) }}{% endmacro %}" \
  > build/lab/compiled/dbt/macros/lab_is_incremental.sql
export K2_TRINO_HOST=127.0.0.1 K2_TRINO_INTERNAL_PORT=18089 DBT_ENV_SECRET_K2_TRINO_PASSWORD=nothing-listens K2_TRINO_CA=/dev/null
L=$PWD/build/lab
uv run --project dbt --locked -q dbt --no-use-colors compile --project-dir $L/compiled/dbt --profiles-dir dbt \
  --target-path $L/target-false --log-path $L/logs --no-partial-parse --selector candles_eur \
  --vars '{"lab_incremental": false}'
M=$L/target-false/compiled/k2/models/market_analytics/candles_eur
grep -n '"instrument" as i\|valid_from <=\|as known_to\|recorded_at <=' $M/candles_eur__ohlcv_1d_eur.sql
```

On 2026-11-29 that printed:

```text
78:  left join "reference_data"."security_master__base"."instrument" as i
80:    and (i.valid_from <= r.window_end and r.window_end < i.valid_to)
98:  select rates.*, coalesce(lead(recorded_at) over (partition by currency order by recorded_at, valid_from), timestamp '9999-12-31 23:59:59 UTC') as known_to
118:    on k.currency = q.quote_currency and (k.recorded_at <= q.window_end and q.window_end < k.known_to)
```

and dbt's log, `$L/logs/dbt.log`, holds `Found 22 models, 4 seeds, 1 operation, 205 data tests, 14
sources, 522 macros, 47 unit tests`, the counts of the whole tree on that day. The macro is gone:
what reaches Trino is the plain predicate. The relation is the unpinned base name, since no wrapper
set `k2_inputs` here; at build the wrapper's pin adds `FOR VERSION AS OF BIGINT '<id>'` (lab 1).

### 4. Known time needs an end

A history row stores where its valid span ends (`valid_to`) but not where its known span ends. It
cannot: a version stops being the newest one known when the *next* version of the same key is
recorded, a fact about another row. `k2_known_to(keys)`, the second macro of the file, computes it
with lab 5's window:

```sql
  coalesce(lead(recorded_at) over (partition by {{ keys | join(', ') }} order by recorded_at, valid_from), timestamp '9999-12-31 23:59:59 UTC')
```

`lead(recorded_at)` within a key is the next version's `recorded_at`; the newest has none, and the
far-future sentinel closes it, never null (lab 5, step 2, why a null end matches nothing). The
`order by` breaks a tie: "Two versions recorded the same instant are ordered by valid_from, so the
earlier one's interval is empty and the later one is known."

A window has to be computed before the join reads it, so it lives in a CTE, and the `k2_as_of`
alias names that CTE. In `ohlcv_1d_eur.sql`:

```sql
known as (
  select rates.*, {{ k2_known_to(['currency']) }} as known_to
  from rates
),
```

That is why the lint refuses mode known on an alias bound straight to a `k2_input`: no contract
has a `known_to` column. The header's last guard: "An alias without known_to fails the build at
Trino, never a fan-out: the predicate holds for at most one version per key."

Three other forms were considered and rejected when the signature was frozen
([`phase-001-interfaces.md`](../phase-001-interfaces.md), "Point in time"). The first, `recorded_at
<= fact_time` with a newest-per-key window after the join, is case 1 of step 2 waiting to happen: a
model that forgets the window "fans out into duplicate rows with no error". The other two are a
correlated `NOT EXISTS`, which reads the history twice, and a stored `known_to` in every history
contract, a schema change of each for what one window computes.

### 5. A daily fixing read as a history

The ECB's gold table, `gold_eur_rates_daily`, has no `valid_from`. It holds one row per TARGET day and
currency, with the rate and `rate_available_at`, when it was published. The model maps it to the
columns the macros read:

```sql
rates as (
  select
    g.currency,
    g.rate_date,
    g.rate,
    with_timezone(cast(g.rate_date as timestamp(6)), 'UTC') as valid_from,
    coalesce(
      g.rate_available_at,
      at_timezone(with_timezone(cast(g.rate_date as timestamp(6)) + interval '16' hour, 'Europe/Berlin'), 'UTC')
    ) as recorded_at
  from {{ k2_input('ecb_fx_rates', 'gold_eur_rates_daily') }} as g
),
```

- `valid_from` is the start of `rate_date` in UTC. Only known time is read on the rates, so here it
  serves as `k2_known_to`'s tie-break.
- `recorded_at` is `rate_available_at`: 16:00 Frankfurt time on `rate_date`, the hour the ECB usually
  publishes, which the ECB product derives from the date, not the time the platform landed the file.
  A row the ECB product stopped carrying (its rate null, the
  last fixing more than five TARGET days old) has none, so it is recorded at the hour that day's
  fixing would have been published, 16:00 Frankfurt time, a named time zone, never an offset
  ([reviewing-dbt-work.md](../reviewing-dbt-work.md)). From then on the newest known row of the
  currency says "no rate", and the candle is `rate_missing` instead of resting on its last carried
  rate for good. Known time records a retraction as it records a fixing.
- `valid_to` is not mapped: "mode known reads recorded_at and k2_known_to's window".

The header names the pattern, `dbt/tests/k2_as_of/models/rate_as_of.sql`, which maps `valid_to` as
well, since it tests both modes.

### 6. The model, join by join

Read `ohlcv_1d_eur.sql` from the top. `candles` and `recent` read the daily candles (step 9 comes
back to `recent`'s filter). Then `quoted` finds each candle's instrument and its quote asset:

```sql
    case when a.kind = 'fiat' then a.asset_code end as quote_currency
  from recent as r
  left join {{ k2_input('security_master', 'instrument') }} as i
    on i.venue = r.venue and i.instrument_id = r.instrument_id
    and {{ k2_as_of('r.window_end', 'i', 'valid') }}
  left join {{ k2_input('security_master', 'asset') }} as a on a.asset_code = i.quote_asset
```

The instrument is joined by **valid** time: the version that held at `window_end`. Known time would
lose old candles: the security master's first version opens at 1970-01-01 although it was fetched
much later (lab 5, step 4), and the boundary test of step 7 shows a fact before the first fetch is
"known to nobody yet". The asset table keeps no history (no `valid_from`), so its join is a plain
equality: one row per code holds at every time. The security master says whether a quote asset is
fiat; a fiat code is an ISO 4217 currency. A stablecoin or crypto quote gets no currency.

`valued` then finds the rate, by **known** time, so that "nothing published later is looked ahead
to":

```sql
    case when q.quote_currency = 'EUR' then cast(1 as decimal(20, 10)) else k.rate end as eur_rate
  from quoted as q
  left join known as k
    on k.currency = q.quote_currency and {{ k2_as_of('q.window_end', 'k', 'known') }}
    and k.rate_date > cast(q.window_start as date) - interval '7' day  -- six days old at most
```

The last line bounds the rate's age: the newest fixing known is used only while its day is less than
seven before the candle's, so rates that stop arriving without a pause leave the later candles
`rate_missing` instead of on the last fixing for good (over Easter, the longest TARGET closure, a
Monday candle takes Thursday's fixing, four days before). The euro is its own currency at rate 1,
with no fixing (`rate_date` stays null). The final select
divides each price by `eur_rate`, and sets `rate_missing` to `eur_rate is null`.

Every join is a `left join`, as in lab 4: a candle is never dropped, it is `rate_missing`. The
product file's limitation says why that is the honest answer for a stablecoin: its row is
`rate_missing` "rather than priced as if a stablecoin were a dollar".

The division has a trap of its own, which the header's "Decimal typing" paragraph measured: Trino
types an uncast `decimal(38,18) / decimal(20,10)` as `decimal(38,8)`, rounding every quotient to 8
digits without a word. Each price is cast to `decimal(28,18)` first, and the first unit test's
`i-aaa` row expects 18 exact digits, so a narrower scale fails it.

Compare `contracts/fx-reference/fx-crosses/models/fx_rates_daily.sql`, which joins the same ECB
table to itself with a plain equality, `on q.rate_date = b.rate_date and q.currency <> b.currency`.
That is right: both sides are fixings of one day, and neither is a history read at a time.

### 7. The boundaries, by hand

`instrument_as_of_each_boundary` gives `AAA-BBB` two versions: version 1 from 1970 (first fetched
2026-02-01 08:00) and version 2 from 2026-03-01 12:00, recorded then. Five of its ten facts, with
the test's expectations:

| fact_time | valid | known | why |
|---|---|---|---|
| 2026-03-01 12:00:00.000000 | 2 | 2 | exactly on `valid_from`: the new version |
| 2026-03-01 11:59:59.999999 | 1 | 1 | the instant before: the old one |
| 2026-01-15 00:00:00 | 1 | null | before the first fetch: the 1970 version, known to nobody yet |
| 9999-12-31 23:59:58.999999 | 2 | 2 | the open row up to its end |
| 9999-12-31 23:59:59 | null | null | the end itself is outside it: half-open |

The other five cover the open row inside its span, the 1970 start itself, and a second key whose
two versions were both recorded after they became valid, at the same instant: step 4's tie.

Now work one row of `candles-eur`'s `ohlcv_1d_eur_joins_each_history_at_its_boundary` yourself.
The instrument `i-aaa` quotes in `AAA` until 2026-01-06 00:00, then in `BBB`. Take the candle of
5 January: `window_end` is 2026-01-06 00:00.

1. Instrument, valid time: version 2 starts exactly at `window_end`, so `valid_from <= window_end`
   holds and the candle takes it. The quote is `BBB`.
2. Rates of `BBB`, known time: 5 January's rate 4, recorded at 2026-01-06 00:00; 6 January's rate
   8, recorded at 15:00. So the first's `known_to` is 15:00, and `[00:00, 15:00)` holds
   `window_end`: rate 4. A rate recorded exactly at the fact's time is known.
3. The close, 12, over 4 is 3.

The test's row for it expects `quote_asset: BBB`, `rate_date: "2026-01-05"`, `eur_rate: 4` and
`close_eur: 3`. In the same test the Sunday candle of 4 January takes Friday's (2 January) rate,
the newest known: step 2's case 3, answered.

### 8. Declaring the join, and what k2gen checks

The model joins; the contract declares. `instrument_id` in `ohlcv_1d_eur.odcs.yaml`:

```yaml
        relationships:
          - type: foreignKey
            to: reference-data/security-master/instrument.odcs.yaml#/schema/instrument/properties/instrument_id
            customProperties:
              - {property: asOf, value: valid}
              - {property: asOfColumn, value: window_end}
```

`k2gen check` holds every relationship to these rules (`platform/k2gen/k2gen/checks/docs.py`), each
with a failing fixture in `platform/k2gen/tests/fixtures/v2/bad/docs/cases.yaml`:

| Rule | Code when broken |
|---|---|
| the target product is in the document set | `docs.reference-unresolved` |
| it is not retired | `docs.relationship-retired` |
| its table and column exist | `docs.relationship-column-unknown` |
| both columns have one physical type | `docs.relationship-type-mismatch` |
| the target table is a declared input port of this product | `docs.foreign-key-not-read` |
| a target with `valid_from` states `asOf` (`valid` or `known`) and `asOfColumn` | `docs.relationship-as-of-missing` |
| `asOfColumn` is a `timestamp(6) with time zone` of this table | `docs.relationship-as-of-column` |
| a target without history states neither | `docs.relationship-as-of-unexpected` |

So `quote_asset`'s relationship to `asset` states no `asOf`, and may not. `make test-k2gen` (no
stack) makes each fixture fail with its code.

Read the input-port rule twice. The key's test is compiled into the product's own dbt tests as
`k2_input_relationships`, which reads the target "through k2_input at its tested snapshot, as the
build does": a target that is not an input port is a table the build never pins. Read what that test
checks, too: dbt's relationships test, that each key exists in the target, in any version. The
point in time is the model's `k2_as_of`, and no check compares the model's `mode` with the
contract's `asOf`. That comparison is the reviewer's.

The declaration is what the catalog shows. The compiled catalog document carries it in `joinKeys`,
and the product's page has a "Joinable to" section. From a trial release compiled on 2026-11-29
(`bash scripts/verify/ci-validate.sh <dir>`, then `k2site.py --no-facts`, as
`scripts/verify/catalog-site.sh` does), the page read, tags stripped:

```text
Table instrument of reference-data.security-master, read as reference_data.security_master.instrument: join on ohlcv_1d_eur.instrument_id = instrument.instrument_id, as of window_end in valid time: the version whose valid_from is at or before window_end and whose valid_to is after it.
Table asset of reference-data.security-master, read as reference_data.security_master.asset: join on ohlcv_1d_eur.quote_asset = asset.asset_code.
```

The ECB join is not on it: no column declares a relationship to the rates table, whose key is a day
and a currency.

### 9. When the rates are paused

All four input ports are `required: false`, and only the ECB port reads as empty when absent:

```yaml
      - property: whenAbsent
        # I-4: ohlcv_1d_eur is incremental, so zero rates rewrite the last seven days rate_missing
        # (a euro quote still valued) and keep the rest; the run records the input with a null
        # snapshot and the product shows partial. The first build with the rates back values every
        # row of a currency left rate_missing, however far the seven days have moved since.
        value: empty
```

While `ecb-fx-rates` is paused, `k2_input` renders zero rows of its columns, so every non-euro
candle the build touches is `rate_missing`. Which candles does it touch? `recent`'s filter, on an
incremental run, joins the candles to the table as the last build left it (`{{ this }}`, alias `t`):

```sql
  where r.window_start > (
      select min(n.newest) from (
        select max(window_start) as newest from candles
        union all
        select max(window_start) from {{ this }}
      ) as n
    ) - interval '7' day
    or t.venue is null  -- (2) not held
    or (t.rate_missing and t.quote_currency is not null)  -- (3)
```

Seven days, counted back from the older of the candles' newest day and the table's, so builds that
did not run widen the days rather than skip some; every candle the table does not hold; and every
row it holds `rate_missing` with a currency. The last is what brings a paused input back: a row
the pause left `rate_missing` is read again on every build until a rate values it, however far the
seven days have moved. The unit test `ohlcv_1d_eur_rewrites_seven_days_and_absent_rates_are_missing`
holds the pause: both newest days are 12 January, so 6 to 12 January are rewritten, 5 January's
valued `AAA` row is not in what the run hands the merge, the euro quote is still valued, `AAA` is
`rate_missing`, and an `AAA` row held `rate_missing` before the window is read again and stays so.
`ohlcv_1d_eur_values_held_rate_missing_rows_and_counts_back_from_the_older_newest_day` holds the
return: with the rate back, an `AAA` row a paused build left `rate_missing`, long out of the window,
is valued, and the seven days count back from the table's newest row, 12 January, not the
candles', 20 January. While the input is paused, the run record lists it with a null snapshot,
which `k2runs.state` reads as `partial: fx-reference.ecb-fx-rates.gold_eur_rates_daily`
(chapter 23, "State"). The other three ports say `whenAbsent: fail`: paused, each is read at its
last audited snapshot, and never audited, the build does not run, since "zero rows of them would
leave nothing to value" (the product file).

### 10. Run it

The unit tests need Trino, which a throwaway lake gives (Docker, minutes; run at a merge point):

```bash
make test-dbt SELECTOR=candles_eur
```

It builds `candles_eur` and every product its inputs name, transitively, each with its tests.
`python3 scripts/dbt_order.py <release> candles_eur`, which the script calls, printed this order on
2026-11-29 for a trial release of the tree: `currency_master kraken_instruments calendars
security_master ecb_fx_rates kraken_trades canonical_trades candles candles_eur`: the four input
ports come from three domains, and through them the build reaches nine products in four. Each
product prints a row per test, as lab 4, step 6, showed; in candles_eur's, look for the four unit
tests of steps 6, 7 and 9 reading `pass` with no failing row. Then, on the same lake, the script
runs `dbt/tests/k2_as_of/`'s unit tests, step 7's boundaries, and prints `ok k2_as_of unit: <n>
unit test(s) passed on Trino as dbt_<selector>, ...`. Its last line is `dbt-test: PASS`, as a run at
`6764e53` printed on a throwaway lake on 2026-11-29.

## Exercise

On paper, with the rows of `ohlcv_1d_eur_joins_each_history_at_its_boundary`:

1. Add a candle of `i-aaa` for 6 January (`window_end` 2026-01-07 00:00). Which instrument version,
   which rate, and which `close_eur` for a close of 16?
2. The ECB input is paused for ten days, then comes back. Which candles are `rate_missing` after the
   first build with the rates back, and what makes the rest right again?
3. Someone changes the instrument's join to `k2_as_of('r.window_end', 'i', 'known')`. What does
   `k2gen check` say, and, once a CTE with `known_to` fixes that, which candles lose their quote?

## Why it works

Every history is half-open and closed by a far-future date, so one predicate picks one version for
one time. The macro renders only that predicate, over a relation the model read through `k2_input`,
so the history is always the tested one. Valid time answers "what held then", known time "what could
have been known then", and the known span's end is computed from the next version, never stored. A
candle with no rate is kept and marked rather than dropped or guessed, and the contract states each
join's time so k2gen can check it and a reader can see it.

## Check yourself

1. A rate is recorded at exactly a candle's `window_end`. Is it known to that candle? Which character
   of `k2_as_of`'s known predicate decides it?
2. Why can `k2_as_of` not take the history's table as an argument, as `k2_input` does?
3. `docs.relationship-as-of-missing` passed and the model uses the other mode. Which check fails?
   Who catches it?
