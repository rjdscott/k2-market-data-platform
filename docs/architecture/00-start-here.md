# 00. Start here

> **You will learn** how this book is organised and where to jump in.
> **Read this if** you are new to the repo.
> **Before this** nothing.

The target the platform is being rebuilt toward is in [chapter 20](20-target-data-product-platform.md); chapters 01 to 19 describe what runs today. The v3 lake ingest retired on 2026-11-26: chapters 08 and 09 are archived in [`legacy/v3-lake-ingest/`](../../legacy/v3-lake-ingest/), each leaving a one-paragraph stub, and the chapters that described it carry a dated status note.

`docs/architecture/` is written as a book: numbered chapters in the order a new joiner
should meet them, each one openable on its own. Every chapter starts with three lines: what you
will learn, who should read it, what to read first, so you can skip.

**The journey.** Chapter 01 says what the platform is for and what it refuses to be.
Chapters 02–03 explain the market-data and data-engineering ideas the rest assumes.
04 is the whole system on one page. 05–11 walk the data path in order: venue socket,
capture process, wire contracts, lake ingest, lake layers, served tier, observability.
12–17 are the design references those chapters cite: strategy, schema, partitioning,
capacity, failure modes, scale-out. 18 is the layer above the tables: domains, data products,
their owners and contracts. 19 is where those products are stored and who may write them. 20 is
the target; 21 to 23 and 25 describe it as it is built: releases and deploy, access and identity,
crypto as products, and joins across domains (24 is held for a later plan's chapter). A1 is the
versions table.

**Four reading paths.**

| You are | Read |
|---|---|
| New to the platform | 01 → 04 → 05 → 19 → 20, then 02–03 when a term bites |
| Reviewing the engineering | 04 → 16 → 20, then the ADRs each chapter cites |
| On call | 11 → 16 → [`../runbooks/`](../runbooks/README.md) |
| Adding or owning a data product | 18 → 19 → 20 → 25 → [`../development/golden-path.md`](../development/golden-path.md) |

**Conventions.** Every number cites [`../benchmarks/`](../benchmarks/README.md); every
decision cites [`../adr/`](../adr/README.md); every practice names the file, test or alert
that enforces it. Diagrams are Mermaid, top to bottom. If a page and the code disagree,
the code is right and the page has a bug, open a PR.
