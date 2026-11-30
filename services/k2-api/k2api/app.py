"""k2-api: read-only REST over the data products of the release it runs. Its routes, parameters
and error bodies are services/k2-api/openapi.yaml, frozen in phase 001 and served as it is.

Every request reads the release the pointer names at that moment, so a deploy needs no restart.
k2-api decides no access: what a caller may read is asked of Trino as the caller (db.run), and
every name a statement holds comes from the release's catalog document, validated and quoted.
It never writes, accepts SQL, evaluates a rule, reads storage or Lakekeeper, or keeps a row.
"""

import base64
import json
import logging
import os
import re
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from email.utils import format_datetime
from pathlib import Path
from typing import Any
from uuid import UUID

import yaml
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, PlainTextResponse, Response
from starlette.exceptions import HTTPException
from starlette.staticfiles import StaticFiles
from starlette.types import Scope

from k2api import db, keys

RELEASES = Path("/k2/releases")  # k2gen.model.RELEASES_MOUNT, mounted read-only
POINTER = "pointers/k2-api"  # scripts/deploy.py POINTERS: deploy moves it inside `tools`
PRINCIPALS = "compiled/api/principals.json"  # k2gen.model.API_PRINCIPALS: whom k2-api may act as
INDEX = "compiled/catalog/index.json"  # k2gen.model.CATALOG_INDEX
VIEWS = "compiled/trino/views.json"  # k2gen.model.VIEWS: each reader view's base
MAX_LIMIT = 10_000  # openapi.yaml `limit`: its maximum and its default
ASOF_SLOTS = 8  # k2gen.model.ASOF_SLOTS: day slots per dbt or code output, 0 to 7 (I-9)
# k2gen.model.ASOF_MAX_AGE_DAYS: a marker dated before today minus this is never read (I-5). The image
# holds no k2gen, so both are copies; tests/test_data.py holds them equal to model.py's literals.
ASOF_MAX_AGE_DAYS = 8
ASOF_WINDOW = (7, 1)  # as_of: a UTC day from today minus 7 to today minus 1 (I-5)
CURSOR = re.compile(r"[A-Za-z0-9_-]{1,4096}")  # a `next`: base64url without padding (I-5)
# How a page's JSON holds a key value of each type (_json): these as JSON's own, every other as a string.
JSON_TYPE: dict[str, Any] = {"boolean": bool, "integer": int, "bigint": int, "real": (int, float), "double": (int, float)}
REF_TYPE = {"audited": "TAG", "main": "BRANCH"}  # k2gen.model.tested_ref, as `$refs` types it
NOT_YET = {"TABLE_NOT_FOUND", "SCHEMA_NOT_FOUND"}  # a base before its first build
# The column types an equality filter takes (k2gen.model.PHYSICAL_TYPE's scalars but varbinary and time).
FILTERABLE = re.compile(r"varchar|boolean|integer|bigint|real|double|date|uuid|decimal\([0-9]+,[0-9]+\)"
                        r"|timestamp\(6\)|timestamp\(6\) with time zone")
SLUG = re.compile(r"[a-z][a-z0-9-]*")  # openapi.yaml Domain, Product
TABLE = re.compile(r"[a-z][a-z0-9_]*")  # openapi.yaml Table
NAME = re.compile(r"[a-z][a-z0-9_]*")  # a relation part or a column (catalog-product.schema.json)
SITE = Path("/srv/k2-site")  # the k2-site volume, read-only: <name>/current/ of each generated site
CURRENT = "current"  # the link each generator renames onto its newest tree (k2site.CURRENT)
RUN_FACTS = "run-facts.json"  # the catalog site's run facts, in each of its trees (I-4)
# The catalog site is static HTML with one inline <style>, no image or font, and one script: the
# search page's filter, search.js, loaded from this origin (I-6). No inline script runs.
CATALOG_CSP = ("default-src 'none'; script-src 'self'; style-src 'unsafe-inline'; frame-ancestors 'none'; "
               "base-uri 'none'; form-action 'none'")
