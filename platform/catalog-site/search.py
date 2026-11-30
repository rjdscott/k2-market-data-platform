"""The catalog's search page (I-6, docs/development/phase-001-interfaces.md, "The catalog site's
additions"; W2-3).

    body(docs) -> str   # search.html's <main>, every entry listed: whole and usable with script off

Every product, every output table (its reader relation; a serving copy by its contract id), every
column (`<relation>.<column>`, its type and description) and every join key (`from` = `to`) of the
release's catalog documents, each an <li> linking to its product's page (a table or column to the
table's #<table>), carrying `data-k2-search`: its words, lower case, space separated. The input
`#k2-search` sits outside any form. k2site.render wraps it in the site's page and writes it as
search.html. Pure: the same documents give the same bytes.

SCRIPT (W2-4) is the site's one script, written by k2site.render as search.js beside search.html,
which alone loads it, `<script src="search.js" defer>`: a release ships only the .py files of
platform/catalog-site/ (k2gen model.PLATFORM_CODE), so the script lives in this string. On the
input's `input` event it hides each entry whose words lack a typed word. No eval, no inline code
or handler, no network, no storage, no URL read: served under `script-src 'self'`.
"""

import html
from typing import Any

e = html.escape  # quote=True: safe in text and in a double-quoted attribute

SCRIPT = """// The catalog's one script (k2site.py, search.py): hides each search entry that lacks a typed word.
"use strict";
(function () {
  var input = document.getElementById("k2-search");
  if (!input) {
    return;
  }
  var items = document.querySelectorAll("li[data-k2-search]");
  input.addEventListener("input", function () {
    var typed = input.value.toLowerCase().split(/\\s+/).filter(function (w) { return w !== ""; });
    for (var i = 0; i < items.length; i++) {
      var found = items[i].getAttribute("data-k2-search");
      items[i].hidden = typed.some(function (w) { return found.indexOf(w) === -1; });
    }
  });
})();
"""


def words(*parts: str) -> str:
    """What an entry is found by: its texts, lower case, whitespace collapsed to one space."""
    return " ".join(" ".join(parts).lower().split())


def _item(href: str, label: str, found_by: str, note: str = "") -> str:
    """One entry; `note` is already HTML."""
    return f'<li data-k2-search="{e(found_by)}"><a href="{e(href)}"><code>{e(label)}</code></a>{note}</li>'


def _section(title: str, items: list[str]) -> str:
    listed = "\n".join(items) if items else "<li>none in this release</li>"
    return f"<h2>{e(title)} ({len(items)})</h2>\n<ul>\n{listed}\n</ul>\n"


def body(docs: list[dict[str, Any]]) -> str:
    products, tables, columns, keys = [], [], [], []
    for doc in sorted(docs, key=lambda d: d["id"]):
        page = f"{doc['domain']}/{doc['name']}/index.html"
        products.append(_item(page, doc["id"], words(doc["id"], doc["owner"], doc["purpose"]), f", owned by {e(doc['owner'])}"))
        for out in sorted(doc["outputs"], key=lambda o: o["contractId"]):
            table = out["contractId"].rsplit(".", 1)[1]
            name = out["relation"] or out["contractId"]
            tables.append(_item(f"{page}#{table}", name, words(name, out["contractId"], out["purpose"]),
                                f", {e(out['layer'])}, of {e(doc['id'])}"))
            for c in out["columns"]:
                columns.append(_item(f"{page}#{table}", f"{name}.{c['name']}", words(f"{name}.{c['name']}", c["type"], c["description"]),
                                     f" <code>{e(c['type'])}</code>: {e(c['description'])}"))
        for j in doc.get("joinKeys", []):
            label = f"{j['from']['relation']}.{j['from']['column']} = {j['to']['relation']}.{j['to']['column']}"
            as_of = f", as of {j['asOf']} time" if j.get("asOf") else ""
            keys.append(_item(page, label, words(label, doc["id"], j.get("product", ""), as_of), f", of {e(doc['id'])}{e(as_of)}"))
    return ('<h1>Search the catalog</h1>\n<p><label for="k2-search">Filter by words</label> '
            '<input id="k2-search" type="search" autocomplete="off"></p>\n'
            '<p class="muted">Every product, table, column and join key of the release is listed below. The filter '
            "needs script; without it, the browser's own find searches the same list.</p>\n"
            + _section("Products", products) + _section("Tables", tables) + _section("Columns", columns)
            + _section("Join keys", keys))
