"""scripts/verify/soak_diff.py (B1-T1a): two sealed releases, every path classified, SAME or each difference.

Releases are written here as k2gen seals them (each file hashed in manifest.json), small but with a file
of every class; scripts/verify/ci-validate.sh's compile is the real one, proven by hand.
"""

import hashlib
import importlib.util
import json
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
                 "prometheus": {"image": "prom/prometheus"}, "capture-kraken": {"build": "services/capture-rust"}},
    "networks": {"k2-net": {}},
    "volumes": {"minio-data": {}, "grafana-data": {}},
}
ONESHOTS = {"oneshots": {"fetch": {"image": "k2-fetch:1", "memory": "512M"}, "dbt-runner": {"image": "k2-dbt:1"},
                         "tools": {"image": "k2-tools:1"}}}
IMAGES = {"trino": "trinodb/trino@sha256:" + "1" * 64, "k2-api": "k2-api:aaaaaaaaaaaa",
          "prometheus": "prom/prometheus@sha256:" + "2" * 64, "capture-kraken": "k2-capture:bbbbbbbbbbbb"}


def base(tag="v0.0.0-t.1", tagged="2026-11-30T00:00:00Z", set_sha=SET_A):
    prov = json.dumps({"tag": tag, "taggedAt": tagged, "setSha256": set_sha}).encode()
    compose = yaml.safe_dump(COMPOSE).encode()
    return {
        "provenance.json": prov,
        "documents/provenance.json": prov,
        "documents/docker-compose.yml": compose,
        "compose/docker-compose.yml": compose,
        "documents/docker/lake/kafka.py": b"print('stage')\n",
        "platform/docker/lake/kafka.py": b"print('stage')\n",
        "documents/docker/lake/README.md": b"# lake\n",
        "documents/domains/fx-reference/parsers/ecb_fx.py": b"parse = 1\n",
        "documents/domains/fx-reference/tests/test_ecb_fx.py": b"test = 1\n",
        "documents/contracts/fx-reference/ecb-fx-rates/product.odps.yaml": b"name: ecb-fx-rates\n",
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
        "compiled/products/fx-reference.ecb-fx-rates/pipeline.json": b"{}\n",
        "compiled/dbt/dbt_project.yml": b"name: k2\n",
        "compiled/airflow/dags.json": b'{"dags": []}\n',
        "compiled/catalog/index.json": json.dumps({"tag": tag, "issued": tagged}).encode(),
        "compiled/api/principals.json": b'{"principals": []}\n',
        "compiled/prometheus/product-alerts.yml": b"groups: []\n",
    }


def seal(root: Path, files: dict, images: dict, extra: dict | None = None) -> Path:
    for path, data in files.items():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_bytes(data)
    hashes = {p: hashlib.sha256(d).hexdigest() for p, d in files.items()}
    manifest = {"schema": 1, "release": root.name, "tag": "t", "files": hashes, "images": images, **(extra or {})}
    (root / "manifest.json").write_text(json.dumps(manifest))
    return root


def run(tmp_path, capsys, old: dict, new: dict, old_images=IMAGES, new_images=IMAGES, extra=None):
    a = seal(tmp_path / "from", old, old_images)
    b = seal(tmp_path / "to", new, new_images, extra)
    rc = soak_diff.main([str(a), str(b)])
    return rc, capsys.readouterr().out


def with_(files: dict, changes: dict) -> dict:
    """`files` with each changed path's new bytes, or without it for None."""
    return {p: d for p, d in {**files, **changes}.items() if d is not None}


def compose(**edit) -> bytes:
    doc = json.loads(json.dumps(COMPOSE))
    for section, entries in edit.items():
        doc[section] = {**doc.get(section, {}), **entries}
    return yaml.safe_dump(doc).encode()


def test_one_tree_under_two_tags_is_same(tmp_path, capsys):
    """Each release's own names (tag, tag time, canary) differ; nothing else does."""
    rc, out = run(tmp_path, capsys, base(), base(tag="v0.0.0-t.2", tagged="2026-12-01T00:00:00Z", set_sha=SET_B),
                  extra={"release": "other", "commit": "c" * 40, "previous": "x"})
    assert rc == 0
    assert out == "soak-diff: data path SAME\nsoak-diff: serving SAME\n"