# dbt's docs app: one index.html of inline script and style (AngularJS, which falls back to its
# no-eval mode under a CSP), data: fonts and images, manifest.json and catalog.json fetched from
# this origin. Nothing else: its usage tracker and any external asset are refused.
DBT_DOCS_CSP = ("default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
                "img-src 'self' data:; font-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; "
                "base-uri 'none'; form-action 'none'")
log = logging.getLogger("k2api")
SPEC = yaml.safe_load((Path(__file__).parent.parent / "openapi.yaml").read_text())

# The frozen document is the one served; FastAPI's generated one and its doc pages are off.
app = FastAPI(openapi_url=None, docs_url=None, redoc_url=None)


class Site(StaticFiles):
    """A generated site, <SITE>/<name>/current/, as files: not an API route, so not in openapi.yaml.
    `current` is read at every lookup, so a new tree is served from the next request on; before the
    first one the answer is 503. Every answer carries the site's headers."""

    def __init__(self, name: str, csp: str) -> None:
        super().__init__(html=True, check_dir=False)
        self.name = name
        self.headers = {"Cache-Control": "no-cache", "X-Content-Type-Options": "nosniff", "Content-Security-Policy": csp}

    def tree(self) -> str | None:
        """The real directory `current` names, only when it is a directory directly beside it:
        `current -> /` would otherwise serve this container's files, its secrets among them."""
        site = os.path.join(os.path.realpath(SITE), self.name)
        tree = os.path.realpath(os.path.join(site, CURRENT))
        return tree if os.path.dirname(tree) == site and os.path.isdir(tree) else None

    def lookup_path(self, path: str) -> tuple[str, os.stat_result | None]:
        """Starlette's lookup with follow_symlink=False, over the tree resolved once for this lookup:
        the path is resolved, links and all, and found only inside the tree, so a planted
        current/evil -> /etc is not followed."""
        tree = self.tree()
        if tree is None or path.startswith(("/", "\\")):
            return "", None
        full = os.path.realpath(os.path.join(tree, path))
        if os.path.commonpath([full, tree]) != tree:
            return "", None
        try:
            return full, os.stat(full)
        except (FileNotFoundError, NotADirectoryError):
            return "", None

    async def check_config(self) -> None:
        """No check at the first request: a site not generated yet is get_response's 503."""

    async def get_response(self, path: str, scope: Scope) -> Response:
        if self.tree() is None:
            response: Response = PlainTextResponse("not generated yet\n", 503)
        else:
            try:
                response = await super().get_response(path, scope)
            except HTTPException as e:  # 404, 405: answered here, so they carry the headers too
                response = PlainTextResponse(f"{e.detail}\n", e.status_code, e.headers)
        response.headers.update(self.headers)
        return response


CATALOG = Site("catalog", CATALOG_CSP)
app.mount("/catalog", CATALOG)  # platform/catalog-site/k2site.py --out /site/catalog
app.mount("/dbt-docs", Site("dbt-docs", DBT_DOCS_CSP))  # k2-dbt docs --out /site/dbt-docs


class Refused(Exception):
    """An answer in the frozen Error shape, {"error": <stable code>, "message": <text>}."""

    def __init__(self, status: int, error: str, message: str) -> None:
        self.status, self.error, self.message = status, error, message


@app.exception_handler(Refused)
def _refused(request: Request, e: Refused) -> JSONResponse:
    headers = {"WWW-Authenticate": "Bearer"} if e.status == 401 else {}  # RFC 6750
    headers |= stated(request)  # a refusal once the product is known says its state too, a 410 among them
    return JSONResponse({"error": e.error, "message": e.message}, e.status, headers)


def stated(request: Request) -> dict[str, str]:
    """The state headers product_doc set for this request's product, or none before it is known."""
    return getattr(request.state, "product_headers", {})


@app.exception_handler(HTTPException)
def _http(request: Request, e: HTTPException) -> JSONResponse:  # no route, or not a GET
    error = {404: "not_found", 405: "method_not_allowed"}.get(e.status_code, "http_error")
    return JSONResponse({"error": error, "message": str(e.detail)}, e.status_code)


def release() -> Path:
    """The directory of the release the pointer names now, a child of the releases root."""
    try:
        path = (RELEASES / POINTER).resolve(strict=True)
        named = path.parent == RELEASES.resolve() and read(path, "manifest.json")["release"] == path.name
    except (OSError, ValueError, KeyError):
        named = False
    if not named:
        raise Refused(503, "no_release", "the k2-api pointer names no release to serve")
    return path


