"""scripts/verify/restore-path.sh's reads of the lake and its claims, in the throwaway lake's tools
container: /work is the lake's state, /work/rp the run's files, /work/backup the backup directory.

    restore_path_probe.py state <release id> <label>     the backup set's tables, rows, holds, landings to rp/restore-<label>.json
    restore_path_probe.py plant <release id> <table>     the table dropped without purge, a new one made at its name
    restore_path_probe.py where <table>                  the table's location as <bucket>/<prefix>/, for the script's wipe
    restore_path_probe.py data-file <table>              one data file of the table's main snapshot, as <bucket>/<key>
    restore_path_probe.py touch-holds                    an operator hold and its release: a commit since the run
    restore_path_probe.py touch-runs <n>                 n run-record rows as svc.runs, one INSERT (one snapshot) each
    restore_path_probe.py history <release id> <label>   each restore table's snapshots, refs and objects to rp/history-<label>.json
    restore_path_probe.py dangle <release id> [<table>...]  the manifest list, as <bucket>/<key>, of each snapshot no ref names
    restore_path_probe.py claim <name> <release id> ...  one PASS or FAIL line; exit 1 on a FAIL

Only `plant` writes, the damage claim 13 needs; the restore itself is scripts/restore.py."""
import json
import os
import sys
import urllib.parse
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path[:0] = ["/src/scripts", "/src/scripts/verify"]
import access_verify as av  # noqa: E402
import catalog_drift as cd  # noqa: E402

RP, BACKUP = Path("/work/rp"), Path("/work/backup")
trino, env = av.connect(Path("/work/env.json"))
LK = f"{env['lakekeeper']}/catalog"
# What each table's rows are read as: the product's builder, or svc.runs for the run records
ROWS = {"k2.ecb_fx_rates.bronze_daily": ("dbt_ecb_fx_rates", "lake.ecb_fx_rates.bronze_daily"),
        "governance.run_records.run_record": ("svc.runs", "governance_build.run_records.run_record"),  # k2runs.TABLE, as svc.runs reads it
        "fx_reference.ecb_fx_rates__base.gold_eur_rates_daily": ("p.analyst-a", "fx_reference.ecb_fx_rates.gold_eur_rates_daily")}
# The access canary: a product whose own dbt output is a rebuild table (not in the backup), which the drill destroys
AC, CANARY, CANARY_VIEW = "governance.access-canary", "governance.access_canary__base.events", "governance.access_canary.events"
CANARY_BUILD = "governance_build.access_canary__base.events"  # as the wrapper names it, and its run records
# What the drill leaves for rebuild, in the order the restore prints: the owners of the rebuild tables it destroys (the
# canary's output, kraken-trades' bronze) and every product downstream of one (candles-eur, phase 005, reads candles)
LEFT = [AC, "market-capture.kraken-trades", "market-analytics.canonical-trades", "market-analytics.candles", "market-analytics.candles-eur"]
cmd, args = sys.argv[1], sys.argv[2:]


def backup_set(rid):
    return json.loads(Path(f"/work/releases/{rid}/compiled/lake/backup-set.json").read_text())


def load(table):
    wh, ns, t = table.split(".")
    st, doc = cd.call("GET", f"{cd.Catalog(LK, wh).base}/namespaces/{ns}/tables/{t}")
    return doc if st == 200 else None


def landing(prefix, pair):
    ns, out, token = "{http://s3.amazonaws.com/doc/2006-03-01/}", {}, ""
    while True:
        q = {"list-type": "2", "prefix": prefix, **({"continuation-token": token} if token else {})}
        st, code, body = av.s3(os.environ.get("K2_S3_ENDPOINT", av.S3_ENDPOINT), pair, "GET", "k2-landing", query=q)
        assert st == 200, f"listing k2-landing/{prefix}: {av.answered(st, code, body)}"
        doc = ET.fromstring(body)
        out |= {c.findtext(f"{ns}Key"): int(c.findtext(f"{ns}Size")) for c in doc.iter(f"{ns}Contents")}
        token = doc.findtext(f"{ns}NextContinuationToken") or ""
        if doc.findtext(f"{ns}IsTruncated") != "true" or not token:
            return out


