-- What this does and why (I-4, docs/development/phase-001-interfaces.md, "Lineage"): each bronze
-- row is one record of k2.governance.openlineage, which anything on the internal network can post
-- (Redpanda has no ACLs, its HTTP proxy no login), and bronze's audit holds no more than a JSON
-- object (I-3). So this model keeps an event only when it is one of the platform's own:
--   - the vendored 2-0-2 RunEvent's required shape (contracts/schema/openlineage-2-0-2.json, as
--     tests/test_openlineage_schema.py holds it): eventTime an RFC 3339 date-time with an offset on
--     a real day; producer and schemaURL strings; run.runId a UUID; job.namespace and job.name
--     strings; inputs and outputs, when present, arrays of datasets with a namespace and a name;
--     every facet (run, job, a dataset's, input and output facets) with _producer and _schemaURL.
--     ponytail: uri formats and a facet's _deleted type unchecked, as that test leaves uri; no
--     producer of the platform's sends _deleted;
--   - an eventType of the spec's (optional in the schema, a key column here);
--   - job namespace k2; a producer of the two pinned ones (docker/airflow/Dockerfile's
--     apache-airflow-providers-openlineage 2.20.1, dbt/pyproject.toml's openlineage-dbt 1.55.0: a
--     bump of either moves its string here in the same change, or run_event keeps none of its
--     events and unlisted_events_zero warns);
--   - a job name of the run path's shape: a DAG (<dag_id>), a task (<dag_id>.<task id> of the
--     factory's), a build (<dag_id>.build.dbt), or a dbt node's (<...>.build.<kind>) under a
--     build. The release's own DAG list is not in dbt, so the shape only; a task event's run id
--     is held to the run records by its reader, which joins them (the run facts, I-4);
--   - outputs on Trino (trino://trino:8443), inputs on Trino or a fetch's https host;
--   - at most 524288 bytes, the wrapper's cap on a whole build's events (I-4): no event the
--     platform sends is larger.
-- The events of the 90 days before the build started, one row per identity (job namespace, job
-- name, run id, event type, event time), the lowest (kafka_partition, kafka_offset) kept: a
-- repost (record retried) adds nothing. What stays out stays in bronze, and the contract's two
-- warn rules count it. Each field is read under try() or a JSON type test, so a malformed value
-- leaves its event out, never fails the build.
{{ config(materialized='table') }}
with events as (
  select
    b.kafka_partition,
    b.kafka_offset,
    try(json_parse(b.payload)) as event
  from {{ source('lineage_events', 'bronze_run_event') }} as b
  where length(to_utf8(b.payload)) <= 524288
),

fields as (
  select
    kafka_partition,
    kafka_offset,
    event,
    json_extract_scalar(event, '$.eventTime') as event_time_text,
    json_extract_scalar(event, '$.eventType') as event_type,
    json_extract_scalar(event, '$.producer') as producer,
    json_extract_scalar(event, '$.run.runId') as run_id,
    json_extract_scalar(event, '$.job.namespace') as job_namespace,
    json_extract_scalar(event, '$.job.name') as job_name,
    json_extract_scalar(event, '$.run.facets.parent.job.name') as parent_job_name,
    json_extract_scalar(event, '$.run.facets.parent.run.runId') as parent_run_id,
    -- a string, never a number or a boolean that json_extract_scalar would also give as text
    json_format(json_extract(event, '$.eventTime')) like '"%'
    and json_format(json_extract(event, '$.eventType')) like '"%'
    and json_format(json_extract(event, '$.producer')) like '"%'
    and json_format(json_extract(event, '$.schemaURL')) like '"%'
    and json_format(json_extract(event, '$.run.runId')) like '"%'
    and json_format(json_extract(event, '$.job.namespace')) like '"%'
    and json_format(json_extract(event, '$.job.name')) like '"%' as strings,
    json_extract(event, '$.inputs') as inputs_json,
    json_extract(event, '$.outputs') as outputs_json,
    try(cast(json_extract(event, '$.inputs') as array(json))) as inputs,
    try(cast(json_extract(event, '$.outputs') as array(json))) as outputs
  from events
),

shaped as (
  select
    f.*,
    -- every facet object the event carries, null where it carries none
    concat(
      array[json_extract(f.event, '$.run.facets'), json_extract(f.event, '$.job.facets')],
      transform(coalesce(f.inputs, cast(array[] as array(json))), d -> json_extract(d, '$.facets')),
      transform(coalesce(f.inputs, cast(array[] as array(json))), d -> json_extract(d, '$.inputFacets')),
      transform(coalesce(f.outputs, cast(array[] as array(json))), d -> json_extract(d, '$.facets')),
      transform(coalesce(f.outputs, cast(array[] as array(json))), d -> json_extract(d, '$.outputFacets'))
    ) as facets,
    try(cast(at_timezone(from_iso8601_timestamp_nanos(f.event_time_text), 'UTC') as timestamp(6) with time zone)) as event_time
  from fields as f
),

kept as (
  select
    s.*,
    row_number() over (
      partition by s.job_namespace, s.job_name, s.run_id, s.event_type, s.event_time
      order by s.kafka_partition, s.kafka_offset
    ) as delivery
  from shaped as s
  where
    s.strings
    and regexp_like(s.event_time_text, '^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(\.[0-9]+)?(Z|[+-][0-9]{2}:[0-9]{2})$')
    and s.event_time is not null  -- a real day: 2026-02-30 does not parse
    and regexp_like(s.run_id, '^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$')
    and (s.inputs_json is null or s.inputs is not null)
    and (s.outputs_json is null or s.outputs is not null)
    and all_match(
      concat(coalesce(s.inputs, cast(array[] as array(json))), coalesce(s.outputs, cast(array[] as array(json)))),
      d -> json_format(json_extract(d, '$.namespace')) like '"%' and json_format(json_extract(d, '$.name')) like '"%'
    )
    and all_match(s.facets, x -> x is null or coalesce(
      substr(json_format(x), 1, 1) = '{' and all_match(
        map_values(try(cast(x as map(varchar, json)))),
        v -> json_format(json_extract(v, '$._producer')) like '"%' and json_format(json_extract(v, '$._schemaURL')) like '"%'
      ), false))
    and s.event_type in ('START', 'RUNNING', 'COMPLETE', 'ABORT', 'FAIL', 'OTHER')
    and s.job_namespace = 'k2'
    and s.producer in (
      'https://github.com/apache/airflow/tree/providers-openlineage/2.20.1',
      'https://github.com/OpenLineage/OpenLineage/tree/1.55.0/integration/dbt'
    )
    and (
      regexp_like(s.job_name, '^[a-z][a-z0-9_]*(\.(resolve|fetch|load|audit|publish|build|expire|record|maintain|compact|refresh))?$')
      or regexp_like(s.job_name, '^[a-z][a-z0-9_]*\.build\.dbt$')
      or (regexp_like(s.parent_job_name, '^[a-z][a-z0-9_]*\.build\.dbt$') and regexp_like(s.job_name, '\.build\.[a-z]+$'))
    )
    and all_match(coalesce(s.outputs, cast(array[] as array(json))), d -> json_extract_scalar(d, '$.namespace') = 'trino://trino:8443')
    and all_match(coalesce(s.inputs, cast(array[] as array(json))), d -> json_extract_scalar(d, '$.namespace') = 'trino://trino:8443'
      or regexp_like(json_extract_scalar(d, '$.namespace'), '^https://[a-z0-9.-]+(:[0-9]+)?$'))
    -- the 90 days before the build started: dbt's run_started_at, one instant for the whole build
    and s.event_time >= timestamp '{{ run_started_at.strftime("%Y-%m-%d %H:%M:%S.%f") }} UTC' - interval '90' day
    and s.event_time < timestamp '{{ run_started_at.strftime("%Y-%m-%d %H:%M:%S.%f") }} UTC'
)

select
  event_type,
  event_time,
  job_namespace,
  job_name,
  run_id,
  parent_job_name,
  parent_run_id,
  transform(coalesce(inputs, cast(array[] as array(json))),
    d -> json_extract_scalar(d, '$.namespace') || '/' || json_extract_scalar(d, '$.name')) as inputs,
  transform(coalesce(outputs, cast(array[] as array(json))),
    d -> json_extract_scalar(d, '$.namespace') || '/' || json_extract_scalar(d, '$.name')) as outputs,
  producer,
  kafka_partition,
  kafka_offset
from kept
where delivery = 1
