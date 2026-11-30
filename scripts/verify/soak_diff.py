#!/usr/bin/env python3
"""Does a release change the soaked data path? (B1-T1; docs/development/phase-001-interfaces.md, "The data
path as code", I-1, and its alignment note)

    soak_diff.py <release dir> <from dir> [--repo <git directory>]      make soak-diff RELEASE=<id> [FROM=<id>]

Six layers between two sealed releases, every item classified dp, serving or other by the tables below,
first match wins: `file` (each path of the manifest's files; documents/<p> and platform/<p> as <p> of the
repository table), `image` (each service of the manifest's images), `compose` (each service, network and
volume of each compose file, parsed: anchors and merge keys resolved), `oneshot` (each key of
compiled/oneshots.json), `rules` (rules.json and groups.txt, every canary name read as one), `repo` (each
path `git diff` names between the two releases' commits, which reaches data-path services through the
checkout's bind mounts, in no release and no image). Lines on stdout, in this order: `soak-diff: from <FROM>
to <RELEASE>`; `UNCLASSIFIED <layer> <item>` for each item no row covers; `ERROR <message>` for each input
error (a release whose files are not its manifest's, a commit the repository lacks); `DP|SERVING <layer>
<item> added|removed|changed` for each difference; and, only when there was neither an UNCLASSIFIED nor
an ERROR line, `data path SAME|CHANGED` and `serving SAME|CHANGED`. Exits: 0 data path SAME (serving may
have changed); 1 data path CHANGED; 2 an UNCLASSIFIED or ERROR line. Read-only: no write, no container.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

import yaml

DP, SERVING, OTHER = "dp", "serving", "other"
COMPOSE, ONESHOT, RULES = "compose", "oneshot", "rules"  # release paths each its own layer, compared by entry

# ---- The data path, as I-1 freezes it: ordered tables, first match wins ---------------------------
# Globs: `**/` is any number of directories, `**` anything, `*` anything within one name.
REPO_PATHS = (  # the repository-path table; also documents/<p> and platform/<p> of a release
    ("services/capture-rust/tests/**", OTHER), ("**/README.md", OTHER),
    ("services/capture-rust/**", DP), ("config/**", DP),
    ("docker/redpanda/**", DP), ("schemas/avro/**", DP), ("docker/postgres/**", DP),
    ("docker/lake/**", DP), ("docker/spark/**", DP), ("docker/fetch/**", DP),
    ("domains/*/tests/**", OTHER), ("domains/**", DP),
    ("docker/airflow/dags/**", DP), ("docker/airflow/Dockerfile", DP), ("docker/airflow/init-db.sh", DP),
    ("docker/airflow/statsd-mapping.yml", OTHER), ("docker/airflow/tests/**", OTHER),
    ("docker/dbt-runner/test_k2_dbt.py", OTHER), ("docker/dbt-runner/**", DP),
    ("dbt/tests/**", OTHER), ("dbt/**", DP),
    ("platform/runs/k2runs.py", DP), ("platform/runs/run_record.sql", DP), ("platform/runs/holds.sql", DP),
    ("platform/runs/test_*.py", OTHER), ("platform/k2gen/tests/**", OTHER),
    ("platform/k2gen/**", DP), ("contracts/**", DP), ("scripts/verify/catalog_drift.py", DP), ("scripts/deploy.py", DP),
    ("tests/access/expectations.yaml", DP),
    ("services/k2-api/**", SERVING), ("platform/catalog-site/**", SERVING),
    ("docker-compose.yml", COMPOSE),  # the compose layer's, from each release's own copy
    *((p, OTHER) for p in ("scripts/**", "mk/**", "Makefile", "tests/**", "docs/**", "legacy/**", ".github/**", ".claude/**",
                           "docker/prometheus/**", "docker/grafana/**", "docker/alertmanager/**", "docker/tools/**",
                           "docker/clickhouse/**", "docker/trino/**", "docker/README.md", "*.md", "LICENSE", "NOTICE",
                           "ruff.toml", ".gitignore", ".env.example", ".trivyignore.yaml", "schemas/README.md")),
)
RELEASE_PATHS = (  # the release-path table, before documents/ and platform/ go to REPO_PATHS
    ("provenance.json", OTHER), ("documents/provenance.json", OTHER),  # each release's own tag and commits
    ("compose/docker-compose.yml", COMPOSE),
    ("compiled/oneshots.json", ONESHOT),
    ("compiled/trino/rules.json", RULES), ("compiled/trino/groups.txt", RULES),
    *((p, DP) for p in ("compiled/products/**", "compiled/airflow/**", "compiled/dbt/**", "compiled/lake/**",
                        "compiled/trino/etc/**", "compiled/trino/views.json", "compiled/trino/views/**")),
    ("compiled/catalog/**", SERVING), ("compiled/api/**", SERVING),
    ("compiled/prometheus/**", OTHER),
)
# Top-level keys a file's JSON loses before it is compared: the release's own tag and tag time.
NORMALISE = (("compiled/lake/backup-set.json", ("tag",)), ("compiled/catalog/**", ("tag", "issued")))
SERVICES = (  # the service table: the image and compose layers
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
    ("k2-site", SERVING),
    *((v, OTHER) for v in ("clickhouse-data", "clickhouse-logs", "prometheus-data", "grafana-data", "alertmanager-data")),
)
COMPOSE_SECTIONS = {"services": ("service", SERVICES), "networks": ("network", NETWORKS), "volumes": ("volume", VOLUMES)}
ONESHOT_KEYS = (("fetch", DP), ("dbt-runner", DP), ("tools", OTHER))  # no DAG task runs tools (factory.py:480-484)
CANARY = re.compile(rb"k2_release_[0-9a-f]{12}")  # model.canary_user, in the queries rule's user pattern
# --------------------------------------------------------------------------------------------------


def _rx(glob: str) -> re.Pattern[str]:
    tr = {"**/": "(?:.*/)?", "**": ".*", "*": "[^/]*"}
    return re.compile("".join(tr.get(p, re.escape(p)) for p in re.split(r"(\*\*/|\*\*|\*)", glob)) + r"\Z")


def match(table: tuple[tuple[str, str], ...], name: str) -> str | None:
    return next((cls for glob, cls in table if _rx(glob).match(name)), None)


def classify(path: str) -> str | None:
    """The class or layer of a release path, None when no row covers it."""
    if (cls := match(RELEASE_PATHS, path)) is not None:
        return cls
    top, _, rest = path.partition("/")
    return match(REPO_PATHS, rest) if top in ("documents", "platform") and rest else None


def read(root: Path) -> tuple[dict[str, bytes], dict]:
    """(every file but the manifest, the manifest) of a sealed release; ValueError unless the files on disk
    are exactly the manifest's, by sha256, as k2gen.release.read checks them."""
    root = root.resolve()  # a pointer resolves once
    if not (root / "manifest.json").is_file():
        raise ValueError(f"{root}: no manifest.json, so not a release")
    manifest = json.loads((root / "manifest.json").read_bytes())
    files = {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}
    files.pop("manifest.json")
    listed = manifest.get("files") or {}
    if listed.keys() != files.keys() or any(hashlib.sha256(files[p]).hexdigest() != h for p, h in listed.items()):
        raise ValueError(f"{root}: its files are not exactly its manifest's, so not a sealed release")
    return files, manifest