def state(rid):
    out = {"tables": {}, "rows": {}, "landings": {}}
    for e in backup_set(rid)["entries"]:
        if e["kind"] == "table":
            d = load(e["table"])
            meta = (d or {}).get("metadata") or {}
            schema = next((s for s in meta.get("schemas", []) if s["schema-id"] == meta.get("current-schema-id")), {})
            out["tables"][e["table"]] = None if d is None else {
                "metadata": d["metadata-location"], "location": meta["location"], "snapshots": len(meta.get("snapshots") or []),
                "refs": {k: r["snapshot-id"] for k, r in (meta.get("refs") or {}).items()},
                "columns": [f["name"] for f in schema.get("fields", [])]}
        elif e["kind"] == "landing":
            out["landings"][e["prefix"]] = landing(e["prefix"], (os.environ["K2_BACKUP_S3_ACCESS_KEY"], os.environ["K2_BACKUP_S3_SECRET_KEY"]))
    for table, (user, rel) in ROWS.items():
        a = trino.run(user, f"SELECT count(*) FROM {rel}")
        out["rows"][table] = None if a.error else a.rows[0][0]
    for name, user, sql in (("canonical", "dbt_canonical_trades", "SELECT count(*) FROM market_analytics_build.canonical_trades__base.trades"),
                            ("candles", "dbt_candles", "SELECT sum(trade_count) FROM market_analytics_build.candles__base.ohlcv_1m")):
        a = trino.run(user, sql)
        out.setdefault("chain", {})[name] = None if a.error or not a.rows else a.rows[0][0]
    a = trino.run("svc.runs", "SELECT product_id, kind, CAST(held_at AS varchar), CAST(released_at AS varchar), reason "
                  "FROM governance.run_records.holds")
    out["holds"] = None if a.error else sorted(a.rows, key=lambda x: [str(v) for v in x])
    view = cd.Catalog(LK, "governance").view(*CANARY_VIEW.split(".")[1:])
    read = trino.run("p.canary-full", f"SELECT count(*) FROM {CANARY_VIEW}")  # a grantee, through the reader view
    record = trino.run("svc.runs", "SELECT run_id, snapshot_after FROM governance_build.run_records.run_record "  # k2runs.NEWEST's row
                       f"WHERE table_name = '{CANARY_BUILD}' AND event = 'audited' AND snapshot_after IS NOT NULL "
                       "ORDER BY recorded_at DESC LIMIT 1")
    out["canary"] = {"view": view and {"uuid": view.get("view-uuid"), **cd.view_state(view)},
                     "rows": None if read.error else read.rows[0][0], "read": read.says(),
                     "record": None if record.error or not record.rows else record.rows[0]}
    return out


def restore_tables(rid):
    return [e["table"] for e in backup_set(rid)["entries"] if e["kind"] == "table" and e["mode"] == "restore"]


def history(rid):
    """Per restore table, as the catalog serves it and as the store holds it (the backup key): its
    snapshots, the snapshots its metadata file lists, those whose manifest list is not in the store, its
    refs, every object at its location, and main's lineage as [snapshot, a Kafka resume point]."""
    import backup_lake as bl
    out = {}
    for t in restore_tables(rid):
        d = load(t)
        if d is None:
            out[t] = None
            continue
        meta = d["metadata"]
        bucket, key = bl.split(meta["location"].rstrip("/") + "/x")
        objects = {f"s3://{bucket}/{k}": n for k, n in bl.ls(bucket, key[:-1])}
        snaps = {s["snapshot-id"]: s for s in meta.get("snapshots") or []}
        lineage, at = [], (meta.get("refs") or {}).get("main", {}).get("snapshot-id")
        while at in snaps and len(lineage) < 50:
            summary = snaps[at].get("summary") or {}
            lineage.append([at, bl.RESUME in summary and summary.get(bl.JOB) == bl.CONNECTOR])
            at = snaps[at].get("parent-snapshot-id")
        out[t] = {"metadata": d["metadata-location"], "snapshots": sorted(snaps),
                  "file_snapshots": sorted(s["snapshot-id"] for s in json.loads(bl.plain(bl.get(d["metadata-location"]))).get("snapshots") or []),
                  "lost": sorted(i for i, s in snaps.items() if s["manifest-list"] not in objects),
                  "refs": {k: r["snapshot-id"] for k, r in (meta.get("refs") or {}).items()}, "objects": sorted(objects), "lineage": lineage}
    return out


def backup_snapshots(t):
    """The snapshot ids the run's copy of a table's metadata file lists: what the restore registers."""
    import backup_lake as bl
    run = sorted(p for p in (BACKUP / "runs").iterdir() if p.is_dir() and not p.name.startswith("."))[-1]
    meta = json.loads(bl.plain((run / ("objects/" + "/".join(bl.split(t["metadata_location"])))).read_bytes()))
    return sorted(s["snapshot-id"] for s in meta.get("snapshots") or [])


def open_restore(rows, kind="restore"):
    """{product: reason} of each open hold of the kind: a hold row no release row of its held_at follows."""
    ended = {(p, k, h) for p, k, h, r, _ in rows if r is not None}
    return {p: why for p, k, h, r, why in rows if k == kind and r is None and (p, k, h) not in ended}


def mark(reason):
    """What a restore hold's reason says it left for rebuild (scripts/rebuild.py's AWAITING), or {}."""
    return json.loads(reason.rsplit(" k2.restore.rebuild=", 1)[1]) if " k2.restore.rebuild=" in (reason or "") else {}


def newest_manifest():
    runs = sorted(p for p in (BACKUP / "runs").iterdir() if p.is_dir() and not p.name.startswith(".")) if (BACKUP / "runs").is_dir() else []
    return json.loads((runs[-1] / "manifest.json").read_text()) if runs else None  # None before the first backup (claim 4)


def text(name):
    p = RP / name
    return p.read_text() if p.is_file() else ""


