"""scripts/verify/soak_diff.py and make soak-diff (B1-T1a, B1-T1b; I-1, "The data path as code"): two sealed
releases, six layers, every item classified, SAME or each difference; an unclassified item or a bad input
exits 2.

Releases are written here as k2gen seals them (each file hashed in manifest.json), small but with an item of
every class, over a scratch git repository whose commits the manifests name. The last test compiles two
releases of one tree with k2gen itself, in platform/k2gen's environment, as tests/test_deploy.py runs.
"""

import hashlib
import importlib.util
import json
import os
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("soak_diff", ROOT / "scripts/verify/soak_diff.py")
soak_diff = importlib.util.module_from_spec(spec)
spec.loader.exec_module(soak_diff)

SET_A, SET_B = "a" * 64, "b" * 64
COMPOSE = {
    "x-env": {"K2": "1"},
    "services": {"trino": {"image": "trinodb/trino:484"}, "k2-api": {"build": "services/k2-api"},
                 "prometheus": {"image": "prom/prometheus"}, "capture-kraken": {"build": "services/capture-rust"},
                 "lake-init": {"image": "minio", "environment": {"K2_STORAGE_PLAN": "${K2_STORAGE_PLAN:-}"}}},
    "networks": {"k2-net": {}},
    "volumes": {"minio-data": {}, "grafana-data": {}, "k2-site": {}},
}
ONESHOTS = {"oneshots": {"fetch": {"image": "k2-fetch:1", "memory": "512M"}, "dbt-runner": {"image": "k2-dbt:1"},
                         "tools": {"image": "k2-tools:1"}}}
IMAGES = {"trino": "trinodb/trino@sha256:" + "1" * 64, "k2-api": "k2-api:aaaaaaaaaaaa", "lake-init": "minio@sha256:" + "5" * 64,
          "prometheus": "prom/prometheus@sha256:" + "2" * 64, "capture-kraken": "k2-capture:bbbbbbbbbbbb"}


def git(repo: Path, *argv: str) -> str:
    return subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.org", *argv],
                          capture_output=True, text=True, check=True).stdout.strip()


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    r = tmp_path / "repo"
    r.mkdir()
    git(r, "init", "-q", "-b", "main")
    (r / "README.md").write_text("k2\n")
    git(r, "add", "-A")
    git(r, "commit", "-q", "-m", "one")
    return r


def commit(repo: Path, change: dict[str, str | None]) -> str:
    """A commit after HEAD with each path written, or removed for None: its sha."""
    for path, text in change.items():
        p = repo / path
        if text is None:
            p.unlink()
        else:
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "--allow-empty", "-m", "change")
    return git(repo, "rev-parse", "HEAD")


