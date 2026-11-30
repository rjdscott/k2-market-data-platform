"""Emits model.CATALOG_INDEX and model.catalog_path(<product id>) for every product
(contracts/schema/catalog-product.schema.json): reader names only (model.reader_relation), never a
__base name; dbtDocs is model.dbt_docs for a dbt output, null otherwise; a build serving output
has relation null and carries its serves.
Filled by step S18.

Only what the documents state: a policy in words, never the rule that enforces it; examples as
written; lineage edges from the output ports' inputContracts, never guessed from model SQL;
quality rules by name and description, never their queries; join keys from the columns'
relationships, each with its target's product and asOf, the page's "joinable to". Run-time facts (the newest audited
snapshot, test results) are not compiled: the site and k2-api read them through each output's
reader relation at run time, at its testedRef. Files are linked by their path inside the release
(documents/<path>, as the tag approved them); the DCAT-style fields are keywords from tags,
issued from the set's taggedAt and periodicity from the schedule.

lineage.up and lineage.down (I-4, docs/development/phase-001-interfaces.md, "Lineage") are closures
over the release's graph, every product's edges of three kinds (_graph): declared, from the ports;
read, from each model's k2_input calls; model, the dbt manifest's parent_map between two models of
contract tables (model_edges), when `k2gen release --dbt-manifest` gives one (modelEdges compiled),
none without it (notCompiled: CI, the spine's release stage). Only the edges are kept, never the
manifest.
"""

import dataclasses
import json
from collections.abc import Mapping
from typing import Any

from k2gen.checks.sql import model_reads
from k2gen.model import (
    BASE_SUFFIX,
    CATALOG_INDEX,
    DBT_PROJECT,
    DOCUMENTS_DIR,
    LAKE_BUILDS,
    V2_PRODUCT_FILE,
    Model,
    Product,
    RolePolicy,
    Table,
    catalog_path,
    contract_id,
    dbt_docs,
    dbt_model,
    fence,
    reader_relation,
    tested_ref,
)

MODEL_NODE = f"model.{DBT_PROJECT}."  # a model's unique id in the manifest: model.k2.<fence>__<table>


def _listed(items: tuple[str | int, ...], conjunction: str) -> str:
    """`a`, `a or b`, `a, b or c`."""
    words = [str(i) for i in items]
    return words[0] if len(words) == 1 else f"{', '.join(words[:-1])} {conjunction} {words[-1]}"


def in_words(policy: RolePolicy | None) -> str:
    """A role's policy as the catalog page says it: what a reader sees, never the rule text."""
    if policy is None:
        return "every row and column"
    rows = []
    if policy.row_scope:
        rows.append(f"whose {policy.row_scope.column} is {_listed(policy.row_scope.values, 'or')}")
    if policy.delay:
        minutes = policy.delay.minutes
        rows.append(f"whose {policy.delay.column} is at least {minutes} minute{'s' * (minutes != 1)} old")
    parts = [f"only rows {' and '.join(rows)}"] if rows else []
    if policy.mask:
        parts.append(f"{_listed(policy.mask, 'and')} read as null")
    return "; ".join(parts)


def _stated(obj: Any) -> dict[str, Any]:
    """A dataclass's fields the document sets, by the schema's own (one-word) names."""
    return {k: v for k, v in dataclasses.asdict(obj).items() if v is not None}


def _policy(p: RolePolicy) -> dict[str, Any]:
    out: dict[str, Any] = {}
    if p.delay:
        out["delay"] = {"column": p.delay.column, "minutes": p.delay.minutes}
    if p.mask:
        out["mask"] = list(p.mask)
    if p.row_scope:
        out["rowScope"] = {"column": p.row_scope.column, "values": list(p.row_scope.values)}
    return out


def _relation(t: Table) -> str | None:
    """The reader name; None for a build serving table, which only its serving copy holds."""
    return reader_relation(t) if t.build.kind in LAKE_BUILDS else None