def _state(old: object, new: object) -> str:
    return "added" if old is None else "removed" if new is None else "changed"


def _normalised(path: str, data: bytes) -> object:
    keys = next((k for glob, k in NORMALISE if _rx(glob).match(path)), None)
    if keys is None:
        return data
    doc = json.loads(data)
    return {k: v for k, v in doc.items() if k not in keys} if isinstance(doc, dict) else doc


class Diff:
    def __init__(self) -> None:
        self.unclassified: list[str] = []
        self.errors: list[str] = []
        self.found: dict[str, list[str]] = {DP: [], SERVING: []}

    def item(self, cls: str | None, layer: str, item: str, old: object, new: object) -> None:
        """One item of a layer: unclassified, or a difference of its class (an `other` one says nothing)."""
        self.note(cls, layer, item, None if old == new else _state(old, new))

    def note(self, cls: str | None, layer: str, item: str, state: str | None) -> None:
        if cls is None:
            self.unclassified.append(f"{layer} {item}")
        elif cls in self.found and state and f"{layer} {item} {state}" not in self.found[cls]:  # both compose files
            self.found[cls].append(f"{layer} {item} {state}")

    def entries(self, layer: str, table, old: dict, new: dict, prefix: str = "") -> None:
        for key in sorted(old.keys() | new.keys()):
            self.item(match(table, key), layer, prefix + key, old.get(key), new.get(key))