def base(tag="v0.0.0-t.1", tagged="2026-11-30T00:00:00Z", set_sha=SET_A) -> dict[str, bytes]:
    prov = json.dumps({"tag": tag, "taggedAt": tagged, "setSha256": set_sha}).encode()
    compose = yaml.safe_dump(COMPOSE).encode()
    return {
        "provenance.json": prov,
        "documents/provenance.json": prov,
        "documents/docker-compose.yml": compose,
        "compose/docker-compose.yml": compose,
        "documents/docker/lake/kafka.py": b"print('stage')\n",
        "platform/docker/lake/kafka.py": b"print('stage')\n",
        "platform/docker/lake/init-lake.sh": b"#!/bin/bash\n",
        "documents/docker/lake/README.md": b"# lake\n",
        "documents/domains/fx-reference/parsers/ecb_fx.py": b"parse = 1\n",
        "documents/domains/fx-reference/tests/test_ecb_fx.py": b"test = 1\n",
        "documents/contracts/fx-reference/ecb-fx-rates/product.odps.yaml": b"name: ecb-fx-rates\n",
        "documents/contracts/schema/README.md": b"# schemas\n",
        "documents/tests/access/expectations.yaml": b"expectations: []\n",
        "documents/platform/runs/k2runs.py": b"runs = 1\n",
        "documents/platform/runs/test_k2runs.py": b"test = 1\n",
        "documents/platform/catalog-site/k2site.py": b"site = 1\n",
        "documents/docker/prometheus/rules/platform-alerts.yml": b"groups: []\n",
        "compiled/oneshots.json": json.dumps(ONESHOTS).encode(),
        "compiled/trino/rules.json": json.dumps({"queries": [{"user": f"dbt_x|k2_release_{set_sha[:12]}|p\\.a", "allow": ["execute"]}]}).encode(),
        "compiled/trino/groups.txt": b"x__full_reader:p.a\n",
        "compiled/trino/etc/config.properties": b"http-server.https.enabled=true\n",
        "compiled/trino/views.json": b'{"views": []}\n',
        "compiled/trino/views/fx_reference.ecb_fx_rates.silver_rates.sql": b"SELECT 1\n",
        "compiled/lake/backup-set.json": json.dumps({"tag": tag, "entries": []}).encode(),
        "compiled/lake/storage-plan.json": b'{"warehouses": [{"name": "k2"}]}\n',
        "compiled/products/fx-reference.ecb-fx-rates/pipeline.json": b"{}\n",
        "compiled/dbt/dbt_project.yml": b"name: k2\n",
        "compiled/airflow/dags.json": b'{"dags": []}\n',
        "compiled/catalog/index.json": json.dumps({"tag": tag, "products": []}).encode(),
        "compiled/catalog/products/fx-reference.ecb-fx-rates.json": json.dumps({"id": "x", "tag": tag, "issued": tagged}).encode(),
        "compiled/api/principals.json": b'{"principals": []}\n',
        "compiled/prometheus/product-alerts.yml": b"groups: []\n",
    }


def seal(root: Path, files: dict, images: dict, sha: str) -> Path:
    for path, data in files.items():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_bytes(data)
    hashes = {p: hashlib.sha256(d).hexdigest() for p, d in files.items()}
    (root / "manifest.json").write_text(json.dumps({"schema": 1, "release": root.name, "commit": sha, "files": hashes, "images": images}))
    return root


def run(tmp_path, capsys, repo, old: dict, new: dict, old_images=IMAGES, new_images=IMAGES, change=None):
    """soak-diff from `old` at HEAD to `new` at a commit with `change` (none: the same commit)."""
    first = git(repo, "rev-parse", "HEAD")
    a = seal(tmp_path / "from", old, old_images, first)
    b = seal(tmp_path / "to", new, new_images, commit(repo, change) if change else first)
    rc = soak_diff.main([str(b), str(a), "--repo", str(repo)])
    out = capsys.readouterr().out.splitlines()
    assert out[0] == "soak-diff: from from to to"
    return rc, out[1:]


def with_(files: dict, changes: dict) -> dict:
    """`files` with each changed path's new bytes, or without it for None."""
    return {p: d for p, d in {**files, **changes}.items() if d is not None}


def compose(**edit) -> bytes:
    doc = json.loads(json.dumps(COMPOSE))
    for section, entries in edit.items():
        doc[section] = {**doc.get(section, {}), **entries} if isinstance(entries, dict) else entries
    return yaml.safe_dump(doc).encode()


SAME = ["soak-diff: data path SAME", "soak-diff: serving SAME"]


def test_one_tree_under_two_tags_is_same(tmp_path, capsys, repo):
    """Each release's tag, tag time and canary differ; nothing else does."""
    rc, out = run(tmp_path, capsys, repo, base(), base(tag="v0.0.0-t.2", tagged="2026-12-01T00:00:00Z", set_sha=SET_B))
    assert (rc, out) == (0, SAME)


ONESHOT_FETCH = json.dumps({"oneshots": {**ONESHOTS["oneshots"], "fetch": {"image": "k2-fetch:2"}}}).encode()


