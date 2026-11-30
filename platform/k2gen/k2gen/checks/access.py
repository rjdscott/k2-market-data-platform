"""Access checks (A9, A10; ARCHITECTURE-V2 4.6; ADR-061 and its gate).

Every finding is an error, on the document that has to change. The documents are read through
`model.parse`; `checks.run` runs this after `docs`, so they are schema-valid here.

**Declarations.** Principal ids are unique (`access.principal-duplicate`). A table offers only
declared roles (`access.role-undeclared`); its `policies` name only roles it offers
(`access.policy-role-not-offered`: a misspelt role would leave the real one with no policy) and
only its own columns (`access.policy-column-unknown`: a misspelt mask leaves the column shown); a
role's `requires` are set for it on every table offering it (`access.role-requirement-unmet`).
The role order in roles.yaml (`within`) names declared roles, never the role itself, with no cycle,
and `public_reader` is within none (`access.role-within-invalid`, A6 of the 2026-11-28 review).
`R within S` lets an output offer R over an input offering only S: with R `public_reader`, whose
holders may take data off the platform, data an input offered only inside it would leave. The other
way is allowed: an output offering an internal role over an input offering `public_reader` is held
to that role's policy there, and nothing leaves. A delay's column is `timestamp(6) with time zone` (`access.delay-type`): Trino compares any other
time type with `current_timestamp` in the reader's own session time zone, which a reader may set,
so a `timestamp(6)` or `date` delay moves with it, and a `time(6)` one fails every read. A row
scope's column is an identity partition field of its table (`access.row-scope-unpartitioned`):
Trino prunes files by the reader's predicates too, and the processed-row count it reports shows
what a file not pruned holds, so an out-of-scope row sharing a file with visible ones gives its
values away to a binary search; partitioned by that column, its files are pruned by the scope
alone (ADR-061's Outcome of 2026-11-26). A connector (bronze) table offers no role
(`access.connector-role`): SELECT on an Iceberg table reads every ref and snapshot of it, the
write-audit-publish branch's unaudited rows included, so readers reach bronze through a dbt
output.

**Grants.** A grant names a declared principal (`access.grant-unknown-principal`) and a declared
role (`access.grant-unknown-role`) that a table of the product offers
(`access.grant-role-not-offered`); a principal holds at most one role per product
(`access.grant-two-roles`, DECISIONS-FINAL O1a). A deprecated product takes no grant the previous
release did not hold (`access.grant-new-on-deprecated`, ADR-055 part 4: no new reader). A grantee is a consumer, so it is never a
principal the platform's patterns match (`model.PIPELINE_PRINCIPALS`, `BUILD_CATALOG_PRINCIPALS`,
`READER_CATALOG_ALL`, `READER_NAMESPACE_OWNERS`, `RETENTION_PROPERTY_PRINCIPALS`, `REFS_READERS`):
those hold writer rights, CALL or the statistics property (`access.grant-to-platform`). And no
declared principal falls under a platform pattern by accident: `dbt_<x>` and `pub_<x>` match
`dbt_.*` and `pub_.*`, so `<x>` must be a product's fence, and a partner (`kind: partner`, another
organisation's service) matches none of the platform's patterns, so it holds only the reader roles
its grants give it (`access.principal-collides`).

**Inheritance: "at least as strict".** For an output O, a role R that O offers, and each input I
that O derives from (the contracts its output port lists in `inputContracts`, a sibling table of
the product replaced by what that sibling derives from; every input port of the product when it
lists none), and each input O's model reads, O's policy for R is at least as strict as I's when:

- role: I offers R, or, where it does not, a role that roles.yaml declares R `within` (a role whose
  holders see no less: `delayed_reader` within `full_reader`), and then each such role's policy on I
  stands in for R's in the three rules below. A role I offers neither itself nor through a
  declaration is I's strictest policy, no access at all, so O may not offer it either
  (`access.inherit-role`), and an input offering no role blocks every role of O. The order is only
  what roles.yaml declares, one pair at a time: no chain is followed, and a role declared within
  none (`public_reader`, whose holders may take data off the platform) is comparable only to itself;
- delay: if I delays R by m minutes on column c, O delays R by at least m minutes, on a column
  never earlier than I.c (`access.inherit-delay`): I.c passed through, or a column declaring
  `neverEarlierThan` I.c (below);
- mask: if I masks column x for R, every column of O declared to derive from I.x is masked for R
  on O; a masked column may also reach O through no column at all (`access.inherit-mask`);
- row scope: if I scopes R to values V on column c, O scopes R to a subset of V, on I.c passed
  through (`access.inherit-row-scope`).

These three are all a policy holds (model.RolePolicy), so they are all "at least as strict"
compares: more minutes on a column never earlier than the input's, every derived column masked or
none, a subset of values on the input's own column.

**Derived is not equal** (the 2026-11-29 review): candles' window_start and window_end both derive
from trade_ts, and a delay on window_start shows a day's candle while its trades are seconds old.
A column passes I.c through when its one `transformSourceObjects` entry is I.c, or a column of its
product's tables that passes I.c through, each a column of its own name, and no
`transformLogic` or `transformDescription` on the way says it is transformed. Any other column
carries a delay only by declaring `neverEarlierThan: {input: I.c, latest: L}` (k2-v2.schema.json),
L another column of O derived from I.c holding each row's latest I.c, on a table dbt builds:
model.never_earlier_proof compiles it into a dbt test of the column >= L on every row, which fails
the build before its rows are published. A row scope has no such proof, so only I.c passed through
carries one.

**What a model reads** (A1 of the 2026-11-28 review: the port's list is the author's claim, and
Trino lets a builder read every input port of its product): each `k2_input` target of O's model,
and of each sibling model it reaches through `ref()`, read by `sql.model_reads`; an expression that
module cannot name stands for every input port. A registered transform (build `{code: name@major}`)
is code k2gen does not read at all, so it reads every input port of its product: it is held to the
policy of each and lists each in its port (plan 005: a registered transform as strict as any
input). One the port does not declare is `access.input-undeclared`, on the product file, naming the
model, the input and the chain. One declared and never read is no finding: it only adds a floor.

A role I offers with no policy constrains nothing. **Derivation** is the column's ODCS
`transformSourceObjects`, each entry `<contract id>.<column>` of an input, or of a table of O's own
product (gold from its silver, a column from another of its table), which the rules follow to the
input columns that one derives from. SQL does not tell it (a column may be computed from any other),
so the conservative rule: where a policy needs a derivation the documents do not declare, on O's
column or on any own column on the way, the check does not guess but asks for it
(`access.inherit-undeclared`): for a delay or a row scope, on the column of O that carries it; for
a mask, on every column of O not masked for R, since any of them might be computed from the masked
one. An entry naming no column of an input of O or of its product's tables is
`access.lineage-unknown`: a misspelt entry would leave a column computed from a masked one shown.
What stays the author's claim: a declared derivation, a pass-through, and that a neverEarlierThan's
L is each row's latest I.c (for candles last_trade_at, max(trade_ts), which the product's unit tests
hold); the generated test proves only the column >= L. A product's own tables (silver from its
bronze) are not inputs: no document states that derivation, and one owner writes both policies.

**Coverage** (A9, the gate's rows; on `tests/access/expectations.yaml`). Hand-written rows must
exist for (`access.expectation-missing`):

- each table in a lake build and each role it offers that someone holds on its product: a read
  row by a holder, at the table's reader name (`model.reader_relation`); when the role has a
  policy, every such row asserts it, masked columns listed, `minRowAgeMinutes` at least the delay,
  a `mustNotAppear` for a row scope, and at least one of them a `mustAppear`, the positive
  assertion a table that built no rows fails (`access.expectation-weak`);
- each reader view of a dbt or code output that nobody holds a role on: some row naming it; no
  row for its day-slot views (I-9, `<view>__asof_<i>`), which carry its policy: its rows cover
  them, and a read row written on one is held to that policy as the view's rows are;
- each such output's base (`model.input_relation`), each seed's table in the base
  (`<domain>.<fence>__base.<stem>`, model.dbt_seed), each bronze table that offers no role, and
  each connector product's landing (`landing_files`, `landing` for kafka): a denied row, by a
  principal holding a role on the product when anyone does, since a denial to a stranger proves
  only the absence of a grant;
- once a set has a reader catalog: the statistics property denied by `SET SESSION` (gate h1.23) and
  by the session header (h1.24); a view planted in a product's reader namespace under a name no
  table or day slot has, denied (the foreign definer view, h1.31); `CREATE OR REPLACE VIEW` on a view's build
  name denied to the product's builder (h1.12) and to `svc.platform` (h1.33).

A row's principal must be declared (`access.expectation-unknown-principal`), unless the row expects
a denial: "an unknown user is refused" is a row worth writing. A row that expects success as an
undeclared principal proves nothing and fails. The gate's other rows (the publisher's write
floor, owner transfer, `table_changes`, time travel on a view, probes, drift) are the owner's to
write and S20's to run; this check does not require them.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from k2gen import model
from k2gen.checks import sql
from k2gen.model import DocumentSet, Finding

_KINDS = {"roles", "principals", "grants", "contract", "product", "expectations"}
# The one type a delay's filter compares as an instant, whatever the reader's time zone (the
# rules suite's c1 rows; emit/trino_rules.DELAY_TYPE refuses the rest again).
_DELAY_TYPE = "timestamp(6) with time zone"
_PLATFORM = (*model.PIPELINE_PRINCIPALS, *model.BUILD_CATALOG_PRINCIPALS, *model.READER_CATALOG_ALL,
             *model.READER_NAMESPACE_OWNERS, *model.RETENTION_PROPERTY_PRINCIPALS,
             *(re.escape(p) for p in model.REFS_READERS))
_VIEW_BUILDS = ("dbt", "code")
PUBLIC_ROLE = "public_reader"  # whose holders may take data off the platform (roles.yaml): within no role
_READER_CATALOG_BUILDS = ("dbt", "code", "platform")


@dataclass
class _Product:
    path: str  # contracts/<domain>/<name>
    domain: str
    name: str
    doc: dict[str, Any]
    tables: dict[str, dict[str, Any]] = field(default_factory=dict)  # contract path -> contract
    grants: list[dict[str, Any]] = field(default_factory=list)


def _err(code: str, path: str, message: str) -> Finding:
    return Finding(f"access.{code}", "error", path, message)


def _props(doc: dict[str, Any]) -> dict[str, Any]:
    return {p["property"]: p["value"] for p in doc.get("customProperties", [])}


def _build(contract: dict[str, Any]) -> str:
    value = _props(contract)["build"]
    return "code" if isinstance(value, dict) else str(value)


def _offered(contract: dict[str, Any]) -> list[str]:
    return [r["role"] for r in contract.get("roles", [])]


def _policies(contract: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return dict(_props(contract).get("policies", {}))


def _columns(contract: dict[str, Any]) -> list[dict[str, Any]]:
    return list(contract["schema"][0]["properties"])


def _table(contract: dict[str, Any]) -> model.Table:
    """Just enough of a model.Table for the relation helpers, which dispatch on id and build."""
    return model.Table(path="", contract_id=contract["id"], name=contract["name"], version="", physical_name="",
                       purpose="", owner="", layer="gold", build=model.Build(_build(contract), None),  # type: ignore[arg-type]
                       backup="rebuild", retention=None, partitioning=(), sort=(), columns=(), roles=(),
                       policies={}, quality=(), sla=())


def _platform(principal: str) -> bool:
    return any(re.fullmatch(p, principal) for p in _PLATFORM)


def check(docs: DocumentSet, previous: DocumentSet | None) -> list[Finding]:
    parsed = {p: model.parse(p, b) for p, b in docs.documents.items() if model.document_kind(p) in _KINDS}
    roles: dict[str, Any] = parsed.get(model.ROLES, {}).get("roles", {})
    declared = parsed.get(model.PRINCIPALS, {}).get("principals", [])
    principals = [p["id"] for p in declared]
    partners = {p["id"] for p in declared if p["kind"] == "partner"}
    rows: list[dict[str, Any]] = parsed.get(model.EXPECTATIONS, {}).get("expectations", [])
    products: dict[str, _Product] = {}
    for path, doc in parsed.items():
        if model.document_kind(path) == "product":
            directory = path.rsplit("/", 1)[0]
            _, domain, name = directory.split("/")
            products[directory] = _Product(directory, domain, name, doc)
    for path, doc in parsed.items():
        product = products.get(path.rsplit("/", 1)[0])
        if product and model.document_kind(path) == "contract":
            product.tables[path] = doc
        elif product and model.document_kind(path) == "grants":
            product.grants = list(doc.get("grants", []))
    return [*_declarations(roles, principals, partners, products), *_grants(roles, principals, products),
            *_deprecated(products, previous), *_inheritance(roles, products, docs.documents),
            *_coverage(principals, products, rows)]


def _declarations(roles: dict[str, Any], principals: list[str], partners: set[str], products: dict[str, _Product]) -> list[Finding]:
    out = [_err("principal-duplicate", model.PRINCIPALS, f"principal {p} is declared {principals.count(p)} times; declare it once")
           for p in sorted({p for p in principals if principals.count(p) > 1})]
    out += _role_order(roles)
    fences = {model.fence(p.name) for p in products.values()}
    for p in principals:
        for prefix, what in (("dbt_", "builder"), ("pub_", "publisher")):
            if p.startswith(prefix) and p.removeprefix(prefix) not in fences:
                out.append(_err("principal-collides", model.PRINCIPALS,
                                f"{p} matches the platform pattern {prefix}.*, which every {what} has (builder, publisher and "
                                f"pipeline rights in Trino's rules), but no product has fence {p.removeprefix(prefix)}; "
                                f"name a consumer p.<name> or svc.<name>"))
    for p in sorted(partners):
        if _platform(p):
            out.append(_err("principal-collides", model.PRINCIPALS,
                            f"{p} is a partner, and its id matches the platform's patterns in k2gen.model, which give writer "
                            f"rights, CALL or the statistics property; a partner holds only the reader roles its grants give it, "
                            f"so give it a svc.<name> of its own"))
    for product in products.values():
        for path, t in product.tables.items():
            columns = {c["name"] for c in _columns(t)}
            offered = _offered(t)
            for role in offered:
                if role not in roles:
                    out.append(_err("role-undeclared", path, f"{t['id']} offers role {role}, which contracts/access/roles.yaml does not declare"))
            for role, policy in _policies(t).items():
                if role not in offered:
                    out.append(_err("policy-role-not-offered", path,
                                    f"{t['id']} sets a policy for {role} but does not offer it (roles: {', '.join(offered) or 'none'}); "
                                    f"a misspelt role leaves the offered one with no policy"))
                named = [policy[k]["column"] for k in ("delay", "rowScope") if k in policy] + list(policy.get("mask", []))
                for column in sorted(set(named) - columns):
                    out.append(_err("policy-column-unknown", path,
                                    f"{t['id']}'s policy for {role} names column {column}, which the table does not have; "
                                    f"a misspelt column leaves the real one unprotected"))
                types = {c["name"]: c["physicalType"] for c in _columns(t)}
                if "delay" in policy and types.get(column := policy["delay"]["column"], _DELAY_TYPE) != _DELAY_TYPE:
                    out.append(_err("delay-type", path,
                                    f"{t['id']}'s delay for {role} is on {column}, a {types[column]}: Trino compares it with "
                                    f"current_timestamp in the reader's own session time zone, which the reader sets, so the delay "
                                    f"moves with it; delay on a {_DELAY_TYPE} column"))
                partitioning = _props(t).get("partitioning", [])
                if "rowScope" in policy and (column := policy["rowScope"]["column"]) in columns and column not in partitioning:
                    out.append(_err("row-scope-unpartitioned", path,
                                    f"{t['id']}'s row scope for {role} is on {column}, which is not an identity partition field "
                                    f"(partitioning: {partitioning or 'none'}): an out-of-scope row in a file with visible ones "
                                    f"shows its values through the processed-row count; add {column} to partitioning"))
            if _build(t) == "connector" and offered:
                out.append(_err("connector-role", path,
                                f"{t['id']} is a connector table offering {', '.join(offered)}: SELECT on it reads every ref and "
                                f"snapshot, the audit branch's unaudited rows included; offer the role on a dbt output built from it"))
            for role in offered:
                missing = [k for k in roles.get(role, {}).get("requires", []) if k not in _policies(t).get(role, {})]
                if missing:
                    out.append(_err("role-requirement-unmet", path,
                                    f"{t['id']} offers {role}, which requires {', '.join(missing)} (roles.yaml), and sets none for it"))
    return out


def _role_order(roles: dict[str, Any]) -> list[Finding]:
    out = []
    within = {r: [w for w in d.get("within", []) if w in roles and w != r] for r, d in roles.items()}
    for role, d in roles.items():
        for other in d.get("within", []):
            if other == role or other not in roles:
                out.append(_err("role-within-invalid", model.ROLES, f"{role} is within {other}, "
                                f"{'itself' if other == role else 'which roles.yaml does not declare'}; name another declared role"))
        if role == PUBLIC_ROLE and d.get("within"):
            out.append(_err("role-within-invalid", model.ROLES, f"{role} is within {', '.join(d['within'])}: its holders may take data "
                            f"off the platform, so an output may offer it only over an input offering it too; declare it within none"))
        seen, todo = set(), list(within[role])
        while todo:
            r = todo.pop()
            if r not in seen:
                seen.add(r)
                todo += within[r]
        if role in seen:
            out.append(_err("role-within-invalid", model.ROLES, f"{role} is within itself through a cycle of within; the order runs one way"))
    return out


def _grants(roles: dict[str, Any], principals: list[str], products: dict[str, _Product]) -> list[Finding]:
    out = []
    for product in products.values():
        path = f"{product.path}/grants.yaml"
        offered = {r for t in product.tables.values() for r in _offered(t)}
        held: dict[str, list[str]] = defaultdict(list)
        for g in product.grants:
            principal, role = g["principal"], g["role"]
            held[principal].append(role)
            if principal not in principals:
                out.append(_err("grant-unknown-principal", path, f"{principal} is not declared in {model.PRINCIPALS}"))
            if role not in roles:
                out.append(_err("grant-unknown-role", path, f"{principal}'s role {role} is not declared in {model.ROLES}"))
            elif role not in offered:
                out.append(_err("grant-role-not-offered", path,
                                f"{principal} is granted {role}, which no table of {product.name} offers "
                                f"(offered: {', '.join(sorted(offered)) or 'none'})"))
            if _platform(principal):
                out.append(_err("grant-to-platform", path,
                                f"{principal} is a platform principal (it matches the platform's patterns in k2gen.model): it holds "
                                f"writer rights, CALL or the statistics property, so it is never a consumer; grant a p.<name> or "
                                f"svc.<name> of its own"))
        for principal, held_roles in held.items():
            if len(held_roles) > 1:
                out.append(_err("grant-two-roles", path,
                                f"{principal} holds {', '.join(held_roles)} on {product.name}; a principal holds one role per product"))
    return out


def _deprecated(products: dict[str, _Product], previous: DocumentSet | None) -> list[Finding]:
    """A grant on a deprecated product that the previous release did not hold. No previous
    release: every product is new there, so none is deprecated yet in a release."""
    if previous is None:
        return []
    out = []
    for product in products.values():
        if product.doc["status"] != "deprecated":
            continue
        path = f"{product.path}/grants.yaml"
        before = previous.documents.get(path)
        held = {(g["principal"], g["role"]) for g in (model.parse(path, before).get("grants", []) if before else [])}
        for g in product.grants:
            if (g["principal"], g["role"]) not in held:
                out.append(_err("grant-new-on-deprecated", path,
                                f"{product.name} is deprecated and takes no new reader (ADR-055 part 4), but {g['principal']} is "
                                f"granted {g['role']}, which the previous release did not hold; grant its successor instead"))
    return out


def _inputs(product: _Product, contract: dict[str, Any], seen: frozenset[str] = frozenset()) -> list[str]:
    """The inputs `contract` derives from. A sibling its port lists (silver from its own bronze) is
    not an input, but what the sibling derives from is, so it is followed, never dropped."""
    siblings = {t["id"]: t for t in product.tables.values()}
    for port in product.doc.get("outputPorts", []):
        if port.get("contractId") == contract["id"] and port.get("inputContracts"):
            found: list[str] = []
            for cid in (c["id"] for c in port["inputContracts"]):
                if cid not in siblings:
                    found.append(cid)
                elif cid not in seen | {contract["id"]}:
                    found += _inputs(product, siblings[cid], seen | {contract["id"]})
            return list(dict.fromkeys(found))
    return [p["contractId"] for p in product.doc.get("inputPorts", [])]


def _reads(product: _Product, contract: dict[str, Any], documents: Mapping[str, bytes], fences: dict[str, _Product],
           seen: frozenset[str] = frozenset()) -> dict[str, str]:
    """Each input `contract`'s model reads, to the chain that reaches it: every k2_input target, a
    sibling's through the product's own ref() chain included. An expression k2gen cannot read
    (sql.model_reads) stands for every input port of the product, all that Trino lets its builder
    read."""
    if _build(contract) == "code":  # no code is read: its fence is every input port of its product
        code = _props(contract)["build"]["code"]
        return {p["contractId"]: f"build {{code: {code}}}, a registered transform k2gen cannot read, so any input port"
                for p in product.doc.get("inputPorts", [])}
    here = f"models/{contract['name']}.sql"
    text = documents.get(f"{product.path}/{here}")
    if _build(contract) != "dbt" or text is None:
        return {}
    inputs, refs, opaque = sql.model_reads(text.decode("utf-8", errors="replace"))
    own = {t["name"]: t for t in product.tables.values()}
    seen = seen | {contract["name"]}
    out: dict[str, str] = {}

    def follow(table: str, how: str) -> None:
        if table in own and table not in seen:
            for cid, chain in _reads(product, own[table], documents, fences, seen).items():
                out.setdefault(cid, f"{here}: {how} -> {chain}")

    for fence, table in inputs:
        p = fences.get(fence)
        if p is product:
            follow(table, f"k2_input('{fence}', '{table}')")
        else:
            out.setdefault(model.contract_id(p.domain, p.name, table) if p else f"{fence}/{table}", f"{here}: k2_input('{fence}', '{table}')")
    for name in refs:  # a seed, or another product's model (sql.foreign-read), has no model here to follow
        follow(name.removeprefix(model.fence(product.name) + "__"), f"ref('{name}')")
    for code in opaque:
        for port in product.doc.get("inputPorts", []):
            out.setdefault(port["contractId"], f"{here}: {{{{ {code} }}}}, which k2gen cannot read, so any input port")
    return out


def _lineage(column: dict[str, Any], own: dict[str, dict[str, Any]], seen: frozenset[str] = frozenset()) -> set[str] | None:
    """The input columns `column` derives from: its transformSourceObjects, an entry naming a
    column of a table in `own` (its product's, its own table included) replaced by what that column
    derives from. None, the safe side, when a column on the way declares no derivation, is not in
    its table, or is reached twice (a cycle): the rules then ask for the derivation
    (access.inherit-undeclared) rather than read part of one as all of it."""
    sources = column.get("transformSourceObjects")
    if sources is None:
        return None
    out: set[str] = set()
    for source in sources:
        cid, _, name = source.rpartition(".")
        if cid not in own:
            out.add(source)
            continue
        found = next((c for c in _columns(own[cid]) if c["name"] == name), None)
        derives = None if found is None or source in seen else _lineage(found, own, seen | {source})
        if derives is None:
            return None
        out |= derives
    return out


def _unknown_lineage(path: str, o: dict[str, Any], derives_from: dict[str, dict[str, Any] | None]) -> list[Finding]:
    """Each entry of O's transformSourceObjects naming no column of `derives_from`: O's inputs and
    its product's tables, None for an input the set does not hold (docs' finding, not this one)."""
    out = []
    for column in _columns(o):
        for source in column.get("transformSourceObjects", []):
            cid, _, name = source.rpartition(".")
            table = derives_from.get(cid)
            if cid in derives_from and (table is None or name in {c["name"] for c in _columns(table)}):
                continue
            what = f"{cid} has no column {name}" if cid in derives_from else f"{cid} is neither an input of {o['id']} nor a table of its product"
            out.append(_err("lineage-unknown", path,
                            f"{o['id']}.{column['name']} derives from {source}, but {what}: a misspelt derivation leaves a column "
                            f"computed from a masked one shown; name <contract id>.<column> of an input or of the product's own tables"))
    return out


def _inheritance(roles: dict[str, Any], products: dict[str, _Product], documents: Mapping[str, bytes]) -> list[Finding]:
    contracts = {t["id"]: t for p in products.values() for t in p.tables.values()}
    fences = {model.fence(p.name): p for p in products.values()}
    out = []
    for product in products.values():
        own = {t["id"]: t for t in product.tables.values()}
        for path, o in product.tables.items():
            lineage = {c["name"]: _lineage(c, own) for c in _columns(o)}
            declared, reads = _inputs(product, o), _reads(product, o, documents, fences)
            out += _unknown_lineage(path, o, {**{i: contracts.get(i) for i in [*declared, *reads]}, **own})
            for input_id, chain in reads.items():
                if input_id not in declared:
                    out.append(_err("input-undeclared", f"{product.path}/{model.V2_PRODUCT_FILE}",
                                    f"{o['id']}'s model reads {input_id} ({chain}), which its output port does not declare "
                                    f"(inputs: {', '.join(declared) or 'none'}): every inherit-* rule runs over what a model "
                                    f"reads, so list it in the port's inputContracts, or stop reading it"))
            for role in _offered(o):
                mine = _policies(o).get(role, {})
                within = list(roles.get(role, {}).get("within", []))  # ponytail: one declared pair, no chain followed
                for input_id in dict.fromkeys([*declared, *reads]):
                    i = contracts.get(input_id)
                    if i is None:  # an unknown input is the docs check's
                        continue
                    # the input's own policy for the role, else each declared looser role's, every one applied
                    floors = [role] if role in _offered(i) else [r for r in within if r in _offered(i)]
                    if not floors:
                        out.append(_err("inherit-role", path,
                                        f"{o['id']} offers {role}, but its input {input_id} offers neither {role} nor a role "
                                        f"{model.ROLES} declares {role} within ({', '.join(within) or 'none'}): holders of {role} may "
                                        f"not read the input, so not what is derived from it; offer {role} on {input_id} or stop "
                                        f"offering it here"))
                        continue
                    for floor in floors:
                        out += _inherit(path, o, own, lineage, role, mine, input_id, floor, _policies(i).get(floor, {}))
    return out


def _passes(column: dict[str, Any], own: dict[str, dict[str, Any]], seen: frozenset[str] = frozenset()) -> str | None:
    """The input column `column` passes through unchanged: its one transformSourceObjects entry, of
    its own name, followed through `own` (its product's tables) while it names one; None when an
    entry on the way is not one column of the same name, or a transformLogic or transformDescription
    says the column is transformed."""
    sources = column.get("transformSourceObjects") or []
    if len(sources) != 1 or "transformLogic" in column or "transformDescription" in column:
        return None
    (source,) = sources
    cid, _, name = source.rpartition(".")
    if name != column["name"]:
        return None
    if cid not in own:
        return str(source)
    found = next((c for c in _columns(own[cid]) if c["name"] == name), None)
    return None if found is None or source in seen else _passes(found, own, seen | {source})


def _carrier(path: str, o: dict[str, Any], own: dict[str, dict[str, Any]], lineage: dict[str, set[str] | None],
             column: str, role: str, kind: str, source: str) -> Finding | None:
    """None when `column` (O's column carrying the policy) is `source` passed through (_passes), or,
    for a delay, declares neverEarlierThan `source` with a proof k2gen runs."""
    if column not in lineage:
        return None  # an unknown column is policy-column-unknown
    derives = lineage[column]
    if derives is None:
        return _err("inherit-undeclared", path,
                    f"{o['id']}'s {kind} for {role} is on {column}, and k2gen cannot tell that it derives from {source}, "
                    f"the input's {kind} column; declare transformSourceObjects: [{source}] on {column}, and on each "
                    f"column of its own product it names")
    code = f"inherit-{'delay' if kind == 'delay' else 'row-scope'}"
    if source not in derives:
        return _err(code, path, f"{o['id']}'s {kind} for {role} is on {column}, which derives from {', '.join(sorted(derives))}, "
                                f"not from {source}, the input's {kind} column")
    carrier = next(c for c in _columns(o) if c["name"] == column)
    if _passes(carrier, own) == source:
        return None
    unchanged = (f"{o['id']}'s {kind} for {role} is on {column}, which derives from {source}, the input's {kind} column, "
                 f"but does not pass it through (one transformSourceObjects entry, of its own name, nothing saying it is transformed)")
    if kind != "delay":
        return _err(code, path, f"{unchanged}: a value computed from the input's could hold rows it keeps from {role}; "
                                f"scope on {source} passed through")
    declared = _props(carrier).get(model.NEVER_EARLIER)
    latest = str(declared["latest"]) if declared else ""
    if declared is None:
        why = "and declares no neverEarlierThan"
    elif declared["input"] != source:
        why = f"and its neverEarlierThan names {declared['input']}"
    elif latest == column or source not in (lineage.get(latest) or ()):
        why = f"and its neverEarlierThan's latest, {latest}, is not another column of {o['id']} derived from {source}"
    elif _build(o) != "dbt":
        why = f"and its neverEarlierThan's proof is a dbt test, which a {_build(o)} table has none of"
    else:
        return None
    return _err(code, path, f"{unchanged}, {why}: a column derived from it may be earlier (a window's start is earlier than "
                            f"its trades); delay on {source} passed through, or declare neverEarlierThan: {{input: {source}, "
                            f"latest: <a column of each row's latest {source}>}} on {column} of a dbt table")


def _inherit(path: str, o: dict[str, Any], own: dict[str, dict[str, Any]], lineage: dict[str, set[str] | None], role: str,
             mine: dict[str, Any], input_id: str, floor: str, theirs: dict[str, Any]) -> list[Finding]:
    """O's policy for `role` against `theirs`, I's policy for `floor` (the role itself, or a role
    roles.yaml declares it within); `lineage` is each column of O to the input columns it derives
    from (_lineage), `own` its product's tables."""
    out: list[Finding | None] = []
    if "delay" in theirs:
        need, source = theirs["delay"]["minutes"], f"{input_id}.{theirs['delay']['column']}"
        if "delay" not in mine or mine["delay"]["minutes"] < need:
            have = f"{mine['delay']['minutes']} minutes" if "delay" in mine else "no delay"
            out.append(_err("inherit-delay", path, f"{input_id} delays {floor} by {need} minutes on {source}; {o['id']} has {have} for "
                                                   f"{role}: delay it by at least {need} minutes on a column never earlier than {source}"))
        else:
            out.append(_carrier(path, o, own, lineage, mine["delay"]["column"], role, "delay", source))
    if "rowScope" in theirs:
        source, allowed = f"{input_id}.{theirs['rowScope']['column']}", theirs["rowScope"]["values"]
        extra = [v for v in mine["rowScope"]["values"] if v not in allowed] if "rowScope" in mine else None
        if extra is None or extra:
            have = f"adds {extra}" if extra else "has no row scope"
            out.append(_err("inherit-row-scope", path, f"{input_id} scopes {floor} to {allowed} on {source}; {o['id']} {have} for {role}: "
                                                       f"scope it to a subset of {allowed} on {source} passed through"))
        else:
            out.append(_carrier(path, o, own, lineage, mine["rowScope"]["column"], role, "row scope", source))
    masked = {f"{input_id}.{x}" for x in theirs.get("mask", [])}
    for name, derives in lineage.items() if masked else ():
        if name in mine.get("mask", []):
            continue
        if derives is None:
            out.append(_err("inherit-undeclared", path,
                            f"{input_id} masks {', '.join(sorted(masked))} for {floor}, and k2gen cannot tell whether {o['id']}.{name} "
                            f"is computed from it; declare transformSourceObjects on {name} (the input columns it derives from, "
                            f"and on each column of its own product it names), or mask {name} for {role}"))
        elif derives & masked:
            out.append(_err("inherit-mask", path, f"{o['id']}.{name} derives from {', '.join(sorted(derives & masked))}, which the "
                                                  f"input masks for {floor}; mask {name} for {role} on {o['id']}"))
    return [f for f in out if f]


def _coverage(principals: list[str], products: dict[str, _Product], rows: list[dict[str, Any]]) -> list[Finding]:
    path = model.EXPECTATIONS
    out = [_err("expectation-unknown-principal", path,
                f"a row runs as {r['principal']}, which {model.PRINCIPALS} does not declare: only a row expecting a denial may")
           for r in rows if "principal" in r and r["principal"] not in principals
           and not (r.get("denied") or r.get("expect") == "denied")]
    named = {r["table"] for r in rows if "table" in r}

    def denied(relation: str, holders: dict[str, str], what: str) -> None:
        by = [r["principal"] for r in rows if r.get("denied") and r["table"] == relation]
        if not any(p in holders for p in by) if holders else not by:
            who = f"a holder of a role on the product ({', '.join(sorted(holders))})" if holders else "some principal"
            out.append(_err("expectation-missing", path, f"no denied row for {relation}, {what}: add "
                                                         f"{{principal: <{who}>, table: {relation}, denied: true}}"))

    reader_catalogs = False
    for product in products.values():
        holders: dict[str, str] = {}
        for g in product.grants:  # a second role is grant-two-roles; coverage counts the first
            holders.setdefault(g["principal"], g["role"])
        tables = [t for t in product.tables.values() if _build(t) in model.LAKE_BUILDS]
        for t in tables:
            build, relation, policies = _build(t), model.reader_relation(_table(t)), _policies(t)
            reader_catalogs |= build in _READER_CATALOG_BUILDS
            granted = sorted({r for r in holders.values() if r in _offered(t)})
            slots = {model.slot_view_relation(relation, i) for i in (*range(model.ASOF_SLOTS), model.SLOT_NEWEST)} if build in _VIEW_BUILDS else set()
            for role in granted:
                reads = [r for r in rows if "visible" in r and r["table"] == relation and holders.get(r["principal"]) == role]
                if not reads:
                    out.append(_err("expectation-missing", path,
                                    f"no read row for {relation} by a holder of {role} "
                                    f"({', '.join(sorted(p for p, r in holders.items() if r == role))}): add one listing the "
                                    f"columns it sees{' and asserting its policy' if role in policies else ''}"))
                for r in reads:
                    out += _weak(r, t, role, policies.get(role))
                for r in rows:  # a day slot's view: no row asked for, its main view's cover it; one written asserts that policy
                    if "visible" in r and r["table"] in slots and holders.get(r["principal"]) == role:
                        out += _weak(r, t, role, policies.get(role))
                if reads and policies.get(role) and not any("mustAppear" in r for r in reads):
                    out.append(_err("expectation-weak", path,
                                    f"no read row of {relation} by a holder of {role} has a mustAppear: every other part of a read "
                                    f"row is negative, so a table that built no rows passes them all; add mustAppear (the rows "
                                    f"{role} must see, {{where: <predicate>, minRows: <n>}}) to one"))
            if build in _VIEW_BUILDS:
                if not granted and relation not in named:
                    out.append(_err("expectation-missing", path, f"the reader view {relation} has no row: nobody holds a role on it, "
                                                                 f"so add {{principal: <someone>, table: {relation}, denied: true}}"))
                denied(model.input_relation(_table(t)), holders, "a base readers must never reach (ADR-061)")
            if _props(t)["layer"] == "bronze" and not _offered(t):
                denied(relation, holders, "a bronze table that offers no role")
        for seed in _props(product.doc).get("seeds", []):  # a seed is a table of the base, built beside its models
            stem = seed["path"].removeprefix("seeds/").removesuffix(".csv")
            denied(model.base_relation(product.domain, product.name, stem), holders, "a seed's table in the base, which readers must never reach")
        connector = _props(product.doc).get("connector")
        if connector:
            landing = model.KAFKA_LANDING if connector["kind"] == "kafka" else model.LANDING_FILES
            denied(model.lake_relation(product.name, landing), holders, "the product's landing")
    if reader_catalogs:
        out += _gate_rows(products, rows)
    return out


def _weak(row: dict[str, Any], contract: dict[str, Any], role: str, policy: dict[str, Any] | None) -> list[Finding]:
    if not policy:
        return []
    columns = {c["name"] for c in _columns(contract)}
    lacks = []
    unmasked = sorted(set(policy.get("mask", [])) & columns - set(row.get("masked", [])))
    if unmasked:
        lacks.append(f"masked to include {', '.join(unmasked)}")
    if "delay" in policy and row.get("minRowAgeMinutes", -1) < policy["delay"]["minutes"]:
        lacks.append(f"minRowAgeMinutes of at least {policy['delay']['minutes']}")
    if "rowScope" in policy and "mustNotAppear" not in row:
        lacks.append(f"a mustNotAppear predicate outside {policy['rowScope']['column']} IN {policy['rowScope']['values']}")
    return [_err("expectation-weak", model.EXPECTATIONS,
                 f"the read row of {row['principal']} on {row['table']} does not assert {role}'s policy: it needs {'; '.join(lacks)}")
            ] if lacks else []


def _gate_rows(products: dict[str, _Product], rows: list[dict[str, Any]]) -> list[Finding]:
    statements = [r for r in rows if "sql" in r and r["expect"] == "denied"]
    stat = model.STATISTICS_PROPERTY
    views = {p.name: {model.view_build_relation(p.domain, p.name, t["name"]) for t in p.tables.values() if _build(t) in _VIEW_BUILDS}
             for p in products.values()}
    # The names a product's reader namespace holds by right: its tables' and each view's day slots (I-9),
    # so a denial on a slot view is never the planted view h1.31 asks for.
    namespaces = {f"{model.reader_catalog(p.domain)}.{model.reader_namespace(p.name)}": {
        n for t in p.tables.values() for n in (t["name"], *(model.slot_view_relation(t["name"], i) for i in (*range(model.ASOF_SLOTS), model.SLOT_NEWEST)
                                                           if _build(t) in _VIEW_BUILDS))}
        for p in products.values() if views[p.name]}

    def replaces(principal: str, product: str | None) -> bool:
        for r in statements:
            m = re.match(r"\s*create\s+(?:or\s+replace\s+)?view\s+(\S+)", r["sql"], re.I)
            if m and r["principal"] == principal and any(m.group(1) in v for n, v in views.items() if product in (None, n)):
                return True
        return False

    wanted = {
        f"SET SESSION <catalog>.{stat} denied to a reader (gate h1.23)":
            any(not r.get("session") and re.match(rf"\s*set\s+session\s+\w+\.{stat}\b", r["sql"], re.I) for r in statements),
        f"a statement sent with the session header {{<catalog>.{stat}: \"true\"}}, denied (gate h1.24)":
            any(k.endswith(f".{stat}") for r in statements for k in r.get("session", {})),
        "a denied read of a view planted in a product's reader namespace under a name no table has (the foreign definer view, gate h1.31)":
            any(r.get("denied") and r["table"].rpartition(".")[0] in namespaces
                and r["table"].rpartition(".")[2] not in namespaces[r["table"].rpartition(".")[0]] for r in rows if "table" in r),
        "CREATE OR REPLACE VIEW on a view's build name (<domain>_build.<fence>.<table>) by that product's builder, denied (gate h1.12)":
            any(replaces(model.builder(name), name) for name, v in views.items() if v),
        "CREATE OR REPLACE VIEW on a view's build name by svc.platform, denied (gate h1.33)": replaces("svc.platform", None),
    }
    return [_err("expectation-missing", model.EXPECTATIONS, f"no row for {what}: add one") for what, found in wanted.items() if not found]