def read(rel: Path, name: str) -> Any:
    return json.loads((rel / name).read_text())


@app.get("/healthz")
def healthz() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/v1/openapi.json")
def openapi() -> dict[str, Any]:
    return SPEC


@app.get("/v1/release")
def get_release() -> dict[str, str]:
    manifest = read(release(), "manifest.json")
    return {k: manifest[k] for k in ("release", "tag", "commit", "builtAt")}


def caller(request: Request, rel: Path, required: bool) -> str | None:
    """The principal of the request's key, or None without one where a key is optional. A key
    the map does not know, or whose principal the release does not list, is 401: k2-api acts
    only as a principal the release's rules let svc.api become (k2gen.emit.api)."""
    header = request.headers.get("authorization")
    if header is None:
        if required:
            raise Refused(401, "unauthorized", "this route needs Authorization: Bearer <key>")
        return None
    principal = keys.principal(header)
    if principal is None or principal not in read(rel, PRINCIPALS)["principals"]:
        raise Refused(401, "unauthorized", "the key is not one this release serves")
    return principal


def state_headers(doc: dict[str, Any]) -> dict[str, str]:
    """I-5's headers from the document's status and lifecycleChange: the state; for a deprecated
    product its Deprecation date (RFC 9745) and, when it states one, its Sunset (RFC 8594), each
    that day at 00:00 UTC. Every state but active carries a lifecycleChange (k2-v2.schema.json)."""
    headers = {"K2-Product-State": doc["status"]}
    if doc["status"] == "deprecated":
        change = doc["lifecycleChange"]
        headers["Deprecation"] = f"@{int(datetime.combine(date.fromisoformat(change['since']), time(), UTC).timestamp())}"
        if "sunset" in change:
            headers["Sunset"] = format_datetime(datetime.combine(date.fromisoformat(change["sunset"]), time(), UTC), usegmt=True)
    return headers


def product_doc(rel: Path, domain: str, product: str, request: Request) -> dict[str, Any]:
    """The product's catalog document, found through the release's index: the path is built only
    from an id the index lists, never from the request. Every answer from here on carries its
    state headers, and a retired product is 410 on every route that finds it."""
    pid = f"{domain}.{product}"
    if SLUG.fullmatch(domain) and SLUG.fullmatch(product):
        for entry in read(rel, INDEX)["products"]:
            if entry["id"] == pid:
                doc = read(rel, f"compiled/catalog/products/{entry['id']}.json")  # k2gen.model.catalog_path
                request.state.product_headers = state_headers(doc)
                if doc["status"] == "retired":
                    raise Refused(410, "retired", f"{pid} is retired since {doc['lifecycleChange']['since']}")
                return doc
    raise Refused(404, "not_found", "no such product in the release")


def output(doc: dict[str, Any], table: str) -> dict[str, Any]:
    if TABLE.fullmatch(table):
        for out in doc["outputs"]:
            if out["contractId"] == f"{doc['id']}.{table}":
                return out
    raise Refused(404, "not_found", f"no such table in {doc['id']}")


def ident(name: str) -> str:
    """A name from the release, held to the catalog's grammar and double-quoted."""
    if not NAME.fullmatch(name):
        raise ValueError(f"{name!r} is not a name the catalog allows")
    return f'"{name}"'


def quoted(relation: str, suffix: str = "") -> str:
    """`a.b.c` as `"a"."b"."c"`; with suffix `$refs`, that table's metadata table `"c$refs"`."""
    parts = relation.split(".")
    if len(parts) != 3:
        raise ValueError(f"{relation!r} is not <catalog>.<schema>.<table>")
    return ".".join([ident(parts[0]), ident(parts[1]), ident(parts[2])[:-1] + suffix + '"'])


def columns(out: dict[str, Any]) -> list[str]:
    return [c["name"] for c in out["columns"]]