@pytest.mark.parametrize("change, images, repo_change, line", [
    ({"documents/docker/lake/kafka.py": b"print('other')\n"}, None, None, "file documents/docker/lake/kafka.py changed"),
    ({"platform/docker/lake/init-lake.sh": b"#!/bin/bash\nset -e\n"}, None, None, "file platform/docker/lake/init-lake.sh changed"),
    ({"documents/contracts/fx-reference/ecb-fx-rates/product.odps.yaml": b"name: other\n"}, None, None,
     "file documents/contracts/fx-reference/ecb-fx-rates/product.odps.yaml changed"),
    ({"documents/tests/access/expectations.yaml": b"expectations: [1]\n"}, None, None, "file documents/tests/access/expectations.yaml changed"),
    ({"documents/platform/runs/k2runs.py": b"runs = 2\n"}, None, None, "file documents/platform/runs/k2runs.py changed"),
    ({"documents/domains/fx-reference/parsers/ecb_fx.py": None}, None, None, "file documents/domains/fx-reference/parsers/ecb_fx.py removed"),
    ({"documents/domains/fx-reference/parsers/other.py": b"x = 1\n"}, None, None, "file documents/domains/fx-reference/parsers/other.py added"),
    ({"compiled/trino/etc/config.properties": b"x=1\n"}, None, None, "file compiled/trino/etc/config.properties changed"),
    ({"compiled/trino/views/fx_reference.ecb_fx_rates.silver_rates.sql": b"SELECT 2\n"}, None, None,
     "file compiled/trino/views/fx_reference.ecb_fx_rates.silver_rates.sql changed"),
    ({"compiled/lake/backup-set.json": json.dumps({"tag": "v0.0.0-t.1", "entries": [1]}).encode()}, None, None,
     "file compiled/lake/backup-set.json changed"),
    ({"compiled/lake/storage-plan.json": b'{"warehouses": [{"name": "k2"}, {"name": "field_trials"}]}\n'}, None, None,
     "file compiled/lake/storage-plan.json changed"),
    ({"compiled/trino/groups.txt": b"x__full_reader:p.b\n"}, None, None, "rules compiled/trino/groups.txt changed"),
    ({"compiled/oneshots.json": ONESHOT_FETCH}, None, None, "oneshot fetch changed"),
    ({"compiled/oneshots.json": json.dumps({"oneshots": {**ONESHOTS["oneshots"], "dbt-runner": {"image": "k2-dbt:1", "memory": "1G"}}}).encode()},
     None, None, "oneshot dbt-runner changed"),
    ({"compose/docker-compose.yml": compose(services={**COMPOSE["services"], "trino": {"image": "trinodb/trino:485"}})}, None, None,
     "compose service:trino changed"),
    ({"compose/docker-compose.yml": compose(services={**COMPOSE["services"], "lake-init": {
        "image": "minio", "environment": {"K2_STORAGE_PLAN": "${K2_STORAGE_PLAN:-}", "K2_LAKE_INIT_SCOPE": "${K2_LAKE_INIT_SCOPE:-all}"}}})},
     None, None, "compose service:lake-init changed"),
    ({"documents/docker-compose.yml": compose(volumes={**COMPOSE["volumes"], "minio-data": {"driver": "local"}})}, None, None,
     "compose volume:minio-data changed"),
    ({"compose/docker-compose.yml": compose(networks={"k2-net": {}, "k2-egress": {}})}, None, None, "compose network:k2-egress added"),
    ({}, {**IMAGES, "trino": IMAGES["trino"][:-6] + "ffffff"}, None, "image trino changed"),
    ({}, {**IMAGES, "capture-kraken": "k2-capture:cccccccccccc"}, None, "image capture-kraken changed"),
    ({}, None, {"docker/lake/init-lake.sh": "#!/bin/bash\n"}, "repo docker/lake/init-lake.sh added"),
    ({}, None, {"config/instruments.yaml": "kraken: []\n"}, "repo config/instruments.yaml added"),
    ({}, None, {"docker/postgres/ddl/10-x.sql": "SELECT 1;\n"}, "repo docker/postgres/ddl/10-x.sql added"),
    ({}, None, {"README.md": None}, None),  # a README: other, so nothing; see the next case for a dp removal
])
def test_each_data_path_difference_is_named(tmp_path, capsys, repo, change, images, repo_change, line):
    rc, out = run(tmp_path, capsys, repo, base(), with_(base(), change), new_images=images or IMAGES, change=repo_change)
    if line is None:
        assert (rc, out) == (0, SAME)
        return
    assert (rc, out) == (1, [f"soak-diff: DP {line}", "soak-diff: data path CHANGED", "soak-diff: serving SAME"])


