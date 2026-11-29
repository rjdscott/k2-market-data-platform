#!/usr/bin/env python3
"""Does a release change the soaked data path? (B1-T1, the breakdown's "Data path" (a) and (b))

    soak_diff.py <from release dir> <to release dir>

Every path of both sealed releases is classified by the tables below, first match wins; a path, image,
one-shot key, compose entry or manifest field no row covers is printed `soak-diff: UNCLASSIFIED <what>`
and exits 2, before anything is compared. Then two lines: `soak-diff: data path SAME|CHANGED` and
`soak-diff: serving SAME|CHANGED`, each CHANGED followed by its differences. Compared: data-path and
serving files byte for byte (documents/ and platform/ by the source path they copy), each release's
own names read as one name: its tag and tag time (provenance.json), which compiled/lake/backup-set.json
and the catalog documents carry, and its canary (model.canary_user, from the set's sha256), which the
rules name; manifest images by service; compiled/oneshots.json by key; the compose file parsed, per
service, network and volume. Exit 1 when the data path changed, else 0 (serving alone is 0). A
directory whose files are not exactly its manifest's is not a sealed release: exit 2.
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path

import yaml

DP, SERVING, OTHER = "data path", "serving", "neither"
COMPOSE, ONESHOTS, MANIFEST = "compose", "oneshots", "manifest"  # compared by entry

# ---- The data path, as one table (the breakdown's "Data path" (a); I-1 freezes it) -------------
# Globs: `**/` is any number of directories, `**` anything, `*` anything within one name.
# Source paths: what a release's documents/ and platform/ copy, and what each image is built from.
SOURCE = (
    ("services/capture-rust/tests/**", OTHER),
    ("services/capture-rust/**/README*", OTHER),
    ("services/capture-rust/**", DP),
    ("config/instruments.yaml", DP),
    ("docker/redpanda/**", DP),
    ("schemas/avro/**", DP),
    ("docker/lake/**/README*", OTHER),
    ("docker/lake/**", DP),
    ("docker/spark/**", DP),
    ("docker/fetch/**", DP),
    ("domains/*/tests/**", OTHER),
    ("domains/**", DP),
    ("docker/airflow/dags/**", DP),
    ("docker/airflow/Dockerfile", DP),
    ("docker/airflow/init-db.sh", DP),
    ("docker/airflow/statsd-mapping.yml", OTHER),
    ("docker/airflow/tests/**", OTHER),
    ("docker/dbt-runner/test_k2_dbt.py", OTHER),
    ("docker/dbt-runner/**", DP),
    ("dbt/tests/**", OTHER),
    ("dbt/**/README*", OTHER),
    ("dbt/**", DP),
    ("platform/runs/k2runs.py", DP),
    ("platform/runs/run_record.sql", DP),
    ("platform/runs/holds.sql", DP),
    ("platform/runs/test_*.py", OTHER),  # not named by (a): a test, never loaded by a run
    ("platform/k2gen/tests/**", OTHER),
    ("platform/k2gen/**", DP),
    ("contracts/**", DP),
    ("tests/access/expectations.yaml", DP),
    ("scripts/verify/catalog_drift.py", DP),
    ("scripts/deploy.py", DP),
    ("docker-compose.yml", COMPOSE),
    ("services/k2-api/**", SERVING),
    ("platform/catalog-site/**", SERVING),
    ("scripts/**", OTHER),
    ("mk/**", OTHER),
    ("Makefile", OTHER),
    ("tests/**", OTHER),
    ("docs/**", OTHER),
    ("docker/prometheus/**", OTHER),
    ("docker/grafana/**", OTHER),
    ("docker/alertmanager/**", OTHER),
    ("docker/tools/k2tools.py", OTHER),
)
# Release paths; documents/ and platform/ (A1: the set and the run code) go on to SOURCE.
RELEASE = (
    ("manifest.json", MANIFEST),
    ("provenance.json", OTHER),
    ("documents/provenance.json", OTHER),
    ("compose/docker-compose.yml", COMPOSE),
    ("compiled/oneshots.json", ONESHOTS),
    ("compiled/trino/rules.json", DP),  # the canary's name aside, as every release's own names
    ("compiled/trino/groups.txt", DP),
    ("compiled/products/**", DP),
    ("compiled/airflow/**", DP),
    ("compiled/dbt/**", DP),
    ("compiled/lake/**", DP),
    ("compiled/trino/etc/**", DP),
    ("compiled/trino/views.json", DP),
    ("compiled/trino/views/**", DP),  # not named by (a): deploy's views step reads each (deploy.py:520-522)
    ("compiled/catalog/**", SERVING),
    ("compiled/api/**", SERVING),
    ("compiled/prometheus/**", OTHER),
)
# Compose entries, by section; a manifest image is its service's.
SERVICES = (
    *((s, DP) for s in ("redpanda", "redpanda-init", "capture-*", "minio", "prefect-db", "lakekeeper-migrate",
                        "lakekeeper", "lake-init", "spark-iceberg", "trino", "airflow-migrate", "airflow-api-server",
                        "airflow-scheduler", "airflow-dag-processor", "fetch", "dbt-runner")),
    ("k2-api", SERVING),
    *((s, OTHER) for s in ("prometheus", "grafana", "cadvisor", "alertmanager", "airflow-statsd",
                           "redpanda-console", "tools", "clickhouse")),
)
NETWORKS = (("k2-net", DP), ("k2-catalog", DP), ("k2-egress", DP))
VOLUMES = (
    *((v, DP) for v in ("redpanda-data", "minio-data", "postgres-data", "k2-spool", "k2-openlineage")),
    ("k2-site", SERVING),  # not named by (a): the site and dbt docs k2-api serves
    # not named by (a): each the volume of a service that is neither
    *((v, OTHER) for v in ("prometheus-data", "grafana-data", "alertmanager-data", "clickhouse-data", "clickhouse-logs")),
)
COMPOSE_SECTIONS = {"services": SERVICES, "networks": NETWORKS, "volumes": VOLUMES}  # `x-*` resolve into services
ONESHOT_KEYS = (("fetch", DP), ("dbt-runner", DP), ("tools", OTHER))  # no DAG task runs tools (factory.py:484)
# Manifest fields other than images: identity, or derived from the files and the previous release.
MANIFEST_DERIVED = ("schema", "release", "tag", "commit", "builtAt", "k2gen", "previous", "setSha256",
                    "products", "files", "needs")
# -------------------------------------------------------------------------------------------------


def _rx(glob: str) -> re.Pattern[str]:
    parts = re.split(r"(\*\*/|\*\*|\*)", glob)
    tr = {"**/": "(?:.*/)?", "**": ".*", "*": "[^/]*"}
    return re.compile("".join(tr.get(p, re.escape(p)) for p in parts) + r"\Z")


def _match(table: tuple[tuple[str, str], ...], name: str) -> str | None:
    return next((cls for glob, cls in table if _rx(glob).match(name)), None)


def classify(path: str) -> str | None:
    """The class of a release path, or None when no row covers it."""
    if (cls := _match(RELEASE, path)) is not None:
        return cls
    top, _, rest = path.partition("/")
    return _match(SOURCE, rest) if top in ("documents", "platform") and rest else None


def read(root: Path) -> dict[str, bytes]:
    """Every file of a sealed release; ValueError unless they are exactly its manifest's."""
    root = root.resolve()  # a pointer resolves once
    files = {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}
    listed = json.loads(files["manifest.json"])["files"] if "manifest.json" in files else None
    if listed is None or listed.keys() != files.keys() - {"manifest.json"} or any(
            hashlib.sha256(files[p]).hexdigest() != h for p, h in listed.items()):
        raise ValueError(f"{root}: its files are not exactly its manifest's, so not a sealed release")
    return files