def primary_key(out: dict[str, Any]) -> list[str]:
    """The declared key, by primaryKeyPosition, then declaration order: what a page is sorted by,
    so SQL and REST answers compare row for row and a phase 007 cursor has an order."""
    key = [(c.get("primaryKeyPosition", len(out["columns"]) + 1), i, c["name"])
           for i, c in enumerate(out["columns"]) if c["primaryKey"]]
    return [name for _, _, name in sorted(key)]


def ask(user: str, sql: str, params: list[Any]) -> list[list[Any]]:
    try:
        return db.run(user, sql, params)
    except db.Unavailable as e:
        log.warning("trino did not answer: %s", e)
        raise Refused(503, "trino_unavailable", "Trino did not answer; try again") from None


def probe(principal: str, out: dict[str, Any]) -> None:
    """A query as the caller that reads no row of out's reader relation: db.Denied when Trino
    refuses the caller, db.Failed on another error."""
    ask(principal, f"SELECT {', '.join(map(ident, columns(out)))} FROM {quoted(out['relation'])} LIMIT 0", [])


def unpublished(e: db.Failed) -> bool:
    """Whether a probe failed only for want of a tested snapshot, so `$refs` decides 404 or a read.
    Taken from Trino 484's source, unproven against a running Trino: a guarded view over a base with
    no `audited` tag is INVALID_VIEW (Trino wraps any error in a view's body; Iceberg's own is
    INVALID_ARGUMENTS), a base or connector table before its first build TABLE_NOT_FOUND or
    SCHEMA_NOT_FOUND. The same source checks the caller's SELECT only after the whole statement is
    analysed, so a denied caller may meet these before PERMISSION_DENIED: the REST leg decides."""
    return e.name in {"INVALID_VIEW", "INVALID_ARGUMENTS", *NOT_YET}


def access(principal: str, doc: dict[str, Any]) -> list[dict[str, Any]]:
    """Per output with a reader relation, whether Trino lets the caller read it, asked with a
    query that reads no row. Any refusal, a rule or a relation not yet published, is False."""
    answer = []
    for out in doc["outputs"]:
        if out["relation"] is None:  # build serving: only its serving copy holds it
            continue
        try:
            probe(principal, out)
            allowed = True
        except (db.Denied, db.Failed):
            allowed = False
        answer.append({"relation": out["relation"], "allowed": allowed})
    return answer


@app.get("/v1/products")
def list_products() -> list[dict[str, Any]]:
    return read(release(), INDEX)["products"]


@app.get("/v1/products/{domain}/{product}")
def get_product(domain: str, product: str, request: Request) -> JSONResponse:
    rel = release()
    principal = caller(request, rel, required=False)
    doc = product_doc(rel, domain, product, request)
    return JSONResponse(doc if principal is None else doc | {"access": access(principal, doc)}, headers=stated(request))


@app.get("/v1/products/{domain}/{product}/contracts/{table}.odcs.yaml")
def get_contract(domain: str, product: str, table: str, request: Request) -> Response:
    rel = release()
    out = output(product_doc(rel, domain, product, request), table)
    path = (rel / out["contractFile"]).resolve()
    if not path.is_relative_to(rel / "documents" / "contracts") or not path.is_file():
        raise Refused(404, "not_found", "the release holds no such contract")
    return Response(path.read_bytes(), media_type="application/yaml", headers=stated(request))


def run_facts(products: set[str]) -> dict[str, Any] | None:
    """The catalog site's run-facts file (I-4) narrowed to `products`, with the release and time it
    was made at; None when it is absent, unreadable, not of its shape or says it is not available.
    Found as a page of the site is, so a link out of the tree is never followed."""
    path, stat = CATALOG.lookup_path(RUN_FACTS)
    try:
        facts = json.loads(Path(path).read_text()) if stat else None
    except (OSError, ValueError):
        return None
    if not (isinstance(facts, dict) and facts.get("schema") == 1 and facts.get("available") is True
            and isinstance(facts.get("release"), str) and isinstance(facts.get("generatedAt"), str)
            and isinstance(facts.get("products"), dict)):
        return None
    held = facts["products"]
    return {"release": facts["release"], "generatedAt": facts["generatedAt"],
            "products": {p: held[p] for p in sorted(products) if p in held}}


