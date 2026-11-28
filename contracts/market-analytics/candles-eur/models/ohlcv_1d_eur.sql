-- What this does and why: each daily candle of candles.ohlcv_1d valued in euros, across three
-- domains, every input read through k2_input at its tested snapshot. A candle finds its
-- instrument as at window_end by valid time (k2_as_of mode valid: the version that held then) and
-- its quote asset; the security master's asset table says whether that asset is fiat, and a fiat
-- code is an ISO 4217 currency. The rate is that currency's newest ECB fixing known at window_end,
-- by knowledge time (mode known), so nothing published later is looked ahead to: a Monday's
-- candle, window_end Tuesday 00:00 UTC, takes Monday's 16:00 Frankfurt fixing, and a Sunday's
-- takes Friday's. The euro is its own currency, rate 1. A stablecoin or crypto quote, or a
-- currency with no rate known, is rate_missing: no euro value is guessed.
--
-- The ECB table is a daily fixing, not a history, so it is read as one (I-6,
-- docs/development/phase-001-interfaces.md, the pattern of dbt/tests/k2_as_of/models/rate_as_of.sql):
-- valid_from the start of rate_date in UTC, recorded_at its rate_available_at. A row whose rate the
-- ECB product stopped carrying (null, more than five TARGET days old) has no rate_available_at: it
-- is recorded at the hour the day's fixing would have been published, the ECB model's own
-- convention, so from then on the currency is rate_missing rather than on its last carried rate
-- for good. valid_to is not mapped: mode known reads recorded_at and k2_known_to's window.
--
-- Incremental: a build rewrites the newest day the candles hold and the six before it, merged on
-- (venue, instrument_id, window_start), so a fixing, an instrument version or a candle that
-- changed within those days reaches this table, and the ECB rates read empty while that input is
-- paused (its port's whenAbsent empty) turn only those days rate_missing; the next build with the
-- rates back rewrites them. Older rows keep what they were built with; make rebuild recomputes all.
--
-- Decimal typing: Trino types a quotient of decimal(p1,s1) by decimal(p2,s2) with scale
-- max(s1, s2) while p1 + s2 + max(0, s2 - s1) fits in 38 digits, and cuts the scale past that.
-- The prices are decimal(38,18) and eur_rate decimal(20,10), so each price is cast to
-- decimal(28,18) first: 28 + 10 is 38, and the quotient is decimal(38,18), the contract's type,
-- its last digit rounded half up. Measured on Trino 484 (2026-11-29, a throwaway lake):
-- typeof(decimal(28,18) / decimal(20,10)) is decimal(38,18), and 12400.5 / 1.2345678901 is
-- 10044.405090590489512036; uncast, decimal(38,18) / decimal(20,10) is decimal(38,8), every
-- quotient silently rounded to 8 digits. A price of ten integer digits or more fails the cast,
-- and the build, rather than round.
{{ config(materialized='incremental') }}
with candles as (
  select c.venue, c.instrument_id, c.window_start, c.window_end, c.open, c.high, c.low, c.close
  from {{ k2_input('candles', 'ohlcv_1d') }} as c
),

recent as (
  select r.venue, r.instrument_id, r.window_start, r.window_end, r.open, r.high, r.low, r.close
  from candles as r
  {% if is_incremental() %}
  -- the newest day the candles hold and the six before it
  where r.window_start > (select max(n.window_start) from candles as n) - interval '7' day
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