def claim(name, rid):
    s = {k: json.loads(text(f"restore-{k}.json") or "null")
         for k in ("built", "refused", "prepg", "postpg", "after", "again", "acfail", "acbuilt", "rebuilt", "cycle", "notwhole", "planted")}
    m = newest_manifest()
    dags = sorted(d["product"] for d in json.loads(Path(f"/work/releases/{rid}/compiled/airflow/dags.json").read_text())["dags"])
    out = text("drill.out")
    seed_rows = len(Path(f"/work/releases/{rid}/documents/contracts/governance/access-canary/seeds/event_offsets.csv").read_text().splitlines()) - 1
    if name == "chain":
        runs = ("cm-1", "ki-1", "sm-1", "kt-1", "ct-1", "ca-1")
        c = s["built"]["chain"]
        checks = [(all(text(f"{x}.build.rc").strip() == "0" for x in runs), f"builds: {[(x, text(f'{x}.build.rc').strip()) for x in runs]}"),
                  (c["canonical"] and c["candles"] == c["canonical"], f"canonical trades {c['canonical']}, ohlcv_1m trades {c['candles']}")]
        what = f"the Kafka chain built (kraken-instruments to candles): {c['canonical']} canonical trades, every one in ohlcv_1m"
    elif name == "catalog-error":
        err = text("pgdown.err")
        same = all((s["postpg"]["tables"][t] or {}).get("metadata") == (s["prepg"]["tables"][t] or {}).get("metadata") for t in s["prepg"]["tables"])
        checks = [(text("pgdown.rc").strip() == "1" and "cannot tell whether the catalog database is lost" in err, f"exit {text('pgdown.rc').strip()}: {err.strip()[-300:]}"),
                  ("replayed" not in text("pgdown.out") and same and s["postpg"]["rows"] == s["prepg"]["rows"], "the catalog was replaced or changed")]
        what = "Postgres down: the catalog's answer is an error, not a loss: the restore fails (exit 1), nothing dropped or replayed, every table as it was"
    elif name == "rebuild-order":
        first = text("rb-ct-first.err")
        left = LEFT
        b, rb_, cy = s["built"]["chain"], s["rebuilt"]["chain"], s["cycle"]["chain"]
        checks = [(text("rb-ct-first.rc").strip() == "2" and "make rebuild PRODUCT=market-capture.kraken-trades" in first,
                   f"canonical-trades before kraken-trades: exit {text('rb-ct-first.rc').strip()}: {first.strip()[-200:]}"),
                  (all(text(f"rb-{x}.rc").strip() == "0" for x in ("ac", "kt", "ct", "ca", "ce")), f"rebuilds: {[text(f'rb-{x}.rc').strip() for x in ('ac', 'kt', 'ct', 'ca', 'ce')]}"),
                  (not open_restore(s["rebuilt"]["holds"] or []), f"holds still open: {sorted(open_restore(s['rebuilt']['holds'] or []))}"),
                  (rb_ == b, f"after the rebuilds {rb_}, before the damage {b}"),
                  (cy["canonical"] == cy["candles"] == b["canonical"] + 1, f"one more trade, a scheduled cycle: {cy}")]
        what = (f"each left product rebuilt in the printed order ({', '.join(left)}), a downstream one first refused; every restore hold "
                f"ended by its passed rebuild; ohlcv_1m holds every trade ({rb_['candles']} of {rb_['canonical']}), and the next trade too")
    elif name == "not-whole":
        gold = "fx_reference.ecb_fx_rates__base.gold_eur_rates_daily"
        still = open_restore(s["notwhole"]["holds"] or [])
        checks = [(text("notwhole.rc").strip() == "0", f"exit {text('notwhole.rc').strip()}: {text('notwhole.err').strip()[-200:]}"),
                  (f"rebuild {gold}: its files are gone" in text("notwhole.out"), "the table missing a data file was not recreated"),
                  ("k2.restore.rebuild=" in still.get("fx-reference.ecb-fx-rates", ""), f"ECB not held for rebuild: {sorted(still)}")]
        what = f"{gold} missing one data file (its metadata and manifests there) is not whole: recreated, ECB held for its rebuild"
    elif name == "backup":
        verify = text("verify.out")
        checks = [("backup-verify: OK: 0 problem(s)" in verify, f"backup-verify: {verify.strip().splitlines()[-1:] or 'no output'}"),
                  (len(m["tables"]) >= 8 and m["dumps"].get("lakekeeper") and m.get("releases"), "the run lacks tables, the catalog dump or the releases tar")]
        what = f"{len(m['tables'])} restore tables, {len(m['rebuild'])} rebuild, {len(m['landings'])} landings, the catalog dump and the releases tar"
    elif name == "refused-run":
        older, partial = text("older.err"), text("partial.err")
        checks = [(text("older.rc").strip() == "2" and "older than the newest complete run" in older, f"an older run: exit {text('older.rc').strip()}: {older.strip()[-200:]}"),
                  (text("partial.rc").strip() == "2" and "is incomplete" in partial, f"an incomplete run: exit {text('partial.rc').strip()}: {partial.strip()[-200:]}"),
                  (s["built"]["holds"] == [], f"a hold was written: {s['built']['holds']}")]
        what = "a run older than the newest and an incomplete run are refused (exit 2) before anything is paused, held or written"
    elif name == "refused-unheld":
        err, gone = text("unheld.err"), json.loads(text("unheld-gone.json") or "{}")
        checks = [(text("unheld.rc").strip() == "2" and "not every product is held" in err, f"exit {text('unheld.rc').strip()}: {err.strip()[-200:]}"),
                  (gone.get("before") == gone.get("after") == 0, f"the wiped table's objects: {gone}")]
        what = "`lake --phase rest` with no product held is refused (exit 2) and puts nothing back"
    elif name == "refused-drill":
        no, stale, lacks, nopol, badkey = (text(f"{x}.err") for x in ("noconfirm", "stale", "lacks", "nopolicy", "badkey"))
        checks = [(text("noconfirm.rc").strip() == "2" and "the drill destroys" in no and f"CONFIRM={rid}" in no
                   and f"rebuild table(s) {CANARY}, k2.kraken_trades.bronze_trade (not in the run" in no and "k2.currency_master.bronze_currencies file product bronze" in no,
                   f"without CONFIRM: exit {text('noconfirm.rc').strip()}: {no.strip()[-300:]}"),
                  (text("stale.rc").strip() == "2" and "cannot put back" in stale and "governance.run_records.holds" in stale,
                   f"a commit after the run: exit {text('stale.rc').strip()}: {stale.strip()[-300:]}"),
                  (text("lacks.rc").strip() == "2" and ("does not hold what the live backup set names" in lacks or "is incomplete" in lacks)
                   and "k2.ecb_fx_rates.added_since" in lacks,
                   f"a release with a table the run lacks: exit {text('lacks.rc').strip()}: {lacks.strip()[-300:]}"),
                  (text("nopolicy.rc").strip() == "2" and f"the live release {rid} cannot be restored onto" in nopol and "restore MinIO user" in nopol,
                   f"a release with no restore user: exit {text('nopolicy.rc').strip()}: {nopol.strip()[-300:]}"),
                  (text("badkey.rc").strip() == "2" and "does not grant the restore key" in badkey and text("badkey.out").count("drill:") == 0,
                   f"a key MinIO does not hold: exit {text('badkey.rc').strip()}: {badkey.strip()[-300:]}"),
                  (s["refused"]["landings"] == s["built"]["landings"] and s["refused"]["rows"] == s["built"]["rows"]
                   and all((s["refused"]["tables"][t] or {}).get("metadata") == (s["built"]["tables"][t] or {}).get("metadata")
                           for t in s["built"]["tables"] if t != "governance.run_records.holds"), "the refused drill changed the lake")]
        what = ("the drill refuses (exit 2) before any pause, hold or damage, the lake as it was: without CONFIRM, saying what it "
                "destroys (the rebuild tables it names) and spares (a file product's bronze); on a run older than a commit since it; "
                "when the live release names a table the run lacks, or makes no restore user; with a restore key MinIO does not hold")
    elif name == "drill":
        rc = text("drill.rc").strip()
        took = [x for x in out.splitlines() if x.startswith(("restore: OK in", "drill:"))]
        keyed = [x for x in out.splitlines() if x.strip().startswith("key ") and "refused as existing (412)" in x]
        checks = [(rc == "0", f"restore.py drill exit {rc}: {text('drill.err').strip()[-300:]}"),
                  (len(keyed) == 3, f"the key proven with a 412 in each of its 3 scopes: {keyed}"),
                  ("catalog database: replayed from" in out, "the catalog database was not replayed from its dump")]
        what = ("the drill empties the catalog database and each restore table's, landing's and rebuildable rebuild table's "
                "location, and restores: " + " | ".join(took))
    elif name == "restored":
        bad, h = [], json.loads(text("history-after.json") or "{}")
        for t in m["tables"]:
            got = (s["after"]["tables"].get(t["table"]) or {})
            if t["table"] == "governance.run_records.holds":  # the restore's own holds commit to it after its register (claim 11)
                continue
            # the backup's metadata, or (claim 24) a later one of the backup's snapshot that lists fewer snapshots: its history cut
            cut = got.get("refs", {}).get("main") == t["snapshot_id"] and set(h.get(t["table"], {}).get("snapshots", [0])) < set(backup_snapshots(t))
            if got.get("metadata") != t["metadata_location"] and not cut:
                bad.append(f"{t['table']} at {got.get('metadata')}, the backup's {t['metadata_location']}")
        rows = {k: (s["built"]["rows"][k], s["after"]["rows"][k]) for k in ROWS}
        checks = [(not bad, "; ".join(bad[:3])),
                  (all(a == b and a for a, b in rows.values()), f"rows before and after: {rows}")]
        what = (f"every restore table back at the backup's snapshot, at the backup's metadata or one that only cut its history; "
                f"rows as before the damage: {rows}")
    elif name == "landings":
        checks = [(s["after"]["landings"] == s["built"]["landings"] and any(s["built"]["landings"].values()),
                   f"after {s['after']['landings']}, before {s['built']['landings']}")]
        what = f"every landing object back: {sum(len(v) for v in s['after']['landings'].values())} object(s)"
    elif name == "rebuilt":
        spared = "k2.currency_master.bronze_currencies"  # a file product's bronze: the drill leaves it
        gone = [t for t in m["rebuild"] if t.startswith(("k2.", "governance.")) and s["built"]["tables"].get(t) and t != spared]
        bad = [t for t in gone if f"rebuild {t}: its files are gone: dropped without purge, recreated empty" not in out
               or (s["after"]["tables"].get(t) or {}).get("columns") != s["built"]["tables"][t]["columns"]
               or (s["after"]["tables"].get(t) or {}).get("snapshots") != 0]
        kept = [t for t in m["rebuild"] if (t == spared or not t.startswith(("k2.", "governance."))) and s["built"]["tables"].get(t)]
        bad += [t for t in kept if f"rebuild {t}: whole: kept" not in out or s["after"]["tables"][t]["refs"] != s["built"]["tables"][t]["refs"]]
        checks = [(CANARY in gone and kept and not bad, f"wrong: {bad}; recreated {gone}; kept {kept}")]
        what = (f"rebuild tables whose files went recreated empty with their columns ({', '.join(gone)}); the whole ones kept with "
                f"their refs ({len(kept)}, {spared} among them)")
    elif name == "holds":
        left = LEFT
        still = open_restore(s["after"]["holds"] or [])
        held = [x.split()[1] for x in out.splitlines() if x.startswith("  held ")]
        order = [x.split("PRODUCT=")[1].split()[0] for x in out.splitlines() if x.startswith("restore: rebuild ")]
        checks = [(sorted(set(held)) == dags, f"held {sorted(set(held))}, products {dags}"),
                  (out.find("  held ") < out.find("table k2.") and "table k2." in out, "a k2 table came back before the holds"),
                  (sorted(still) == sorted(left) and all("k2.restore.rebuild=" in w for w in still.values()),
                   f"open after: {sorted(still)}, want {left} each with its rebuild mark"),
                  (order == left, f"the rebuild order printed: {order}")]
        what = (f"every product of dags.json ({len(dags)}) held (restore) before its tables came back; released after but the "
                f"{len(left)} left for rebuild (the recreated tables' products and all downstream), printed in order: {', '.join(left)}")
    elif name == "tags":
        d, rc = text("drift-runs.out"), text("drift-runs.rc").strip()
        compared = [x for x in d.splitlines() if x.startswith("SKIP tag")]
        # the one dbt output the drill recreated names itself twice until its rebuild (claims 21 to 23); nothing else differs
        awaited = [f"DRIFT view {CANARY_VIEW}: its base {CANARY} has no audited tag to read", f"DRIFT tag {CANARY}: no 'audited' tag"]
        lines = [x for x in d.splitlines() if x.startswith("DRIFT ")]
        checks = [(rc == "1" and sorted(lines) == sorted(awaited) and f": {len(awaited)} difference(s);" in d, f"catalog_drift.py --runs exit {rc}: {d.strip()[-400:]}"),
                  (not compared, f"tags not held to the run records: {compared[:2]}"),
                  ("the audited tags equal the run records" in out, "restore did not report the tags equal")]
        tagged = [t for t, v in s["after"]["tables"].items() if v and "audited" in v["refs"]]
        checks.append((tagged and all(s["after"]["tables"][t]["refs"] == s["built"]["tables"][t]["refs"] for t in tagged), f"tags {tagged}"))
        what = (f"catalog_drift.py --runs: each audited tag ({len(tagged)}) equal to its newest audited run record, as before the damage; "
                f"its one difference {CANARY}, recreated and awaiting its rebuild (its tag and its view's base)")
    elif name == "again":
        a = text("again.out")
        moved = [x for x in a.splitlines() if x.strip().startswith(("table", "landing", "rebuild")) and
                 not (" 0 file(s) put back" in x or " 0 object(s) put back" in x or "whole: kept" in x or ": absent: " in x)]
        moved += [x for x in a.splitlines() if x.strip().startswith(("table", "landing", "rebuild"))
                  and ("registered at" in x or "re-pointed" in x or "recreated" in x)]
        checks = [(text("again.rc").strip() == "0", f"exit {text('again.rc').strip()}: {text('again.err').strip()[-200:]}"),
                  (not moved, f"moved: {moved[:3]}"),
                  ({k: v for k, v in s["again"]["rows"].items()} == s["after"]["rows"], "rows changed"),
                  (sorted(open_restore(s["again"]["holds"] or [])) == sorted(open_restore(s["after"]["holds"] or [])),
                   "a second restore ended a hold the first left for rebuild"),
                  (f"  REBUILD DRIFT tag {CANARY}: no 'audited' tag" in a, f"{CANARY}'s drift lines not taken as awaiting its rebuild")]
        what = ("a second restore on the restored lake puts nothing back, registers, re-points and recreates nothing, "
                f"keeps every hold the first left for rebuild, and takes the drift lines of {CANARY}, which the first recreated, as awaiting it")
    elif name == "refused-lake":
        err = text("planted.err")
        checks = [(text("planted.rc").strip() == "2" and "not the ones the backup holds" in err, f"exit {text('planted.rc').strip()}: {err.strip()[-200:]}"),
                  (s["planted"]["holds"] == s["notwhole"]["holds"], "the refused restore wrote a hold")]
        what = "a restore onto a lake whose restore table is another table (dropped, a new one made at its name) is refused (exit 2) before any hold or write"
    elif name == "canary-lost":
        b, af = s["built"], s["after"]
        bt, at = b["tables"][CANARY] or {}, af["tables"][CANARY] or {}
        refs, held = bt.get("refs") or {}, open_restore(af["holds"] or [])
        checks = [(text("ac-1.build.rc").strip() == "0" and refs.get("audited") is not None and refs.get("audited") == refs.get("main")
                   and b["canary"]["rows"] == seed_rows,
                   f"before the backup: build exit {text('ac-1.build.rc').strip()}, refs {refs}, p.canary-full {b['canary']['read']}"),
                  (at.get("snapshots") == 0 and at.get("refs") == {} and at.get("columns") == bt.get("columns"), f"after the drill: {at}"),
                  (mark(held.get(AC)).get("recreated") == [CANARY], f"{AC}'s restore hold: {(held.get(AC) or 'none')[-300:]}"),
                  (af["canary"]["view"] is not None and not af["canary"]["rows"],
                   f"the restored view {'present' if af['canary']['view'] else 'missing'}, p.canary-full {af['canary']['read']}")]
        what = (f"{AC} built and audited before the backup ({seed_rows} rows to p.canary-full); after the drill its output {CANARY} has "
                "no snapshot and no tag, its columns kept, the product held for rebuild with that table in its hold's mark, and the "
                "restored reader view serves no row")
    elif name == "canary-fail":
        f, err = s["acfail"], text("rb-ac-fail.err")
        held, locks = open_restore(f["holds"] or []), open_restore(f["holds"] or [], "rebuild")
        tag = ((f["tables"][CANARY] or {}).get("refs") or {}).get("audited")
        failed = [x.split(" FAIL ")[1].split()[1] for x in err.splitlines() if " FAIL " in x and " of " in x]
        lost = [x for x in err.splitlines() if x.startswith(f"k2-dbt: reconcile {CANARY_BUILD}: its newest audited snapshot ")]
        checks = [(text("rb-ac-fail.rc").strip() == "1" and "k2-dbt build --full-refresh exited" in err, f"exit {text('rb-ac-fail.rc').strip()}: {err.strip()[-300:]}"),
                  (failed and all(x.startswith("k2_unique_key") for x in failed), f"failed nodes {failed}: not the canary's key test"),
                  (len(lost) == 1 and lost[0].endswith(f", view {CANARY_VIEW} dropped; this full refresh builds it again"), f"the lost-output line: {lost}"),
                  (s["after"]["canary"]["view"] is not None and f["canary"]["view"] is None, f"the reader view after the failed rebuild: {f['canary']['view']}"),
                  (tag is None and not f["canary"]["rows"], f"tag {tag}, p.canary-full {f['canary']['read']}"),
                  (mark(held.get(AC)).get("recreated") == [CANARY] and AC not in locks, f"restore hold {(held.get(AC) or 'none')[-200:]}; lock {locks.get(AC)}")]
        what = (f"make rebuild of {AC} on a release whose model writes row 1 twice: its key test fails, exit 1; the wrapper took the output "
                "as lost and dropped the restored reader view as the publisher (gone from the catalog: the DROP VIEW passed the release's "
                "rules on Trino) before the build, so no reader saw it; no tag, the restore hold kept with its mark, the lock released")
    elif name == "canary-rebuilt":
        out, err = text("rb-ac.out"), text("rb-ac.err")
        was = s["built"]["tables"][CANARY]["refs"]["audited"]
        line = f"k2-dbt: reconcile {CANARY_BUILD}: its newest audited snapshot {was} is gone and it has no tag; this full refresh builds it again"
        checks = [(text("rb-ac.rc").strip() == "0", f"exit {text('rb-ac.rc').strip()}: {err.strip()[-300:]}"),
                  (line in err.splitlines(), f"the lost-output line: {[x for x in err.splitlines() if 'reconcile' in x][:2]}"),
                  (f"rebuild: released the restore hold on {AC}" in out and AC not in open_restore(s["acbuilt"]["holds"] or []),
                   f"{AC}'s restore hold: {open_restore(s['acbuilt']['holds'] or []).get(AC, 'ended')[-200:]}")]
        what = (f"the next make rebuild of {AC} (the release's own model) accepts what the failed one left and passes: exit 0, the wrapper "
                f"logging its lost-output line (audited snapshot {was} gone, no tag, no view left to drop), the restore hold ended")
    elif name == "canary-served":
        a, d, rc = s["acbuilt"], text("drift-ac.out"), text("drift-ac.rc").strip()
        refs, view = (a["tables"][CANARY] or {}).get("refs") or {}, a["canary"]["view"] or {}
        run = next((x.split(" run ")[1].split()[0] for x in text("rb-ac.out").splitlines() if " locked (" in x), None)
        spec = cd.expected(Path(f"/work/releases/{rid}"))["views"][("governance", CANARY_VIEW.split(".")[1])][CANARY_VIEW.split(".")[2]]
        tag = refs.get("audited")
        want = cd.generated_sql(spec["view"], list(spec["view"].columns), tag) if tag else None
        checks = [(tag is not None and tag == refs.get("main") and a["canary"]["record"] == [run, tag],
                   f"refs {refs}; the newest audited run record {a['canary']['record']}, the rebuild's run {run}"),
                  (view.get("owner") == spec["view"].owner and view.get("dialects") == ["trino"] and len(view.get("sql") or []) == 1
                   and cd.tokens(view["sql"][0]) == cd.tokens(want or ""), f"the view {view}, the release's SQL {want!r}"),
                  (view.get("uuid") and view["uuid"] != (s["after"]["canary"]["view"] or {}).get("uuid"), "the view is the restored one, not publish's"),
                  (a["canary"]["rows"] == seed_rows, f"p.canary-full {a['canary']['read']}"),
                  (rc == "0" and "clean, the catalog equals the release" in d and not [x for x in d.splitlines() if x.startswith("SKIP tag")],
                   f"catalog_drift.py --runs exit {rc}: {d.strip()[-300:]}")]
        what = (f"after it {CANARY}'s audited tag is main and its newest audited run record (the rebuild's run); the reader view, made "
                f"again by publish, owned by {spec['view'].owner} with the release's generated SQL at that tag; p.canary-full reads its "
                f"{seed_rows} rows; catalog_drift.py --runs clean")
    elif name == "history":
        h, lines = json.loads(text("history-after.json")), [x for x in out.splitlines() if x.strip().startswith("table ")]
        before = {t["table"]: len(backup_snapshots(t)) for t in m["tables"]}
        removed = {x.split()[1].rstrip(":"): int(x.split("history: removed ")[1].split()[0]) for x in lines if "history: removed " in x}
        mains = {t["table"]: t["snapshot_id"] for t in m["tables"] if t["table"] != "governance.run_records.holds"}  # holds: claim 11
        landing = next(t for t in h if t.endswith(".kraken_trades.landing"))
        checks = [(all(v and not v["lost"] for v in h.values()), f"a snapshot without its manifest list: {[(t, v and v['lost'][:3]) for t, v in h.items() if not v or v['lost']]}"),
                  (all(h[t]["refs"].get("main") == sid for t, sid in mains.items()), "a restore table's main is not the backup's snapshot"),
                  (all(v["snapshots"] == v["file_snapshots"] for v in h.values()), "the catalog's snapshots are not its metadata file's"),
                  (max(before.values()) >= 3 and removed and all(removed.get(t, 0) == n - len(h[t]["snapshots"]) for t, n in before.items()
                                                                  if t != "governance.run_records.holds"),
                   f"snapshots in the backup's metadata {before}, removed {removed}"),
                  ([r for _, r in h[landing]["lineage"][:2]] == [False, True], f"{landing}'s main lineage {h[landing]['lineage'][:3]}")]
        what = (f"after the drill no snapshot of a restore table lacks its manifest list: the backup's metadata listed {sum(before.values())} "
                f"snapshot(s) of {len(before)} tables (at most {max(before.values())}), the restore removed those it does not hold "
                f"({sum(removed.values())}, from the catalog, which agrees with each metadata file); main the backup's; {landing} at its "
                "compaction with the connector commit it resumes from")
    elif name == "maintained":
        runs = ("m-ecb-1", "m-kt-1", "m-qr-1")
        checks = [(all(text(f"{x}.maintain.rc").strip() == "0" for x in runs),
                   "; ".join(f"{x} exit {text(f'{x}.maintain.rc').strip()}: {text(f'{x}.maintain.err').strip()[-200:]}" for x in runs)),
                  ("maintain: governance_build.run_records.run_record: " in text("m-qr-1.maintain.out"), "the run records were not in the pass")]
        what = ("maintain.py as the factory runs it exits 0 on the restored lake: ECB (a restored product), kraken-trades (its "
                "continuity check) and governance.quality-results (the run records' expiry and orphans)")
    elif name == "resumed":
        frames = sum(len(text(f).splitlines()) for f in ("frames.jsonl", "more.jsonl"))
        cont = [x for x in text("m-kt-1.maintain.out").splitlines() if "pass offset_continuity" in x]
        checks = [(len(cont) == 1 and f": {frames} rows over " in cont[0] and cont[0].endswith("each unbroken"), f"offset_continuity: {cont} want {frames} rows")]
        what = f"kraken-trades' load after the restore resumed where the restored landing left: {frames} frames, {frames} landing rows, each partition unbroken"
    elif name == "repaired":
        h = {k: json.loads(text(f"history-{k}.json") or "{}") for k in ("restored", "dangled", "probed", "dry", "repaired")}
        lost = {t: len(v["lost"]) for t, v in h["probed"].items() if v and v["lost"]}  # as the repair finds them, after the failed passes
        dry, wet = text("prune-dry.out"), text("prune.out")
        added = {t: sorted(set(h["repaired"][t]["objects"]) - set(h["dry"][t]["objects"])) for t in h["dry"]}
        checks = [(len(lost) >= 3 and all(not v["lost"] for v in h["restored"].values()) and
                   all(v and v["lost"] for t, v in h["dangled"].items() if t in lost), f"dangled {lost}"),
                  (all(text(f"{x}.maintain.rc").strip() == "1" and "NoSuchKey" in text(f"{x}.maintain.err") for x in ("m-kt-2", "m-qr-2")),
                   f"maintain on the dangled lake: {[(x, text(f'{x}.maintain.rc').strip()) for x in ('m-kt-2', 'm-qr-2')]}"),
                  (text("prune-dry.rc").strip() == "0" and "restore-prune: a dry run, nothing changed" in dry
                   and all(f"table {t}: history: would remove {n} of" in dry for t, n in lost.items())
                   and all(h["dry"][t]["metadata"] == h["probed"][t]["metadata"] for t in h["probed"]),
                   f"the dry run: exit {text('prune-dry.rc').strip()}: {dry.strip()[-300:]}"),
                  (text("prune.rc").strip() == "0" and "restore-prune: done" in wet and all(f"table {t}: history: removed {n} of" in wet for t, n in lost.items()),
                   f"the repair: exit {text('prune.rc').strip()}: {wet.strip()[-300:]}"),
                  (all(not v["lost"] and v["snapshots"] == v["file_snapshots"] and v["refs"] == h["dry"][t]["refs"] for t, v in h["repaired"].items()),
                   "after the repair a snapshot without its manifest list, or a ref moved"),
                  (all(set(h["dry"][t]["objects"]) <= set(h["repaired"][t]["objects"]) and all(u.endswith(".metadata.json") for u in a)
                       for t, a in added.items()), f"objects deleted or other than metadata files added: {[(t, a[:2]) for t, a in added.items() if a]}"),
                  (all(text(f"{x}.maintain.rc").strip() == "0" for x in ("m-kt-3", "m-qr-3", "m-ecb-3")),
                   f"maintain after: {[(x, text(f'{x}.maintain.rc').strip(), text(f'{x}.maintain.err').strip()[-150:]) for x in ('m-kt-3', 'm-qr-3', 'm-ecb-3')]}")]
        what = (f"a lake left as the old restore left it (the manifest lists of {sum(lost.values())} snapshot(s) no ref names deleted, "
                f"{len(lost)} tables): maintain fails on it (NoSuchKey); make restore-prune's dry run names each count and changes "
                "nothing; CONFIRM repairs it from the metadata alone (no object deleted, only metadata files added; refs unmoved); "
                "maintain exits 0 after")
        if (x := text("expiry.out").strip()):
            print(f"INFO expiry two hours on, each run-records table with snapshots lost: {x.splitlines()[-1][:600]}")
    else:
        raise SystemExit(f"no claim {name}")
    failed = [why for ok, why in checks if not ok]
    print(f"{'FAIL' if failed else 'PASS'} {name}: {what}" + (f": {'; '.join(failed)}" if failed else ""))
    return 1 if failed else 0


