"""k2site: pages from a small release on disk, parsed with html.parser, never whole-file goldens."""

import copy
import json
import os
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

import k2site
import pytest
import search
import trino

REPO = Path(__file__).resolve().parents[2]
NOW = datetime(2026, 11, 27, 16, 0, tzinfo=timezone.utc)
T = datetime(2026, 11, 27, 15, 40, tzinfo=timezone.utc)
RELEASE_ID = "v0.0.0-ci.1-000000000000"
# The release's principals file, as k2gen validates it, by kind: the platform's own are kind service.
PRINCIPALS = """principals:
  - id: svc.catalog
    kind: service
  - id: svc.api
    kind: service
  - id: dbt_rates
    kind: service
  - id: p.analyst-a
    kind: person
  - id: svc.partner-dashboard
    kind: partner
"""


def column(name: str, **kw: Any) -> dict[str, Any]:
    return {"name": name, "type": "varchar", "required": True, "primaryKey": False, "description": f"{name} column"} | kw


def output(table: str, product: str = "fx-reference.rates", **kw: Any) -> dict[str, Any]:
    domain, fence = (x.replace("-", "_") for x in product.split("."))
    return {"contractId": f"{product}.{table}", "relation": f"{domain}.{fence}.{table}", "build": "dbt",
            "testedRef": "audited", "contractFile": f"documents/contracts/x/{table}.odcs.yaml", "layer": "gold",
            "version": "1.0.0", "purpose": f"The {table} table.", "columns": [column("day", primaryKey=True, primaryKeyPosition=1), column("note")],
            "retentionDays": None, "roles": [], "readers": [],
            "dbtDocs": f"dbt-docs/#!/model/model.k2.{fence}__{table}"} | kw


def product(pid: str = "fx-reference.rates", **kw: Any) -> dict[str, Any]:
    domain, name = pid.split(".")
    return {"id": pid, "name": name, "domain": domain, "version": "1.0.0", "status": "active", "type": "sourceAligned",
            "owner": f"{domain}-team", "purpose": f"The {name} product. A second sentence.", "issued": "2026-11-27T04:15:06Z",
            "periodicity": "30 15 * * 1-5", "productFile": "documents/contracts/x/product.odps.yaml", "inputs": [],
            "outputs": [output("daily", pid)], "joinKeys": [], "lineage": {"nodes": [], "edges": []}, "tag": "v0.0.0-ci.1"} | kw


def release(tmp_path: Path, *docs: dict[str, Any]) -> Path:
    root = tmp_path / "release"
    (root / "compiled/catalog/products").mkdir(parents=True, exist_ok=True)
    (root / "compiled/trino").mkdir(parents=True, exist_ok=True)
    index = {"tag": "v0.0.0-ci.1", "products": sorted(
        ({k: d[k] for k in ("id", "name", "domain", "status", "owner", "purpose")} for d in docs), key=lambda d: d["id"])}
    (root / k2site.CATALOG_INDEX).write_text(json.dumps(index))
    views = []
    for d in docs:
        (root / f"compiled/catalog/products/{d['id']}.json").write_text(json.dumps(d))
        for o in d["outputs"]:
            if o["relation"] and o["build"] in ("dbt", "code"):
                c, s, t = o["relation"].split(".")
                views.append({"relation": o["relation"], "base": f"{c}.{s}__base.{t}"})
    (root / k2site.VIEWS).write_text(json.dumps({"views": views}))
    (root / k2site.MANIFEST).write_text(json.dumps({"release": RELEASE_ID, "tag": "v0.0.0-ci.1"}))
    (root / k2site.PRINCIPALS).parent.mkdir(parents=True, exist_ok=True)
    (root / k2site.PRINCIPALS).write_text(PRINCIPALS)
    return root


NO_FACTS = {"available": False, "reason": "not read (--no-facts)"}


def facts(pid: str = "fx-reference.rates", table: str = "daily", **pf: Any) -> dict[str, Any]:
    base = {"outputs": {f"{pid}.{table}": {"snapshot": 42, "publishedAt": T}},
            "lastRun": {"runId": "rates/scheduled__1", "at": T, "ok": True, "failedTasks": "", "lastOkAt": T},
            "tests": {"invocation": "inv-1", "at": T, "counts": {"pass": 7}}}
    return {"available": True, "products": {pid: base | pf}}


class Page(HTMLParser):
    """Text, links, sources, tags and attributes of one page."""

    def __init__(self, text: str) -> None:
        super().__init__(convert_charrefs=True)
        self.text: list[str] = []
        self.hrefs: list[str] = []
        self.srcs: list[str] = []
        self.tags: list[str] = []
        self.attrs: list[tuple[str, str | None]] = []
        self._style = False
        self.feed(text)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.tags.append(tag)
        self.attrs += attrs
        if tag not in ("a", "code", "span"):  # a block or cell starts: a word break
            self.text.append(" ")
        self._style = tag == "style"
        for k, v in attrs:
            (self.hrefs if k == "href" else self.srcs if k == "src" else []).append(v or "")

    def handle_endtag(self, tag: str) -> None:
        self._style = False

    def handle_data(self, data: str) -> None:
        if not self._style:
            self.text.append(data)

    @property
    def words(self) -> str:
        return " ".join("".join(self.text).split())


