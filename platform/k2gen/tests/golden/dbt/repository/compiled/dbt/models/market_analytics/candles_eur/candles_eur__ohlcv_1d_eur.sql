-- What this does and why: each daily candle of candles.ohlcv_1d valued in euros, across three
-- domains, every input read through k2_input at its tested snapshot. A candle finds its
-- instrument as at window_end by valid time (k2_as_of mode valid: the version that held then) and
-- its quote asset; the security master's asset table says whether that asset is fiat, and a fiat
-- code is an ISO 4217 currency. The rate is that currency's newest ECB fixing known at window_end,
-- by knowledge time (mode known), so nothing published later is looked ahead to: a Monday's
-- candle, window_end Tuesday 00:00 UTC, takes Monday's 16:00 Frankfurt fixing, and a Sunday's
-- takes Friday's. A fixing is used for six days at most: one whose rate_date is seven days or more
-- before the candle's day is no rate (over the longest TARGET closure, Easter, an Easter Monday
-- candle takes Thursday's fixing, four days before), so rates that stop arriving without a pause
-- value six days of candles, not every later one. The euro is its own currency, rate 1. A
-- stablecoin or crypto quote, or a currency with no rate known, is rate_missing: no euro value is
-- guessed.
--
-- The ECB table is a daily fixing, not a history, so it is read as one (I-6,
-- docs/development/phase-001-interfaces.md, the pattern of dbt/tests/k2_as_of/models/rate_as_of.sql):
-- valid_from the start of rate_date in UTC, recorded_at its rate_available_at. That is 16:00
-- Frankfurt time on rate_date, the ECB's usual publication, a convention the ECB product derives
-- from rate_date: "known" here is the hour the ECB usually publishes, not when the platform landed
-- the file, so a build that reads a fixing landed late values the candles it rewrites as a build on
-- time would have. A row whose rate the ECB product stopped carrying (null, more than five TARGET
-- days old) has no rate_available_at: it is recorded at the same hour of its day, so from then on
-- the currency is rate_missing rather than on its last carried rate for good. valid_to is not
-- mapped: mode known reads recorded_at and k2_known_to's window.
--
-- Incremental, merged on (venue, instrument_id, window_start): a build rewrites three sets of
-- candles. (1) The newest day and the six before it, counted back from the older of the candles'
-- newest day and this table's, so a fixing, an instrument version or a candle that changed within
-- those days reaches this table, and builds that failed or candles that arrived late widen the
-- days rather than skip some. (2) Every candle this table does not hold, however old: a new
-- venue's history. (3) Every row held rate_missing whose quote is a currency. While the ECB input
-- is paused or never tested (its port's whenAbsent empty) the rates read as zero rows: the
-- window's rows of a currency other than the euro turn rate_missing, and a first build or make
-- rebuild then turns every such row. The first build with a rate for them values them again,
-- however far the window has moved since, so the wrapper refuses neither while an input is absent.
-- A valued row outside the window keeps what it was built with: a candle valued on an older
-- fixing while newer ones were late keeps it (rate_date names it). make rebuild recomputes all.
-- ponytail: (3) re-reads and merges, unchanged, every currency row no rate can value yet on each
-- build (a day before the currency's first fixing, which the ECB's 90-day file puts 90 days before
-- the first file landed; a fiat code the ECB does not fix): at most one row per instrument and day.
-- Bound it to the days a fixing covers once select count(*) of this table where rate_missing and
-- quote_currency is not null passes 10000.
--
-- Decimal typing: Trino types a quotient of decimal(p1,s1) by decimal(p2,s2) with scale
-- max(s1, s2) while p1 + s2 + max(0, s2 - s1) fits in 38 digits, and cuts the scale past that.
-- The prices are decimal(38,18) and eur_rate decimal(20,10), so each price is cast to
-- decimal(28,18) first: 28 + 10 is 38, and the quotient is decimal(38,18), the contract's type,
-- its last digit rounded half up. Measured on Trino 484 (2026-11-29, a throwaway lake):
-- typeof(decimal(28,18) / decimal(20,10)) is decimal(38,18), and 12400.5 / 1.2345678901 is
-- 10044.405090590489512036; uncast, decimal(38,18) / decimal(20,10) is decimal(38,8), every
-- quotient silently rounded to 8 digits. decimal(28,18) holds ten integer digits, so a price of
-- eleven or more fails the cast, and the build, rather than round.
{{ config(materialized='incremental') }}
with candles as (
  select c.venue, c.instrument_id, c.window_start, c.window_end, c.open, c.high, c.low, c.close
  from {{ k2_input('candles', 'ohlcv_1d') }} as c
),

recent as (
  select r.venue, r.instrument_id, r.window_start, r.window_end, r.open, r.high, r.low, r.close
  from candles as r
  {% if is_incremental() %}
  left join {{ this }} as t
    on t.venue = r.venue and t.instrument_id = r.instrument_id and t.window_start = r.window_start
  -- (1) the seven days to the older newest day (min skips this table's null max while it is empty)
  where r.window_start > (
      select min(n.newest) from (
        select max(window_start) as newest from candles
        union all
        select max(window_start) from {{ this }}
      ) as n
    ) - interval '7' day
    or t.venue is null  -- (2) not held
    or (t.rate_missing and t.quote_currency is not null)  -- (3)
  {% endif %}
),

quoted as (
  select
    r.venue,
    r.instrument_id,
    r.window_start,
    r.window_end,
    r.open,
    r.high,
    r.low,
    r.close,
    i.quote_asset,
    case when a.kind = 'fiat' then a.asset_code end as quote_currency
  from recent as r
  left join {{ k2_input('security_master', 'instrument') }} as i
    on i.venue = r.venue and i.instrument_id = r.instrument_id
    and {{ k2_as_of('r.window_end', 'i', 'valid') }}
  left join {{ k2_input('security_master', 'asset') }} as a on a.asset_code = i.quote_asset
),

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

known as (
  select rates.*, {{ k2_known_to(['currency']) }} as known_to
  from rates
),

valued as (
  select
    q.venue,
    q.instrument_id,
    q.window_start,
    q.window_end,
    q.open,
    q.high,
    q.low,
    q.close,
    q.quote_asset,
    q.quote_currency,
    case when k.rate is not null then k.rate_date end as rate_date,
    case when q.quote_currency = 'EUR' then cast(1 as decimal(20, 10)) else k.rate end as eur_rate
  from quoted as q
  left join known as k
    on k.currency = q.quote_currency and {{ k2_as_of('q.window_end', 'k', 'known') }}
    and k.rate_date > cast(q.window_start as date) - interval '7' day  -- six days old at most
)

select
  venue,
  instrument_id,
  window_start,
  window_end,
  quote_asset,
  quote_currency,
  rate_date,
  eur_rate,
  cast(cast(open as decimal(28, 18)) / eur_rate as decimal(38, 18)) as open_eur,
  cast(cast(high as decimal(28, 18)) / eur_rate as decimal(38, 18)) as high_eur,
  cast(cast(low as decimal(28, 18)) / eur_rate as decimal(38, 18)) as low_eur,
  cast(cast(close as decimal(28, 18)) / eur_rate as decimal(38, 18)) as close_eur,
  eur_rate is null as rate_missing
from valued
