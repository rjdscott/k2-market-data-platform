-- What this does and why: a reader wants the rate between any two currencies, and the ECB fixes
-- each against the euro only. Every pair is therefore its two euro legs: units of the quote
-- currency per euro divided by units of the base currency per euro, from ecb-fx-rates' gold table
-- (read through k2_input, so at its tested snapshot), on every TARGET day both legs have a row.
-- The euro is a leg too, rate 1 on every day the table holds, so a pair with the euro is the
-- ECB's own rate or its inverse. A carried leg carries the cross (the ECB's terms: a carried rate
-- is stated, not passed off as a fixing); a null leg nulls it. A table rebuilt whole on every run:
-- some thirty currencies make about a thousand pairs a day.
--
-- Decimal typing: Trino types a quotient of decimal(p1,s1) by decimal(p2,s2) with scale
-- max(s1, s2) while p1 + s2 + max(0, s2 - s1) fits in 38 digits, and cuts the scale past that.
-- Both legs are decimal(20,10), so the quote leg is cast to decimal(28,18) first: 28 + 10 is 38,
-- and the quotient is decimal(38,18), the contract's type, its last digit rounded half up.
-- Measured on Trino 484 (2026-11-29, a throwaway lake): typeof(decimal(28,18) / decimal(20,10))
-- is decimal(38,18), and 2 / 1.2345678901 is 1.620000014610780132; a decimal(38,18) dividend
-- instead gives decimal(38,8). Uncast, the scale would be the legs' ten digits, which leave a
-- cross of two far-apart currencies few significant ones. The gold contract holds a rate to ten
-- integer digits, which the cast keeps.
{{ config(materialized='table') }}
with gold as (
  select g.rate_date, g.currency, g.rate, g.is_carried, g.carried_days, g.rate_available_at
  from {{ k2_input('ecb_fx_rates', 'gold_eur_rates_daily') }} as g
),

legs as (
  select rate_date, currency, rate, is_carried, carried_days, rate_available_at
  from gold
  union all
  -- the euro's own leg, known as soon as the other leg is
  select distinct
    rate_date,
    'EUR',
    cast(1 as decimal(20, 10)),
    false,
    0,
    cast(null as timestamp(6) with time zone)
  from gold
),

pairs as (
  select
    b.rate_date,
    b.currency as base_currency,
    q.currency as quote_currency,
    cast(cast(q.rate as decimal(28, 18)) / b.rate as decimal(38, 18)) as rate,
    b.is_carried or q.is_carried as either_carried,
    greatest(b.carried_days, q.carried_days) as carried_days,
    -- the later leg's; a euro leg has none, so coalesce takes the other's
    coalesce(greatest(b.rate_available_at, q.rate_available_at), b.rate_available_at, q.rate_available_at) as available_at
  from legs as b
  join legs as q on q.rate_date = b.rate_date and q.currency <> b.currency
)

select
  rate_date,
  base_currency,
  quote_currency,
  rate,
  rate is not null and either_carried as is_carried,
  cast(carried_days as integer) as carried_days,
  case when rate is not null then available_at end as rate_available_at
from pairs
