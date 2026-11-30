"""scripts/api_verify.py (W3-6a) against a k2-api faked over HTTP.

The route lines pass on an API that answers as the release says and fail on a wrong state header
or a route that is not there. The checks need
k2gen's model, so the module reruns itself in platform/k2gen's locked environment, as
tests/test_deploy.py does.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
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

    sys.path.insert(0, str(ROOT / "scripts"))
    import api_verify as apv

    ID = "v3.0.0-test-0123456789ab"
    CANARY = "governance.access-canary"
    REL = "governance.access_canary.events"
    KEY = "k2_key-of-the-test-0123456789"

    def release(root: Path) -> Path:
        """A release directory with what the checks read: its manifest and its catalog, read-only as a sealed one is."""
        r = root / ID
        (r / "compiled/catalog/products").mkdir(parents=True)
        (r / "manifest.json").write_text(json.dumps({"release": ID}))
        cols = [{"name": n, "type": t, "required": True, "primaryKey": n != "note",
                 **({"primaryKeyPosition": 1 + (n == "region")} if n != "note" else {})} for n, t in (("id", "bigint"), ("region", "varchar"), ("note", "varchar"))]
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
        rel = release(tmp_path / "releases")
        api.answer = k2api(rel)
        asked: set[str] = set()
        lines, served = apv.routes(rel, KEY, asked)
        assert [v for _, v, _ in lines] == ["PASS"] * 7, lines
        assert sorted(set(served) - asked) == [apv.DATA]  # the rows' REST legs ask that one
        assert ("/v1/lineage/access-canary", {"direction": "down"}) in api.seen

    @pytest.mark.parametrize("wrong,line,says", [
        ("state", "GET /v1/products/{domain}/{product}", "K2-Product-State None"),
        ("lineage", "GET /v1/lineage/{product}", "expected 200"),
        ("unasked", None, None)])
    def test_a_route_answering_otherwise_fails_its_line(api, tmp_path, wrong, line, says):
        rel = release(tmp_path / "releases")
        api.answer = k2api(rel, wrong)
        asked: set[str] = set()
        lines, served = apv.routes(rel, KEY, asked)
        if line is None:  # a path of the served document never asked: run()'s last line fails on it
            assert "/v1/unasked" in served and "/v1/unasked" not in asked
            return
        (verdict, why), = [(v, w) for what, v, w in lines if what == line]
        assert verdict == "FAIL" and says in why, why