def _document(path: str) -> str:
    """A document's path inside the release: what the tag approved, byte for byte."""
    return f"{DOCUMENTS_DIR}/{path}"


def _quality(t: Table) -> list[dict[str, Any]]:
    return [{k: v for k, v in (("name", q.name), ("type", q.type), ("description", q.description), ("metric", q.metric)) if v}
            for q in t.quality]


def _find(tables: dict[str, Table], key: str, where: str) -> Table:
    if key not in tables:
        raise ValueError(f"{where}: names {key}, which no contract of the set declares")
    return tables[key]


def model_edges(model: Model, manifest: Mapping[str, Any]) -> list[tuple[str, str]]:
    """(parent, child) by contract id, sorted: each parent_map edge of `manifest` whose parent and
    child are both models of contract tables (model.k2.<fence>__<table>); seeds, tests, sources and
    macros are left out. The manifest must be `dbt parse`'s of this set's tree (`k2gen dbt-tree`):
    its models exactly the set's dbt tables, each with the set's SQL (dbt keeps the file stripped
    as raw_code), or it is refused, so a release never carries another tree's edges."""
    models = {f"{MODEL_NODE}{dbt_model(p.name, t.name)}": (t.contract_id, p.models[f"{t.name}.sql"])
              for p in model.products for t in p.tables if t.build.kind == "dbt"}
    nodes, parents = manifest.get("nodes"), manifest.get("parent_map")
    if not isinstance(nodes, dict) or not isinstance(parents, dict):
        raise ValueError("--dbt-manifest: not a dbt manifest, it has no nodes or parent_map")
    parsed = {uid for uid in nodes if uid.startswith(MODEL_NODE)}
    if parsed != models.keys():
        raise ValueError(f"--dbt-manifest: its models are not this set's dbt tables (only in the manifest: "
                         f"{sorted(parsed - models.keys())}, only in the set: {sorted(models.keys() - parsed)}); "
                         "parse the tree `k2gen dbt-tree` writes from this set")
    if stale := sorted(uid for uid, (_, sql) in models.items() if str(nodes[uid].get("raw_code", "")).strip() != sql.strip()):
        raise ValueError(f"--dbt-manifest: {', '.join(stale)} parsed from other SQL than this set's; "
                         "parse the tree `k2gen dbt-tree` writes from this set")
    return sorted({(models[parent][0], models[child][0]) for child, of in parents.items() if child in models
                   for parent in of if parent in models})


def _graph(model: Model, by_id: dict[str, Table], modelled: list[tuple[str, str]]) -> list[tuple[str, str, str]]:
    """The release's lineage graph, (from, to, kind) by contract id, sorted, each triple once (I-4):
    declared, each output port's inputContracts entry to the port's table; read, each k2_input
    target a dbt table's model reads (checks.sql.model_reads), and every input port of its product
    when the model holds an expression k2gen cannot read, as checks/access.py reads it; model,
    `modelled` (model_edges)."""
    fences = {fence(p.name): p for p in model.products}
    edges = {(a, b, "model") for a, b in modelled}
    for p in model.products:
        edges |= {(ref.id, port.contract_id, "declared") for port in p.output_ports for ref in port.input_contracts}
        for t in p.tables:
            sql = p.models.get(f"{t.name}.sql") if t.build.kind == "dbt" else None
            if sql is None:  # a code build has no model to read: its declared edges stand for its reads
                continue
            inputs, _, opaque = model_reads(sql)
            read = [contract_id(fences[f].domain, fences[f].name, table) if f in fences else f"{f}/{table}" for f, table in inputs]
            read += [port.contract_id for port in p.input_ports] if opaque else []
            edges |= {(_find(by_id, cid, t.path).contract_id, t.contract_id, "read") for cid in read}
    return sorted(edges)


def _node(t: Table) -> dict[str, Any]:
    domain, _, _ = t.contract_id.split(".")
    return {"id": t.contract_id, "product": t.contract_id.rsplit(".", 1)[0], "domain": domain,
            "relation": _relation(t), "layer": t.layer, "build": t.build.kind}


