# The golden path: adding a data product

A product is defined once, in its contract under `contracts/<domain>/<name>/`, and carried through
one ingestion, storage, catalog and service layer
([ADR-056](../adr/ADR-056-unified-data-product-platform.md); what domains, products and contracts
are: [chapter 18](../architecture/18-data-mesh.md)). Which runbook adds one depends on where its
data comes from:

| Source | Connector kind | Runbook | Worked example on the live stack |
|---|---|---|---|
| One file fetched over HTTPS | `https-file` | [onboard-a-file-product.md](../runbooks/onboard-a-file-product.md) | `fx-reference/ecb-fx-rates`, `reference-data/currency-master`; the same runbook covers `reference-data/calendars`, a seed a person writes, with no connector |
| A Redpanda topic its own domain writes | `kafka` | [onboard-a-kafka-product.md](../runbooks/onboard-a-kafka-product.md) | `market-capture/kraken-trades` and the products built on it; `governance/query-usage` and `governance/lineage-events` |
| A public JSON endpoint | `public-api` | [onboard-a-public-api-product.md](../runbooks/onboard-a-public-api-product.md) | `market-capture/kraken-instruments`, `macro-economy/world-gdp` |

Each runbook walks the same path: the documents and the parser, the checks that need no container,
the pull request, then a tag, `make release`, the secret files, `make deploy`, the DAG unpaused in
input order, its first run and its catalog page. Granting a reader is
[grant-and-revoke-access.md](../runbooks/grant-and-revoke-access.md).

The old path this page described (`make new-product`, `k2gen validate`, `make generate`) is retired
with the v3 lake ingest pipeline on 2026-11-26 and its tools on 2026-11-27; the page as it stood is
in git history (`git show 6429a58:docs/development/golden-path.md`).
