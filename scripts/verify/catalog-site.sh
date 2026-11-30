#!/usr/bin/env bash
# The catalog site against its release (plan 003 Verification, W3-10; plan 006, W2-7; I-6 of
# docs/development/phase-001-interfaces.md):
#   bash scripts/verify/catalog-site.sh                      # offline: compile a trial release
#        (ci-validate.sh), generate with --no-facts into a temp dir, check it, then plant a secret
#        in a copy and check that the check fails
#   bash scripts/verify/catalog-site.sh <release dir> <site dir>   # check a generated site; <site
#        dir> is what k2-api serves at /catalog/ (<out>/current)
# Asserts a page per product of the release's catalog index, each linking /dbt-docs/ and holding
# the product's owner, every table name, each table's readers or "no reader role", and its lineage
# (one diagram per closure with an edge), quality and usage sections; every product and column in
# search.html; exactly one .js file, search.js, byte for byte the release's search.SCRIPT, loaded
# by search.html's one <script> tag and by no other page; no src but that, no event handler, no
# href but https: or site-relative; run-facts.json in I-4's shape with no principal id, base name
# or query text; and no secret-looking text in any file. It reads no secret file: it only looks for
# the patterns.
set -euo pipefail
cd "$(dirname "$0")/../.."

check() {  # check <release dir> <site dir>; pyyaml reads the release's principals file
  uv run -q --no-project --with pyyaml==6.0.4 python3 - "$1" "$2" <<'PY'
import json, re, sys
from html.parser import HTMLParser
from pathlib import Path

import yaml

release, site = Path(sys.argv[1]), Path(sys.argv[2])
sys.path.insert(0, str(release / "platform/platform/catalog-site"))
import search  # the release's own: search.js must be its SCRIPT byte for byte
# The names and shapes of secrets: a password or secret named, a bearer token, a k2 API key
# ("k2_" + token_urlsafe(32), scripts/principal-secret.py), an AWS-style access key, a PEM key.
PATTERNS = [r"(?i)password", r"(?i)secret", r"Bearer\s+\S", r"\bk2_[A-Za-z0-9_-]{32,}",
            r"\b(AKIA|ASIA)[A-Z0-9]{16}\b", r"-----BEGIN [A-Z ]*PRIVATE KEY-----"]
# Phrases a contract description may hold that match a pattern and are not a secret; each added
# by hand with the contract it comes from. Empty: no description today names one.
ALLOW: list[str] = []


class Page(HTMLParser):
    def __init__(self, text):
        super().__init__(convert_charrefs=True)
        self.text, self.hrefs, self.srcs, self.tags, self.ids = [], [], [], [], []
        self.feed(text)

    def handle_starttag(self, tag, attrs):
        self.tags.append(tag)
        for k, v in attrs:
            if k == "href":
                self.hrefs.append(v or "")
            if k == "id":
                self.ids.append(v or "")
            if k == "src" or k.startswith("on"):
                self.srcs.append(f"{k}={v}")

    def handle_data(self, data):
        self.text.append(data)


fails = []
index = json.loads((release / "compiled/catalog/index.json").read_text())
docs = [json.loads((release / f"compiled/catalog/products/{e['id']}.json").read_text()) for e in index["products"]]
found = Page((site / "search.html").read_text()) if (site / "search.html").is_file() else None
if found is None:
    fails.append("no search.html")
listed = " ".join(" ".join(found.text).split()) if found else ""
for doc in docs:
    pid = doc["id"]
    path = site / doc["domain"] / doc["name"] / "index.html"
    if not path.is_file():
        fails.append(f"{pid}: no page at {path.relative_to(site)}")
        continue
    page = Page(path.read_text())
    words = " ".join(page.text)
    if not any(h.startswith("/dbt-docs/") for h in page.hrefs):
        fails.append(f"{pid}: no link to /dbt-docs/")
    if doc["owner"] not in words:
        fails.append(f"{pid}: owner {doc['owner']} not on the page")
    for section in ("lineage", "quality", "usage"):
        if section not in page.ids:
            fails.append(f"{pid}: no {section} section")
    lineage = doc.get("lineage") or {}
    drawn = sum(1 for side in ("up", "down") if (lineage.get(side) or {}).get("edges"))
    if page.tags.count("svg") != drawn:
        fails.append(f"{pid}: {page.tags.count('svg')} lineage diagrams, {drawn} closures with an edge")
    if "up" not in lineage and "Lineage not compiled for this release." not in words:
        fails.append(f"{pid}: no closures and no line saying so")
    if f"{doc['domain']}/{doc['name']}/index.html" not in (found.hrefs if found else []) or pid not in listed:
        fails.append(f"{pid}: not in search.html")
    for out in doc["outputs"]:
        table = out["contractId"].rsplit(".", 1)[1]
        if table not in words:
            fails.append(f"{pid}: table {table} not on the page")
        readers = [r["principal"] for r in out["readers"]] if out["roles"] else []
        if not out["roles"] and "this table offers no reader role" not in words:
            fails.append(f"{pid}: table {table} offers no role and the page does not say so")
        for reader in readers:
            if reader not in words:
                fails.append(f"{pid}: table {table} reader {reader} not on the page")
        name = out["relation"] or out["contractId"]
        for c in out["columns"]:
            if f"{name}.{c['name']}" not in listed:
                fails.append(f"{pid}: column {name}.{c['name']} not in search.html")
scripts = sorted(str(p.relative_to(site)) for p in site.rglob("*.js"))
if scripts != ["search.js"]:
    fails.append(f"the tree's scripts are {scripts}, not exactly search.js")
elif (site / "search.js").read_text() != search.SCRIPT:
    fails.append("search.js is not search.py's SCRIPT byte for byte")
pages = sorted(site.rglob("*.html"))
for path in pages:
    raw = path.read_text()
    page = Page(raw)
    where = path.relative_to(site)
    one = where.as_posix() == "search.html"
    if page.tags.count("script") != one or raw.lower().count("<script") != one or page.srcs != (["src=search.js"] if one else []):
        fails.append(f"{where}: a script, a src or an event handler, other than search.html's one search.js")
    for h in page.hrefs:
        if not (h.startswith("https://") or (h.startswith("/") and not h.startswith("//")) or ":" not in h.split("/")[0]):
            fails.append(f"{where}: href {h[:60]!r} is neither https: nor site-relative")
        if h.startswith("//"):
            fails.append(f"{where}: protocol-relative href {h[:60]!r}")
facts_file = site / "run-facts.json"
try:
    facts = json.loads(facts_file.read_text())
except (OSError, ValueError) as e:
    facts = None
    fails.append(f"run-facts.json: not JSON ({type(e).__name__})")
if facts is not None:
    manifest = json.loads((release / "manifest.json").read_text())
    if sorted(facts) != ["available", "generatedAt", "products", "release", "schema"] or facts["schema"] != 1 \
            or facts["release"] != manifest["release"] or not isinstance(facts["available"], bool) \
            or not re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d+)?Z", str(facts["generatedAt"])) \
            or not isinstance(facts["products"], dict) or (not facts["available"] and facts["products"]):
        fails.append("run-facts.json: not I-4's shape")
    for pid, entry in (facts.get("products") or {}).items():
        if pid not in {d["id"] for d in docs} or not isinstance(entry, dict) or sorted(entry) != ["inputsRead", "jobs", "lastRun"]:
            fails.append(f"run-facts.json: product {pid} is not I-4's shape")
    raw = facts_file.read_text()
    declared = yaml.safe_load((release / "documents/contracts/access/principals.yaml").read_text())["principals"]
    for who in sorted(x["id"] for x in declared if x["id"] in raw):
        fails.append(f"run-facts.json: names principal {who}")
    if "__base" in raw or re.search(r"(?i)\bselect\s", raw):
        fails.append("run-facts.json: holds a base name or query text")
