# K2 Documentation

Everything here describes the system as built. Where intent and reality diverge, the docs
say so, the divergence is usually the interesting part.

## Ten-minute review path

For a reviewer opening this repo cold, in order:

1. [Root README](../README.md), what the platform is, and how to run it; the
   [operator guide](operations/README.md) is the full path.
2. [architecture/README.md](architecture/README.md), each component: how it is built,
   how it works, what it trades away; and what is *not* built.
3. [adr/ADR-026](adr/ADR-026-four-layer-lake-and-gold-served-from-clickhouse.md), the
   decision that shaped the lake and the serving tier, with its rejected alternatives.
4. [adr/ADR-008](adr/ADR-008-eliminate-prefect-orchestration.md), a decision argued,
   accepted, and reversed in practice. The `Outcome` section is the point.
5. [benchmarks/2026-08-27.md](benchmarks/2026-08-27.md), the numbers quoted everywhere
   else, the command behind each, and the window they came from.
6. [audits/2026-08-26-doc-accuracy.md](audits/2026-08-26-doc-accuracy.md), 31 findings
   from an adversarial pass over these docs, published rather than quietly fixed, and
   [audits/2026-09-03-ux-end-to-end.md](audits/2026-09-03-ux-end-to-end.md), the same
   treatment applied to every user story the platform exposes, not just the docs.

## The pipeline

Five surfaces, one flow. Research asks, ADRs commit, plans sequence, audits verify, and
benchmarks supply the numbers all four of them cite. Runbooks sit alongside: ADRs record
*why*, runbooks record *how*.

```
research/  →  adr/  →  plans/  →  audits/
    ↑                                 │
    └──────── benchmarks/ ────────────┘        runbooks/  (operations)
```

| Surface | Holds | Conventions |
|---------|-------|-------------|
| [research/](research/) | Analysis before a decision, dated. Allowed to be wrong in hindsight | [README](research/README.md) |
| [adr/](adr/) | 44 ADRs. Immutable once accepted; divergence recorded in an `Outcome` section | [README](adr/README.md) · [template](adr/template.md) |
| [plans/](plans/) | Multi-phase design documents with exit criteria per phase | [README](plans/README.md) |
| [audits/](audits/) | Point-in-time sweeps of one surface, with a findings table | [README](audits/README.md) |
| [benchmarks/](benchmarks/) | Dated measurement snapshots. Every published number traces here | [README](benchmarks/README.md) |
| [runbooks/](runbooks/) | The procedures: one per alert family or host failure, and the operations a product's life needs (deploy and roll back a release, back up and restore, [onboard a file product](runbooks/onboard-a-file-product.md), a [failed file audit](runbooks/file-source-audit-failed.md), a [connector failure](runbooks/connector-failure.md)), with measured MTTR where a failure was induced | [README](runbooks/README.md) · [template](runbooks/template.md) |

## Reference

The system as built, for readers who want the detail rather than the argument.

