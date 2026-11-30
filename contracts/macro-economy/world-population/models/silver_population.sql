-- What this does and why: as world-gdp's silver_gdp, a run lands only the pages that changed, so
-- this model keeps each (economy_id, year) once, from the newest fetch that holds it (fetched_at;
-- on a tie the larger sha256, only so the choice is repeatable), so a revised value replaces the
-- one before it.
-- The value is read as a double, the type the World Bank serves it as, so a count written with an
-- exponent (2.5E+7) reads as well as 25000000, then cast to a whole number: a double holds every
-- whole number up to 2^53 exactly, far above any population.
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
  from {{ source('world_population', 'bronze_observations') }}
)

select
  economy_id,
  year,
  economy_iso3,
  economy_name,
  cast(cast(value as double) as bigint) as population,
  obs_status,
  last_updated,
  fetched_at,
  source_file_sha256
from ranked
where fetch_rank = 1
