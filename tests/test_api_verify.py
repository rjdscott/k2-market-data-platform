"""scripts/api_verify.py (W3-6a to W3-6c) against a k2-api faked over HTTP and a Trino faked in process.

The plant puts a retired fixture in a scratch copy and leaves the release as it was; the route lines
pass on an API that answers as the release says and fail on a retired product served 200, a wrong
state header or a route that is not there; a cursor walk follows `next` to null and fails on a
skipped row or a page short of its limit with a next; `as_of` reads the published day's slot view
and fails on a row of a failing build, a missing asOf or rows SQL does not read. The checks need
k2gen's model, so the module reruns itself in platform/k2gen's locked environment, as
tests/test_deploy.py does. The run against a real k2-api is `make api-verify RELEASE=<dir>`.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import date
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent

try:
    import k2gen  # noqa: F401
except ImportError:
    if os.environ.get("K2_API_VERIFY_TESTS_INNER"):  # the rerun itself lacks it: fail, never recurse
        raise

    def test_api_verify_cases_in_the_k2gen_environment() -> None:
        p = subprocess.run(["uv", "run", "--project", "platform/k2gen", "--locked", "-q", "python", "-m", "pytest", "-q",
                            "-p", "no:cacheprovider", str(Path(__file__).relative_to(ROOT))],
                           cwd=ROOT, capture_output=True, text=True, env={**os.environ, "K2_API_VERIFY_TESTS_INNER": "1"})
        assert p.returncode == 0, p.stdout[-8000:] + p.stderr[-2000:]
else:
    import http.server
    import threading
    import urllib.parse

    from k2gen import model

    sys.path.insert(0, str(ROOT / "scripts"))
    import access_verify as av
    import api_verify as apv

    ID = "v3.0.0-test-0123456789ab"
    CANARY = "governance.access-canary"
    REL = "governance.access_canary.events"
    PATH = "/v1/data/governance/access-canary/events"
    KEY = "k2_key-of-the-test-0123456789"
    COLS = [("id", "bigint"), ("region", "varchar"), ("note", "varchar")]
    SEED = [[1, "north", "n1"], [1, "south", "s1"], [2, "north", "n2"], [3, "north", "n3"], [4, "south", "s4"]]

    def release(root: Path) -> Path:
        """A release directory with what the checks read: its manifest and its catalog, read-only as a sealed one is."""
        r = root / ID
        (r / "compiled/catalog/products").mkdir(parents=True)
        (r / "manifest.json").write_text(json.dumps({"release": ID}))
        cols = [{"name": n, "type": t, "required": True, "primaryKey": n != "note",
                 **({"primaryKeyPosition": 1 + (n == "region")} if n != "note" else {})} for n, t in COLS]
        doc = {"id": CANARY, "name": "access-canary", "domain": "governance", "status": "active",
               "outputs": [{"contractId": f"{CANARY}.events", "relation": REL, "columns": cols}]}
        (r / f"compiled/catalog/products/{CANARY}.json").write_text(json.dumps(doc))
        (r / "compiled/catalog/index.json").write_text(json.dumps({"tag": "t", "products": [
            {"id": CANARY, "name": "access-canary", "domain": "governance", "status": "active", "owner": "o", "purpose": "p"}]}))
        for p in (*r.rglob("*"), r):
            p.chmod(p.stat().st_mode & ~0o222)
        return r

    class FakeApi:
        """k2-api over HTTP, in memory: `self.answer(path, query, auth)` gives (status, headers, body)."""

        def __init__(self) -> None:
            fake = self
            self.answer = lambda path, query, auth: (404, {}, {"error": "not_found", "message": "m"})
            self.seen: list[tuple[str, dict[str, str]]] = []

            class Handler(http.server.BaseHTTPRequestHandler):
                def log_message(self, *a: object) -> None:
                    pass

                def do_GET(self) -> None:
                    path, _, q = self.path.partition("?")
                    query = dict(urllib.parse.parse_qsl(q))
                    fake.seen.append((path, query))
                    status, headers, body = fake.answer(urllib.parse.unquote(path), query, self.headers.get("Authorization"))
                    data = body.encode() if isinstance(body, str) else json.dumps(body).encode()
                    self.send_response(status)
                    for k, v in headers.items():
                        self.send_header(k, v)
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)

            self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
            threading.Thread(target=self.server.serve_forever, daemon=True).start()
            self.url = f"http://127.0.0.1:{self.server.server_port}"

    @pytest.fixture
    def api(monkeypatch):
        fake = FakeApi()
        monkeypatch.setenv("K2_API_URL", fake.url)
        yield fake
        fake.server.shutdown()

    class FakeTrino:
        """Every statement answers `rows` in COLS; records (user, sql)."""

        def __init__(self, rows: list[list[object]]) -> None:
            self.rows, self.seen = rows, []

        def run(self, user, sql, session=None, as_user=None, zone=None):
            self.seen.append((user, sql))
            return av.Answer(rows=self.rows, columns=COLS)

    # ---- the plant --------------------------------------------------------------------------------

    def test_the_plant_puts_a_retired_fixture_in_a_scratch_copy_and_leaves_the_release(tmp_path):
        r = release(tmp_path / "releases")
        before = {p: p.read_bytes() for p in r.rglob("*") if p.is_file()}
        out = apv.plant(r, tmp_path / "scratch")
        assert out == tmp_path / "scratch" / ID and {p: p.read_bytes() for p in r.rglob("*") if p.is_file()} == before
        index = json.loads((out / apv.INDEX).read_text())["products"]
        fixture = f"governance.{apv.FIXTURE}"
        assert [e["id"] for e in index] == [CANARY, fixture] and index[1]["status"] == "retired"
        doc = json.loads((out / f"compiled/catalog/products/{fixture}.json").read_text())
        assert doc["id"] == fixture and doc["status"] == "retired" and doc["lifecycleChange"]["since"]
        assert doc["outputs"][0]["contractId"] == f"{fixture}.events" and doc["outputs"][0]["relation"] is None
        assert av.route(out, REL) == (PATH, ["id", "region"])  # a row's route stays the real product's
        with pytest.raises(SystemExit, match="never be a real one"):
            apv.plant(out, tmp_path / "again")

    # ---- routes -----------------------------------------------------------------------------------

    def k2api(rel: Path, wrong: str = ""):
        """An answer function serving `rel` as I-5 says, but for the one `wrong` named."""
        index = {e["id"]: e for e, _ in apv.products(rel)}
        paths = ["/healthz", "/v1/openapi.json", "/v1/release", "/v1/products", "/v1/products/{domain}/{product}",
                 "/v1/products/{domain}/{product}/contracts/{table}.odcs.yaml", apv.DATA, "/v1/lineage/{product}"]

        def product(pid: str, ok: object):
            e = index[pid]
            state = {apv.STATE: e["status"]} if wrong != "state" else {}
            if e["status"] == "retired" and wrong != "retired-200":
                return 410, state, {"error": "gone" if wrong == "retired-error" else "retired", "message": f"{pid} is retired"}
            return 200, state, ok

        def answer(path: str, query: dict[str, str], auth: str | None):
            parts = path.split("/")
            if path == "/healthz":
                return 200, {}, {"status": "ok"}
            if path == "/v1/openapi.json":
                return 200, {}, {"paths": {p: {} for p in paths + (["/v1/unasked"] if wrong == "unasked" else [])}}
            if path == "/v1/release":
                return 200, {}, {"release": rel.name}
            if path == "/v1/products":
                return 200, {}, list(index.values())
            if path.startswith("/v1/lineage/") and wrong != "lineage":
                pid = next(i for i, e in index.items() if e["name"] == parts[3])
                return product(pid, {"product": pid, "direction": query["direction"]})
            if path.startswith("/v1/products/") and len(parts) == 5:
                return product(f"{parts[3]}.{parts[4]}", {"id": f"{parts[3]}.{parts[4]}"})
            if path.startswith("/v1/products/") and parts[5] == "contracts":
                return product(f"{parts[3]}.{parts[4]}", "kind: DataContract\n")
            if path.startswith("/v1/data/") and auth == f"Bearer {KEY}":
                return product(f"{parts[3]}.{parts[4]}", {"rows": [], "next": None})
            return 404, {}, {"error": "not_found", "message": "m"}
        return answer

    def test_the_routes_pass_on_an_api_that_answers_as_the_release_says(api, tmp_path):
        rel = apv.plant(release(tmp_path / "releases"), tmp_path / "scratch")
        api.answer = k2api(rel)
        asked: set[str] = set()
        lines, served = apv.routes(rel, KEY, asked)
        assert [v for _, v, _ in lines] == ["PASS"] * 8, lines
        assert sorted(served) == sorted(asked)  # the retired product's data route asked too
        assert ("/v1/lineage/retired-fixture", {"direction": "down"}) in api.seen

    @pytest.mark.parametrize("wrong,line,says", [
        ("retired-200", "GET /v1/products/{domain}/{product}", "expected 410"),
        ("retired-error", "GET /v1/products/{domain}/{product}", "without error `retired`"),
        ("state", "GET /v1/products/{domain}/{product}", "K2-Product-State None"),
        ("lineage", "GET /v1/lineage/{product}", "expected 200"),
        ("unasked", None, None)])
    def test_a_route_answering_otherwise_fails_its_line(api, tmp_path, wrong, line, says):
        rel = apv.plant(release(tmp_path / "releases"), tmp_path / "scratch")
        api.answer = k2api(rel, wrong)
        asked: set[str] = set()
        lines, served = apv.routes(rel, KEY, asked)
        if line is None:  # a path of the served document never asked: run()'s last line fails on it
            assert "/v1/unasked" in served and "/v1/unasked" not in asked
            return
        (verdict, why), = [(v, w) for what, v, w in lines if what == line]
        assert verdict == "FAIL" and says in why, why

    # ---- the cursor walk --------------------------------------------------------------------------

    def pages(rows: list[list[object]], skip: int = 0, full_next: bool = False):
        """The data route paging `rows` by an offset cursor; `skip` rows lost between pages, or a next on every page."""
        def answer(path, query, auth):
            if "as_of" in query:
                return 400, {}, {"error": "bad_as_of", "message": "m"}
            at, limit = int(query.get("cursor", 0)), int(query["limit"])
            page = rows[at:at + limit]
            more = at + limit < len(rows) or full_next
            return 200, {}, {"rows": [dict(zip([c for c, _ in COLS], r)) for r in page],
                             "next": str(at + limit + skip) if more else None}
        return answer

    def test_a_cursor_walk_follows_next_to_null_and_matches_sql_in_key_order(api):
        api.answer = pages(SEED)
        trino = FakeTrino(SEED)
        ok, why = apv.walk(trino, "p.canary-full", REL, PATH, ["id", "region"], KEY)
        assert ok and "3 page(s) of limit 2" in why, why
        assert trino.seen == [("p.canary-full", 'SELECT * FROM "governance"."access_canary"."events" ORDER BY "id", "region"')]
        assert [q.get("cursor") for _, q in api.seen] == [None, "2", "4"] and {q["limit"] for _, q in api.seen} == {"2"}

    @pytest.mark.parametrize("answer,says", [
        (pages(SEED, skip=1), "not SQL's 5 in key order"),
        (pages(SEED[::-1]), "not SQL's 5 in key order"),  # every row, out of order
        (pages(SEED, full_next=True), "with a next"),
        (lambda p, q, a: (422, {}, {"error": "result_too_large", "message": "m"}), "result_too_large")])
    def test_a_walk_that_loses_a_row_or_never_ends_fails(api, answer, says):
        api.answer = answer
        ok, why = apv.walk(FakeTrino(SEED), "p.canary-full", REL, PATH, ["id", "region"], KEY)
        assert not ok and says in why, why

    # ---- as_of ------------------------------------------------------------------------------------

    DAY = date(2026, 11, 29)
    PUBLISHED = DAY.isoformat()

    def dated(rows, published=PUBLISHED, status=200):
        def answer(path, query, auth):
            if status != 200:
                return status, {}, {"error": "as_of_unavailable", "message": "m"}
            return 200, {}, {"rows": [dict(zip([c for c, _ in COLS], r)) for r in rows], "next": None,
                             "asOf": {"requested": query["as_of"], **({"published": published} if published else {})}}
        return answer

    def test_as_of_reads_the_published_days_slot_view_and_no_failed_row(api):
        api.answer = dated(SEED)
        trino = FakeTrino(SEED)
        ok, why = apv.as_of(trino, "p.canary-full", REL, PATH, ["id", "region"], KEY, DAY, {(1001, "north")})
        assert ok and "none of the 1 key(s)" in why, why
        view = model.quote_relation(model.slot_view_relation(REL, model.slot_of(DAY)))
        assert trino.seen == [("p.canary-full", f"SELECT * FROM {view}")]
        assert api.seen[0][1] == {"as_of": "2026-11-29", "limit": str(av.REST_PAGE)}

    @pytest.mark.parametrize("answer,failed,says", [
        (dated(SEED + [[1001, "north", "zz"]]), {(1001, "north")}, "not the 5 SQL reads"),
        (dated(SEED, published=None), None, "without asOf.published"),
        (dated(SEED, published="2026-11-30"), None, "asOf"),
        (dated(SEED[:4]), None, "not the 5 SQL reads"),
        (dated([[1, "north", "changed"], *SEED[1:]]), None, "not the 5 SQL reads"),  # as many rows, one value other
        (dated(SEED, status=422), None, "as_of_unavailable")])
    def test_an_as_of_answer_otherwise_fails(api, answer, failed, says):
        api.answer = answer
        ok, why = apv.as_of(FakeTrino(SEED), "p.canary-full", REL, PATH, ["id", "region"], KEY, DAY, failed)
        assert not ok and says in why, why

    def test_a_failing_builds_row_fails_as_of_even_where_sql_reads_it_too(api):
        leaked = SEED + [[1001, "north", "zz"]]  # the slot view would have to be wrong too: the key check still holds
        api.answer = dated(leaked)
        ok, why = apv.as_of(FakeTrino(leaked), "p.canary-full", REL, PATH, ["id", "region"], KEY, DAY, {(1001, "north")})
        assert not ok and "a failing build's" in why, why