if cmd == "touch-holds":  # a commit to a restore table since the run: an operator hold and its release, as svc.operator
    row = "'reference-data.calendars', 'operator', 'restore-path: a commit since the run', 'restore-path', TIMESTAMP '2026-11-28 00:00:00 UTC'"
    for sql in (f"INSERT INTO governance_build.run_records.holds VALUES ({row}, NULL, NULL)",
                f"INSERT INTO governance_build.run_records.holds VALUES ({row}, current_timestamp(6), 'restore-path')"):
        a = trino.run("svc.operator", sql)
        assert not a.error, a.says()
    print("touched the holds: a hold and its release")
elif cmd == "touch-runs":  # history on the run record, one snapshot per row, as every run writes it (k2runs.record)
    for i in range(int(args[0])):
        a = trino.run("svc.runs", "INSERT INTO governance_build.run_records.run_record (run_id, product_id, release_id, task, event, "
                      f"recorded_at) VALUES ('quality_results/rp-{i}', 'governance.quality-results', 'restore-path', 'record', 'passed', "
                      "current_timestamp)")
        assert not a.error, a.says()
    print(f"touched the run record: {args[0]} row(s)")
elif cmd == "state":
    (RP / f"restore-{args[1]}.json").write_text(json.dumps(state(args[0]), indent=1, default=str))
