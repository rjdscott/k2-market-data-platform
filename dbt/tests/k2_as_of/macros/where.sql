{#- Where this project's models live: vars k2_as_of_database and k2_as_of_schema, as written, else
    the profile's. A unit test makes and drops a temporary table beside its model, so on a lake
    scripts/dbt-test.sh points them at the build schema of the builder that runs the tests; a
    compile reaches no warehouse and needs neither. Not a shipped macro: the symlinks beside it are. -#}
{% macro generate_database_name(custom_database_name, node) -%}
  {{ var('k2_as_of_database', target.database) }}
{%- endmacro %}

{% macro generate_schema_name(custom_schema_name, node) -%}
  {{ var('k2_as_of_schema', target.schema) }}
{%- endmacro %}
