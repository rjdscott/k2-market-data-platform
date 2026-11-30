# ADR-065: Lineage events come from the run itself and are posted after it

**Status:** Accepted
**Date:** 2026-11-30
**Author:** Platform
**Category:** Governance / Orchestration
**Decided by:** the owner, decision D4 of the
[phases 006 and 007 build breakdown](../research/2026-11-29-phases-006-007-build-breakdown.md)
(2026-11-29 and 2026-11-30), with R1 of 2026-11-30 (a topic of its own) and the default kept on plan
006's open question (keep OpenLineage beside the lineage the release already compiles). Plan 006 names
this ADR.
**Evidence:** `scripts/verify/openlineage-path.sh` (the Airflow side on a throwaway Airflow) and
`scripts/verify/dbt-ol-path.sh` (the dbt side) on the B1 branch; `scripts/verify/run-path.sh` claim 24
inside `make spine-e2e` on the serving branch, `run-path: 24 PASS, 0 FAIL`; live from release
`v3.0.0-alpha.8-rc.2-904066994831`, deployed 2026-11-30 at 09:47 UTC.

---

## In plain words

**Each product run reports what it read and wrote in OpenLineage, an open event format, and the
run's last task delivers those reports to a topic the platform lands like any other.** The release
already knows which products feed which, from their documents and dbt's model graph; what it cannot
know is what a given run actually did. Airflow and dbt both have OpenLineage emitters; we write their
events to files, and the task that already writes each run's record posts them to Redpanda through
its HTTP proxy, so the dbt container needs no new network. A failed delivery fails that task, which
raises an alert, but never the run. The cost: one more package in two images and a task that can now
fail after the data is published. Nothing to decide; the owner decided it.

---

## Context

### Terms, for a reader new to them

- **OpenLineage.** An open standard for lineage events: a **run event** says that a **job** (named in
  a **namespace**) started, completed or failed a **run** (a UUID), with the **datasets** it read and
  wrote, and may name a **parent** run. The platform vendors the event schema, version 2-0-2, as
  `contracts/schema/openlineage-2-0-2.json`.
- **The emitters.** `apache-airflow-providers-openlineage` (2.20.1 in the Airflow image) emits events
  for each task and DAG run; `openlineage-dbt` (1.55.0 in `dbt/uv.lock`) turns what dbt wrote after a
  build (`manifest.json`, `run_results.json`) into events for the dbt command and each model and test.
  An emitter sends through a **transport**: HTTP, Kafka, or a **file** per event.
- **The run path.** Each product's DAG ([glossary](glossary.md#airflow-dag-and-cosmos)): `resolve`
  pins a release, then fetch or load, audit, publish, `build` (a `dbt-runner` one-shot running the dbt
  wrapper, [ADR-062](ADR-062-dbt-builds-silver-and-gold-per-product-through-one-wrapper.md)), expire,
  and `record`, which writes the run records on every outcome. `record` is an Airflow **teardown**:
  it runs whatever happened, and its failure does not change the run's state.