def _closure(own: set[str], graph: list[tuple[str, str, str]], by_id: dict[str, Table], up: bool) -> dict[str, Any]:
    """Every edge of `graph` (sorted, each (from, to, kind) once) ending at (`up`) or starting from
    a table of `own` or one it reaches against (up) or along the edges; its nodes are those edges'
    endpoints and `own`, sorted by id (I-4)."""
    near: dict[str, set[str]] = {}
    for a, b, _ in graph:
        near.setdefault(b if up else a, set()).add(a if up else b)
    reached, frontier = set(own), list(own)
    while frontier:
        for n in near.get(frontier.pop(), ()):
            if n not in reached:
                reached.add(n)
                frontier.append(n)
    edges = [(a, b, k) for a, b, k in graph if (b if up else a) in reached]
    ids = own | {a for a, _, _ in edges} | {b for _, b, _ in edges}
    return {"nodes": [_node(_find(by_id, i, "lineage")) for i in sorted(ids)],
            "edges": [{"from": a, "to": b, "kind": k} for a, b, k in edges]}


def _product(p: Product, by_id: dict[str, Table], by_path: dict[str, Table], tag: str, issued: str,
             graph: list[tuple[str, str, str]], compiled: bool) -> dict[str, Any]:
    ports = {port.contract_id: port for port in p.output_ports}
    outputs, join_keys = [], []
    for t in p.tables:
        relation = _relation(t)
        columns = []
        for c in t.columns:
            column: dict[str, Any] = {"name": c.name, "type": c.physical_type, "required": c.required,
                                      "primaryKey": c.primary_key, "description": c.description}
            if c.unit:
                column["unit"] = c.unit
            if c.time:
                column["time"] = c.time
            column |= {k: v for k, v in (("logicalType", c.logical_type), ("primaryKeyPosition", c.primary_key_position),
                                         ("classification", c.classification)) if v is not None}
            if c.unique:
                column["unique"] = True
            references = []
            for r in c.relationships:
                file, _, pointer = r.to.partition("#")  # <domain>/<product>/<table>.odcs.yaml#/.../<column>
                target = _find(by_path, f"contracts/{file}", t.path)
                to = {"relation": reader_relation(target), "column": pointer.rsplit("/", 1)[-1]}
                as_of = {"asOf": r.as_of} if r.as_of else {}
                references.append(to | as_of)
                if relation:  # a serving copy has no reader name to join from
                    join_keys.append({"from": {"relation": relation, "column": c.name}, "to": to} | as_of
                                     | ({"asOfColumn": r.as_of_column} if r.as_of_column else {})
                                     | {"product": target.contract_id.rsplit(".", 1)[0]})
            if references:
                column["references"] = references
            columns.append(column)
        offered = {r.role for r in t.roles}
        port = ports.get(t.contract_id)
        outputs.append({
            "contractId": t.contract_id, "relation": relation,
            **({"serves": _stated(port.serves)} if port and port.serves else {}),
            "build": t.build.kind, "testedRef": tested_ref(t) if relation else None, "contractFile": _document(t.path),
            "layer": t.layer, "version": t.version, "purpose": t.purpose, "columns": columns,
            **({"partitioning": list(t.partitioning)} if t.partitioning else {}),
            "retentionDays": t.retention,
            **({"sla": [_stated(sla) for sla in t.sla]} if t.sla else {}),
            **({"quality": _quality(t)} if t.quality else {}),
            "roles": [{"role": r.role, **({"policies": _policy(t.policies[r.role])} if r.role in t.policies else {}),
                       "inWords": in_words(t.policies.get(r.role)),
                       **({"approvers": r.first_level_approvers} if r.first_level_approvers else {})} for r in t.roles],
            "readers": [{"principal": g.principal, "role": g.role} for g in p.grants if g.role in offered],
            "dbtDocs": dbt_docs(p.name, t.name) if t.build.kind == "dbt" else None,
        })

    nodes: dict[str, dict[str, Any]] = {}
    sources = [port.contract_id for port in p.input_ports] + [t.contract_id for t in p.tables]
    sources += [ref.id for port in p.output_ports for ref in port.input_contracts]
    for cid in sources:
        nodes.setdefault(cid, {"id": cid, "product": cid.rsplit(".", 1)[0], "relation": _relation(_find(by_id, cid, p.path))})
    edges = [{"from": ref.id, "to": port.contract_id} for port in p.output_ports for ref in port.input_contracts]

    return {
        "id": p.id, "name": p.name, "domain": p.domain, "version": p.version, "status": p.status,
        **({"lifecycleChange": _stated(p.lifecycle_change)} if p.lifecycle_change else {}),
        "type": p.type, "owner": p.owner, "purpose": p.purpose,
        **{k: v for k, v in (("limitations", p.limitations), ("usage", p.usage)) if v},
        **({"terms": _stated(p.terms)} if p.terms else {}),
        **({"licence": p.licence} if p.licence else {}),
        **({"keywords": list(p.tags)} if p.tags else {}),
        "issued": issued,
        **({"periodicity": p.schedule.cron} if p.schedule else {}),
        "productFile": _document(f"{p.path}/{V2_PRODUCT_FILE}"),
        **({"support": [_stated(s) for s in p.support]} if p.support else {}),
        **({"links": [_stated(link) for link in p.links]} if p.links else {}),
        "inputs": [{"contractId": port.contract_id, "version": port.version,
                    "relation": reader_relation(_find(by_id, port.contract_id, p.path)),
                    "required": port.required, "maxLagMinutes": port.max_lag_minutes} for port in p.input_ports],
        "outputs": outputs,
        **({"examples": [_stated(e) for e in p.examples]} if p.examples else {}),
        "joinKeys": join_keys,
        "lineage": {"nodes": list(nodes.values()), "edges": edges, "modelEdges": "compiled" if compiled else "notCompiled",
                    **{side: _closure({t.contract_id for t in p.tables}, graph, by_id, side == "up") for side in ("up", "down")}},
        "tag": tag,
    }


