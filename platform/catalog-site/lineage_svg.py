"""A catalog document's lineage closure as one inline SVG (I-6, docs/development/phase-001-interfaces.md,
"The catalog site's additions"; W2-2).

    svg(closure, product_id) -> str

`closure` is a document's `lineage.up` or `lineage.down` (I-4: nodes sorted by id, edges by from, to and
kind). Nodes are laid out in columns by their distance from the product's own tables along the edges:
own tables in one column, what they feed to its right, what feeds them to its left, so an upstream
closure reads left to right into the product and a downstream one out of it. Each node is a box
labelled with its contract id, its layer and build below, linked to its product's page from a product
page (../../<domain>/<product>/index.html#<table>); the product's own boxes are drawn heavier.
Edges: `declared` solid, `read` dashed, `model` dotted, each with an arrowhead, and a legend says so;
an edge inside one column bends out to the column's right. Every text and attribute value goes
through html.escape; no script, style attribute, id or external reference, so the markup needs
nothing the catalog's CSP (default-src 'none') refuses and two diagrams on one page never clash.
Pure: the same closure gives the same bytes.
"""

import html
import math
from typing import Any

BOX_H = 34  # two lines of text
ROW = BOX_H + 12
GAP = 64  # between columns, room for an arrow and a bend
CHAR = 7.3  # width of one 12px monospace character, near enough to size a box
PAD = 8
TOP = 34  # the legend's band
DASH = {"declared": "", "read": "6 4", "model": "1.5 3"}
SHIFT = {"declared": 0, "read": 4, "model": -4}  # an edge declared and also read is two visible lines
WORDS = {"declared": "declared: an output port's input", "read": "read: the model reads it",
         "model": "model: the dbt manifest"}

e = html.escape


def _distances(start: set[str], pairs: list[tuple[str, str]]) -> dict[str, int]:
    """Breadth-first hops from `start` along `pairs` (a, b): a reaches b."""
    near: dict[str, list[str]] = {}
    for a, b in pairs:
        near.setdefault(a, []).append(b)
    dist, frontier = dict.fromkeys(start, 0), sorted(start)
    while frontier:
        nxt = []
        for n in frontier:
            for m in near.get(n, ()):
                if m not in dist:
                    dist[m] = dist[n] + 1
                    nxt.append(m)
        frontier = nxt
    return dist


def columns(closure: dict[str, Any], product_id: str) -> dict[str, int]:
    """Each node's signed column: hops downstream from the product's tables, or minus hops upstream."""
    own = {n["id"] for n in closure["nodes"] if n["product"] == product_id}
    pairs = [(x["from"], x["to"]) for x in closure["edges"]]
    down, up = _distances(own, pairs), _distances(own, [(b, a) for a, b in pairs])
    return {n["id"]: down[n["id"]] if n["id"] in down else -up.get(n["id"], 0) for n in closure["nodes"]}


def _arrow(x: float, y: float, dx: float, dy: float) -> str:
    """A filled arrowhead with its tip at (x, y), pointing along (dx, dy)."""
    n = math.hypot(dx, dy) or 1.0
    ux, uy = dx / n, dy / n
    bx, by = x - 8 * ux, y - 8 * uy
    pts = f"{x:.1f},{y:.1f} {bx - 4 * uy:.1f},{by + 4 * ux:.1f} {bx + 4 * uy:.1f},{by - 4 * ux:.1f}"
    return f'<polygon points="{pts}" fill="currentColor"/>'


def _stroke(kind: str) -> str:
    return f' stroke-dasharray="{DASH[kind]}"' if DASH.get(kind) else ""


def svg(closure: dict[str, Any], product_id: str) -> str:
    col = columns(closure, product_id)
    order = sorted(set(col.values()))
    nodes = sorted(closure["nodes"], key=lambda n: n["id"])
    width = max([len(n["id"]) for n in nodes] + [len(f"{n['layer']}, {n['build']}") for n in nodes] + [24]) * CHAR + 2 * PAD
    place: dict[str, tuple[float, float]] = {}
    rows: dict[int, int] = {}
    for n in nodes:
        c = col[n["id"]]
        place[n["id"]] = (PAD + order.index(c) * (width + GAP), TOP + rows.get(c, 0) * ROW)
        rows[c] = rows.get(c, 0) + 1
    w = PAD + len(order) * (width + GAP)
    legend_w = 16 + sum(40 + len(t) * CHAR + 20 for t in WORDS.values())
    w, h = max(w, legend_w), TOP + max(rows.values(), default=0) * ROW + PAD
    out = [f'<svg viewBox="0 0 {w:.0f} {h:.0f}" width="{w:.0f}" height="{h:.0f}" font-family="ui-monospace, monospace" '
           f'font-size="12" fill="currentColor" stroke="none">']
    x = 8.0
    for kind, words in WORDS.items():  # the legend
        out.append(f'<line x1="{x:.1f}" y1="12" x2="{x + 32:.1f}" y2="12" stroke="currentColor"{_stroke(kind)}/>')
        out.append(f'<text x="{x + 38:.1f}" y="16">{e(words)}</text>')
        x += 40 + len(words) * CHAR + 20
    for edge in closure["edges"]:
        (x1, y1), (x2, y2) = place[edge["from"]], place[edge["to"]]
        dy = BOX_H / 2 + SHIFT.get(edge["kind"], 0)
        a, b = order.index(col[edge["from"]]), order.index(col[edge["to"]])
        if a == b:  # one column: bend out to its right
            bend = x1 + width + GAP * 0.6
            out.append(f'<path d="M{x1 + width:.1f},{y1 + dy:.1f} C{bend:.1f},{y1 + dy:.1f} {bend:.1f},{y2 + dy:.1f} '
                       f'{x2 + width:.1f},{y2 + dy:.1f}" fill="none" stroke="currentColor"{_stroke(edge["kind"])}/>')
            out.append(_arrow(x2 + width, y2 + dy, -1, 0))
            continue
        sx, tx = (x1 + width, x2) if a < b else (x1, x2 + width)
        out.append(f'<line x1="{sx:.1f}" y1="{y1 + dy:.1f}" x2="{tx:.1f}" y2="{y2 + dy:.1f}" stroke="currentColor"{_stroke(edge["kind"])}/>')
        out.append(_arrow(tx, y2 + dy, tx - sx, y2 - y1))
    for n in nodes:
        bx, by = place[n["id"]]
        domain, rest = n["product"].split(".", 1)
        table = n["id"].rsplit(".", 1)[1]
        heavy = "2" if n["product"] == product_id else "1"
        href, kind = f"../../{domain}/{rest}/index.html#{table}", f"{n['layer']}, {n['build']}"
        out.append(f'<a href="{e(href)}">'
                   f'<rect x="{bx:.1f}" y="{by:.1f}" width="{width:.1f}" height="{BOX_H}" rx="3" fill="none" '
                   f'stroke="currentColor" stroke-width="{heavy}"/>'
                   f'<text x="{bx + PAD:.1f}" y="{by + 14:.1f}">{e(n["id"])}</text>'
                   f'<text x="{bx + PAD:.1f}" y="{by + 28:.1f}" font-size="11">{e(kind)}</text></a>')
    out.append("</svg>")
    return "\n".join(out) + "\n"