@pytest.mark.parametrize("change, line", [
    ({"documents/docker/lake/kafka.py": b"print('other')\n"}, "changed documents/docker/lake/kafka.py"),
    ({"platform/docker/lake/kafka.py": b"print('other')\n"}, "changed platform/docker/lake/kafka.py"),
    ({"documents/contracts/fx-reference/ecb-fx-rates/product.odps.yaml": b"name: other\n"},
     "changed documents/contracts/fx-reference/ecb-fx-rates/product.odps.yaml"),
    ({"documents/tests/access/expectations.yaml": b"expectations: [1]\n"}, "changed documents/tests/access/expectations.yaml"),
    ({"documents/platform/runs/k2runs.py": b"runs = 2\n"}, "changed documents/platform/runs/k2runs.py"),
    ({"documents/domains/fx-reference/parsers/ecb_fx.py": None}, "removed documents/domains/fx-reference/parsers/ecb_fx.py"),
    ({"documents/domains/fx-reference/parsers/other.py": b"x = 1\n"}, "added documents/domains/fx-reference/parsers/other.py"),
    ({"compiled/trino/etc/config.properties": b"x=1\n"}, "changed compiled/trino/etc/config.properties"),
    ({"compiled/trino/views/fx_reference.ecb_fx_rates.silver_rates.sql": b"SELECT 2\n"},
     "changed compiled/trino/views/fx_reference.ecb_fx_rates.silver_rates.sql"),
    ({"compiled/lake/backup-set.json": json.dumps({"tag": "v0.0.0-t.1", "entries": [1]}).encode()},
     "changed compiled/lake/backup-set.json"),
    ({"compiled/trino/groups.txt": b"x__full_reader:p.b\n"}, "changed compiled/trino/groups.txt"),
    ({"compiled/oneshots.json": json.dumps({"oneshots": {**ONESHOTS["oneshots"], "fetch": {"image": "k2-fetch:2"}}}).encode()},
     "compiled/oneshots.json fetch: changed"),
    ({"compiled/oneshots.json": json.dumps({"oneshots": {**ONESHOTS["oneshots"], "dbt-runner": {"image": "k2-dbt:1", "memory": "1G"}}}).encode()},
     "compiled/oneshots.json dbt-runner: changed"),
    ({"compose/docker-compose.yml": compose(services={"trino": {"image": "trinodb/trino:485"}})},
     "compose/docker-compose.yml service trino: changed"),
    ({"compose/docker-compose.yml": compose(services={"capture-kraken": {"build": "services/capture-rust", "mem_limit": "1g"}})},
     "compose/docker-compose.yml service capture-kraken: changed"),
    ({"documents/docker-compose.yml": compose(volumes={"minio-data": {"driver": "local"}})},
     "documents/docker-compose.yml volume minio-data: changed"),
    ({"compose/docker-compose.yml": compose(networks={"k2-egress": {}})}, "compose/docker-compose.yml network k2-egress: added"),
])
def test_each_data_path_difference_is_named(tmp_path, capsys, change, line):
    rc, out = run(tmp_path, capsys, base(), with_(base(), change))
    assert rc == 1
    assert out.splitlines() == ["soak-diff: data path CHANGED", f"  {line}", "soak-diff: serving SAME"]


def test_the_rules_apart_from_the_canary_are_compared(tmp_path, capsys):
    rules = json.dumps({"queries": [{"user": f"dbt_x|k2_release_{SET_B[:12]}|p\\.b", "allow": ["execute"]}]}).encode()
    rc, out = run(tmp_path, capsys, base(), with_(base(set_sha=SET_B), {"compiled/trino/rules.json": rules}))
    assert rc == 1
    assert "  changed compiled/trino/rules.json" in out.splitlines()


@pytest.mark.parametrize("service", ["trino", "capture-kraken"])
def test_a_data_path_image_is_compared_by_id(tmp_path, capsys, service):
    images = {**IMAGES, service: IMAGES[service][:-6] + "ffffff"}
    rc, out = run(tmp_path, capsys, base(), base(), new_images=images)
    assert rc == 1
    assert f"  image {service}: {IMAGES[service]} -> {images[service]}" in out.splitlines()


@pytest.mark.parametrize("change, images, line", [
    ({"compiled/catalog/index.json": b'{"tag": "v0.0.0-t.1", "issued": "2026-11-30T00:00:00Z", "x": 1}'}, IMAGES,
     "changed compiled/catalog/index.json"),
    ({"compiled/api/principals.json": b'{"principals": ["p.a"]}\n'}, IMAGES, "changed compiled/api/principals.json"),
    ({"documents/platform/catalog-site/k2site.py": b"site = 2\n"}, IMAGES, "changed documents/platform/catalog-site/k2site.py"),
    ({}, {**IMAGES, "k2-api": "k2-api:cccccccccccc"}, "image k2-api: k2-api:aaaaaaaaaaaa -> k2-api:cccccccccccc"),
    ({"compose/docker-compose.yml": compose(services={"k2-api": {"build": "services/k2-api", "ports": ["8095:8095"]}})},
     IMAGES, "compose/docker-compose.yml service k2-api: changed"),
])
def test_a_serving_only_difference_leaves_the_data_path_same(tmp_path, capsys, change, images, line):
    rc, out = run(tmp_path, capsys, base(), with_(base(), change),
                  new_images=images)
    assert rc == 0
    assert out.splitlines() == ["soak-diff: data path SAME", "soak-diff: serving CHANGED", f"  {line}"]


