"""search: the page's entries parsed with html.parser, documents from test_k2site's builders."""

import json
import shutil
import subprocess
from html.parser import HTMLParser
from typing import Any

import pytest
import search
from test_k2site import column, output, product


class Entries(HTMLParser):
    """Each <li>: its data-k2-search, its link, its link's label and its text; every tag with its attributes."""

    def __init__(self, text: str) -> None:
        super().__init__(convert_charrefs=True)
        self.items: list[dict[str, Any]] = []
        self.tags: list[tuple[str, dict[str, str | None]]] = []
        self._li: dict[str, Any] | None = None
        self._a = False
        self.feed(text)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.tags.append((tag, dict(attrs)))
        if tag == "li":
            self._li = {"words": dict(attrs).get("data-k2-search"), "href": None, "label": "", "text": ""}
            self.items.append(self._li)
        if tag == "a" and self._li is not None:
            self._li["href"] = dict(attrs)["href"]
            self._a = True

    def handle_endtag(self, tag: str) -> None:
        self._a = self._a and tag != "a"
        if tag == "li":
            self._li = None

    def handle_data(self, data: str) -> None:
        if self._li is not None:
            self._li["text"] += data
            self._li["label"] += data if self._a else ""


def docs() -> list[dict[str, Any]]:
    rates = product("fx-reference.rates", joinKeys=[
        {"from": {"relation": "fx_reference.rates.daily", "column": "day"},
         "to": {"relation": "reference_data.calendars.daily", "column": "day"}, "asOf": "valid", "product": "reference-data.calendars"}])
    rates["outputs"][0]["columns"].append(column("iso", type="varchar(3)", description="The ISO 4217 Code"))
    serving = output("hot", "reference-data.calendars", relation=None, build="serving", testedRef=None, layer="gold")
    calendars = product("reference-data.calendars", outputs=[output("daily", "reference-data.calendars"), serving])
    return [calendars, rates]


def test_every_product_table_column_and_join_key_is_listed_and_linked() -> None:
    items = {i["label"]: i for i in Entries(search.body(docs())).items}
    assert items["fx-reference.rates"]["href"] == "fx-reference/rates/index.html"
    assert items["reference-data.calendars"]["href"] == "reference-data/calendars/index.html"
    assert items["fx_reference.rates.daily"]["href"] == "fx-reference/rates/index.html#daily"
    assert items["reference-data.calendars.hot"]["href"] == "reference-data/calendars/index.html#hot"  # a serving copy
    for col in ("day", "note", "iso"):
        assert items[f"fx_reference.rates.daily.{col}"]["href"] == "fx-reference/rates/index.html#daily"
    assert items["reference_data.calendars.daily.day"]["href"] == "reference-data/calendars/index.html#daily"
    key = items["fx_reference.rates.daily.day = reference_data.calendars.daily.day"]
    assert key["href"] == "fx-reference/rates/index.html" and "as of valid time" in key["text"]
    assert len(items) == 2 + 3 + 7 + 1  # products, tables, columns, join keys


def test_each_entry_is_found_by_its_words_in_lower_case() -> None:
    items = {i["label"]: i for i in Entries(search.body(docs())).items}
    iso = items["fx_reference.rates.daily.iso"]
    assert iso["words"] == "fx_reference.rates.daily.iso varchar(3) the iso 4217 code"
    assert "varchar(3): The ISO 4217 Code" in iso["text"]  # shown as written
    assert items["fx-reference.rates"]["words"] == "fx-reference.rates fx-reference-team the rates product. a second sentence."


def test_the_filter_input_stands_outside_any_form_and_nothing_is_active() -> None:
    doc = product(purpose='<script>alert("x")</script> <b onclick=y>')
    doc["outputs"][0]["columns"][0]["description"] = '"><img src=x>'
    parsed = Entries(search.body([doc]))
    tags = [t for t, _ in parsed.tags]
    assert ("input", {"id": "k2-search", "type": "search", "autocomplete": "off"}) in parsed.tags
    assert "form" not in tags and "script" not in tags and "img" not in tags and "b" not in tags
    assert not any(k.startswith("on") or k in ("src", "style") for _, attrs in parsed.tags for k in attrs)
    words = [i["words"] for i in parsed.items]
    assert 'fx-reference.rates fx-reference-team <script>alert("x")</script> <b onclick=y>' in words  # as text, in the value


def test_a_release_with_no_join_key_says_so() -> None:
    text = search.body([product()])
    assert "<h2>Join keys (0)</h2>\n<ul>\n<li>none in this release</li>" in text


# --- the filter script (W2-4) --------------------------------------------------------------------

# A stand-in for the page's DOM: the two lookups the script makes and the one event it listens to.
HARNESS = """
const made = (w) => ({ hidden: false, getAttribute: (n) => (n === "data-k2-search" ? w : null) });
const items = WORDS.map(made);
let onInput = null;
const input = { value: "", addEventListener: (type, f) => { if (type === "input") onInput = f; } };
globalThis.document = {
  getElementById: (id) => (id === "k2-search" ? input : null),
  querySelectorAll: (q) => (q === "li[data-k2-search]" ? items : []),
};
"""
TYPE = """
for (const typed of TYPED) {
  input.value = typed;
  onInput();
  console.log(JSON.stringify(items.map((i) => i.hidden)));
}
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed: the script's run is not checked here")
def test_the_script_hides_each_entry_lacking_a_typed_word() -> None:
    entries = [i["words"] for i in Entries(search.body(docs())).items]
    typed = ["", "ISO", "  daily   iso ", "fx_reference.rates.daily.", "no-such-word", "rates daily"]
    js = (f"const WORDS = {json.dumps(entries)};\nconst TYPED = {json.dumps(typed)};\n"
          + HARNESS + search.SCRIPT + TYPE)
    out = subprocess.run(["node", "-"], input=js, capture_output=True, text=True, check=True, timeout=30).stdout.split()
    hidden = [json.loads(line) for line in out]
    for got, t in zip(hidden, typed, strict=True):
        assert got == [not all(w in words for w in t.lower().split()) for words in entries], t
    assert hidden[0] == [False] * len(entries) and hidden[4] == [True] * len(entries)
    assert 0 < hidden[1].count(False) < len(entries)  # "ISO" finds the one column, case aside


def test_the_script_makes_no_call_out_and_runs_no_text_as_code() -> None:
    assert '"k2-search"' in search.SCRIPT and "li[data-k2-search]" in search.SCRIPT  # the page's own names
    for word in ("eval", "Function(", "fetch", "XMLHttpRequest", "WebSocket", "EventSource", "sendBeacon", "import",
                 "Storage", "indexedDB", "cookie", "location", "history", "innerHTML", "outerHTML", "write(",
                 "setTimeout", "setInterval", "src", "href", "http", "//"):
        assert word not in search.SCRIPT.split("\n", 1)[1], word