def test_a_removed_data_path_file_of_the_repository_is_named(tmp_path, capsys, repo):
    commit(repo, {"dbt/macros/k2.sql": "{{ x }}\n"})
    rc, out = run(tmp_path, capsys, repo, base(), base(), change={"dbt/macros/k2.sql": None})
    assert (rc, out) == (1, ["soak-diff: DP repo dbt/macros/k2.sql removed", "soak-diff: data path CHANGED", "soak-diff: serving SAME"])


def test_the_rules_apart_from_the_canary_are_compared(tmp_path, capsys, repo):
    rules = json.dumps({"queries": [{"user": f"dbt_x|k2_release_{SET_B[:12]}|p\\.b", "allow": ["execute"]}]}).encode()
    rc, out = run(tmp_path, capsys, repo, base(), with_(base(set_sha=SET_B), {"compiled/trino/rules.json": rules}))
    assert (rc, out[0]) == (1, "soak-diff: DP rules compiled/trino/rules.json changed")


@pytest.mark.parametrize("change, images, repo_change, line", [
    ({"compiled/catalog/index.json": json.dumps({"tag": "v0.0.0-t.1", "products": [1]}).encode()}, None, None, "file compiled/catalog/index.json changed"),
    ({"compiled/api/principals.json": b'{"principals": ["p.a"]}\n'}, None, None, "file compiled/api/principals.json changed"),
    ({"documents/platform/catalog-site/k2site.py": b"site = 2\n"}, None, None, "file documents/platform/catalog-site/k2site.py changed"),
    ({}, {**IMAGES, "k2-api": "k2-api:cccccccccccc"}, None, "image k2-api changed"),
    ({"compose/docker-compose.yml": compose(services={**COMPOSE["services"], "k2-api": {"build": "services/k2-api", "ports": ["8095:8095"]}})},
     None, None, "compose service:k2-api changed"),
    ({"compose/docker-compose.yml": compose(volumes={**COMPOSE["volumes"], "k2-site": {"driver": "local"}})}, None, None, "compose volume:k2-site changed"),
    ({}, None, {"services/k2-api/k2api/app.py": "app = 1\n"}, "repo services/k2-api/k2api/app.py added"),
    ({}, None, {"platform/catalog-site/search.py": "x = 1\n"}, "repo platform/catalog-site/search.py added"),
])
def test_a_serving_only_difference_leaves_the_data_path_same(tmp_path, capsys, repo, change, images, repo_change, line):
    rc, out = run(tmp_path, capsys, repo, base(), with_(base(), change), new_images=images or IMAGES, change=repo_change)
    assert (rc, out) == (0, [f"soak-diff: SERVING {line}", "soak-diff: data path SAME", "soak-diff: serving CHANGED"])


