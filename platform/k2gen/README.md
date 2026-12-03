# k2gen

The compiler between a product's documents and a running release. It reads the data product
documents under `contracts/` at an annotated git tag (ODPS and ODCS, as
[ADR-055](../../docs/adr/ADR-055-products-defined-once-in-odps-and-odcs-documents.md) records),
checks them, and emits everything the platform runs from as one sealed release: Trino's etc and
access rules, the lake and Lakekeeper warehouse setup, the dbt project, the Airflow DAG list and one-shot specs,
the Prometheus alert rules, k2-api's principals and the catalog site's product index. `make release TAG=<tag>` runs it and
`make deploy` swaps the result in by pointer
([ADR-058](../../docs/adr/ADR-058-deploy-sealed-releases-by-pointer-swap.md)). Nothing it compiles is
committed.

## Commands

`uv run --project platform/k2gen k2gen <command>`:

| Command | Does |
|---------|------|
| `docset --tag <tag> --out <dir>` | Extracts a tag's document set and its `provenance.json` |
| `check --set <dir> --previous <dir\|none>` | Runs the checks over a document set; exit 1 on any error |
| `dbt-tree --set <dir> --out <dir>` | Writes the dbt project a release would carry, for `dbt parse` |
| `release --set <dir> --previous <dir\|none> --images <json> --out <root>` | Compiles a document set into a sealed release and prints its id |
| `diff <old release> <new release>` | Prints the file-level and storage-plan difference of two releases as Markdown |

## Layout

| Path | Holds |
|------|-------|
| `k2gen/model.py`, `docset.py`, `release.py`, `diff.py`, `cli.py` | The document model, the tag extraction, the compile and the commands |
| `k2gen/checks/` | One module per check (`access`, `connectors`, `docs`, `refresh`, `sql`, `versions`), each returning findings |
| `k2gen/emit/` | One module per emitter (`lake`, `trino_etc`, `trino_rules`, `trino_identity`, `dbt`, `pipeline`, `alerts`, `api`, `catalog`): pure functions from the model to file text, so one document set always gives one release id |
| `tests/` | The checks, the emitters against their goldens, the compiler, and each check made to fail on a bad fixture |

The frozen signatures every module is held to are in [INTERFACES.md](./INTERFACES.md); a data
product's contract format is in [`contracts/`](../../contracts/).

## Tests

`make test-k2gen` runs `cd platform/k2gen && uv run --locked -q pytest -q`; it needs no stack.
`make test-dbt-tree` compiles the dbt tree of the fixtures and of `contracts/` and runs `dbt parse`,
`compile` and `ls --selector` on it. `make lint` runs ruff and strict mypy over this directory with
the versions pinned in its own lock.
