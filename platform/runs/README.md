# runs

The run-records client and the two tables it writes. Everything is in `k2runs.py`; its only
dependency is `trino`.

## What a run record and a hold are

A run record is one row for one step of one product run, appended to
`governance_build.run_records.run_record` ([`run_record.sql`](./run_record.sql)): the run, product and
release, the task (`fetch`, `load`, `audit`, `publish`, `build`, `expire`, `record`, `maintain`),
the event (`started`, `passed`, `failed`, `rolled_back`, `audited`, `reconciled`, `expired`,
`offset_gap`), the snapshots before and after, the inputs read and the rows written. The table is
append-only history, written as `svc.runs`. The schema is
[`contracts/schema/run-record.schema.json`](../../contracts/schema/run-record.schema.json).

A hold stops a product's runs. It is one row in `governance_build.run_records.holds`
([`holds.sql`](./holds.sql)) with `released_at` null; its release is a second row copying the first.
A hold is open until a release row with its product, kind and `held_at` exists. Kinds are `operator`
(`make hold`), `rebuild` and `restore`, one open hold per product and kind, so ending a restore
never ends an operator's hold. The table is append-only: `svc.operator` holds INSERT and nothing else.

## API

| Function | Does |
|----------|------|
| `connect()` | HTTPS connection as `svc.runs`; the password is read from its file at each call and never held or logged |
| `record(conn, **row)` | Validates task and event before any call, cuts `detail` at its length bound, retries once on a connection error |
| `newest_audited`, `audited_snapshots` | The newest, and every, snapshot an `audited` row names for a table |
| `hold`, `release`, `held` | Open or end a hold by one conditional INSERT; read the newest open hold. Reads go through the read-only `governance` catalog |
| `state`, `offset_gaps` | A product's `complete`, `partial: ...` or `degraded` state, and its `offset_gap` rows, from its records |

## Who uses it

- Writers of run records: the dbt wrapper (`docker/dbt-runner/k2_dbt.py`) and the Airflow DAG
  factory's record task (`docker/airflow/dags/factory.py`). Both load `k2runs.py` from the pinned release.
- Writers of holds: `scripts/hold.py` (`make hold`, `make unhold`), `scripts/rebuild.py` and
  `scripts/restore.py`, from the host.
- Readers: the DAG factory's resolve step (fails fast on a held product), `scripts/deploy.py`,
  `scripts/verify/catalog_drift.py`, and the catalog site generator
  ([`../catalog-site`](../catalog-site/README.md)) for state and gaps.
- The two `.sql` files are copied into each release by k2gen and applied by deploy.

## Tests

`make test-platform` runs `pytest platform/runs platform/catalog-site` (see `mk/run.mk`); fakes only,
no stack. `test_k2runs.py` covers row binding, refusals before any call, the retry, the password
never leaking, the state rules, and the hold and release statements.