elif cmd == "plant":
    import restore
    lake, table = restore.Lake(LK), args[1]
    meta = lake.load(table)["metadata"]
    lake.drop(table)
    lake.create(table, meta)
    print(f"planted {table}: a new table at {lake.load(table)['metadata']['location']}, the old at {meta['location']}")
elif cmd == "data-file":
    import backup_lake as bl
    meta = load(args[0])["metadata"]
    _, files = bl.snapshot_files(meta, "main", bl.get)
    print(next(u for u, _ in files if "/data/" in u).removeprefix("s3://"))
elif cmd == "where":
    loc = urllib.parse.urlsplit(load(args[0])["metadata"]["location"])
    print(f"{loc.netloc}/{loc.path.strip('/')}/")
elif cmd == "history":
    (RP / f"history-{args[1]}.json").write_text(json.dumps(history(args[0]), indent=1))
elif cmd == "dangle":  # what the restore before 2026-11-29 left: the manifest lists of the snapshots it did not put back
    for t in args[1:] or restore_tables(args[0]):
        meta = load(t)["metadata"]
        named = {r["snapshot-id"] for r in (meta.get("refs") or {}).values()}
        for snap in meta.get("snapshots") or []:
            if snap["snapshot-id"] not in named:
                print(snap["manifest-list"].removeprefix("s3://"))
elif cmd == "claim":
    sys.exit(claim(args[0], args[1]))
