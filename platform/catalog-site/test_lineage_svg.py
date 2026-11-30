"""lineage_svg: the diagram parsed as XML, never compared as a whole-file golden."""

import xml.etree.ElementTree as ET
from typing import Any

import lineage_svg


def node(cid: str, layer: str = "gold", build: str = "dbt") -> dict[str, Any]:
    product = cid.rsplit(".", 1)[0]
    return {"id": cid, "product": product, "domain": product.split(".")[0], "relation": None, "layer": layer, "build": build}


def edge(a: str, b: str, kind: str) -> dict[str, str]:
    return {"from": a, "to": b, "kind": kind}


UP = {"nodes": [node("a.x.s", "silver"), node("b.y.t", "bronze", "connector"), node("d.p.gold"), node("d.p.silver", "silver")],
      "edges": [edge("a.x.s", "d.p.silver", "declared"), edge("a.x.s", "d.p.silver", "read"),
                edge("b.y.t", "a.x.s", "read"), edge("d.p.silver", "d.p.gold", "model")]}


def parsed(closure: dict[str, Any], pid: str = "d.p") -> ET.Element:
    return ET.fromstring(lineage_svg.svg(closure, pid))


def boxes(root: ET.Element) -> dict[str, ET.Element]:
    """Each node's rect by the contract id its first text line says."""
    return {a.findall("text")[0].text or "": a.find("rect") for a in root.iter("a")}  # type: ignore[misc]


def test_upstream_reads_left_to_right_into_the_product_by_distance() -> None:
    assert lineage_svg.columns(UP, "d.p") == {"a.x.s": -1, "b.y.t": -2, "d.p.gold": 0, "d.p.silver": 0}
    rects = boxes(parsed(UP))
    x = {cid: float(r.get("x", "")) for cid, r in rects.items()}
    assert x["b.y.t"] < x["a.x.s"] < x["d.p.gold"] == x["d.p.silver"]
    assert float(rects["d.p.gold"].get("y", "")) < float(rects["d.p.silver"].get("y", ""))  # one column, by id
    assert {cid: r.get("stroke-width") for cid, r in rects.items()} == {"a.x.s": "1", "b.y.t": "1", "d.p.gold": "2", "d.p.silver": "2"}


def test_downstream_reads_out_of_the_product_to_the_right() -> None:
    down = {"nodes": [node("d.p.gold"), node("m.n.u"), node("q.r.v")],
            "edges": [edge("d.p.gold", "m.n.u", "declared"), edge("m.n.u", "q.r.v", "read")]}
    assert lineage_svg.columns(down, "d.p") == {"d.p.gold": 0, "m.n.u": 1, "q.r.v": 2}
    x = {cid: float(r.get("x", "")) for cid, r in boxes(parsed(down)).items()}
    assert x["d.p.gold"] < x["m.n.u"] < x["q.r.v"]


def test_each_edge_is_drawn_in_its_kinds_line_with_an_arrowhead_and_a_legend() -> None:
    root = parsed(UP)
    strokes = [el for el in root if el.tag in ("line", "path")]
    legend, drawn = strokes[:3], strokes[3:]
    assert [el.get("stroke-dasharray") for el in legend] == [None, "6 4", "1.5 3"]
    texts = [t.text for t in root.findall("text")]
    assert texts == ["declared: an output port's input", "read: the model reads it", "model: the dbt manifest"]
    assert [el.get("stroke-dasharray") for el in drawn] == [None, "6 4", "6 4", "1.5 3"]  # the edges' order
    assert [el.tag for el in drawn] == ["line", "line", "line", "path"]  # silver to gold in one column bends
    assert len(root.findall("polygon")) == len(UP["edges"])
    declared, read = drawn[0], drawn[1]
    assert declared.get("y1") != read.get("y1")  # declared and read between one pair: two visible lines


def test_each_box_links_its_products_page_and_says_its_layer_and_build() -> None:
    root = parsed(UP)
    links = {a.findall("text")[0].text: a.get("href") for a in root.iter("a")}
    assert links == {"a.x.s": "../../a/x/index.html#s", "b.y.t": "../../b/y/index.html#t",
                     "d.p.gold": "../../d/p/index.html#gold", "d.p.silver": "../../d/p/index.html#silver"}
    assert [a.findall("text")[1].text for a in root.iter("a")][1] == "bronze, connector"


def test_hostile_text_is_escaped_and_nothing_active_is_drawn() -> None:
    evil = 'd.p.x<script>alert("1")</script>&\''
    closure = {"nodes": [node(evil, layer='<b onclick="x">')], "edges": []}
    text = lineage_svg.svg(closure, "d.p")
    root = ET.fromstring(text)  # well-formed: every text and value escaped
    tags = {el.tag for el in root.iter()}
    assert tags <= {"svg", "line", "path", "polygon", "text", "a", "rect"} and "script" not in tags
    for el in root.iter():
        assert not any(k == "style" or k == "id" or k.startswith("on") for k in el.attrib), el.attrib
    assert [t.text for t in root.iter("text")][3:] == [evil, '<b onclick="x">, dbt']
    assert "<script" not in text and "http" not in text and "url(" not in text


def test_the_same_closure_gives_the_same_bytes() -> None:
    assert lineage_svg.svg(UP, "d.p") == lineage_svg.svg(UP, "d.p")
