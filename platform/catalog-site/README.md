# catalog-site

The generator of the catalog site: one static HTML page per data product of a release, an index, a
search page and a `run-facts.json` file. It is read-only and has no external asset: every value is
HTML-escaped and only an https or site-relative URL becomes a link.

## What it reads and writes

It reads two things:

- The release's compiled catalog documents (`compiled/catalog/index.json` and one JSON document per
  product under `compiled/catalog/products/`, both emitted by [k2gen](../k2gen/README.md)), and
  `compiled/trino/views.json` for each reader view's base table.
- Run-time facts, read through Trino as `svc.catalog` (password from `/run/k2-secrets/catalog.password`):
  each output's tested snapshot, the product's newest runs and inputs, the newest dbt tests
  (`governance.quality_results`), query counts (`governance.query_usage`) and the last run's
  OpenLineage jobs (`governance.lineage_events`). If Trino cannot be reached, or with `--no-facts`,
  the pages are still written and say the facts were not read.

It writes a fresh tree under `<out>`, then renames the symlink `<out>/current` onto it, so a reader
sees the old site or the new one and never half of one. The tree holds `index.html`, `search.html`,
`search.js` (the site's one script), `run-facts.json` and `<domain>/<product>/index.html`. Rendering
is pure: the same release, facts and time give the same bytes.

## Run it

```
python platform/catalog-site/k2site.py --release <release dir> --out <site root> [--no-facts] [--strict]
```

`--strict` exits 1 when any run-time fact could not be read. Exit 2 means a policy could not be
rendered.

## Files

| File | Holds |
|------|-------|
| `k2site.py` | Loading, the Trino fact reads, one `_sec_*` function per page section, `render`, `publish`, `main` |
| `lineage_svg.py` | A document's lineage closure as one inline SVG, with no script or external reference |
| `search.py` | The search page body and the `SCRIPT` text that becomes `search.js` |

The release ships these `.py` files, so a release is rendered by the generator that matches its
documents. `k2site.py` also imports the run-records client from [`../runs`](../runs/README.md).

## Who calls it

- `scripts/deploy.py` runs the release's own copy in a `tools` one-shot after each deploy and
  rollback, into the `k2-site` volume under `/site/catalog`; `make site` reruns it with `--strict`.
  A failure is recorded and never fails or rolls back the deploy.
- k2-api serves the site on its port (`services/k2-api/README.md`) and reads `run-facts.json` for its
  lineage route.

## Tests

`make test-platform` runs `pytest platform/runs platform/catalog-site` with pytest, trino and pyyaml
pinned in `mk/run.mk`; fakes only, no stack. `test_k2site.py`, `test_lineage_svg.py` and
`test_search.py` cover the page sections, the diagram and the search page.
