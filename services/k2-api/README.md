# k2-api

Read-only REST over the data products of the release it runs, on `127.0.0.1:8095`. Its routes,
parameters and error bodies are [`openapi.yaml`](openapi.yaml), frozen in phase 001 and served as
it is at `/v1/openapi.json`. k2-api decides no access: a data request runs on Trino as the key's
principal (svc.api logs in with its own password and impersonates the caller, which the release's
`rules.json` allows only for the principals of `compiled/api/principals.json`), and Trino's rules
decide what it sees. It never writes, accepts SQL, reads storage or Lakekeeper, or keeps a row.

| Module | What |
|---|---|
| `k2api/app.py` | the routes; every name a statement holds comes from the release's catalog document |
| `k2api/keys.py` | `Authorization: Bearer <key>` to a principal through `/run/k2-secrets/api/keys.json` |
| `k2api/db.py` | the one Trino client: svc.api's login, the caller as session user, values bound |

`/catalog/` and `/dbt-docs/` are files, not API routes (so not in `openapi.yaml`): the trees that
`k2site.py` and `k2-dbt docs` publish as `<name>/current` on the `k2-site` volume, mounted read-only
at `/srv/k2-site`. Each answer is 503 `not generated yet` before the first tree, carries
`Cache-Control: no-cache`, `nosniff` and a CSP of its own, and never follows a link out of the tree.
The catalog's CSP is `script-src 'self'` for its one script, `search.js`; `/catalog/run-facts.json` is the
file `GET /v1/lineage/{product}` serves its run facts from.

Since phase 007 (2026-11-30) every answer of the product, contract, data and lineage routes carries
`K2-Product-State`, and a deprecated product's `Deprecation` and `Sunset`; the data route pages by a
keyset cursor and reads a past day through its day slot's view (`as_of`); the frozen document was
moved with them, and [chapter 26](../../docs/architecture/26-metadata-usage-and-lineage.md) explains
each. `make api-verify` checks a running k2-api against SQL.

```bash
cd services/k2-api && uv run --locked pytest -q && uv run --locked ruff check .   # or: make test-api
```

The tests need no network and no Trino: a fake at `db.run` enforces the compiled rules of the
release in [`tests/release/`](tests/release/README.md).

## Status codes

| Status | Error codes | When |
|---|---|---|
| 400 | `unknown_parameter`, `unknown_column`, `bad_limit`, `bad_filter`, `bad_cursor`, `bad_as_of`, `bad_direction`, `bad_request` | a name the route or the contract does not declare, a malformed value, a parameter twice; a `cursor` that is not a `next` this output gave for these parameters; an `as_of` that is not a real UTC day; a lineage `direction` that is not `up` or `down` |
| 401 | `unauthorized` | no key on a data route; an unknown key, or one whose principal the release does not serve |
| 403 | `forbidden` | Trino denied the caller (a bronze table offers no role) |
| 404 | `not_found`, `not_published` | no such product or table in the release, or an output with no reader relation, or no lineage closure in the release; a table never tested, to a caller Trino lets read it |
| 410 | `retired` | the product is retired in the release (product, contract, data and lineage routes) |
| 422 | `as_of_unavailable`, `snapshot_moved`, `result_too_large` | no day slot holds the `as_of` day within the last seven, or the output has no slots; a cursor's snapshot is no longer the tested one (walk again from the first page); more rows match than `limit` on an output that offers no cursor |
| 503 | `trino_unavailable`, `query_failed`, `snapshot_moving`, `no_release` | Trino did not answer or could not run the read; the tested tag moved during two reads; the pointer names no release |

## Where the frozen document is silent

Decided 2026-11-27. Every status and code above is in `openapi.yaml` since its version 1.1.0
(2026-12-02; `tests/test_skeleton.py` fails on a code the app answers and the document does not
name). What it does not say:

- Row values: a decimal is its exact string, a time is an ISO date and time in UTC, a bigint is a JSON
  number. The snapshot id is a decimal string, as the document says.
- Rows are sorted by the table's declared primary key (`primaryKeyPosition`, then declaration
  order), so SQL and REST answers compare row for row; a table with no key is not sorted.
- `access.allowed` is false for any refusal, a relation not yet published included.
- 2026-11-27: a data request asks Trino first, as the caller, for a zero-row read of the relation
  (the probe `access` uses): a denial is 403 whatever the relation's publication state, and only an
  allowed caller learns `not_published`. It costs one more query per data request, accepted.