@app.get("/v1/lineage/{product}")
def get_lineage(product: str, request: Request) -> JSONResponse:
    """The product's lineage closure as its catalog document holds it, found by the product's
    name alone (names are unique platform-wide), with the run facts the catalog site last read."""
    rel = release()
    entry = next((e for e in read(rel, INDEX)["products"] if e["name"] == product), None)
    if entry is None:
        raise Refused(404, "not_found", "no such product in the release")
    doc = product_doc(rel, entry["domain"], entry["name"], request)
    items = request.query_params.multi_items()
    if unknown := [name for name, _ in items if name != "direction"]:
        raise Refused(400, "unknown_parameter", f"{unknown[0][:64]!r} is not a parameter of this route")
    if len(items) != 1 or items[0][1] not in ("up", "down"):
        raise Refused(400, "bad_direction", "direction is up or down, given once")
    direction = items[0][1]
    lineage = doc.get("lineage", {})
    if direction not in lineage:
        raise Refused(404, "not_found", f"the release compiled no lineage closure for {doc['id']}")
    closure = lineage[direction]
    return JSONResponse({"release": rel.name, "product": doc["id"], "direction": direction, "modelEdges": lineage["modelEdges"],
                         "nodes": closure["nodes"], "edges": closure["edges"],
                         "facts": run_facts({node["product"] for node in closure["nodes"]})}, headers=stated(request))


def typed(value: str, type_: str) -> Any:
    """A filter value as the Python value the Trino client binds as a literal of the column's
    declared type; ValueError when it is not one."""
    if any(c < " " for c in value):
        raise ValueError("a control character")
    if type_ == "varchar":
        return value
    if type_ == "boolean":
        return {"true": True, "false": False}[value]
    if type_ in ("integer", "bigint"):
        bound = 2**31 if type_ == "integer" else 2**63
        if not re.fullmatch(r"-?[0-9]{1,19}", value) or not -bound <= int(value) < bound:
            raise ValueError("out of range")
        return int(value)
    if type_.startswith("decimal("):
        if not re.fullmatch(r"-?[0-9]{1,38}(\.[0-9]{1,38})?", value):
            raise ValueError("not a decimal")
        return Decimal(value)
    if type_ in ("real", "double"):
        if not re.fullmatch(r"-?[0-9]{1,38}(\.[0-9]{1,38})?([eE][-+]?[0-9]{1,3})?", value):
            raise ValueError("not a number")
        return float(value)
    if type_ == "date":
        if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
            raise ValueError("not a date")
        return date.fromisoformat(value)
    if type_ == "uuid":
        return UUID(value)
    at = datetime.fromisoformat(value)  # a timestamp: with an offset exactly when the type has a time zone
    if (at.tzinfo is None) != (type_ == "timestamp(6)"):
        raise ValueError("a time zone where the type has none, or none where it has one")
    return at if at.tzinfo is None else at.astimezone(UTC)


def cursor_key(out: dict[str, Any]) -> list[str]:
    """The key a cursor walks (I-5): the declared key when every column of it is required and
    takes an equality filter, else none and the output offers no cursor: a null would be skipped by
    the predicate, and a type no filter binds cannot be one."""
    key, declared = primary_key(out), {c["name"]: c for c in out["columns"]}
    return key if all(declared[k]["required"] and FILTERABLE.fullmatch(declared[k]["type"]) for k in key) else []


def from_page(value: Any, type_: str) -> Any:
    """A key value as a page's JSON holds it, as the value typed() makes of it; ValueError otherwise."""
    if not isinstance(value, JSON_TYPE.get(type_, str)) or (isinstance(value, bool) and type_ != "boolean"):
        raise ValueError("not a value of the key column's type")
    return value if type_ == "boolean" else typed(str(value), type_)


def next_cursor(snapshot: int, slot: int | None, as_of: str | None, values: list[Any]) -> str:
    """A page's `next` (I-5): base64url without padding of the compact JSON of the snapshot read,
    the slot and day with as_of, and the page's last key, each value as the page's JSON holds it."""
    body = json.dumps({"v": 1, "snapshot": str(snapshot), "slot": slot, "asOf": as_of, "key": values},
                      separators=(",", ":"), default=_json)
    return base64.urlsafe_b64encode(body.encode()).rstrip(b"=").decode()


