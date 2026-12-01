# dbt

The dbt project on Trino: the configuration, the macros and the pins every product's silver and gold
build shares ([ADR-035](../docs/adr/ADR-035-trino-and-dbt-for-marts.md),
[ADR-044](../docs/adr/ADR-044-producer-lake-and-domain-mart-warehouses.md)).

**`dbt/models/` is empty on purpose.** A model is written in its product's contract,
`contracts/<domain>/<product>/models/<table>.sql`, and `k2gen` compiles every product's models into
the release as `compiled/dbt/models/<domain fence>/<fence>/<fence>__<table>.sql`, with the model
contracts and tests from its ODCS documents (`_models.yml`), its unit tests, the sources and one
selector per product (`platform/k2gen/k2gen/emit/dbt.py`). The old marts retired with the old lake
ingest to [`legacy/v3-lake-ingest/dbt/`](../legacy/v3-lake-ingest/dbt/README.md)
([ADR-056](../docs/adr/ADR-056-unified-data-product-platform.md)).

On the live stack a product's DAG runs its build through the wrapper
[`docker/dbt-runner/k2_dbt.py`](../docker/dbt-runner/k2_dbt.py) (`k2-dbt build --release <id>
--product <domain>.<product> --run-id <dag_id>/<run_id>`), in the `dbt-runner` one-shot: it
reconciles any output an earlier run left half built, pins each input at its tested snapshot
(`k2_input`), runs dbt with the product's selector, and publishes an output to readers only when its
tests passed (the tag and the guarded view, [ADR-061](../docs/adr/ADR-061-readers-see-dbt-outputs-through-a-view-over-the-tested-tag.md)).

| Path | What it is |
|---|---|
| `dbt_project.yml` | the source project's defaults: a model is a view unless configured otherwise, a table is rebuilt with `CREATE OR REPLACE`, and the `on-run-end` hook. The release's compiled project carries its own, from `k2gen` |
| `profiles.yml` | one target, `trino`, logged in with a password over HTTPS (`method: ldap`, dbt-trino's name for it) and verified against the platform's CA ([ADR-060](../docs/adr/ADR-060-trino-logins-by-password-over-tls-under-a-local-ca.md)): host, port and user from `K2_TRINO_HOST`, `K2_TRINO_INTERNAL_PORT` (default 8443) and `K2_TRINO_USER`, the password from `DBT_ENV_SECRET_K2_TRINO_PASSWORD` (scrubbed from dbt's logs), the CA from `K2_TRINO_CA` (default `/run/k2-secrets/tls/ca.pem`) |
| `macros/k2_input.sql` | `k2_input(product_fence, table)`: an input product's table at the snapshot the wrapper resolved (`FOR VERSION AS OF`), unpinned for a developer's run, zero typed rows for an optional absent input |
| `macros/k2_as_of.sql` | `k2_as_of(fact_time, target_alias, mode)`: the join predicate that picks the version of a history row that held at a fact's time (`valid`) or was known then (`known`), the point-in-time join of `candles-eur` and `fx-crosses` |
| `macros/k2_results.sql` | the per-product `on-run-end` hook: every test an invocation ran, one row each, into the builder's `<fence>__base.dq_test_results` |
| `macros/naming.sql`, `macros/record_test_results.sql` | the source project's catalog and schema naming rule and the older results hook ([ADR-046](../docs/adr/ADR-046-governance-domain-and-quality-results.md)); the compiled project has its own `k2_naming.sql` and `k2_results.sql` |
| `tests/k2_input/`, `tests/k2_as_of/` | the render cases and boundary unit tests of the two macros (`make test-dbt`) |
| `_sources.yml`, `selectors.yml` | not in this tree: `k2gen` compiles them into each release's `compiled/dbt/`; `make dbt-dev` compiles the working tree's into `~/k2-dbt-dev`, and `make test-dbt-tree` parses and compiles that tree |
| `packages.yml`, `package-lock.yml` | `metaplane/dbt_expectations` 0.10.10 and `godatadriven/dbt_date` 0.21.0 |
| `pyproject.toml`, `uv.lock` | `dbt-core` 1.12.7 and `dbt-trino` 1.12.0; `sqlfluff` 4.5.0 in the dev group. dbt-trino's README says it is tested on Trino 478; the stack runs 484 |

## Check it

```bash
make test-dbt      # lint, deps, parse, compile, the manifest check, the macro cases, then every compiled product built with its tests on a throwaway lake (needs Docker)
make test-dbt SELECTOR=<selector>   # one product with its inputs, e.g. candles_eur
make test-dbt-tree # the dbt tree k2gen compiles from its fixtures and contracts/: parse, compile, ls --selector; no stack
make test-airflow  # the Airflow image's dbt and packages are the ones uv.lock and package-lock.yml pin
```

`make test-dbt` is `scripts/dbt-test.sh` (CI job "dbt (marts)"); its last lines are
`ok build: <n> compiled product(s) of <release> built with their tests on a throwaway lake` and
`dbt-test: PASS`. By hand, from this directory:

```bash
uv sync --locked
uv run --locked dbt deps
uv run --locked dbt parse
```