| Doc | What's in it |
|---|---|
| [architecture/](architecture/README.md) | The book: numbered chapters from purpose to scale-out, one per component, each with a practices table |
| [architecture/20-target-data-product-platform.md](architecture/20-target-data-product-platform.md) | **The target**: the domain-agnostic data product platform K2 is being rebuilt into ([ADR-056](adr/ADR-056-unified-data-product-platform.md); plans [to the demo tag](plans/2026-11-26-unified-product-platform/README.md) and [to release](plans/2026-11-26-unified-product-platform-to-release/README.md)). Chapters 04 to 19 describe what runs today, except the lake ingest of 08 and 09, retired in phase 000 |
| [architecture/A1-technology-stack.md](architecture/A1-technology-stack.md) | Every component, its version, its job, and the ADR that chose it |
| products/ | Gone since 2026-11-27, with `k2gen generate`: each release now carries its product catalog in `compiled/catalog/` (`contracts/schema/catalog-product.schema.json`), outside git. [architecture/18-data-mesh.md](architecture/18-data-mesh.md) explains the domains and contracts |
| [architecture/19-lakehouse-and-domain-warehouses.md](architecture/19-lakehouse-and-domain-warehouses.md) | How a lakehouse table, the catalog and a warehouse work; the producer lake beside one mart warehouse per domain, and who may read or write each |
| [adr/glossary.md](adr/glossary.md) | Every internal label and technical term the ADRs use, from the ingest's stage numbers to snapshots, selectors and the resource ceiling, each explained with a pointer to where it lives. Read an older ADR with it open |
| [legacy/v3-lake-ingest/](../legacy/v3-lake-ingest/) | The retired lake ingest, its marts, labs and notebooks, archived in phase 000 ([ADR-056](adr/ADR-056-unified-data-product-platform.md)); its tables were dropped. The old [data catalog](../legacy/v3-lake-ingest/docs/operations/data-catalog.md), [Airflow schedules](../legacy/v3-lake-ingest/docs/operations/airflow-schedules.md), [data inspection](../legacy/v3-lake-ingest/docs/operations/data-inspection.md) and [lakehouse labs](../legacy/v3-lake-ingest/docs/development/lakehouse-labs.md) are there |
| [architecture/13-schema-design.md](architecture/13-schema-design.md) | Bronze / Silver / Gold columns, the Avro normalized-trade contract, precision choices |
| [architecture/14-partitioning-strategy.md](architecture/14-partitioning-strategy.md) | Redpanda keys and partition counts, Iceberg partition specs and sort orders, and why symbol is in neither. The ClickHouse section lands with Phase E |
| [architecture/17-scale-out-path.md](architecture/17-scale-out-path.md) | How each tier becomes highly available and fault tolerant on AWS, single-region and multi-region, what it costs at 1× and 200×, and the partition/file/manifest arithmetic at PB scale. *Designed, not exercised* |
| [architecture/15-capacity-model.md](architecture/15-capacity-model.md) | Predicted msg/s, bytes/day and headroom for the v3 capture and lake tiers, each row naming its assumption |
| [architecture/16-failure-modes.md](architecture/16-failure-modes.md) | FMEA: one row per component × failure, with its detection signal, blast radius, recovery step and proof |
| [architecture/06-capture-venues.md](architecture/06-capture-venues.md) | How a capture process works, the per-venue dialects, and what a fourth exchange costs |
| [architecture/01-what-k2-is.md](architecture/01-what-k2-is.md) | What this platform is for, the workloads it is deliberately wrong for, and the six rules the design is held to |
| [operations/](operations/README.md) | Running the stack: the [operator guide](operations/README.md) (start, health, consoles, stop, recreate one service, roll out a change, logs), [quick reference](operations/quick-reference.md), [Docker budget](operations/docker-resources.md), [observability](operations/observability.md), [dashboards and consoles](operations/dashboards.md), [latency budgets](operations/latency-budgets.md), [adding an exchange](operations/adding-new-exchanges.md), [cost model](operations/cost-model.md) |
| [development/](development/) | [setup.md](development/setup.md) and [testing.md](development/testing.md), prerequisites, and how to run the Rust and Python suites; [spine-e2e.md](development/spine-e2e.md), the release and rules spine end to end at every merge point; [golden-path.md](development/golden-path.md), adding a data product; [dbt labs](development/dbt-labs/README.md), six labs: three on the ECB products (a source and a model, an incremental merge with a unit test, a failing test that rolls back), two on Kraken's (`UNNEST WITH ORDINALITY` with window flags, type-2 history from listings) and one on point-in-time joins across domains; [reviewing-dbt-work.md](development/reviewing-dbt-work.md), what to read in a dbt pull request |

## Migration journey

[MIGRATION-JOURNEY.md](MIGRATION-JOURNEY.md), why v1 was replaced, what each phase
shipped, the measured resource / latency / MTTR results, a scorecard of predictions
against reality, and what is still unfinished.

The v1 platform itself is archived at [`legacy/v1/`](../legacy/v1/README.md), including
its 14 runbooks. They describe an architecture that no longer exists. Every archive is indexed in [`legacy/README.md`](../legacy/README.md).
