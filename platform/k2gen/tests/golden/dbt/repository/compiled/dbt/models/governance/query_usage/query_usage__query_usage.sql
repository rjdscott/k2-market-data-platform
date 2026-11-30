-- What this does and why (I-2, docs/development/phase-001-interfaces.md, "Usage"): each bronze row
-- is one completed-query event as Trino's listener wrote it, {"eventPayload": ..., "eventMetadata":
-- {}}. This model types the events created in the 90 days before the build started and unnests each
-- one's inputs WITH ORDINALITY into one row per query and input table, input_ordinal from 0; a
-- query that read no table is one row, input_ordinal 0, its input columns null (LEFT JOIN UNNEST).
--
-- A table, rebuilt each build over the window, so a row leaves 90 days after its query. A query
-- listed twice (the producer's retry) keeps its lowest (kafka_partition, kafka_offset). An event is
-- kept only with every column the contract requires: a record on the topic is anyone's on the
-- internal network (Redpanda has no ACLs), and one lacking a required field would otherwise fail
-- the build's not_null test on every build while bronze holds it. Each field is typed under try()
-- or try_cast, so a malformed value is a null here, never an error that rolls the build back.
--
-- product: every catalog of a release is `lake`, a domain's reader or build catalog, or `system`
-- (platform/k2gen/k2gen/emit/trino_etc.py), so I-2's rule (the schema less a trailing __base, each
-- _ made -, for lake and the domains' catalogs) is "any catalog but system", and a new domain needs
-- no change here. ponytail: revisit if a release ever adds a catalog of another kind.
-- columns: Trino 484 writes each input column as {"name", "type"} (QueryInputMetadata.Column); a
-- bare string is taken too, until W0-1 (scripts/verify/usage-listener.sh) prints the shape.
{{ config(materialized='table') }}
with events as (
  select
    b.kafka_partition,
    b.kafka_offset,
    try(json_parse(b.payload)) as event
  from {{ source('query_usage', 'bronze_query_event') }} as b
),

typed as (
  select
    kafka_partition,
    kafka_offset,
    -- a string, never a number taken as one: I-2's "a payload with no queryId string is not in silver"
    case when json_format(json_extract(event, '$.eventPayload.metadata.queryId')) like '"%'
      then json_extract_scalar(event, '$.eventPayload.metadata.queryId') end as query_id,
    json_extract_scalar(event, '$.eventPayload.metadata.queryState') as query_state,
    json_extract_scalar(event, '$.eventPayload.context.user') as session_user,
    json_extract_scalar(event, '$.eventPayload.context.principal') as principal,
    json_extract_scalar(event, '$.eventPayload.context.source') as source,
    try_cast(json_extract_scalar(event, '$.eventPayload.failureInfo.errorCode.code') as integer) as error_code,
    json_extract_scalar(event, '$.eventPayload.failureInfo.errorCode.name') as error_name,
    json_extract_scalar(event, '$.eventPayload.failureInfo.errorCode.type') as error_type,
    try(cast(at_timezone(from_iso8601_timestamp_nanos(json_extract_scalar(event, '$.eventPayload.createTime')), 'UTC') as timestamp(6) with time zone)) as created_at,
    try(cast(at_timezone(from_iso8601_timestamp_nanos(json_extract_scalar(event, '$.eventPayload.executionStartTime')), 'UTC') as timestamp(6) with time zone)) as started_at,
    try(cast(at_timezone(from_iso8601_timestamp_nanos(json_extract_scalar(event, '$.eventPayload.endTime')), 'UTC') as timestamp(6) with time zone)) as ended_at,
    try(cast(json_extract(event, '$.eventPayload.ioMetadata.inputs') as array(json))) as inputs
  from events
),

windowed as (
  select
    t.*,
    row_number() over (partition by t.query_id order by t.kafka_partition, t.kafka_offset) as delivery
  from typed as t
  where
    t.query_id is not null
    and t.query_state is not null
    and t.session_user is not null
    and t.ended_at is not null
    -- the 90 days before the build started: dbt's run_started_at, one instant for the whole build
    and t.created_at >= timestamp '{{ run_started_at.strftime("%Y-%m-%d %H:%M:%S.%f") }} UTC' - interval '90' day
    and t.created_at < timestamp '{{ run_started_at.strftime("%Y-%m-%d %H:%M:%S.%f") }} UTC'
)

select
  w.query_id,
  cast(coalesce(i.ordinal - 1, 0) as integer) as input_ordinal,
  w.query_state,
  w.session_user,
  w.principal,
  w.source,
  w.error_code,
  w.error_name,
  w.error_type,
  w.created_at,
  w.started_at,
  w.ended_at,
  json_extract_scalar(i.input, '$.catalogName') as catalog_name,
  json_extract_scalar(i.input, '$.schema') as schema_name,
  json_extract_scalar(i.input, '$.table') as table_name,
  transform(
    try(cast(json_extract(i.input, '$.columns') as array(json))),
    c -> coalesce(json_extract_scalar(c, '$.name'), json_extract_scalar(c, '$'))
  ) as columns,
  case
    when json_extract_scalar(i.input, '$.catalogName') <> 'system'
      then replace(regexp_replace(json_extract_scalar(i.input, '$.schema'), '__base$', ''), '_', '-')
  end as product,
  w.kafka_partition,
  w.kafka_offset
from windowed as w
left join unnest(w.inputs) with ordinality as i (input, ordinal) on true
where w.delivery = 1
