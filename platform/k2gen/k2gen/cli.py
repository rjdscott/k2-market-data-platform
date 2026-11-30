"""k2gen: the v2 spine's command line (platform/k2gen/INTERFACES.md).

    uv run --project platform/k2gen k2gen docset --tag <tag> --out <dir>
    uv run --project platform/k2gen k2gen check --set <dir> --previous <dir|none> [--usage <json>]
    uv run --project platform/k2gen k2gen dbt-tree --set <dir> --out <dir>
    uv run --project platform/k2gen k2gen release --set <dir> --previous <dir|none> --images <json> --out <root> [--dbt-manifest <json>]
    uv run --project platform/k2gen k2gen diff <old release> <new release>

The old format's validate, generate and new, and the files generate wrote into the repository,
were deleted in step S23: a release compiles everything it runs (k2gen.release).
"""

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


def _optional_dir(value: str) -> Path | None:
    return None if value == "none" else Path(value)


def parser() -> argparse.ArgumentParser:
    """Every subcommand: docset, check, dbt-tree, release and diff (platform/k2gen/INTERFACES.md)."""
    parser = argparse.ArgumentParser(prog="k2gen", description="Data product contracts for the K2 lake (ADR-032).")
    sub = parser.add_subparsers(dest="command", required=True)
    docset = sub.add_parser("docset", help="extract a release tag's document set and its provenance.json (A2)")
    docset.add_argument("--tag", required=True, help="an annotated release tag")
    docset.add_argument("--out", required=True, type=Path, help="an empty directory to write the set to")
    docset.add_argument("--repo", type=Path, default=ROOT, help="the git repository (default: this checkout)")
    check = sub.add_parser("check", help="run the checks library on a document set; exit 1 on any error (A3)")
    check.add_argument("--set", required=True, type=Path, dest="set_dir", help="a document set directory")
    check.add_argument("--previous", required=True, type=_optional_dir, help="the previous release's document set, or none")
    check.add_argument("--usage", type=Path, help="deploy's usage file (I-7): hold each retirement to its window of queries; "
                       "without it that rule is not evaluated, a warning; a file not of its shape exits 2")
    tree = sub.add_parser("dbt-tree", help="write a document set's dbt project, the release's compiled/dbt/ file for file, for dbt parse (I-4)")
    tree.add_argument("--set", required=True, type=Path, dest="set_dir", help="a document set directory")
    tree.add_argument("--out", required=True, type=Path, help="an empty directory to write the dbt project to")
    release = sub.add_parser("release", help="compile a document set into a sealed release; print its id (A1, A3)")
    release.add_argument("--set", required=True, type=Path, dest="set_dir", help="a document set directory")
    release.add_argument("--previous", required=True, type=_optional_dir, help="the previous release directory, or none")
    release.add_argument("--images", required=True, type=Path, help="a JSON file of compose service to image ref")
    release.add_argument("--out", required=True, type=Path, help="the releases root")
    release.add_argument("--compose", type=Path, help="the compose file the release runs (default: the set's own docker-compose.yml)")
    release.add_argument("--dbt-manifest", type=Path, help="dbt parse's manifest.json of the set's dbt-tree: its model edges into the "
                         "catalog's lineage (I-4); without it the catalog says modelEdges notCompiled")
    diff = sub.add_parser("diff", help="print the file-level and storage-plan difference of two releases, as Markdown")
    diff.add_argument("old", type=Path)
    diff.add_argument("new", type=Path)
    return parser


def _dbt_tree(set_dir: Path, out: Path) -> None:
    from k2gen import docset, model
    from k2gen.emit import dbt

    files = dbt.emit(model.load(docset.read(set_dir)))  # what the release compiles at dbt.ROOT, from the same set
    if out.exists() and any(out.iterdir()):
        raise ValueError(f"{out}: not empty; the dbt project is written to an empty directory")
    for path, text in files.items():
        target = out / path.removeprefix(f"{dbt.ROOT}/")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)


def _spine(args: argparse.Namespace) -> int:
    from k2gen import checks, diff, docset, release
    from k2gen.checks import versions

    if args.command == "docset":
        docset.write(docset.load(args.tag, args.repo), args.out)
        return 0
    if args.command == "check":
        usage = None
        if args.usage:
            try:
                usage = json.loads(args.usage.read_bytes())
                problem = versions.usage_problem(usage)
            except (OSError, ValueError) as e:
                problem = str(e)
            if problem:
                print(f"k2gen check: --usage {args.usage}: {problem}", file=sys.stderr)
                return 2
        previous = docset.read(args.previous) if args.previous else None
        docs = docset.read(args.set_dir)
        findings = checks.run(docs, previous)
        # the file's two codes in place of the warning; never on a set the documents check refused, as checks.run
        if usage is not None and not any(f.severity == "error" and f.code.startswith(f"{checks.FIRST}.") for f in findings):
            findings = sorted([f for f in findings if f.code != versions.NOT_EVALUATED] + versions.retirement(docs, previous, usage),
                              key=lambda f: (f.path, f.code, f.message))
        for f in findings:
            where = f"{f.path} {f.pointer}" if f.pointer else f.path
            print(f"{f.severity} {f.code} {where}: {f.message}", file=sys.stderr)
        return 1 if any(f.severity == "error" for f in findings) else 0
    if args.command == "dbt-tree":
        _dbt_tree(args.set_dir, args.out)
        print(args.out)
        return 0
    if args.command == "release":
        compose = args.compose or args.set_dir / "docker-compose.yml"  # k2gen.model.COMPOSE
        print(release.release(args.set_dir, args.previous, args.images, args.out, compose, args.dbt_manifest))
        return 0
    print(diff.diff(args.old, args.new))
    return 0


def main(argv: list[str] | None = None) -> int:
    return _spine(parser().parse_args(argv))


if __name__ == "__main__":
    sys.exit(main())