def site(tmp_path: Path, *docs: dict[str, Any], f: dict[str, Any] = NO_FACTS) -> tuple[Path, list[str]]:
    out = tmp_path / "site"
    problems = k2site.generate(release(tmp_path, *docs), f, out, NOW)
    return out / k2site.CURRENT, problems


def test_a_page_per_product_and_an_index_by_domain(tmp_path: Path) -> None:
    docs = [product("fx-reference.rates"), product("reference-data.calendars"), product("reference-data.currencies")]
    current, problems = site(tmp_path, *docs)
    assert problems == []
    assert sorted(str(p.relative_to(current)) for p in current.rglob("*.html")) == [
        "fx-reference/rates/index.html", "index.html", "reference-data/calendars/index.html", "reference-data/currencies/index.html",
        "search.html"]
    index = Page((current / "index.html").read_text())
    assert {"fx-reference/rates/index.html", "reference-data/calendars/index.html"} <= set(index.hrefs)
    assert index.words.index("fx-reference") < index.words.index("reference-data") < index.words.index("calendars")
    assert "The calendars product." in index.words and "A second sentence" not in index.words  # one line of purpose
    page = Page((current / "reference-data/calendars/index.html").read_text())
    assert "reference-data-team" in page.words and "daily" in page.words and "/dbt-docs/" in page.hrefs
    assert "/dbt-docs/#!/model/model.k2.calendars__daily" in page.hrefs
    assert "../../index.html" in page.hrefs


def test_hostile_values_are_escaped_and_a_javascript_url_is_not_a_link(tmp_path: Path) -> None:
    evil = '<script>alert("x")</script> "quoted" \'single\' & <b onclick=x>'
    doc = product(purpose=evil, limitations=evil, licence="javascript:alert(1)",
                  links=[{"type": "runbook", "url": "javascript:alert(2)", "description": evil},
                         {"type": "glossary", "url": "//evil.example/x"}],
                  examples=[{"description": evil, "sql": "SELECT '<x>' FROM t WHERE a < 1 AND b > 2"}])
    doc["outputs"][0]["columns"][1]["description"] = evil
    current, _ = site(tmp_path, doc)
    for path in current.rglob("*.html"):
        text = path.read_text()
        parsed = Page(text)
        assert parsed.tags.count("script") == (path.name == "search.html") and "b" not in parsed.tags  # only its own one
        assert not any(k.startswith("on") for k, _ in parsed.attrs)
        assert not any(h.startswith(("javascript:", "//")) for h in parsed.hrefs)
    page = Page((current / "fx-reference/rates/index.html").read_text())
    assert '<script>alert("x")</script> "quoted" \'single\'' in page.words  # shown as text, exactly
    assert "(javascript:alert(2), not linked)" in page.words
    assert "SELECT '<x>' FROM t WHERE a < 1 AND b > 2" in page.words  # the example as the document gives it


def test_links_are_site_relative_or_the_documents_own_https(tmp_path: Path) -> None:
    doc = product(licence="https://example.org/terms", links=[{"type": "licence", "url": "https://example.org/terms"}])
    current, _ = site(tmp_path, doc, product("reference-data.calendars"))
    for path in current.rglob("*.html"):
        parsed = Page(path.read_text())
        assert parsed.srcs == (["search.js"] if path.name == "search.html" else [])  # no image, frame or other script
        for href in parsed.hrefs:
            assert href == "https://example.org/terms" or (href.startswith("/") and not href.startswith("//")) \
                or not (":" in href or href.startswith("//")), href


@pytest.mark.parametrize(("policies", "words"), [
    ({"delay": {"column": "event_ts", "minutes": 20}}, "Readers with role analyst see only rows whose event_ts is at least 20 minutes old."),
    ({"delay": {"column": "event_ts", "minutes": 1}}, "see only rows whose event_ts is at least 1 minute old."),
    ({"mask": ["note"]}, "see column note reads as null."),
    ({"mask": ["note", "day"]}, "see columns note and day read as null."),
    ({"rowScope": {"column": "region", "values": ["north", "south"]}}, "see only rows whose region is north or south."),
    ({"delay": {"column": "event_ts", "minutes": 20}, "mask": ["note"]},
     "see only rows whose event_ts is at least 20 minutes old; column note reads as null."),
    (None, "Readers with role analyst see every row and column. Held by p.reader-a."),
])
def test_each_policy_kind_in_words(tmp_path: Path, policies: dict[str, Any] | None, words: str) -> None:
    doc = product()
    doc["outputs"][0]["roles"] = [{"role": "analyst", "inWords": "x"} | ({"policies": policies} if policies else {})]
    doc["outputs"][0]["readers"] = [{"principal": "p.reader-a", "role": "analyst"}]
    current, problems = site(tmp_path, doc)
    assert problems == []
    assert words in Page((current / "fx-reference/rates/index.html").read_text()).words


def test_the_policy_kinds_are_the_schemas() -> None:
    """A kind added to the contract schema fails here until the page can say it in words."""
    schema = json.loads((REPO / "contracts/schema/k2-v2.schema.json").read_text())
    assert set(schema["$defs"]["rolePolicy"]["properties"]) == set(k2site.POLICY_KINDS)