@pytest.mark.parametrize("change, images, repo_change", [
    ({"documents/docker/lake/README.md": b"# other\n"}, None, None),
    ({"documents/contracts/schema/README.md": b"# other\n"}, None, None),  # a README anywhere
    ({"documents/domains/fx-reference/tests/test_ecb_fx.py": b"test = 2\n"}, None, None),
    ({"documents/platform/runs/test_k2runs.py": b"test = 2\n"}, None, None),
    ({"documents/docker/prometheus/rules/platform-alerts.yml": b"groups: [1]\n"}, None, None),
    ({"compiled/prometheus/product-alerts.yml": b"groups: [1]\n"}, None, None),
    ({"provenance.json": b'{"tag": "other"}'}, None, None),
    ({"compiled/oneshots.json": json.dumps({"oneshots": {**ONESHOTS["oneshots"], "tools": {"image": "k2-tools:2"}}}).encode()}, None, None),
    ({"compose/docker-compose.yml": compose(services={**COMPOSE["services"], "prometheus": {"image": "prom/prometheus:v3"}},
                                            volumes={**COMPOSE["volumes"], "grafana-data": {"driver": "local"}})}, None, None),
    ({"compose/docker-compose.yml": compose(**{"x-env": {"K2": "2"}})}, None, None),
    ({}, {**IMAGES, "prometheus": "prom/prometheus@sha256:" + "3" * 64}, None),
    ({}, None, {"docs/runbooks/x.md": "x\n", "scripts/x.sh": "x\n", "contracts/schema/README.md": "x\n", "CHANGELOG.md": "x\n"}),
    ({}, None, {"docker-compose.yml": "services: {}\n"}),  # the compose layer's, from each release's own copy
])
def test_a_change_to_neither_is_same(tmp_path, capsys, repo, change, images, repo_change):
    rc, out = run(tmp_path, capsys, repo, base(), with_(base(), change), new_images=images or IMAGES, change=repo_change)
    assert (rc, out) == (0, SAME)


@pytest.mark.parametrize("change, images, repo_change, what", [
    ({"compiled/new/thing.json": b"{}"}, None, None, "file compiled/new/thing.json"),
    ({"stray.txt": b"x"}, None, None, "file stray.txt"),
    ({"documents/platform/runs/new.py": b"x = 1\n"}, None, None, "file documents/platform/runs/new.py"),
    ({"documents/docker/new/thing.py": b"x = 1\n"}, None, None, "file documents/docker/new/thing.py"),
    ({}, {**IMAGES, "new-service": "x@sha256:" + "4" * 64}, None, "image new-service"),
    ({"compiled/oneshots.json": json.dumps({"oneshots": {**ONESHOTS["oneshots"], "spark": {}}}).encode()}, None, None, "oneshot spark"),
    ({"compose/docker-compose.yml": compose(services={**COMPOSE["services"], "new-service": {"image": "x"}})}, None, None,
     "compose service:new-service"),
    ({"compose/docker-compose.yml": compose(networks={"k2-net": {}, "new-net": {}})}, None, None, "compose network:new-net"),
    ({"compose/docker-compose.yml": compose(volumes={**COMPOSE["volumes"], "new-data": {}})}, None, None, "compose volume:new-data"),
    ({"compose/docker-compose.yml": compose(secrets={"s": {"file": "x"}})}, None, None, "compose secrets"),
    ({}, None, {"notebooks/x.ipynb": "{}\n"}, "repo notebooks/x.ipynb"),
    ({}, None, {"services/new/main.rs": "fn main() {}\n"}, "repo services/new/main.rs"),
    ({}, None, {"platform/runs/new.py": "x = 1\n"}, "repo platform/runs/new.py"),
])
def test_an_unclassified_item_of_each_layer_fails_closed(tmp_path, capsys, repo, change, images, repo_change, what):
    rc, out = run(tmp_path, capsys, repo, base(), with_(base(), change), new_images=images or IMAGES, change=repo_change)
    assert (rc, out) == (2, [f"soak-diff: UNCLASSIFIED {what}"])