- **The release's lineage.** k2gen compiles each product's catalog document with its declared edges
  (output ports' inputs), each model's reads, and, since phase 006, the edges of dbt's manifest, and
  the closures up and down over the whole release ([glossary](glossary.md#lineage)).
- **Redpanda's HTTP proxy.** Redpanda serves a REST endpoint, `redpanda:8082`, that produces a JSON
  record to a topic from a plain HTTP `POST`.

### What forced the decision

Plan 006 asks for OpenLineage events from Airflow and dbt, landed like usage, and left it to the owner
whether to keep that source at all, since the ports, the manifest and the run records already give
lineage across domains. The owner kept it (D4). How it reaches the lake was constrained:

1. **The dbt runner has no route to Redpanda.** It is a one-shot on the network its build needs; a
   Kafka or HTTP transport from inside it would put it on `k2-net` beside the broker.
2. **An emitter must never fail a run.** Every soaked task runs the provider; a lineage fault that
   failed a build would make the data path depend on a governance feature.
3. **A lost event must be seen.** An emitter that fails quietly gives a lineage table with holes no one
   notices.
4. **One topic, one product.** Usage already has its topic and product
   ([ADR-064](ADR-064-query-usage-from-trinos-own-event-listener.md)); a topic is read by one product.

---

## Decision

**We will emit OpenLineage from the run path, the Airflow provider for each task and DAG run and
openlineage-dbt's processor for each build, write every event to a file, and have each run's `record`
task post them one by one to topic `k2.governance.openlineage` through Redpanda's HTTP proxy, failing
as a task (never the run) when one is not delivered; the product `governance.lineage-events` lands
them, because only the run knows what it did, and this delivery adds no network to the dbt runner and
no failure to the data.** Scope: the run path's DAGs; deploys, `make rebuild` outside Airflow and
manual queries emit nothing.

1. **Airflow.** The provider, under Airflow 3.3.2's constraints file, with `AIRFLOW__OPENLINEAGE__NAMESPACE=k2`
   and the file transport, `append: false`, writing each event to a file of its own under
   `/var/lib/k2/openlineage/events/` on volume `k2-openlineage`, which only `airflow-scheduler` mounts
   (LocalExecutor runs every task there). The factory's Spark and one-shot tasks give the provider
   their datasets from their results; that method catches everything and returns nothing on error.
2. **dbt.** The build task passes the provider's run id of its own task to the wrapper as
   `--openlineage-parent k2/<dag_id>.build/<uuid>`. After dbt returns, the wrapper runs openlineage-dbt's
   artifact processor (not the `dbt-ol` command, which would run dbt itself) in a **forked child** it
   kills after 10 s, and puts the events in its result line under `openlineage`, at most 512 KiB, over
   it a count. The events never touch a file or the network inside the dbt runner, and no exit code
   depends on them.
3. **Delivery, by `record`.** After writing the run's rows, each task row carrying the run id of its
   task's events (`openlineage_run_id`, a column the run record had reserved, null until now), `record`
   writes the build's events into the spool, claims the run's files by atomic rename, posts each alone
   to `http://redpanda:8082/topics/k2.governance.openlineage` with the standard library and a 10 s
   timeout, and deletes it on a 2xx. A failed post leaves the file claimed for a later `record`; files
   left over an hour are swept by the next. `record` then fails as a task when a post failed, a task of
   the run has no event, or the build's events were dropped over the cap: `AirflowTaskFailed` fires.
4. **The product** `governance.lineage-events`: the Kafka connector, JSON payload, hourly at minute
   43; silver `run_event`, a dbt table over the 90 days before the build, one row per event identity
   (namespace, job, run, event type, time), so a repost adds nothing, and only events that validate
   against the vendored schema from the platform's two producers. Readers: `svc.catalog` alone; the
   catalog site's run-facts file carries each product's newest jobs, and `GET /v1/lineage/{product}`
   serves them beside the compiled closure. Dataset names can be base namespaces, which is why no reader holds it.

---

## Rationale

- **Files, then one poster.** The file transport cannot fail on the network; the poster is a task
  that already runs on every outcome and already fails loudly. The dbt runner gains no network and no
  credential.
- **A forked child for dbt.** openlineage-dbt runs after dbt has returned and cannot change its exit;
  killed at 10 s and imported only there, a broken or slow processor costs the events and nothing
  else.
- **Fail the task, not the run.** The data is published before `record` runs; a delivery fault is a
  governance fault, surfaced by the alert every task failure already raises.
- **Keep OpenLineage beside the compiled lineage.** The compiled closure says what may feed what; the
  events say what a given run read and wrote, in a format other tools read.

---

## Alternatives Considered

| Option | Why not |
|--------|---------|
| No OpenLineage: rely on ports, the dbt manifest and run records (plan 006's open question) | Says what may feed what, not what a run did; the owner kept the events (default as written) |
| The emitters' own HTTP or Kafka transport, straight to Redpanda | The dbt runner would join `k2-net`; a network fault inside a task becomes the emitter's to handle (D4: no new network for the dbt runner) |
| The `dbt-ol` command around `dbt build` | It runs dbt itself and its setup runs before dbt; whether it could sit beside dbt-core 1.12.7 under the runner's pins was contingent question C2, and the processor in process was the fallback taken |
| Usage and lineage on one governance topic (plan 006's text) | A topic is read by one product (R1) |
| The provider off by default, on when ready | The 48-hour soak would not run it (the breakdown's wave 0) |

---

## Consequences

**Easier:** each run record row joins its OpenLineage run by `openlineage_run_id`; the run-facts file and
the lineage route carry each product's newest jobs; other OpenLineage tools can read `run_event`.

**Harder:** `record` can now fail after a run that published, which an operator reads as a lineage
problem, not a data one ([airflow-scheduling.md](../runbooks/airflow-scheduling.md) section 2). A
release that adds the topic must have it created before the deploy
([deploy-a-release.md](../runbooks/deploy-a-release.md) section 9): on 2026-11-30 the first live
deploy of this batch ran before the topic existed, and `lineage_events.load` and the `record` task of
two products failed once until `redpanda-init` ran.

**Committed to:** job namespace `k2`; Trino's dataset naming (`trino://trino:8443`,
`<catalog>.<schema>.<table>`); the result line's `openlineage` key and its 512 KiB cap; the spool's
layout (`events/`, `claimed/<dag_id>__<run_id>/`, `unparsed/`).

**Risks:** Redpanda's HTTP proxy has no login and the broker no ACLs, so anything on `k2-net` can post
a false event; silver keeps only events of the vendored shape from the two pinned producers, and its
build warns on what it left out, but a well-formed false event is still a claim, not proof. A provider
upgrade can change event shapes.

**What is not yet verified:** the provider's cost per task under the five-minute chain over a full
soak (the breakdown's 200 s chain rule, read by `scripts/verify/chain_times.py`); the lineage landing's
growth over a month against the 2 GiB line of contingent question C3.

**Revisit when:** a run's events pass 512 KiB (its `record` fails naming `dropped`); Redpanda gains ACLs
or its proxy a login; the chain's p90 passes 200 s with the provider on; or an OpenLineage consumer
outside the platform is wanted (then a transport to it, still from the spool).

---

## References

- Plan [`006-catalog-metadata-lineage-usage.md`](../plans/2026-11-26-unified-product-platform/006-catalog-metadata-lineage-usage.md),
  "Lineage"; the [build breakdown](../research/2026-11-29-phases-006-007-build-breakdown.md), D4, R1,
  C2, the defaults' "Lineage".
- Frozen interface: [`phase-001-interfaces.md`](../development/phase-001-interfaces.md), "Lineage"
  (the closures, the route, the run-facts file, the OpenLineage path).
- Code: `docker/airflow/dags/factory.py` (`Record`, `openlineage_parent`, `lineage_facets`),
  `docker/dbt-runner/k2_dbt.py` (`processed`, `lineage`, `capped`), `contracts/governance/lineage-events/`,
  `docker-compose.yml` (`k2-openlineage`, the Airflow environment).
- Chapter [26](../architecture/26-metadata-usage-and-lineage.md), "Lineage".