def cursor(token: str, out: dict[str, Any], as_of: str | None) -> dict[str, Any]:
    """A `next` decoded, its key typed by the key's columns; ValueError when it is not one this
    output could have given a request with this as_of."""
    key = cursor_key(out)
    if not key or not CURSOR.fullmatch(token):
        raise ValueError("the output offers no cursor, or the token is not base64url")
    c = json.loads(base64.urlsafe_b64decode(token + "=" * (-len(token) % 4)))
    if not (isinstance(c, dict) and c.keys() == {"v", "snapshot", "slot", "asOf", "key"} and c["v"] == 1
            and isinstance(c["snapshot"], str) and re.fullmatch(r"-?[0-9]{1,20}", c["snapshot"])
            and c["asOf"] == as_of and (c["slot"] is None) == (as_of is None)
            and (c["slot"] is None or type(c["slot"]) is int and 0 <= c["slot"] < ASOF_SLOTS)
            and isinstance(c["key"], list) and len(c["key"]) == len(key)):
        raise ValueError("not a cursor of this output and request")
    types = {col["name"]: col["type"] for col in out["columns"]}
    return c | {"key": [from_page(v, types[k]) for k, v in zip(key, c["key"], strict=True)]}


def after_key(key: list[str]) -> str:
    """`(k1 > ?) OR (k1 = ? AND k2 > ?) OR ...`: the rows after a key in its ascending order,
    each value bound (I-5); its values are the key's first one, then its first two, and so on."""
    return " OR ".join("(" + " AND ".join([f"{ident(k)} = ?" for k in key[:i]] + [f"{ident(key[i])} > ?"]) + ")"
                       for i in range(len(key)))


def parameters(request: Request, out: dict[str, Any]) -> tuple[list[str], int, list[tuple[str, Any]], dict[str, Any] | None, date | None]:
    """fields, limit, the equality filters, the cursor and the as_of day, held to the output's declared columns."""
    items = request.query_params.multi_items()
    given = dict(items)
    if len(given) != len(items):
        raise Refused(400, "bad_request", "a parameter is given more than once")
    for name in given:
        if name not in ("fields", "limit", "cursor", "as_of") and not name.startswith("filter."):
            raise Refused(400, "unknown_parameter", f"{name[:64]!r} is not a parameter of this route")
    day = None
    if "as_of" in given:
        try:
            day = date.fromisoformat(given["as_of"]) if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", given["as_of"]) else None
        except ValueError:
            pass
        if day is None:
            raise Refused(400, "bad_as_of", "as_of is a real UTC day, YYYY-MM-DD")
    after = None
    if "cursor" in given:
        try:
            after = cursor(given["cursor"], out, given.get("as_of"))
        except (ValueError, KeyError, RecursionError):
            raise Refused(400, "bad_cursor", "the cursor is not a next this output gave for these parameters") from None
    declared = {c["name"]: c["type"] for c in out["columns"]}
    fields = given["fields"].split(",") if "fields" in given else list(declared)
    if len(set(fields)) != len(fields) or not set(fields) <= set(declared):
        raise Refused(400, "unknown_column", "fields names a column the contract does not declare, or one twice")
    limit = given.get("limit", str(MAX_LIMIT))
    if not re.fullmatch(r"[0-9]{1,5}", limit) or not 1 <= int(limit) <= MAX_LIMIT:
        raise Refused(400, "bad_limit", f"limit is an integer from 1 to {MAX_LIMIT}")
    filters = []
    for name, value in given.items():
        if not name.startswith("filter."):
            continue
        column = name.removeprefix("filter.")
        if column not in declared:
            raise Refused(400, "unknown_column", f"{name[:64]!r} names a column the contract does not declare")
        if not FILTERABLE.fullmatch(declared[column]):
            raise Refused(400, "bad_filter", f"{name}: a {declared[column]} column takes no equality filter")
        try:
            filters.append((column, typed(value, declared[column])))
        except (ValueError, KeyError):
            raise Refused(400, "bad_filter", f"{name}: not a {declared[column]} value") from None
    return fields, int(limit), filters, after, day