for path in sorted(p for p in site.rglob("*") if p.is_file()):
    text = path.read_text()
    for phrase in ALLOW:
        text = text.replace(phrase, "")
    for pattern in PATTERNS:
        for m in re.finditer(pattern, text):
            fails.append(f"{path.relative_to(site)}: secret-looking text {pattern!r} at offset {m.start()}")  # never the match itself
for f in fails:
    print(f"FAIL {f}")
print(f"catalog-site: {len(index['products'])} products, {len(pages)} pages, {len(fails)} failures")
sys.exit(1 if fails else 0)
PY
}

if [ $# -eq 2 ]; then
  check "$1" "$2"
  exit
fi
[ $# -eq 0 ] || { echo "usage: catalog-site.sh [<release dir> <site dir>]" >&2; exit 2; }

tmp=$(mktemp -d)
trap 'chmod -R u+w "$tmp"; rm -rf "$tmp"' EXIT  # a release's files are read-only
rel=$(bash scripts/verify/ci-validate.sh "$tmp/ci" 2> "$tmp/ci.log" | tail -1) || { cat "$tmp/ci.log" >&2; exit 1; }
# The copy the release ships: the generator always matches the documents it renders.
python3 "$rel/platform/platform/catalog-site/k2site.py" --release "$rel" --out "$tmp/site" --no-facts
check "$rel" "$tmp/site/current"

# The check must bite: a planted bearer token in a copy of one page fails it.
cp -rL "$tmp/site/current" "$tmp/planted"
page=$(find "$tmp/planted" -name index.html -path '*/*/*/index.html' | sort | head -1)
printf '<p>Authorization: Bearer %s</p>\n' "$(printf 'x%.0s' {1..40})" >> "$page"
if check "$rel" "$tmp/planted" > "$tmp/planted.log"; then
  echo "FAIL the check passed a page with a planted bearer token" >&2
  exit 1
fi
grep -q "secret-looking text 'Bearer" "$tmp/planted.log"
echo "catalog-site: a planted bearer token fails the check, as it must"