def _text(path: str, doc: dict[str, Any]) -> str:
    text = json.dumps(doc, indent=2, ensure_ascii=False) + "\n"
    if BASE_SUFFIX in text:  # the schema's relation refuses one; this holds every other field to it
        raise ValueError(f"{path}: holds a {BASE_SUFFIX} name; a reader sees reader names only")
    return text


def emit(model: Model) -> dict[str, str]:
    """Every product's page and the index, modelEdges notCompiled: the emitter shape (A3)."""
    return with_manifest(model, None)


def with_manifest(model: Model, manifest: Mapping[str, Any] | None) -> dict[str, str]:
    """emit's files; `manifest`, dbt parse's of the set's tree, which only `k2gen release
    --dbt-manifest` passes (k2gen.release), adds its model edges to the closures."""
    tables = [t for p in model.products for t in p.tables]
    by_id, by_path = {t.contract_id: t for t in tables}, {t.path: t for t in tables}
    tag = model.provenance.tag
    issued = model.provenance.tagged_at
    graph = _graph(model, by_id, model_edges(model, manifest) if manifest is not None else [])
    files = {catalog_path(p.id): _text(p.id, _product(p, by_id, by_path, tag, issued, graph, manifest is not None))
             for p in model.products}
    if len(files) != len(model.products):
        raise ValueError("two products share an id, so they would share one catalog file")
    index = {"tag": tag, "products": sorted(
        ({"id": p.id, "name": p.name, "domain": p.domain, "status": p.status, "owner": p.owner, "purpose": p.purpose}
         for p in model.products), key=lambda e: e["id"])}
    return {**files, CATALOG_INDEX: _text(CATALOG_INDEX, index)}
