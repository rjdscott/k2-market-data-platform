"""One page of the World Bank Indicators API (v2, format=json) -> one row per economy and year.

fetch calls parse(bytes) once per kept page of a `page` run (I-10: page=1, 2, ..., records at the
JSON pointer /1), the stop page included; any raise is a parse failure (exit 30, bytes kept,
nothing staged). A page is a JSON array of two: the paging metadata, {"page", "pages",
"per_page", "total", "sourceid", "lastupdated"}, and the records, one object per economy and
year. The page after the last holds [] there (read on 2026-11-30: page 3 of a 2-page answer), and
the run stops on it; null is taken the same way. Each check below fails the fetch:
  - not JSON, a NaN or Infinity, or an object repeating a key (json would keep the last one);
  - not [metadata, records]: the publisher's error body is a one-element array, [{"message": ...}];
  - metadata whose page, pages, per_page or total is not a whole number, or lastupdated not a date;
  - a page within the pages the metadata states that holds no record, or one past them that holds
    any: the publisher contradicting itself (an empty page mid-run would stop the run early, and
    the pages before it would land as the whole);
  - a record without an indicator id, economy id or economy name, a date that is not a year, a
    value neither a number nor null, or one economy and year twice on the page.
A row keeps the indicator id, the economy's id (the API's own, every economy has one), its ISO
3166 alpha-3 code (null where the page gives "", as for some aggregates) and name, the year, the
value as the page writes the number (its text, so nothing is rounded here; null where the
publisher has no value), the observation status (null where ""), and the page's own statement:
lastupdated, page, per_page and total, which complete_against_total reads. unit and decimal stay
in the landed bytes only.

The audits, complete_against_total and no_future_year, are the bronze table's declared parser
audits: fetch calls each on the rows of every kept page (`def <audit>(rows) -> list[str]`, one
description per failure, [] passes) and the connector's audit task records the result.
Standard library only; a parser cannot import a sibling module.
"""
import collections
import datetime
import json
import re

YEAR = re.compile(r"[0-9]{4}")
WHOLE = re.compile(r"0|[1-9][0-9]*")
DAY = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")


class Number(str):
    """A JSON number as the page writes it: parse_int and parse_float both make one, so a value
    keeps its text and an integer is told from a string."""


def _object(pairs: list[tuple[str, object]]) -> dict:
    out: dict = {}
    for key, value in pairs:
        if key in out:
            raise ValueError(f"key {key!r} twice in one object")
        out[key] = value
    return out


def _constant(name: str) -> None:
    raise ValueError(f"{name} is not JSON")


def _whole(meta: dict, name: str) -> int:
    value = meta.get(name)
    if type(value) is not Number or not WHOLE.fullmatch(value):
        raise ValueError(f"metadata {name} {value!r} is not a whole number")
    return int(value)


def _text(where: str, value: object, name: str) -> str:
    if type(value) is not str or not value.strip() or value != value.strip():
        raise ValueError(f"{where}: {name} missing, empty or not a plain string")
    return value


def parse(raw: bytes) -> list[dict]:
    doc = json.loads(raw.decode("utf-8"), object_pairs_hook=_object, parse_constant=_constant,
                     parse_int=Number, parse_float=Number)
    if isinstance(doc, list) and len(doc) == 1 and isinstance(doc[0], dict) and "message" in doc[0]:
        raise ValueError(f"the publisher answered with an error: {str(doc[0]['message'])[:300]}")
    if not isinstance(doc, list) or len(doc) != 2 or not isinstance(doc[0], dict):
        raise ValueError("not an indicator page: not a JSON array of metadata and records")
    meta, records = doc
    page, pages, per_page, total = (_whole(meta, n) for n in ("page", "pages", "per_page", "total"))
    updated = meta.get("lastupdated")
    if type(updated) is not str or not DAY.fullmatch(updated):
        raise ValueError(f"metadata lastupdated {updated!r} is not a date")
    datetime.date.fromisoformat(updated)  # a real day, not 2026-13-40
    if page < 1 or per_page < 1:
        raise ValueError(f"metadata page {page} or per_page {per_page} is below 1")
    records = [] if records is None else records
    if not isinstance(records, list):
        raise ValueError("the records are not an array")
    if page <= pages and not records:
        raise ValueError(f"page {page} of the {pages} stated holds no record")
    if page > pages and records:
        raise ValueError(f"page {page} is past the {pages} stated and holds records")
    rows, seen = [], set()
    for i, r in enumerate(records):
        where = f"page {page} record {i}"
        if not isinstance(r, dict) or not isinstance(r.get("indicator"), dict) or not isinstance(r.get("country"), dict):
            raise ValueError(f"{where}: not a record with an indicator and a country")
        date, value, iso3, status = r.get("date"), r.get("value"), r.get("countryiso3code"), r.get("obs_status")
        if type(date) is not str or not YEAR.fullmatch(date):
            raise ValueError(f"{where}: date {date!r} is not a year")
        if value is not None and type(value) is not Number:
            raise ValueError(f"{where}: value {value!r} is neither a number nor null")
        if type(iso3) is not str or type(status) is not str:
            raise ValueError(f"{where}: countryiso3code or obs_status is not a string")
        row = {"indicator_id": _text(where, r["indicator"].get("id"), "indicator id"),
               "economy_id": _text(where, r["country"].get("id"), "country id"),
               "economy_iso3": iso3 or None, "economy_name": _text(where, r["country"].get("value"), "country name"),
               "year": int(date), "value": None if value is None else str(value), "obs_status": status or None,
               "last_updated": updated, "page": page, "per_page": per_page, "publisher_total": total}
        if (key := (row["indicator_id"], row["economy_id"], row["year"])) in seen:
            raise ValueError(f"{where}: {key[1]} {key[2]} twice on one page")
        seen.add(key)
        rows.append(row)
    return rows


def complete_against_total(rows: list[dict]) -> list[str]:
    """I-10's completeness audit: every page's rows number what the publisher's metadata states
    for that page, min(per_page, total - (page - 1) * per_page), and every page states one total
    and one page size. Per page, since fetch parses only the pages that changed since the DAG's
    last fetch; when every page changed, the rows number exactly the total. A short page fails
    the batch at bronze; so does a total that moved between two pages of one run (the publisher
    released mid-run, so the pages may overlap or miss rows)."""
    statements = sorted({(r["publisher_total"], r["per_page"]) for r in rows})
    if len(statements) > 1:
        return [f"the pages of one run state different totals and page sizes: {statements}"]
    if not rows:
        return []  # nothing stated, nothing to compare: bronze's non_empty fails an empty batch
    [(total, per_page)] = statements
    counts = collections.Counter(r["page"] for r in rows)
    out = []
    for page, n in sorted(counts.items()):
        want = max(0, min(per_page, total - (page - 1) * per_page))
        if n != want:
            out.append(f"page {page}: {n} rows, the publisher states {want} (total {total}, {per_page} a page)")
    return out


def today() -> datetime.date:
    """The UTC date now; the tests replace it to hold the clock still."""
    return datetime.datetime.now(datetime.timezone.utc).date()


def no_future_year(rows: list[dict]) -> list[str]:
    """No value is for a year after the fetch's year in UTC: an annual indicator is published
    after its year, so a later one is corrupt."""
    year = today().year
    return [f"{r['economy_id']} {r['year']}: a year after this one ({year}, UTC)" for r in rows if r["year"] > year]