@pytest.mark.parametrize("change, images", [
    ({"documents/docker/lake/README.md": b"# other\n"}, IMAGES),
    ({"documents/domains/fx-reference/tests/test_ecb_fx.py": b"test = 2\n"}, IMAGES),
    ({"documents/platform/runs/test_k2runs.py": b"test = 2\n"}, IMAGES),
    ({"documents/docker/prometheus/rules/platform-alerts.yml": b"groups: [1]\n"}, IMAGES),
    ({"compiled/prometheus/product-alerts.yml": b"groups: [1]\n"}, IMAGES),
    ({"compiled/oneshots.json": json.dumps({"oneshots": {**ONESHOTS["oneshots"], "tools": {"image": "k2-tools:2"}}}).encode()}, IMAGES),
    ({"compose/docker-compose.yml": compose(services={"prometheus": {"image": "prom/prometheus:v3"}},
                                            volumes={"grafana-data": {"driver": "local"}})}, IMAGES),
    ({"compose/docker-compose.yml": compose(**{"x-env": {"K2": "2"}})}, IMAGES),
    ({}, {**IMAGES, "prometheus": "prom/prometheus@sha256:" + "3" * 64}),
])
def test_a_change_to_neither_is_same(tmp_path, capsys, change, images):
    rc, out = run(tmp_path, capsys, base(), with_(base(), change),
                  new_images=images)
    assert (rc, out) == (0, "soak-diff: data path SAME\nsoak-diff: serving SAME\n")


@pytest.mark.parametrize("change, images, extra, what", [
    ({"compiled/new/thing.json": b"{}"}, IMAGES, None, "compiled/new/thing.json"),
    ({"stray.txt": b"x"}, IMAGES, None, "stray.txt"),
    ({"documents/platform/runs/new.py": b"x = 1\n"}, IMAGES, None, "documents/platform/runs/new.py"),
    ({"documents/docker/new/thing.py": b"x = 1\n"}, IMAGES, None, "documents/docker/new/thing.py"),
    ({}, {**IMAGES, "new-service": "x@sha256:" + "4" * 64}, None, "image new-service"),
    ({"compiled/oneshots.json": json.dumps({"oneshots": {**ONESHOTS["oneshots"], "spark": {}}}).encode()}, IMAGES, None,
     "compiled/oneshots.json spark"),
    ({"compose/docker-compose.yml": compose(services={"new-service": {"image": "x"}})}, IMAGES, None,
     "compose/docker-compose.yml service new-service"),
    ({"compose/docker-compose.yml": compose(volumes={"new-data": {}})}, IMAGES, None, "compose/docker-compose.yml volume new-data"),
    ({"compose/docker-compose.yml": compose(secrets={"s": {"file": "x"}})}, IMAGES, None, "compose/docker-compose.yml secrets"),
    ({}, IMAGES, {"newField": 1}, "manifest.json newField"),
])
def test_an_unclassified_entry_fails_closed(tmp_path, capsys, change, images, extra, what):
    rc, out = run(tmp_path, capsys, base(), with_(base(), change),
                  new_images=images, extra=extra)
    assert rc == 2
    assert out.splitlines() == [f"soak-diff: UNCLASSIFIED {what}"]


def test_an_unchanged_unclassified_entry_still_fails(tmp_path, capsys):
    """The tables cannot fall behind a release unseen: an unknown entry in both is still named."""
    images = {**IMAGES, "new-service": "x@sha256:" + "4" * 64}
    rc, out = run(tmp_path, capsys, base(), base(), old_images=images, new_images=images)
    assert (rc, out) == (2, "soak-diff: UNCLASSIFIED image new-service\n")


def test_a_directory_unlike_its_manifest_is_refused(tmp_path, capsys):
    a = seal(tmp_path / "from", base(), IMAGES)
    b = seal(tmp_path / "to", base(), IMAGES)
    (b / "documents/docker/lake/kafka.py").write_bytes(b"tampered\n")
    assert soak_diff.main([str(a), str(b)]) == 2
    assert "not a sealed release" in capsys.readouterr().err


def test_globs():
    assert soak_diff.classify("documents/docker/lake/README.md") == soak_diff.OTHER
    assert soak_diff.classify("documents/docker/lake/minio/policies/spark.json") == soak_diff.DP
    assert soak_diff.classify("documents/domains/fx-reference/tests/fixtures/x.xml") == soak_diff.OTHER
    assert soak_diff.classify("documents/domains/fx-reference/parsers/tests.py") == soak_diff.DP
    assert soak_diff.classify("documents/platform/runs/k2runs.pyc") is None
    assert soak_diff.classify("compiledx/thing") is None