def test_an_unchanged_unclassified_item_still_fails(tmp_path, capsys, repo):
    """The tables cannot fall behind a release unseen: an unknown item in both is still named."""
    images = {**IMAGES, "new-service": "x@sha256:" + "4" * 64}
    rc, out = run(tmp_path, capsys, repo, base(), base(), old_images=images, new_images=images)
    assert (rc, out) == (2, ["soak-diff: UNCLASSIFIED image new-service"])


def test_a_directory_unlike_its_manifest_or_a_commit_the_repository_lacks_is_an_error(tmp_path, capsys, repo):
    head = git(repo, "rev-parse", "HEAD")
    a = seal(tmp_path / "from", base(), IMAGES, head)
    b = seal(tmp_path / "to", base(), IMAGES, head)
    (b / "documents/docker/lake/kafka.py").write_bytes(b"tampered\n")
    assert soak_diff.main([str(b), str(a), "--repo", str(repo)]) == 2
    out = capsys.readouterr().out.splitlines()
    assert len(out) == 2 and out[1].startswith("soak-diff: ERROR ") and "not a sealed release" in out[1]
    c = seal(tmp_path / "other", base(), IMAGES, "f" * 40)
    assert soak_diff.main([str(c), str(a), "--repo", str(repo)]) == 2
    assert capsys.readouterr().out.splitlines()[1] == f"soak-diff: ERROR commit {'f' * 40} is not in {repo}"


def test_globs():
    assert soak_diff.classify("documents/docker/lake/README.md") == soak_diff.OTHER
    assert soak_diff.classify("documents/docker/lake/minio/policies/spark.json") == soak_diff.DP
    assert soak_diff.classify("platform/docker/lake/init-lake.sh") == soak_diff.DP  # B1-N1's per-domain scope
    assert soak_diff.classify("documents/domains/fx-reference/tests/fixtures/x.xml") == soak_diff.OTHER
    assert soak_diff.classify("documents/domains/fx-reference/parsers/tests.py") == soak_diff.DP
    assert soak_diff.classify("documents/docker-compose.yml") == soak_diff.COMPOSE
    assert soak_diff.classify("documents/platform/runs/k2runs.pyc") is None
    assert soak_diff.classify("compiledx/thing") is None
    assert soak_diff.match(soak_diff.REPO_PATHS, "README.md") == soak_diff.OTHER
    assert soak_diff.match(soak_diff.REPO_PATHS, "docs/x.md") == soak_diff.OTHER and soak_diff.match(soak_diff.REPO_PATHS, "x/y.md") is None


def test_every_tracked_path_of_this_repository_is_classified():
    """A new kind of path joins I-1's table before a tag carries it, so no soak-diff meets it UNCLASSIFIED."""
    tracked = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-z"], capture_output=True, text=True, check=True).stdout
    assert [p for p in tracked.split("\0") if p and soak_diff.match(soak_diff.REPO_PATHS, p) is None] == []


# --- make soak-diff ----------------------------------------------------------------------------------

def make(tmp_path: Path, *args: str, soak_from: str | None = None) -> subprocess.CompletedProcess:
    (tmp_path / "bin").mkdir(exist_ok=True)
    (tmp_path / "bin/uv").write_text('#!/bin/sh\necho "uv $*"\n')  # the script's own run is the tests above
    (tmp_path / "bin/uv").chmod(0o755)
    (tmp_path / "root").mkdir(exist_ok=True)
    if soak_from:
        (tmp_path / "root/soak-from").write_text(soak_from + "\n")
    env = {**os.environ, "PATH": f"{tmp_path / 'bin'}:{os.environ['PATH']}", "K2_RELEASES": str(tmp_path / "root")}
    return subprocess.run(["make", "-s", "-C", str(ROOT), "soak-diff", *args], capture_output=True, text=True, env=env)


