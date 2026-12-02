# K2 Documentation

Everything here describes the system as built. Where intent and reality diverge, the docs
say so, the divergence is usually the interesting part.

## Ten-minute review path

For a reviewer opening this repo cold, in order. To see it run rather than read about it, follow
[the walkthrough](operations/demo.md): ten stops from a product's contract to a reader, each with the
command it rests on and what it printed, then what is not built or not proven.

1. [Root README](../README.md), what the platform is, and how to run it; the
   [operator guide](operations/README.md) is the full path.
2. [architecture/04-system-overview.md](architecture/04-system-overview.md), the system that
   runs on one page, then [chapter 23](architecture/23-crypto-as-products.md), live crypto data
   as products, from topic to candle.
3. [adr/ADR-056](adr/ADR-056-unified-data-product-platform.md), the decision that shaped what
   runs now, a product platform in place of one pipeline, with its rejected alternatives.
4. [adr/ADR-058](adr/ADR-058-deploy-sealed-releases-by-pointer-swap.md) and
   [adr/ADR-061](adr/ADR-061-readers-see-dbt-outputs-through-a-view-over-the-tested-tag.md),
   how a change reaches the stack only as a sealed release, and why a reader only ever sees
   tested data.
5. [adr/ADR-008](adr/ADR-008-eliminate-prefect-orchestration.md), a decision argued,
   accepted, and reversed in practice. The `Outcome` section is the point.
6. [audits/2026-11-29-phase-004-kraken-chain.md](audits/2026-11-29-phase-004-kraken-chain.md),
   a phase audit: the adversarial findings on the Kraken chain and what was unproven at its tag,
   published rather than quietly fixed.
7. `make demo`, the four demo moments on the live release, one PASS or FAIL line each
   ([runbooks/run-the-demo-and-reset-it.md](runbooks/run-the-demo-and-reset-it.md)).

## The pipeline

Five surfaces, one flow. Research asks, ADRs commit, plans sequence, audits verify, and
benchmarks supply the numbers all four of them cite. Runbooks sit alongside: ADRs record
*why*, runbooks record *how*.

```mermaid
flowchart TB
  RS["research/"] --> AD["adr/"] --> PL["plans/"] --> AU["audits/"]
  BM["benchmarks/"] -.->|"the numbers each cites"| RS & AD & PL & AU
  RB["runbooks/: how, beside each ADR's why"]
```

| Surface | Holds | Conventions |
|---------|-------|-------------|
| [research/](research/) | Analysis before a decision, dated. Allowed to be wrong in hindsight | [README](research/README.md) |
| [adr/](adr/) | 57 ADRs. Immutable once accepted; divergence recorded in an `Outcome` section | [README](adr/README.md) · [template](adr/template.md) |
| [plans/](plans/) | Multi-phase design documents with exit criteria per phase | [README](plans/README.md) |
| [audits/](audits/) | Point-in-time sweeps of one surface, with a findings table | [README](audits/README.md) |
| [benchmarks/](benchmarks/) | Dated measurement snapshots. Every published number traces here | [README](benchmarks/README.md) |
| [runbooks/](runbooks/) | The procedures: one per alert family or host failure, and the operations a product's life needs (deploy and roll back a release, back up and restore, [onboard a file product](runbooks/onboard-a-file-product.md), a [failed file audit](runbooks/file-source-audit-failed.md), a [connector failure](runbooks/connector-failure.md)), with measured MTTR where a failure was induced | [README](runbooks/README.md) · [template](runbooks/template.md) |

## Reference

The system as built, for readers who want the detail rather than the argument.

