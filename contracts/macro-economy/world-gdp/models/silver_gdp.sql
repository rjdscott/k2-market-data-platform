-- What this does and why: a run lands only the pages of the World Bank's answer that changed since
-- the last fetch, so bronze holds an economy and year once per landed page that carried it, from
-- several releases. This model keeps each (economy_id, year) once, from the newest fetch that holds
-- it (fetched_at, the connector's lineage; on a tie the larger sha256, only so the choice is
-- repeatable), so a revised value replaces the one before it.
-- The value is cast to a double, not a decimal: the World Bank serves it as a JSON number written
-- from a double (2.5E+12 among them), so a double holds exactly what was published and a decimal of
-- fixed scale could round it.
-- ponytail: rebuilt whole each run, reading all of bronze, about 17,000 rows a landed release. Make
-- it incremental on fetched_at when the run time, measured by the soak, says so.
{{ config(materialized='table') }}
with ranked as (
  select
    economy_id,
    year,
    economy_iso3,
    economy_name,
    value,
    obs_status,
    last_updated,
    fetched_at,
    source_file_sha256,
    row_number() over (
      partition by economy_id, year
      order by fetched_at desc, source_file_sha256 desc
    ) as fetch_rank
  from {{ source('world_gdp', 'bronze_observations') }}
)

select
  economy_id,
  year,
  economy_iso3,
  economy_name,
  cast(value as double) as gdp_usd,
  obs_status,
  last_updated,
  fetched_at,
  source_file_sha256
from ranked
where fetch_rank = 1