def test_make_soak_diff_takes_from_or_the_recorded_one_and_refuses_anything_but_two_ids(tmp_path):
    script = f"python scripts/verify/soak_diff.py {tmp_path}/root/r2 {tmp_path}/root"
    done = make(tmp_path, "RELEASE=r2", "FROM=r1")
    assert done.returncode == 0 and done.stdout.strip().endswith(f"{script}/r1")
    done = make(tmp_path, "RELEASE=r2", soak_from="r0")
    assert done.returncode == 0 and done.stdout.strip().endswith(f"{script}/r0")
    (tmp_path / "root/soak-from").unlink()
    done = make(tmp_path, "RELEASE=r2")
    assert done.returncode == 2 and done.stdout.startswith("soak-diff: ERROR no FROM")
    for bad in (["RELEASE=../r2", "FROM=r1"], ["RELEASE=r2", "FROM=.."], ["RELEASE=r2", "FROM=a/b"], ["FROM=r1"]):
        done = make(tmp_path, *bad)
        assert done.returncode == 2 and "is not a release id" in done.stdout and "uv " not in done.stdout, bad


# --- two releases compiled by k2gen ---------------------------------------------------------------------

try:
    import k2gen  # noqa: F401
except ImportError:
    def test_compiled_releases_in_the_k2gen_environment() -> None:
        if os.environ.get("K2_SOAK_TESTS_INNER"):  # the rerun itself lacks k2gen: fail, never recurse
            raise
        p = subprocess.run(["uv", "run", "--project", "platform/k2gen", "--locked", "-q", "python", "-m", "pytest", "-q",
                            "-p", "no:cacheprovider", "-k", "compiled", str(Path(__file__).relative_to(ROOT))],
                           cwd=ROOT, capture_output=True, text=True, env={**os.environ, "K2_SOAK_TESTS_INNER": "1"})
        assert p.returncode == 0, p.stdout[-6000:] + p.stderr[-2000:]
else:
    def test_compiled_releases_of_one_tree_under_two_tags_are_same_and_a_data_path_file_is_named(tmp_path, capsys, repo) -> None:
        import sys

        from k2gen import model
        from k2gen import release as k2release
        sys.path.insert(0, str(ROOT / "platform/k2gen/tests"))
        from test_release import write_set  # the good fixture set as `k2gen docset` writes it

        def compiled(n: int, tag: str, sha: str, over: dict[str, bytes] | None = None) -> Path:
            set_dir = write_set(tmp_path / f"set{n}", {"services": {"trino": {"image": "trinodb/trino:484"},
                                                                    "tools": {"image": "tools:local"}}}, over)
            prov = json.loads((set_dir / model.PROVENANCE).read_text()) | {"tag": tag, "commit": sha, "taggedAt": f"2026-11-3{n}T00:00:00Z"}
            (set_dir / model.PROVENANCE).write_text(json.dumps(prov, indent=2, sort_keys=True) + "\n")
            (tmp_path / "images.json").write_text(json.dumps({"trino": "trinodb/trino@sha256:" + "c" * 64, "tools": "tools:0123456789ab"}))
            rid = k2release.release(set_dir, None, tmp_path / "images.json", tmp_path / "releases", set_dir / model.COMPOSE)
            return tmp_path / "releases" / rid

        head = git(repo, "rev-parse", "HEAD")
        one, two = compiled(0, "v0.0.0-t.1", head), compiled(1, "v0.0.0-t.2", commit(repo, {"docs/x.md": "x\n"}))
        assert soak_diff.main([str(two), str(one), "--repo", str(repo)]) == 0
        assert capsys.readouterr().out.splitlines()[1:] == SAME
        three = compiled(2, "v0.0.0-t.3", head, {"docker/lake/kafka.py": b"print('a change')\n"})
        assert soak_diff.main([str(three), str(one), "--repo", str(repo)]) == 1
        out = capsys.readouterr().out.splitlines()[1:]
        assert "soak-diff: DP file platform/docker/lake/kafka.py added" in out and out[-2:] == ["soak-diff: data path CHANGED", "soak-diff: serving SAME"]