| Doc | What's in it |
|---|---|
| [architecture/](architecture/README.md) | The book: numbered chapters from purpose to scale-out, one per component, each with a practices table; 21 to 26 describe what runs as products |
| [architecture/20-target-data-product-platform.md](architecture/20-target-data-product-platform.md) | **The target**: the domain-agnostic data product platform K2 is being rebuilt into ([ADR-056](adr/ADR-056-unified-data-product-platform.md); plans [to the demo tag](plans/2026-11-26-unified-product-platform/README.md) and [to release](plans/2026-11-26-unified-product-platform-to-release/README.md)). Chapters 21 to 26 describe what runs today, product by product; chapters 04 to 19 describe the platform under them, and where one describes the v3 lake ingest retired in phase 000 (all of 08 and 09, most of 10 and 12 to 15) a dated note says it is the record of what ran |
| [architecture/A1-technology-stack.md](architecture/A1-technology-stack.md) | Every component, its version, its job, and the ADR that chose it |
| products/ | Gone since 2026-11-27, with `k2gen generate`: each release now carries its product catalog in `compiled/catalog/` (`contracts/schema/catalog-product.schema.json`), outside git. [architecture/18-data-mesh.md](architecture/18-data-mesh.md) explains the domains and contracts |
| [architecture/19-lakehouse-and-domain-warehouses.md](architecture/19-lakehouse-and-domain-warehouses.md) | How a lakehouse table, the catalog and a warehouse work; the producer lake beside one mart warehouse per domain, and who may read or write each |
| [adr/glossary.md](adr/glossary.md) | Every internal label and technical term the ADRs use, from the ingest's stage numbers to snapshots, selectors and the resource ceiling, each explained with a pointer to where it lives. Read an older ADR with it open |
| [legacy/v3-lake-ingest/](../legacy/v3-lake-ingest/) | The retired lake ingest, its marts, labs and notebooks, archived in phase 000 ([ADR-056](adr/ADR-056-unified-data-product-platform.md)); its tables were dropped. The old [data catalog](../legacy/v3-lake-ingest/docs/operations/data-catalog.md), [Airflow schedules](../legacy/v3-lake-ingest/docs/operations/airflow-schedules.md), [data inspection](../legacy/v3-lake-ingest/docs/operations/data-inspection.md) and [lakehouse labs](../legacy/v3-lake-ingest/docs/development/lakehouse-labs.md) are there |
| [architecture/13-schema-design.md](architecture/13-schema-design.md) | The Avro contracts that still run, the retired v3 lake's bronze, silver and gold columns, precision choices |
| [architecture/14-partitioning-strategy.md](architecture/14-partitioning-strategy.md) | Redpanda keys and partition counts, the retired Iceberg partition specs and sort orders, ClickHouse keys, and why symbol is in neither |
| [architecture/17-scale-out-path.md](architecture/17-scale-out-path.md) | How each tier becomes highly available and fault tolerant on AWS, single-region and multi-region, what it costs at 1× and 200×, and the partition/file/manifest arithmetic at PB scale. *Designed, not exercised* |
| [architecture/15-capacity-model.md](architecture/15-capacity-model.md) | Predicted msg/s, bytes/day and headroom for the v3 capture and lake tiers, each row naming its assumption |
| [architecture/16-failure-modes.md](architecture/16-failure-modes.md) | FMEA: one row per component × failure, with its detection signal, blast radius, recovery step and proof |
| [architecture/06-capture-venues.md](architecture/06-capture-venues.md) | How a capture process works, the per-venue dialects, and what a fourth exchange costs |
| [architecture/01-what-k2-is.md](architecture/01-what-k2-is.md) | What this platform is for, the workloads it is deliberately wrong for, and the six rules the design is held to |
| [operations/](operations/README.md) | Running the stack: the [operator guide](operations/README.md) (start, health, consoles, stop, recreate one service, roll out a change, logs), [quick reference](operations/quick-reference.md), [Docker budget](operations/docker-resources.md), [observability](operations/observability.md), [dashboards and consoles](operations/dashboards.md), [latency budgets](operations/latency-budgets.md), [adding an exchange](operations/adding-new-exchanges.md), [cost model](operations/cost-model.md) |
| [development/](development/) | [setup.md](development/setup.md) and [testing.md](development/testing.md), prerequisites, and how to run the Rust and Python suites; [spine-e2e.md](development/spine-e2e.md), the release and rules spine end to end at every merge point; [golden-path.md](development/golden-path.md), an index that sends you to the file, Kafka or public-API onboarding runbook; [dbt labs](development/dbt-labs/README.md), six labs: three on the ECB products (a source and a model, an incremental merge with a unit test, a failing test that rolls back), two on Kraken's (`UNNEST WITH ORDINALITY` with window flags, type-2 history from listings) and one on point-in-time joins across domains; [reviewing-dbt-work.md](development/reviewing-dbt-work.md), what to read in a dbt pull request |

## Migration journey

[MIGRATION-JOURNEY.md](MIGRATION-JOURNEY.md), why v1 was replaced, what each phase
shipped, the measured resource / latency / MTTR results, a scorecard of predictions
against reality, and what is still unfinished.

The v1 platform itself is archived at [`legacy/v1/`](../legacy/v1/README.md), including
its 14 runbooks. They describe an architecture that no longer exists. Every archive is indexed in [`legacy/README.md`](../legacy/README.md).