def _own_names(files: dict[str, bytes]) -> list[tuple[bytes, bytes]]:
    """A release's own names, each with the one name it is read as: its tag and tag time as JSON
    strings, and its canary."""
    prov = json.loads(files.get("provenance.json") or b"{}")
    names = [(json.dumps(prov[k]).encode(), f'"<{k}>"'.encode()) for k in ("tag", "taggedAt") if k in prov]
    return names + ([(f"k2_release_{prov['setSha256'][:12]}".encode(), b"<canary>")] if "setSha256" in prov else [])


def _anonymous(data: bytes, names: list[tuple[bytes, bytes]]) -> bytes:
    for own, one in names:
        data = data.replace(own, one)
    return data


def _entries(name: str, table, old: dict, new: dict, unknown: list[str], diffs: dict[str, list[str]]) -> None:
    for key in sorted(old.keys() | new.keys()):
        cls = _match(table, key)
        if cls is None:
            unknown.append(f"{name} {key}")
        elif cls != OTHER and old.get(key) != new.get(key):
            state = "added" if key not in old else "removed" if key not in new else "changed"
            diffs[cls].append(f"{name} {key}: " + (f"{old[key]} -> {new[key]}" if state == "changed" and name == "image" else state))


def diff(old: dict[str, bytes], new: dict[str, bytes]) -> tuple[list[str], dict[str, list[str]]]:
    """(unclassified, {DP: [difference], SERVING: [difference]}) between two releases' files. Entries
    are classified whether or not they changed, so the tables cannot fall behind unseen."""
    unknown: list[str] = []
    diffs: dict[str, list[str]] = {DP: [], SERVING: []}
    names_a, names_b = _own_names(old), _own_names(new)
    for p in sorted(old.keys() | new.keys()):
        cls, a, b = classify(p), old.get(p), new.get(p)
        if cls is None:
            unknown.append(p)
        elif a is None or b is None:  # a whole file; one of the entry-compared ones counts as data path
            if cls != OTHER:
                diffs[SERVING if cls == SERVING else DP].append(f"{'added' if a is None else 'removed'} {p}")
        elif cls in (DP, SERVING):
            if a != b and _anonymous(a, names_a) != _anonymous(b, names_b):
                diffs[cls].append(f"changed {p}")
        elif cls == MANIFEST:
            ma, mb = json.loads(a), json.loads(b)
            unknown += [f"{p} {k}" for k in sorted(ma.keys() | mb.keys()) if k not in (*MANIFEST_DERIVED, "images")]
            _entries("image", SERVICES, ma.get("images") or {}, mb.get("images") or {}, unknown, diffs)
        elif cls == ONESHOTS:
            oa, ob = json.loads(a), json.loads(b)
            unknown += [f"{p} {k}" for k in sorted(oa.keys() | ob.keys()) if k != "oneshots"]
            _entries(p, ONESHOT_KEYS, oa.get("oneshots") or {}, ob.get("oneshots") or {}, unknown, diffs)
        elif cls == COMPOSE:
            ca, cb = yaml.safe_load(a) or {}, yaml.safe_load(b) or {}
            for key in sorted(ca.keys() | cb.keys()):
                if key in COMPOSE_SECTIONS:
                    _entries(f"{p} {key.removesuffix('s')}", COMPOSE_SECTIONS[key], ca.get(key) or {}, cb.get(key) or {},
                             unknown, diffs)
                elif not key.startswith("x-"):  # an x- block is an anchor, compared where a service merges it
                    unknown.append(f"{p} {key}")
    return unknown, diffs


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__.strip().splitlines()[2].strip(), file=sys.stderr)
        return 2
    try:
        old, new = read(Path(argv[0])), read(Path(argv[1]))
    except (OSError, ValueError) as e:
        print(f"soak-diff: {e}", file=sys.stderr)
        return 2
    unknown, diffs = diff(old, new)
    if unknown:
        for u in unknown:
            print(f"soak-diff: UNCLASSIFIED {u}")
        return 2
    for cls in (DP, SERVING):
        print(f"soak-diff: {cls} {'CHANGED' if diffs[cls] else 'SAME'}")
        for d in diffs[cls]:
            print(f"  {d}")
    return 1 if diffs[DP] else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