def test_an_unknown_policy_kind_is_shown_and_fails_the_run(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    doc = product()
    doc["outputs"][0]["roles"] = [{"role": "analyst", "inWords": "x", "policies": {"sample": {"percent": 5}}}]
    current, problems = site(tmp_path, doc)
    assert problems == ["fx-reference.rates.daily role analyst: unrendered policy sample"]
    assert "unrendered policy: sample" in Page((current / "fx-reference/rates/index.html").read_text()).words
    rel = release(tmp_path / "cli", doc)
    assert k2site.main(["--release", str(rel), "--out", str(tmp_path / "cli-site"), "--no-facts"]) == 2
    assert "unrendered policy sample" in capsys.readouterr().err


def test_joinable_to_names_the_product_table_columns_and_as_of_in_words(tmp_path: Path) -> None:
    def key(column: str, to: str, **kw: Any) -> dict[str, Any]:
        return {"from": {"relation": "fx_reference.rates.daily", "column": column}, "to": {"relation": to, "column": column}} | kw

    doc = product(joinKeys=[
        key("instrument_id", "reference_data.security_master.instrument", asOf="valid", asOfColumn="window_end",
            product="reference-data.security-master"),
        key("quote", "fx_reference.ecb.rates", asOf="known", asOfColumn="window_end", product="fx-reference.ecb"),
        key("asset_code", "reference_data.security_master.asset", product="reference-data.security-master"),
        key("day", "reference_data.calendars.days", asOf="valid")])  # a release compiled before phase 005
    current, problems = site(tmp_path, doc, product("reference-data.security-master"), product("reference-data.calendars"))
    assert problems == []
    page = Page((current / "fx-reference/rates/index.html").read_text())
    joinable = page.words[page.words.index("Joinable to"):]
    for words in (
        "Table instrument of reference-data.security-master, read as reference_data.security_master.instrument: join on "
        "daily.instrument_id = instrument.instrument_id, as of window_end in valid time: "
        "the version whose valid_from is at or before window_end and whose valid_to is after it.",
        "Table rates of fx-reference.ecb, read as fx_reference.ecb.rates: join on daily.quote = rates.quote, "
        "as of window_end in known time: the newest version recorded by window_end, so nothing recorded later is looked ahead to.",
        "Table asset of reference-data.security-master, read as reference_data.security_master.asset: join on "
        "daily.asset_code = asset.asset_code.",
        "Table days, read as reference_data.calendars.days: join on daily.day = days.day, as of valid time."):
        assert words in joinable
    assert page.hrefs.count("../../reference-data/security-master/index.html") == 2  # in the release: linked
    assert "../../fx-reference/ecb/index.html" not in page.hrefs  # not in it: named, never a dead link
    assert "Joinable to" not in Page((current / "reference-data/calendars/index.html").read_text()).words  # declares none


def test_a_product_never_built_says_not_yet_published(tmp_path: Path) -> None:
    doc = product()
    never = {"available": True, "products": {doc["id"]: {"outputs": {f"{doc['id']}.daily": {"snapshot": None, "publishedAt": None}},
                                                         "lastRun": None, "tests": None}}}
    current, _ = site(tmp_path, doc, f=never)
    words = Page((current / "fx-reference/rates/index.html").read_text()).words
    assert "Newest tested publish not yet published" in words
    assert "no test results" in words and "No successful run recorded" in words
    assert "not yet published" in Page((current / "index.html").read_text()).words


def closure(*edges: tuple[str, str, str]) -> dict[str, Any]:
    ids = sorted({x for a, b, _ in edges for x in (a, b)})
    return {"nodes": [{"id": i, "product": i.rsplit(".", 1)[0], "domain": i.split(".")[0], "relation": None, "layer": "gold", "build": "dbt"}
                      for i in ids], "edges": [{"from": a, "to": b, "kind": k} for a, b, k in edges]}


def sections(page: Page) -> list[str]:
    words = page.words
    return sorted((h for h in ("Tables", "Lineage", "Quality", "Usage", "Joinable to", "Models on the dbt docs site") if h in words),
                  key=words.index)


def test_lineage_quality_and_usage_follow_the_tables_with_a_diagram_per_closure(tmp_path: Path) -> None:
    lineage = {"nodes": [], "edges": [], "modelEdges": "notCompiled",
               "up": closure(("fx-reference.ecb.gold", "fx-reference.rates.daily", "declared")),
               "down": {"nodes": closure(("fx-reference.rates.daily", "x.y.z", "read"))["nodes"][:1], "edges": []}}
    f = facts(testsByName=[{"name": "not_null_day", "status": "pass", "failures": 0}, {"name": "unique_day", "status": "fail", "failures": 2}],
              builds=[{"runId": "rates/2", "at": T, "ok": False, "failedTasks": "build"}, {"runId": "rates/1", "at": T, "ok": True, "failedTasks": ""}],
              usage={"queries30d": 3, "byTable": {"fx-reference.rates.daily": 3}},
              inputsRead=[{"contractId": "fx-reference.ecb.gold", "snapshot": "77", "state": "active", "lagMinutes": 2.5}])
    current, _ = site(tmp_path, product(lineage=lineage, joinKeys=[{"from": {"relation": "fx_reference.rates.daily", "column": "day"},
                                                                    "to": {"relation": "a.b.c", "column": "day"}}]), f=f)
    raw = (current / "fx-reference/rates/index.html").read_text()
    page = Page(raw)
    assert sections(page) == ["Tables", "Lineage", "Quality", "Usage", "Joinable to", "Models on the dbt docs site"]
    assert page.tags.count("svg") == 1 and "Nothing is built from this product's tables." in page.words  # down has no edge
    assert "../../fx-reference/ecb/index.html#gold" in page.hrefs and "model edges from the dbt manifest not compiled" in page.words
    assert "/v1/lineage/rates?direction=up" in page.hrefs and "/v1/lineage/rates?direction=down" in page.hrefs
    assert "not_null_day pass 0 unique_day fail 2" in page.words and "rates/2 2026-11-27 15:40 UTC failed at build" in page.words
    assert "3 queries of this product in the 30 days before 2026-11-27 16:00 UTC" in page.words and "daily: 3" in page.words
    assert "Inputs the newest build read Input Snapshot State Lag, minutes fx-reference.ecb.gold 77 active 2.5" in page.words


def test_each_section_says_no_data_yet_when_its_table_is_empty_or_not_built(tmp_path: Path) -> None:
    current, _ = site(tmp_path, product(), f=facts(testsByName=[], builds=[], usage=None))
    words = Page((current / "fx-reference/rates/index.html").read_text()).words
    assert "Lineage not compiled for this release." in words
    assert "No data yet: no test result recorded for this product." in words and "No data yet: no run recorded in the last 35 days." in words
    assert "No data yet: the usage records (governance.query-usage) are not built yet." in words
    current, _ = site(tmp_path / "zero", product(), f=facts(usage={"queries30d": 0, "byTable": {"fx-reference.rates.daily": 0}}))
    words = Page((current / "fx-reference/rates/index.html").read_text()).words
    assert "No data yet: no query of this product by a reader in the 30 days before 2026-11-27 16:00 UTC." in words
    current, _ = site(tmp_path / "unread", product())
    words = Page((current / "fx-reference/rates/index.html").read_text()).words
    assert words.count("Not read: run-time facts unavailable (see Run-time status).") == 2  # quality and usage


def test_every_page_links_the_search_page_which_alone_loads_the_one_script(tmp_path: Path) -> None:
    current, _ = site(tmp_path, product(), product("reference-data.calendars"))
    assert (current / "search.js").read_text() == search.SCRIPT
    assert sorted(p.name for p in current.rglob("*.js")) == ["search.js"]
    assert "search.html" in Page((current / "index.html").read_text()).hrefs
    assert "../../search.html" in Page((current / "reference-data/calendars/index.html").read_text()).hrefs
    raw = (current / "search.html").read_text()
    assert raw.count("<script") == 1 and '<script src="search.js" defer></script>' in raw
    found = Page(raw)
    assert "reference_data.calendars.daily.note" in found.words and "reference-data/calendars/index.html#daily" in found.hrefs


def test_published_facts_and_freshness_in_words(tmp_path: Path) -> None:
    current, _ = site(tmp_path, product(), f=facts())
    words = Page((current / "fx-reference/rates/index.html").read_text()).words
    assert "2026-11-27 15:40 UTC, snapshot 42" in words
    assert "rates/scheduled__1, finished 2026-11-27 15:40 UTC: passed" in words
    assert "tests passing 7 pass (dbt invocation inv-1" in words
    assert "Current: the newest successful run finished 2026-11-27 15:40 UTC, after the run due 2026-11-27 15:30 UTC." in words
    index = Page((current / "index.html").read_text()).words
    assert "2026-11-27 15:40 UTC tests passing" in index


def test_failing_tests_and_a_failed_run_say_so_in_words(tmp_path: Path) -> None:
    f = facts(tests={"invocation": "inv-2", "at": T, "counts": {"pass": 5, "fail": 2, "error": 1}},
              lastRun={"runId": "r/2", "at": T, "ok": False, "failedTasks": "build", "lastOkAt": None})
    current, _ = site(tmp_path, product(), f=f)
    words = Page((current / "fx-reference/rates/index.html").read_text()).words
    assert "tests failing: 3" in words and "failed at build" in words
    assert "tests failing: 3" in Page((current / "index.html").read_text()).words


def test_state_badge_and_offset_gaps_are_shown_and_escaped(tmp_path: Path) -> None:
    gap = {"at": T, "partitions": [{"partition": 3, "fromOffset": 10, "toOffset": 19}], "reason": "<script>alert(1)</script>"}
    current, _ = site(tmp_path, product(), f=facts(state="partial: market-capture.kraken-trades.silver_trade", gaps=[gap]))
    raw = (current / "fx-reference/rates/index.html").read_text()
    words = Page(raw).words
    assert "State partial: market-capture.kraken-trades.silver_trade" in words
    assert "partition 3 offsets 10 to 19; reason: <script>alert(1)</script>" in words  # as text
    assert "<script>alert" not in raw and "&lt;script&gt;" in raw


def test_state_says_not_built_when_there_is_none(tmp_path: Path) -> None:
    current, _ = site(tmp_path, product(), f=facts(state=None, gaps=[]))
    words = Page((current / "fx-reference/rates/index.html").read_text()).words
    assert "State not built yet" in words and "Offset gaps" not in words


@pytest.mark.parametrize(("last_ok", "status", "cron", "start"), [
    (datetime(2026, 11, 27, 15, 35, tzinfo=timezone.utc), "active", "30 15 * * 1-5", "Current:"),
    (datetime(2026, 11, 26, 15, 35, tzinfo=timezone.utc), "active", "30 15 * * 1-5", "Due: the run due 2026-11-27 15:30 UTC"),
    (datetime(2026, 11, 20, 15, 35, tzinfo=timezone.utc), "active", "30 15 * * 1-5", "Late:"),
    (None, "paused", None, "Paused:"),
    (None, "active", None, "Nothing schedules"),
])
def test_freshness(last_ok: datetime | None, status: str, cron: str | None, start: str) -> None:
    doc = product(status=status, periodicity=cron) if cron else {k: v for k, v in product(status=status).items() if k != "periodicity"}
    pf = {"lastRun": {"lastOkAt": last_ok}}
    assert k2site.freshness(doc, pf, NOW).startswith(start)


def test_cron_fires_before() -> None:
    fri = datetime(2026, 11, 27, 15, 29, tzinfo=timezone.utc)  # a Friday
    assert k2site.fires_before("30 15 * * 1-5", fri) == [datetime(2026, 11, 26, 15, 30, tzinfo=timezone.utc),
                                                         datetime(2026, 11, 25, 15, 30, tzinfo=timezone.utc)]
    mon = datetime(2026, 11, 30, 10, 0, tzinfo=timezone.utc)
    assert k2site.fires_before("30 15 * * 1-5", mon)[0] == datetime(2026, 11, 27, 15, 30, tzinfo=timezone.utc)  # skips the weekend
    assert k2site.fires_before("*/10 * * * *", NOW) == [NOW, datetime(2026, 11, 27, 15, 50, tzinfo=timezone.utc)]
    assert k2site.fires_before("0 5 * * 1", NOW)[0] == datetime(2026, 11, 23, 5, 0, tzinfo=timezone.utc)
    assert k2site.fires_before("0 4 1 * 0", NOW)[0] == datetime(2026, 11, 22, 4, 0, tzinfo=timezone.utc)  # day 1 OR a Sunday


def test_facts_unavailable_is_a_visible_line_and_fails_only_when_strict(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    rel = release(tmp_path, product())

    def refused() -> None:
        raise k2site.FactsUnavailable("Trino not asked: no connection settings (OSError)")

    monkeypatch.setattr(k2site, "connect", refused)
    assert k2site.main(["--release", str(rel), "--out", str(tmp_path / "a")]) == 0
    assert k2site.main(["--release", str(rel), "--out", str(tmp_path / "b"), "--strict"]) == 1
    for name in ("index.html", "fx-reference/rates/index.html"):
        words = Page((tmp_path / "a" / k2site.CURRENT / name).read_text()).words
        assert "Run-time facts unavailable at 2026" in words and "Trino not asked: no connection settings (OSError)" in words
    assert "fx-reference-team" in Page((tmp_path / "a/current/fx-reference/rates/index.html").read_text()).words


def test_two_runs_are_byte_identical(tmp_path: Path) -> None:
    docs = [product(), product("reference-data.calendars")]
    a, _ = site(tmp_path / "1", *copy.deepcopy(docs), f=facts())
    b, _ = site(tmp_path / "2", *copy.deepcopy(docs), f=facts())
    files = sorted(str(p.relative_to(a)) for p in a.rglob("*") if p.is_file())
    assert files == sorted(str(p.relative_to(b)) for p in b.rglob("*") if p.is_file())
    assert all((a / f).read_bytes() == (b / f).read_bytes() for f in files)


def test_the_swap_renames_one_symlink_and_keeps_the_tree_before(tmp_path: Path) -> None:
    out = tmp_path / "site"
    first = k2site.publish({"index.html": "one"}, out)
    second = k2site.publish({"index.html": "two"}, out)
    assert os.readlink(out / "current") == second.name and (out / "current/index.html").read_text() == "two"
    assert first.exists()  # a reader mid-request on the old tree still finds it
    assert oct((second / "index.html").stat().st_mode & 0o777) == "0o644" and oct(second.stat().st_mode & 0o777) == "0o755"
    third = k2site.publish({"index.html": "three"}, out)
    assert not first.exists() and second.exists() and os.readlink(out / "current") == third.name
    assert sorted(p.name for p in out.iterdir()) == sorted(["current", second.name, third.name])


def test_a_real_directory_where_the_symlink_goes_is_refused(tmp_path: Path) -> None:
    (tmp_path / "site/current").mkdir(parents=True)
    with pytest.raises(RuntimeError, match="not a symlink"):
        k2site.publish({"index.html": "x"}, tmp_path / "site")


class Cursor:
    def __init__(self, conn: "Conn") -> None:
        self.conn = conn
        self.rows: list[tuple[Any, ...]] = []

    def execute(self, sql: str, params: list[Any]) -> None:
        self.conn.calls.append((sql, params))
        for needle, answer in self.conn.answers.items():
            if needle in sql:
                if isinstance(answer, Exception):
                    raise answer
                self.rows = answer
                return
        raise AssertionError(f"unexpected query {sql}")

    def fetchall(self) -> list[tuple[Any, ...]]:
        return self.rows


class Conn:
    def __init__(self, answers: dict[str, Any]) -> None:
        self.answers = answers
        self.calls: list[tuple[str, list[Any]]] = []

    def cursor(self) -> Cursor:
        return Cursor(self)


def not_found(name: str = "TABLE_NOT_FOUND") -> trino.exceptions.TrinoUserError:
    return trino.exceptions.TrinoUserError({"errorName": name, "message": "m"}, "q")


TIMED_OUT = trino.exceptions.TrinoQueryError({"errorName": "EXCEEDED_TIME_LIMIT", "errorType": "INSUFFICIENT_RESOURCES",
                                              "message": "Query exceeded the maximum execution time limit of 30.00s"}, "q")


def test_read_facts_binds_values_and_reads_the_bases_refs(tmp_path: Path) -> None:
    connector = output("bronze", relation="lake.rates.bronze", build="connector", testedRef="main", dbtDocs=None)
    rel = release(tmp_path, product(outputs=[output("daily"), connector]), product("reference-data.calendars"))
    conn = Conn({'"fx_reference"."rates__base"."daily$refs"': [(42,)], '"lake"."rates"."bronze$refs"': [(7,)],
                 '"reference_data"."calendars__base"."daily$refs"': not_found("SCHEMA_NOT_FOUND"),
                 'min("recorded_at")': [("fx-reference.rates", 42, T), ("fx-reference.rates", 7, T)],
                 "WITH runs AS": [("fx-reference.rates", "r/1", T, True, "", T, None)],
                 '"task" = \'build\'': [],
                 "WITH newest AS": [("fx-reference.rates", "inv-1", T, f"t{i}", "pass", 0) for i in range(7)]
                 + [("fx-reference.rates", "inv-1", T, "t7", "fail", 3)], '"query_usage"': []})
    got = k2site.read_facts(conn, rel)
    pf = got["products"]["fx-reference.rates"]
    assert pf["outputs"] == {"fx-reference.rates.daily": {"snapshot": 42, "publishedAt": T},
                             "fx-reference.rates.bronze": {"snapshot": 7, "publishedAt": T}}
    assert pf["tests"] == {"invocation": "inv-1", "at": T, "counts": {"pass": 7, "fail": 1}}
    assert pf["lastRun"]["ok"] is True
    never = got["products"]["reference-data.calendars"]
    assert never["outputs"]["reference-data.calendars.daily"] == {"snapshot": None, "publishedAt": None}
    refs = [p for s, p in conn.calls if "$refs" in s]
    assert ["audited", "TAG"] in refs and ["main", "BRANCH"] in refs
    assert got["missing"] == {}
    assert [p for s, p in conn.calls if "min(" in s] == [[7, 42]]  # one lookup for every output's publish, never one each
    assert [p for s, p in conn.calls if "WITH runs" in s] == [["fx-reference.rates", "reference-data.calendars"]]
    for sql, _ in conn.calls:  # no value is ever part of a statement: only names from the release
        assert "fx-reference.rates" not in sql and "42" not in sql and "TAG" not in sql


def test_read_facts_with_no_run_records_yet(tmp_path: Path) -> None:
    rel = release(tmp_path, product())
    conn = Conn({"$refs": not_found(), "WITH runs AS": not_found(), "WITH newest AS": not_found(), '"task" = \'build\'': not_found(),
                 '"query_usage"': not_found("SCHEMA_NOT_FOUND")})
    got = k2site.read_facts(conn, rel)
    assert got["missing"] == {}  # not built yet is no data, never an unread fact
    pf = got["products"]["fx-reference.rates"]
    assert pf == {"outputs": {"fx-reference.rates.daily": {"snapshot": None, "publishedAt": None}}, "lastRun": None, "tests": None, "state": None,
                  "gaps": [], "testsByName": [], "builds": [], "inputsRead": None, "usage": None, "jobs": []}


def test_read_facts_gives_each_tests_status_by_name_and_the_last_runs_newest_first(tmp_path: Path) -> None:
    rel = release(tmp_path, product(), product("reference-data.calendars"))
    t = [datetime(2026, 11, 27, h, 0, tzinfo=timezone.utc) for h in range(10)]
    conn = Conn({"$refs": [], "WITH runs AS": [("fx-reference.rates", "r/9", t[9], False, "build", t[8], None),  # Trino's order: newest first
                                               ("fx-reference.rates", "r/8", t[8], True, "", t[8], None),
                                               ("reference-data.calendars", "c/1", t[1], True, "", t[1], None)],
                 '"task" = \'build\'': [],
                 "WITH newest AS": [("fx-reference.rates", "inv-2", t[9], "unique_x", "fail", 2),
                                    ("fx-reference.rates", "inv-2", t[9], "not_null_day", "pass", 0)],
                 '"query_usage"': []})
    got = k2site.read_facts(conn, rel)["products"]
    pf = got["fx-reference.rates"]
    assert pf["lastRun"] == {"runId": "r/9", "at": t[9], "ok": False, "failedTasks": "build", "lastOkAt": t[8]}
    assert pf["builds"] == [{"runId": "r/9", "at": t[9], "ok": False, "failedTasks": "build"},
                            {"runId": "r/8", "at": t[8], "ok": True, "failedTasks": ""}]
    assert pf["testsByName"] == [{"name": "not_null_day", "status": "pass", "failures": 0},
                                 {"name": "unique_x", "status": "fail", "failures": 2}]
    assert pf["tests"] == {"invocation": "inv-2", "at": t[9], "counts": {"fail": 1, "pass": 1}}
    assert got["reference-data.calendars"]["builds"] == [{"runId": "c/1", "at": t[1], "ok": True, "failedTasks": ""}]
    assert got["reference-data.calendars"]["testsByName"] == []
    runs = next(sql for sql, _ in conn.calls if "WITH runs AS" in sql)
    assert f"n <= {k2site.BUILDS}" in runs and k2site.BUILDS == 5 and 'ORDER BY "product_id", n' in runs
    assert not any('"message"' in sql for sql, _ in conn.calls)  # a unit test's diff holds rows: never read


def test_usage_counts_queries_by_counted_principals_only_and_never_names_one(tmp_path: Path) -> None:
    rates = product(outputs=[output("daily"), output("bronze", relation="lake.rates.bronze", build="connector", testedRef="main", dbtDocs=None),
                             output("hot", relation=None, build="serving", testedRef=None, dbtDocs=None)])
    rel = release(tmp_path, rates, product("reference-data.calendars"))
    conn = Conn({"$refs": [], "WITH runs AS": [], '"task" = \'build\'': [], "WITH newest AS": [],
                 "split_part": [("rates", "daily", "p.analyst-a", 3), ("rates", "daily", "svc.partner-dashboard", 1),
                                ("rates", "landing", "p.analyst-a", 1), ("rates", "daily", "pub_rates", 7),
                                ("rates", "bronze", "dbt_rates", 2), ("calendars", "daily", "svc.catalog", 5)],
                 '"query_usage"': [("rates", "p.analyst-a", 3), ("rates", "svc.api", 9), ("rates", "dbt_rates", 4),
                                   ("rates", "k2_release_0123456789ab", 1), ("rates", "svc.partner-dashboard", 2),
                                   ("rates", "k2_release_x", 1), ("calendars", "svc.catalog", 5)]})
    got = k2site.read_facts(conn, rel)["products"]
    assert got["fx-reference.rates"]["usage"] == {"queries30d": 6, "byTable": {"fx-reference.rates.daily": 4, "fx-reference.rates.bronze": 0}}
    assert got["reference-data.calendars"]["usage"] == {"queries30d": 0, "byTable": {"reference-data.calendars.daily": 0}}
    reads = [(sql, params) for sql, params in conn.calls if k2site.USAGE in sql]
    assert len(reads) == 2 and all(params == ["rates", "calendars"] for _, params in reads)
    assert all(f"INTERVAL '{k2site.USAGE_DAYS}' DAY" in sql and "svc." not in sql and "p.analyst" not in sql for sql, _ in reads)


def test_the_inputs_the_newest_build_read_and_its_lineage_jobs(tmp_path: Path) -> None:
    rel = release(tmp_path, product())
    t = [datetime(2026, 11, 27, h, 0, tzinfo=timezone.utc) for h in range(10)]
    listed = [{"contractId": "fx-reference.ecb.silver_rates", "relation": "fx_reference.ecb.silver_rates", "snapshot": 7123456789012345678,
               "state": "active", "lagMinutes": 12.5}, {"contractId": "fx-reference.ecb.gold", "relation": "fx_reference.ecb.gold",
                                                         "snapshot": None, "state": "paused", "lagMinutes": None}]
    old = [{"contractId": "fx-reference.ecb.silver_rates", "relation": "x", "snapshot": 1, "state": "active", "lagMinutes": 1}]
    build = [("fx-reference.rates", "rates/2", "build", "started", t[5], json.dumps(listed), None),
             ("fx-reference.rates", "rates/2", "build", "started", t[5], json.dumps(listed[:1]), None),
             ("fx-reference.rates", "rates/2", "build", "audited", t[6], None, None),
             ("fx-reference.rates", "rates/1", "build", "started", t[1], json.dumps(old), None)]
    ol_task, ol_dbt = "0193a2b4-0000-7000-8000-000000000001", "0193a2b4-0000-7000-8000-000000000002"
    conn = Conn({"$refs": [], "WITH runs AS": [("fx-reference.rates", "rates/2", t[6], True, "", t[6], [ol_task, ol_dbt])],
                 '"task" = \'build\'': build, "WITH newest AS": [], '"query_usage"': not_found(),
                 '"run_event"': [(ol_task, None, "k2", "rates.build", "START", t[4]), (ol_task, None, "k2", "rates.build", "COMPLETE", t[7]),
                                 (ol_dbt, ol_task, "k2", "rates.build.dbt", "COMPLETE", t[6]),
                                 ("node-1", ol_dbt, "k2", "fx_reference_build.rates__base.daily.build.run", "COMPLETE", t[6])]})
    pf = k2site.read_facts(conn, rel)["products"]["fx-reference.rates"]
    assert pf["inputsRead"] == [{"contractId": "fx-reference.ecb.gold", "snapshot": None, "state": "paused", "lagMinutes": None},
                                {"contractId": "fx-reference.ecb.silver_rates", "snapshot": "7123456789012345678", "state": "active", "lagMinutes": 12.5}]
    assert pf["jobs"] == [{"namespace": "k2", "name": "rates.build", "runId": ol_task, "eventType": "COMPLETE", "eventTime": t[7]},
                          {"namespace": "k2", "name": "rates.build.dbt", "runId": ol_dbt, "eventType": "COMPLETE", "eventTime": t[6]}]
    assert pf["usage"] is None  # the usage view not built yet: no data, never a failed site
    events = next(params for sql, params in conn.calls if '"run_event"' in sql)
    assert sorted(events) == sorted([ol_task, ol_dbt] * 2)  # the lastRun's ids, read with its run
    recs = next(sql for sql, _ in conn.calls if '"task" = \'build\'' in sql)
    assert 'WHERE "event" = \'offset_gap\' OR "run_id" = newest_build' in recs  # the newest build's rows, not every build's


def test_no_lineage_job_without_a_run_or_before_the_events_are_built(tmp_path: Path) -> None:
    rel = release(tmp_path, product(), product("reference-data.calendars"))
    conn = Conn({"$refs": [], "WITH runs AS": [("fx-reference.rates", "rates/2", T, True, "", T, ["u-1"])], '"task" = \'build\'': [],
                 "WITH newest AS": [], '"query_usage"': [], '"run_event"': not_found()})
    got = k2site.read_facts(conn, rel)["products"]
    assert got["fx-reference.rates"]["jobs"] == [] and got["reference-data.calendars"]["jobs"] == []
    assert got["reference-data.calendars"]["inputsRead"] is None  # never built


def test_the_run_facts_file_is_i4s_shape_and_says_when_the_facts_were_not_read(tmp_path: Path) -> None:
    f = facts(inputsRead=[{"contractId": "fx-reference.ecb.gold", "snapshot": "9", "state": "active", "lagMinutes": 0.5}],
              jobs=[{"namespace": "k2", "name": "rates.build", "runId": "u-1", "eventType": "COMPLETE", "eventTime": T}],
              usage={"queries30d": 4, "byTable": {}}, testsByName=[{"name": "t", "status": "pass", "failures": 0}])
    current, _ = site(tmp_path / "read", product(), f=f)
    got = json.loads((current / "run-facts.json").read_text())
    assert got == {"schema": 1, "release": RELEASE_ID, "generatedAt": "2026-11-27T16:00:00.000000Z", "available": True, "products": {
        "fx-reference.rates": {"lastRun": {"runId": "rates/scheduled__1", "at": "2026-11-27T15:40:00.000000Z", "ok": True,
                                           "failedTasks": "", "lastOkAt": "2026-11-27T15:40:00.000000Z"},
                               "inputsRead": [{"contractId": "fx-reference.ecb.gold", "snapshot": "9", "state": "active", "lagMinutes": 0.5}],
                               "jobs": [{"namespace": "k2", "name": "rates.build", "runId": "u-1", "eventType": "COMPLETE",
                                         "eventTime": "2026-11-27T15:40:00.000000Z"}]}}}
    current, _ = site(tmp_path / "unread", product())
    assert json.loads((current / "run-facts.json").read_text()) == {
        "schema": 1, "release": RELEASE_ID, "generatedAt": "2026-11-27T16:00:00.000000Z", "available": False, "products": {}}


@pytest.mark.parametrize("error", [trino.exceptions.HttpError("503"), ConnectionRefusedError(),
                                   trino.exceptions.TrinoConnectionError("failed to execute: refused")])
def test_read_facts_unreachable_is_unavailable(tmp_path: Path, error: Exception) -> None:
    with pytest.raises(k2site.FactsUnavailable, match="^Trino did not answer"):
        k2site.read_facts(Conn({"$refs": error}), release(tmp_path, product()))


def test_a_query_trino_stops_leaves_only_its_facts_unknown_and_names_the_error(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    """The live failure (2026-12-01): a run-record read ran past query_max_run_time. Trino answered
    EXCEEDED_TIME_LIMIT; the page says so, and shows each fact the other queries read."""
    rel = release(tmp_path, product(), product("reference-data.calendars"))
    answers = {'"fx_reference"."rates__base"."daily$refs"': [(42,)],
               '"reference_data"."calendars__base"."daily$refs"': not_found("PERMISSION_DENIED"),
               'min("recorded_at")': [("fx-reference.rates", 42, T)], "WITH runs AS": TIMED_OUT,
               "WITH newest AS": [("fx-reference.rates", "inv-1", T, "t0", "pass", 0)], '"query_usage"': []}
    got = k2site.read_facts(Conn(answers), rel)
    why = "a query failed in Trino (EXCEEDED_TIME_LIMIT)"
    assert got["available"] is True
    assert got["missing"] == {"publishes": "a query failed in Trino (PERMISSION_DENIED)", "runs": why, "jobs": why}
    assert got["products"]["fx-reference.rates"]["tests"]["counts"] == {"pass": 1}
    monkeypatch.setattr(k2site, "connect", lambda: Conn(answers))
    assert k2site.main(["--release", str(rel), "--out", str(tmp_path / "a")]) == 0
    assert f"facts read but jobs: {why}; publishes:" in capsys.readouterr().out
    assert k2site.main(["--release", str(rel), "--out", str(tmp_path / "b"), "--strict"]) == 1
    words = Page((tmp_path / "a/current/fx-reference/rates/index.html").read_text()).words
    assert "Some run-time facts unavailable at 2026" in words and f"runs: {why}" in words and "did not answer" not in words
    assert f"Last run unknown: {why}" in words and f"Freshness unknown: {why}" in words
    assert "tests passing 1 pass" in words  # the tests were read: shown
    assert f"Not read: {why} (see Run-time status)." in words  # the last runs, under Quality
    assert json.loads((tmp_path / "a/current/run-facts.json").read_text())["available"] is False


def test_a_name_that_is_not_the_catalogs_grammar_is_never_sent() -> None:
    with pytest.raises(ValueError):
        k2site._quoted('a.b"; DROP TABLE x; --.c')