def refs(source: str, select: str, where: str, params: list[Any]) -> list[list[Any]]:
    """Rows of source's `$refs`, read as svc.api: the one read k2-api makes as itself; none
    before the table's first build."""
    try:
        return ask(db.API_USER, f'SELECT {select} FROM {quoted(source, "$refs")} WHERE {where}', params)
    except db.Failed as e:
        if e.name in NOT_YET:
            return []
        log.error("reading %s$refs failed: %s", source, e.name)
        raise Refused(503, "trino_unavailable", "Trino could not read the tested snapshot") from None
    except db.Denied:
        log.error("svc.api was refused %s$refs: the release's rules and catalog disagree", source)
        raise Refused(503, "trino_unavailable", "Trino could not read the tested snapshot") from None


def tested_snapshot(rel: Path, out: dict[str, Any]) -> int | None:
    """The id of the snapshot the output's tested ref names, read as svc.api from the `$refs` of
    the table the ref is on: a view's base (views.json), else the relation itself. None when
    the table was never tested."""
    source = out["relation"]
    if out["build"] in ("dbt", "code"):
        source = {v["relation"]: v["base"] for v in read(rel, VIEWS)["views"]}[source]
    ref = out["testedRef"]
    rows = refs(source, '"snapshot_id"', '"name" = ? AND "type" = ?', [ref, REF_TYPE[ref]])
    return rows[0][0] if rows else None


def today() -> date:
    """k2-api's UTC date at the request: I-5's `today`."""
    return datetime.now(UTC).date()


def marker_day(name: str) -> tuple[int, date] | None:
    """k2gen.model.marker_day: (slot, day) of a marker `asof_<i>_<yyyymmdd>`, a real day of slot i
    (its UTC epoch day mod ASOF_SLOTS), else None."""
    m = re.fullmatch(r"asof_([0-9])_([0-9]{4})([0-9]{2})([0-9]{2})", name)
    if not m or int(m[1]) >= ASOF_SLOTS:
        return None
    try:
        day = date(int(m[2]), int(m[3]), int(m[4]))
    except ValueError:
        return None
    return (int(m[1]), day) if (day - date(1970, 1, 1)).days % ASOF_SLOTS == int(m[1]) else None


def day_slot(rel: Path, out: dict[str, Any], day: date, now: date) -> tuple[int, date, int]:
    """(slot, the day its marker names, its snapshot) that answers as_of=day (I-5, step 3): of
    the base's markers dated at or before the day, the newest, read as svc.api from its `$refs`;
    422 when there is none, it is dated before now minus ASOF_MAX_AGE_DAYS (it may stand where a
    later day's publish was overwritten), or the slot's tag is absent or on another snapshot."""
    base = {v["relation"]: v["base"] for v in read(rel, VIEWS)["views"]}[out["relation"]]
    tags = {name: snapshot for name, snapshot in refs(base, '"name", "snapshot_id"', '"type" = ?', ["TAG"])}
    marked = sorted((m[1], m[0], name) for name in tags if (m := marker_day(name)) and m[1] <= day)
    if not marked:
        raise Refused(422, "as_of_unavailable", f"no day slot of {out['contractId']} holds {day}")
    published, slot, marker = marked[-1]
    if published < now - timedelta(days=ASOF_MAX_AGE_DAYS) or tags.get(f"asof_{slot}") != tags[marker]:
        raise Refused(422, "as_of_unavailable", f"no day slot of {out['contractId']} holds {day}")
    return slot, published, tags[marker]


def read_as(principal: str, sql: str, values: list[Any], out: dict[str, Any]) -> list[list[Any]]:
    try:
        return ask(principal, sql, values)
    except db.Denied:
        raise Refused(403, "forbidden", f"Trino denied the caller {out['relation']}") from None
    except db.Failed as e:
        log.error("reading %s failed: %s", out["relation"], e.name)
        raise Refused(503, "query_failed", "Trino could not run the read") from None


def _json(value: Any) -> Any:
    """What JSON has no type for: a decimal as its exact string, never a float; a time in ISO 8601."""
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    if isinstance(value, bytes):
        return base64.b64encode(value).decode()
    return str(value)  # uuid


