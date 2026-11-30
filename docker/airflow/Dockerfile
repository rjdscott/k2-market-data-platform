# Airflow 3 for the lake schedules (ADR-034): api-server, scheduler, dag-processor
# and the airflow-migrate one-shot all run this one image.
#
# 3.3.2, not 3.4.0: astronomer-cosmos 1.16.0 added Airflow 3.4 to its test
# matrix as a pre-release (3.4.0b1, cosmos PR #3049), so 3.3 is the newest
# minor it supports outside beta. Python 3.12 is the image's default and the
# Python the retired scheduler's worker ran. ADR-034 records how this was chosen.
#
# The slim image, because the full one carries some fifty providers K2 does
# not use. It already ships docker-ce-cli (the scheduler dispatches every lake
# job as `docker exec k2-spark-iceberg ...`) and psql (the migrate one-shot
# creates the `airflow` role and database). The RUN line fails the build if
# either goes missing from a later tag.
FROM apache/airflow:slim-3.3.2-python3.12@sha256:a54e7bd6c4d7a17e55cd14b0ead257877b8f8111680d2692cbdba2ff32bd3ff3

# postgres: the metadata DB driver. statsd: metrics to the statsd exporter.
# astronomer-cosmos rendered the retired dbt_marts DAG from the dbt project (archived
# with the old lake ingest in legacy/v3-lake-ingest/airflow/dags/); no DAG uses
# cosmos today. 1.16.0 (2026-11-03) is the newest release
# on 2026-11-26; its compatibility policy lists Airflow 3.3 and dbt Core 1.12.
# The constraints file is the one Airflow publishes for this exact release and
# Python, so every transitive dependency is the set Airflow tested; it pins
# every one of cosmos's own dependencies too (aenum, deprecation, msgpack,
# openlineage-integration-common, virtualenv and the rest).
# trino: the client the `record` task writes run records with (platform/runs/k2runs.py, loaded
# from the run's release). 0.339.0, not the newest 0.340.0 that dbt/uv.lock pins for dbt-runner:
# the constraints file pins 0.339.0, and pip refuses a requirement that contradicts it.
# apache-airflow-providers-openlineage: the lineage listener (D4). 2.20.1 is the one version the
# constraints file allows (2.21.1, the newest, is refused); it adds itself and nothing else, since
# cosmos already brings openlineage-python, -integration-common and -sql 1.53.0 under the same
# file. With no transport configured it registers no listener and no macro
# (airflow/providers/openlineage/plugins/openlineage.py, conf.is_disabled), so until compose sets
# one, every task runs as before.
RUN pip install --no-cache-dir "apache-airflow[postgres,statsd]==3.3.2" "astronomer-cosmos==1.16.0" "trino==0.339.0" \
      "apache-airflow-providers-openlineage==2.20.1" \
      --constraint=https://raw.githubusercontent.com/apache/airflow/constraints-3.3.2/constraints-3.12.txt \
    && docker --version && psql --version

# dbt in a virtualenv of its own, from dbt/uv.lock: dbt-core's pins (protobuf,
# networkx, jsonschema and more) are not Airflow's, and one environment for both
# is the clash the plan names. Cosmos calls /opt/k2/dbt-venv/bin/dbt as a
# subprocess. The packages come from dbt/package-lock.yml at build time, never at
# task time, into a directory outside the project, which the services mount
# read-only at /opt/k2/dbt (docker-compose.yml, dbt_project.yml
# packages-install-path). uv 0.13.10 (2026-11-24) is the newest release; the digest is the one
# docker/dbt-runner/Dockerfile and docker/tools/Dockerfile pin.
COPY --from=ghcr.io/astral-sh/uv:0.13.10@sha256:a3ea1357342c1a4bf9a0c53a3deb1b55379aefa037338d8113d5771efa01774f /uv /usr/local/bin/uv
USER root
COPY dbt/pyproject.toml dbt/uv.lock /opt/k2/dbt-env/
RUN UV_PROJECT_ENVIRONMENT=/opt/k2/dbt-venv UV_PYTHON=/usr/python/bin/python3.12 UV_PYTHON_DOWNLOADS=never \
      uv sync --locked --no-dev --no-cache --project /opt/k2/dbt-env \
    && /opt/k2/dbt-venv/bin/dbt --version
COPY dbt/dbt_project.yml dbt/packages.yml dbt/package-lock.yml /tmp/dbt-deps/
# The lock the packages came from is kept beside uv.lock, so a test can hold the image to
# the checkout's dbt/ (docker/airflow/tests/test_dbt_image.py).
RUN cd /tmp/dbt-deps && K2_DBT_PACKAGES=/opt/k2/dbt_packages DBT_SEND_ANONYMOUS_USAGE_STATS=false \
      /opt/k2/dbt-venv/bin/dbt deps --log-path /tmp/dbt-deps/logs \
    && cp package-lock.yml /opt/k2/dbt-env/ \
    && rm -rf /tmp/dbt-deps && ls /opt/k2/dbt_packages/dbt_expectations /opt/k2/dbt_packages/dbt_date >/dev/null
# The OpenLineage spool (phase-001-interfaces.md, "Lineage"): airflow-scheduler mounts volume
# k2-openlineage here, and a new named volume takes this directory's content, owner and mode.
# events/ must exist, group 0 writable, for the scheduler's uid (the host user, group 0): the file
# transport does not create it, and a write it cannot make is only logged.
RUN mkdir -p /var/lib/k2/openlineage/events && chown -R airflow:0 /var/lib/k2/openlineage \
    && chmod -R 775 /var/lib/k2/openlineage
USER airflow

COPY docker/airflow/init-db.sh /opt/k2/init-db.sh