def compare(old: dict[str, bytes], new: dict[str, bytes], old_manifest: dict, new_manifest: dict,
            repo_paths: list[tuple[str, str]], d: Diff) -> None:
    """Every layer but the repository's reading of the commits: `repo_paths` is its (state, path) list."""
    composes: list[tuple[dict, dict]] = []
    for p in sorted(old.keys() | new.keys()):
        cls, a, b = classify(p), old.get(p), new.get(p)
        if cls in (DP, SERVING, OTHER, None):
            d.item(cls, "file", p, None if a is None else _normalised(p, a), None if b is None else _normalised(p, b))
        elif cls == RULES:
            d.item(DP, "rules", p, a if a is None else CANARY.sub(b"k2_release_CANARY", a),
                   b if b is None else CANARY.sub(b"k2_release_CANARY", b))
        elif cls == ONESHOT:
            d.entries("oneshot", ONESHOT_KEYS, (json.loads(a) if a else {}).get("oneshots") or {},
                      (json.loads(b) if b else {}).get("oneshots") or {})
        elif cls == COMPOSE:
            composes.append((yaml.safe_load(a) or {} if a else {}, yaml.safe_load(b) or {} if b else {}))
    for ca, cb in composes:
        for key in sorted(ca.keys() | cb.keys()):
            if key in COMPOSE_SECTIONS:
                kind, table = COMPOSE_SECTIONS[key]
                d.entries("compose", table, ca.get(key) or {}, cb.get(key) or {}, f"{kind}:")
            elif not key.startswith("x-"):  # an x- block is an anchor, compared where a service merges it
                d.unclassified.append(f"compose {key}")
    d.entries("image", SERVICES, old_manifest.get("images") or {}, new_manifest.get("images") or {})
    for state, path in repo_paths:
        cls = match(REPO_PATHS, path)
        if cls != COMPOSE:  # docker-compose.yml: the compose layer, from each release's own copy
            d.note(cls, "repo", path, state)


def repo_changes(repo: Path, old_commit: str, new_commit: str) -> list[tuple[str, str]]:
    """(added|removed|changed, path) for each path the two commits' trees differ in; ValueError naming a
    commit the repository lacks."""
    for c in (old_commit, new_commit):
        if subprocess.run(["git", "-C", str(repo), "cat-file", "-e", f"{c}^{{commit}}"], capture_output=True).returncode:
            raise ValueError(f"commit {c} is not in {repo}")
    out = subprocess.run(["git", "-C", str(repo), "diff", "--name-status", "--no-renames", "-z", old_commit, new_commit],
                         capture_output=True, check=True).stdout.decode().split("\0")
    states = {"A": "added", "D": "removed"}
    return [(states.get(out[i][:1], "changed"), out[i + 1]) for i in range(0, len(out) - 1, 2)]


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("release", type=Path)
    ap.add_argument("frm", metavar="from", type=Path)
    ap.add_argument("--repo", type=Path, default=Path(__file__).resolve().parents[2])
    a = ap.parse_args(argv)
    print(f"soak-diff: from {a.frm.resolve().name} to {a.release.resolve().name}")
    d = Diff()
    try:
        (new, new_m), (old, old_m) = read(a.release), read(a.frm)
        compare(old, new, old_m, new_m, repo_changes(a.repo, old_m.get("commit", ""), new_m.get("commit", "")), d)
    except (OSError, ValueError, subprocess.CalledProcessError) as e:
        d.errors.append(str(e))
    lines = [f"UNCLASSIFIED {u}" for u in d.unclassified] + [f"ERROR {e}" for e in d.errors]
    lines += [f"{cls.upper()} {x}" for cls in (DP, SERVING) for x in d.found[cls]]
    for line in lines:
        print(f"soak-diff: {line}")
    if d.unclassified or d.errors:
        return 2
    print(f"soak-diff: data path {'CHANGED' if d.found[DP] else 'SAME'}")
    print(f"soak-diff: serving {'CHANGED' if d.found[SERVING] else 'SAME'}")
    return 1 if d.found[DP] else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