@app.get("/v1/data/{domain}/{product}/{table}")
def get_data(domain: str, product: str, table: str, request: Request) -> Response:
    rel = release()
    principal = caller(request, rel, required=True)
    out = output(product_doc(rel, domain, product, request), table)
    if out["relation"] is None:
        raise Refused(404, "not_found", f"{out['contractId']} has no reader relation: only its serving copy holds it")
    fields, limit, filters, walk, day = parameters(request, out)
    now, slots = today(), {}
    if day is not None:  # I-5 steps 1 and 2, and an output whose release compiled no slot views
        slots = {s["slot"]: s["relation"] for s in read(rel, VIEWS).get("slots", []) if s["slotOf"] == out["relation"]}
        first, last = (now - timedelta(days=d) for d in ASOF_WINDOW)
        if out["testedRef"] == "main" or not slots or not first <= day <= last:
            raise Refused(422, "as_of_unavailable", f"as_of is a day from {first} to {last} of an output with day slots")
    key = cursor_key(out)
    select = fields + [k for k in key if k not in fields]  # the key is read for `next`, returned only as fields asks
    where = [f"{ident(column)} = ?" for column, _ in filters]
    values = [value for _, value in filters]
    if walk is not None:
        where.append(f"({after_key(key)})")
        values += [v for i in range(len(key)) for v in walk["key"][: i + 1]]
    # ponytail: a table that declares no key is read in Trino's order; give it a key to sort it
    order = ", ".join(map(ident, primary_key(out)))

    def statement(relation: str) -> str:
        """The one read as the caller: the reader view, or with as_of its day's slot view, never the
        base and never a version clause (readers enter through views only, ADR-061)."""
        return (f"SELECT {', '.join(map(ident, select))} FROM {quoted(relation)}"
                f"{' WHERE ' + ' AND '.join(where) if where else ''}{' ORDER BY ' + order if order else ''}"
                f" LIMIT {limit + 1}")  # one row past the limit: a next page, or result_too_large with no cursor

    def pin() -> tuple[int | None, int | None, date | None]:
        """(snapshot, slot, the slot's day) the rows are read at: the tested ref's, or as_of's slot's (I-5)."""
        if day is None:
            return tested_snapshot(rel, out), None, None
        slot, published, snapshot = day_slot(rel, out, day, now)
        return snapshot, slot, published

    # The caller first: a relation's publication state is told only to a caller Trino lets read it.
    try:
        probe(principal, out)
    except db.Denied:
        raise Refused(403, "forbidden", f"Trino denied the caller {out['relation']}") from None
    except db.Failed as e:
        if not unpublished(e):
            log.error("probing %s failed: %s", out["relation"], e.name)
            raise Refused(503, "query_failed", "Trino could not run the read") from None
    held = pin()
    for _ in range(2):  # the tag (or the slot) read before and after; when it moved, once more
        snapshot, slot, published = held
        if snapshot is None:
            raise Refused(404, "not_published", f"{out['contractId']} has no tested snapshot yet")
        if walk is not None and (str(snapshot), slot) != (walk["snapshot"], walk["slot"]):  # a view is read only at its tag
            raise Refused(422, "snapshot_moved", "a publish moved the snapshot since the walk began; start again from the first page")
        rows = read_as(principal, statement(out["relation"] if slot is None else slots[slot]), values, out)
        again = pin()
        if again == held:
            break
        held = again
    else:
        raise Refused(503, "snapshot_moving", "the tested snapshot moved during two reads; try again")
    as_of = None if day is None else day.isoformat()
    following = None
    if len(rows) > limit:
        if not key:
            raise Refused(422, "result_too_large", f"more than {limit} rows match and the output offers no cursor; narrow the filters")
        rows = rows[:limit]
        following = next_cursor(snapshot, slot, as_of, [rows[-1][select.index(k)] for k in key])
    log.info("%s read %s at snapshot %s (slot %s): %d rows", principal, out["contractId"], snapshot, slot, len(rows))
    page = {"release": rel.name, "snapshot": str(snapshot),
            **({} if published is None else {"asOf": {"requested": as_of, "published": published.isoformat()}}),
            "rows": [dict(zip(fields, row[: len(fields)], strict=True)) for row in rows], "next": following}
    return Response(json.dumps(page, default=_json), media_type="application/json", headers=stated(request))
