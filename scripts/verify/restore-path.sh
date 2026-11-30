#!/usr/bin/env bash
# W0-10 and W1-16 (phase 004): the restore drill on ONE throwaway lake (prefix restore-path), the
# lake a deploy of <release> leaves, filled by the run path's own steps, backed up by the backup's own
# code, emptied and restored by scripts/restore.py as `make restore-drill` runs it. The restore's
# in-network half runs in the tools image built from this tree (the image a release pins), with the
# restore key; the throwaway publishes no Trino port, so its holds go in-network too
# (--holds-in-network), as svc.operator. No Airflow here (--no-airflow): the pause, the drain and the
# selective unpause are tests/test_restore.py's, against a recording fake.
#
#   bash scripts/verify/restore-path.sh <release dir>     # KEEP=1 keeps the scratch directory
#
# Claims, one PASS or FAIL line each, then `<n> PASS, <m> FAIL`; a FAIL stops the run:
#   1 to 3 run-path.sh's claims 1 to 3: calendars built; ECB's good fixture loaded, audited, published; ECB built
#   4 the Kafka chain as run-path.sh builds it (a Redpanda joins, K2_THROWAWAY_REDPANDA=1): currency-master, kraken-instruments,
#     security-master, kraken-trades on the synthetic frames, canonical-trades, candles; every trade in ohlcv_1m. Then the
#     access canary, whose own dbt output is a rebuild table of warehouse governance (claims 20 to 23)
#   5 the backup: scripts/backup-lake.sh --dump of the catalog database, then scripts/backup_lake.py copy
#     in the tools image with the backup key, twice (two runs); backup_lake.py verify OK on the newest
#   6 refused (exit 2) before anything is paused, held or written: a run older than the newest, and a
#     copy of the backup whose newest run lacks one file
#   7 (R1) the drill refused (exit 2) before any pause, hold or damage, the lake as it was: without CONFIRM
#     (its statement names what it destroys and what it spares); after a commit since the run (an operator
#     hold and its release); with a live release whose backup set names a table the run lacks; (E2) with
#     a live release whose lake-init makes no restore user; (E1) with a restore key MinIO does not hold.
#     Then a third backup run, the one the drill restores
#   8 one restore table's files wiped: `restore.py lake --phase rest` with no product held is refused
#     (exit 2) and puts nothing back
#   9 (R2) Postgres stopped: the catalog's answer is an error, not a loss: `restore.py run` fails (exit 1)
#     and drops, replays and changes nothing
#  10 the drill (CONFIRM=<release id> restore.py drill): the catalog database emptied, every object at
#     each restore table's location, each landing and each rebuildable rebuild table of warehouses k2
#     and governance deleted with the root pair; then the restore, the catalog database replayed from
#     its dump; exit 0 and its times; (E1) before it, the key proven in each scope it writes, every put
#     refused as existing (412): nothing written
#  11 every restore table back at the backup's snapshot (its metadata the backup's, or one that only cut its history:
#     claim 24), its rows as before the damage
#  12 every landing object back, key for key and size for size
#  13 kraken-trades' bronze and the canary's output recreated empty with their columns; the whole rebuild tables
#     kept, refs and all, currency-master's bronze (a file product's, which the drill spares) among them
#  14 (R3) every product held (restore) before any k2 table came back; released after but the canary, kraken-trades
#     and everything downstream of it (to candles-eur), held with make rebuild's mark, the rebuild order printed
#  15 catalog_drift.py --runs: each audited tag equal to its newest audited run record; its only differences the
#     canary output's two lines (no tag, its view's base untagged), awaiting its rebuild
#  16 a second restore on the restored lake puts nothing back, moves nothing, ends no hold left for rebuild,
#     and takes the canary output's drift lines as awaiting that rebuild
#  17 (R3) make rebuild (scripts/rebuild.py's rebuild(), scripts/lib/restore_path_rebuild.py's stand-ins for
#     Airflow and the scheduler's one-shot) refuses canonical-trades before kraken-trades, then rebuilds the
#     five in the printed order (the canary after claim 21's failure), each ending its restore hold; ohlcv_1m
#     holds every trade, as before the damage, and a scheduled cycle after takes one more trade, none skipped
#  18 (R6) ECB's gold missing one data file is not whole: a restore recreates it and holds ECB for rebuild
#  19 a restore table replaced by another table of its name: the restore is refused (exit 2), no hold written
#  20 (E4) the canary built and audited before the backup; after the drill its output has no snapshot and no tag,
#     its product held for rebuild with that table in the hold's mark, the restored reader view serving no row
#  21 make rebuild of the canary on a release of this tree whose model writes a seed row twice (the plant of
#     dbt-failing-test.sh): its key test fails, exit 1; the wrapper's lost-output line, and the restored view
#     dropped by the publisher through Trino under the release's rules (gone from the catalog) before the
#     build; no tag, the restore hold kept, the lock released
#  22 the next make rebuild of the canary (this release) accepts that state: exit 0, its lost-output line, the
#     restore hold ended
#  23 after it the canary's audited tag is main and its newest audited run record, the rebuild's run; the reader
#     view made again by publish, the release's generated SQL; p.canary-full reads the seed's rows;
#     catalog_drift.py --runs clean
#  24 (history, 2026-11-29) after the drill no snapshot of any restore table lacks its manifest list: the backup's
#     metadata listed every snapshot the table had (at least one table three or more), the run holds its ref's
#     files alone, and the restore removed the rest from the catalog (each table's snapshots its metadata
#     file's), main the backup's; kraken-trades' landing, compacted before the run so its head is no resume
#     point, restored with the connector commit the next load resumes from (backup_lake.resume_chain)
#  25 maintain.py as the factory runs it exits 0 on the restored lake: ECB (a restored product), kraken-trades and
#     governance.quality-results (the run records' tables, hourly since ccfd710)
#  26 kraken-trades' load after the restore resumed without a hole: the landing holds each frame once, every
#     partition unbroken (its maintain's offset_continuity)
#  27 a lake left as the old restore left it (the manifest lists of the snapshots no ref names deleted, as the
#     live drill of 2026-11-28 left 4106): maintain fails on it (NoSuchKey); `restore.py prune` (make
#     restore-prune) without CONFIRM names each table's count and changes nothing; with CONFIRM it removes
#     them from the metadata (no object deleted, refs unmoved), and maintain exits 0 after. An INFO line: the
#     expiry two hours on, per run-records table with snapshots lost, its outcome (holds against run_record)
#
# One container job (run-path-lib.sh's guards); a killed run leaves the lake to
# `bash scripts/lib/throwaway-lake.sh down restore-path`, the images to `docker rmi dbt-runner:restore-path tools:restore-path`.
# Claims 20 to 27 are evaluated last, so claims 1 to 19 keep the numbers the audits cite; their steps run in place.
set -uo pipefail
# shellcheck source=scripts/lib/run-path-lib.sh
. "$(dirname "$0")/../lib/run-path-lib.sh"
rp_start restore-path "${1:-}" 27
TOOLS=tools:restore-path
trap 'rp_cleanup; docker rmi -f "$TOOLS" >/dev/null 2>&1' EXIT
AC=governance.access-canary QR=governance.quality-results
# claim 21's release: this tree with the canary writing seed row 1 twice, so its k2_unique_key data test fails
# on the built table (the plant of scripts/chaos/dbt-failing-test.sh and kafka-path.sh d3)
rp_fail_release "$(cat <<'PY'
import sys
from pathlib import Path
p = Path(sys.argv[1]) / "contracts/governance/access-canary/models/events.sql"
sql = p.read_text()
tail = "\nfrom {{ ref('access_canary__event_offsets') }}\n"
assert sql.endswith(tail) and sql.count(tail) == 1, "the canary model no longer ends 'from <its seed>': move the plant"
p.write_text(sql.removesuffix(tail) + "\nfrom (select * from {{ ref('access_canary__event_offsets') }} union all select * from "
             "{{ ref('access_canary__event_offsets') }} where cast(id as bigint) = 1) as offsets\n")
PY
)"
rp_image
docker build -q -f docker/tools/Dockerfile -t "$TOOLS" . > "$W/tools-build.log" 2>&1 || { tail -20 "$W/tools-build.log" >&2; die "the tools image did not build"; }
export K2_THROWAWAY_REDPANDA=1
rp_lake  # exports the lake's root pair and every engine's pair, the restore key's included (s3.env)
rp_chain_files
# svc.operator's statements for make rebuild's holds, in-network (scripts/lib/restore_path_rebuild.py)
docker run -d --name "$P-sql" --label "k2.throwaway=$P" --network "$NET" --user "$(id -u):$(id -g)" --memory 256m \
  -v "$S/principals/svc.operator.password:/run/k2-secrets/operator.password:ro" -v "$S/tls/ca.pem:/run/k2-secrets/tls/ca.pem:ro" \
  "$TOOLS" sleep infinity > /dev/null || die "the holds helper did not start"
MINIO=$(grep -oE 'image: *ghcr.io/rjdscott/minio@sha256:[^ ]*' docker-compose.yml | head -1 | sed 's/image: *//')
B=$STATE/backup
mkdir -p "$B/catalog" "$B/runs"
rpy() { bash "$L" py "$P" scripts/lib/restore_path_probe.py "$@"; }
ran() {  # ran <label> <command...>: its stdout, stderr and exit to $RP/<label>.{out,err,rc}
  local label=$1; shift
  "$@" > "$RP/$label.out" 2> "$RP/$label.err"; echo $? > "$RP/$label.rc"
  echo "$P: $label exit $(cat "$RP/$label.rc")"
}
restore() {  # restore.py <run|drill> on this lake, as make restore runs it on the stack
  python3 scripts/restore.py "$@" --releases "$STATE/releases" --backup "$BK" --secrets "$S" --network "$NET" \
    --tools-image "$TOOLS" --minio-image "$MINIO" --postgres "$P-postgres" --lakekeeper "$P-lakekeeper" --no-airflow --holds-in-network \
    --dbt-image "$IMAGE"  # the image this lake's builds run: the scratch release pins a placeholder
}
backup() {  # backup <stamp>: the backup's two halves, as scripts/backup-lake.sh runs them
  bash scripts/backup-lake.sh --dump "$P-postgres" lakekeeper "$B/catalog/$1.sql.gz" > /dev/null || die "the catalog dump $1 failed"
  docker run --rm --network "$NET" --user "$(id -u):$(id -g)" --cpus 1 --memory 512m --read-only \
    --tmpfs /tmp:rw,noexec,nosuid,size=64m --cap-drop ALL --security-opt no-new-privileges:true \
    -e K2_BACKUP_S3_ACCESS_KEY -e K2_BACKUP_S3_SECRET_KEY -v "$STATE/releases:/k2/releases:ro" \
    -v "$REPO/scripts:/opt/k2/scripts:ro" -v "$B:/backup" "$TOOLS" /opt/k2/venv/bin/python /opt/k2/scripts/backup_lake.py \
    copy --release "/k2/releases/$ID" --dir /backup --run "$1" --dump "lakekeeper=catalog/$1.sql.gz" > "$RP/backup-$1.out" 2>&1 \
    || die "the copy $1 failed: $(tail -3 "$RP/backup-$1.out")"
  echo "$P: backup $1: $(tail -1 "$RP/backup-$1.out")"
}
nobjects() {  # run-path-lib.sh has objects(): never shadow it
   docker exec "$P-minio" mc ls -r --json "local/$1" 2>/dev/null | grep -c '"type":"file"'; }
pclaim() { local out; out=$(rpy claim "$1" "$ID" 2>&1); claimed "$1" "$out" $?; }

rp_calendars  # 1
rp_good       # 2
rp_build      # 3
build "$ID" reference-data.currency-master cm-1  # security-master's required input, its bronze empty here
listing ki-1 listing-1.json; build "$ID" "$KI" ki-1; build "$ID" "$SM" sm-1
kseed "$RP/frames.jsonl"; trades kt-1; build "$ID" "$CT" ct-1; build "$ID" "$CA" ca-1
build "$ID" "$AC" ac-1  # its output is a rebuild table in warehouse governance: the drill destroys it (claims 13, 20)
rpy state "$ID" built
pclaim chain   # 4

T1=$(date -u +%Y%m%dT%H%M%SZ); backup "$T1"; sleep 1
T2=$(date -u +%Y%m%dT%H%M%SZ); backup "$T2"
python3 scripts/backup_lake.py verify --dir "$B" --backup-set "$STATE/releases/$ID/compiled/lake/backup-set.json" > "$RP/verify.out" 2>&1
pclaim backup  # 5

BK=$B; ran older restore run --run "$T1"
BK=$W/backup-partial; cp -al "$B" "$BK"
victim=$(find "$BK/runs/$T2/objects/k2-lake" -type f | head -1); rm -f "$victim"
ran partial restore run; BK=$B
pclaim refused-run  # 6

BK=$B CONFIRM= ran noconfirm restore drill
rpy touch-holds
BK=$B CONFIRM=$ID ran stale restore drill
EXTRA=$W/releases-extra; cp -a "$STATE/releases" "$EXTRA"; chmod -R u+w "$EXTRA"
python3 - "$EXTRA/$ID/compiled/lake/backup-set.json" <<'PY2' || die "the extra table could not be planted"
import json, sys
s = json.load(open(sys.argv[1]))
s["entries"].append({"kind": "table", "mode": "restore", "ref": "main", "table": "k2.ecb_fx_rates.added_since"})
json.dump(s, open(sys.argv[1], "w"))
PY2
BK=$B CONFIRM=$ID ran lacks python3 scripts/restore.py drill --releases "$EXTRA" --backup "$B" --secrets "$S" --network "$NET" \
  --tools-image "$TOOLS" --minio-image "$MINIO" --postgres "$P-postgres" --lakekeeper "$P-lakekeeper" --no-airflow --holds-in-network
NOPOL=$W/releases-nopolicy; cp -a "$STATE/releases" "$NOPOL"; chmod -R u+w "$NOPOL"
rm "$NOPOL/$ID/platform/docker/lake/minio/policies/restore.json"  # a release from before the restore key
BK=$B CONFIRM=$ID ran nopolicy python3 scripts/restore.py drill --releases "$NOPOL" --backup "$B" --secrets "$S" --network "$NET" \
  --tools-image "$TOOLS" --minio-image "$MINIO" --postgres "$P-postgres" --lakekeeper "$P-lakekeeper" --no-airflow --holds-in-network
BK=$B CONFIRM=$ID K2_RESTORE_S3_SECRET_KEY=not-the-secret-minio-holds ran badkey restore drill  # make engine-keys ran, lake-init did not
rpy state "$ID" refused
pclaim refused-drill  # 7
# claim 24: kraken-trades' landing compacted, as maintain --compact commits (rewrite_data_files, k2.job maintenance, no
# k2.kafka-offsets), every file rewritten so a small landing commits one: its head is no resume point
docker exec -i -w "/k2/releases/$ID/platform/docker/lake" "$SPARK" python3 - > "$RP/compact.out" 2> "$RP/compact.err" <<'PY3' \
  || die "the landing's compaction failed: $(tail -3 "$RP/compact.err")"
import json
import maintain as M
from spark_conf import lake_session
spark = lake_session("restore-path-compact", key=M.PASS_KEYS["compact"], catalogs=["lake"])
jvm, js = spark._jvm, spark._jsparkSession
table = jvm.org.apache.iceberg.spark.Spark3Util.loadIcebergTable(js, "lake.kraken_trades.landing")
r = (jvm.org.apache.iceberg.spark.actions.SparkActions.get(js).rewriteDataFiles(table).option("rewrite-all", "true")
     .snapshotProperty(M.O.JOB, M.JOB_COMPACTION).execute())
print(json.dumps({"rewritten": r.rewrittenDataFilesCount(), "added": r.addedDataFilesCount()}))
spark.stop()
PY3
echo "$P: the landing compacted: $(tail -1 "$RP/compact.out")"
sleep 1; T3=$(date -u +%Y%m%dT%H%M%SZ); backup "$T3"  # after the touch: the run the drill restores

where=$(rpy where k2.ecb_fx_rates.audit_checks)
docker exec "$P-minio" mc rm -r --force "local/$where" > /dev/null
before=$(nobjects "$where")
ran unheld docker run --rm --network "$NET" --user "$(id -u):$(id -g)" -e K2_RESTORE_S3_ACCESS_KEY -e K2_RESTORE_S3_SECRET_KEY \
  -e K2_TRINO_HOST=trino -e K2_TRINO_INTERNAL_PORT=8443 -v "$STATE/releases:/k2/releases:ro" -v "$REPO/scripts:/opt/k2/scripts:ro" \
  -v "$B:/backup:ro" -v "$S/principals/svc.runs.password:/run/k2-secrets/runs.password:ro" -v "$S/tls/ca.pem:/run/k2-secrets/tls/ca.pem:ro" \
  "$TOOLS" /opt/k2/venv/bin/python /opt/k2/scripts/restore.py lake --phase rest --release "/k2/releases/$ID" --run-dir "/backup/runs/$T3"
echo "{\"before\": $before, \"after\": $(nobjects "$where")}" > "$RP/unheld-gone.json"
pclaim refused-unheld  # 8

rpy state "$ID" prepg
docker stop "$P-postgres" > /dev/null
BK=$B ran pgdown restore run
docker start "$P-postgres" > /dev/null
for _ in $(seq 60); do docker exec "$P-postgres" pg_isready -U lk -d lakekeeper >/dev/null 2>&1 && break; sleep 1; done
docker restart "$P-lakekeeper" > /dev/null  # its pool held connections to the stopped Postgres
for _ in $(seq 60); do docker exec "$P-lakekeeper" /home/nonroot/lakekeeper healthcheck >/dev/null 2>&1 && break; sleep 1; done
rpy state "$ID" postpg
pclaim catalog-error  # 9

BK=$B CONFIRM=$ID ran drill restore drill
cat "$RP/drill.out"
rpy state "$ID" after
rpy history "$ID" after  # claims 11 and 24
pclaim drill     # 10
pclaim restored  # 11
pclaim landings  # 12
pclaim rebuilt   # 13
pclaim holds     # 14
drift() {  # drift <label>: catalog_drift.py --runs on the live release, as svc.runs, in-network
  ran "$1" docker run --rm --network "$NET" --user "$(id -u):$(id -g)" -e K2_TRINO_HOST=trino -e K2_TRINO_INTERNAL_PORT=8443 \
    -v "$STATE/releases:/k2/releases:ro" -v "$REPO/scripts:/opt/k2/scripts:ro" \
    -v "$S/principals/svc.runs.password:/run/k2-secrets/runs.password:ro" -v "$S/tls/ca.pem:/run/k2-secrets/tls/ca.pem:ro" \
    "$TOOLS" /opt/k2/venv/bin/python /opt/k2/scripts/verify/catalog_drift.py --release "/k2/releases/$ID" --runs
}
drift drift-runs
pclaim tags      # 15

BK=$B ran again restore run
rpy state "$ID" again
pclaim again     # 16

rebuildx() {  # rebuildx <label> <product> [release id, default the live one]
  P=$P NET=$NET STATE=$STATE IMAGE=$IMAGE ID=${3:-$ID} ran "$1" python3 scripts/lib/restore_path_rebuild.py "$2"; }
rebuildx rb-ct-first "$CT"
rebuildx rb-ac-fail "$AC" "$IDF"; rpy state "$ID" acfail  # claim 21: its key test fails
rebuildx rb-ac "$AC"; rpy state "$ID" acbuilt; drift drift-ac  # claims 22 and 23
rebuildx rb-kt "$KT"; rebuildx rb-ct "$CT"; rebuildx rb-ca "$CA"; rebuildx rb-ce "$CE"
rpy state "$ID" rebuilt
kseed "$RP/more.jsonl"; trades kt-2; build "$ID" "$CT" ct-2; build "$ID" "$CA" ca-2
rpy state "$ID" cycle
pclaim rebuild-order  # 17

# claims 25 and 26: maintain on the restored lake, after the cycle above
TP=$ECB task "$ID" m-ecb-1 maintain; TP=$KT task "$ID" m-kt-1 maintain; TP=$QR task "$ID" m-qr-1 maintain
# claim 27: the lake as the restore before 2026-11-29 left it, then make restore-prune
rpy history "$ID" restored
rpy dangle "$ID" > "$RP/dangle.txt" || die "the dangle list failed"
while read -r key; do docker exec "$P-minio" mc rm --force "local/$key" > /dev/null || die "could not delete $key"; done < "$RP/dangle.txt"
echo "$P: $(wc -l < "$RP/dangle.txt") manifest list(s) deleted"
rpy history "$ID" dangled
TP=$KT task "$ID" m-kt-2 maintain; TP=$QR task "$ID" m-qr-2 maintain  # the defect: each fails
rpy history "$ID" probed
BK=$B ran prune-dry restore prune
rpy history "$ID" dry
BK=$B CONFIRM=$ID ran prune restore prune
cat "$RP/prune.out"
rpy history "$ID" repaired
TP=$KT task "$ID" m-kt-3 maintain; TP=$QR task "$ID" m-qr-3 maintain; TP=$ECB task "$ID" m-ecb-3 maintain
# claim 27's INFO line: the run records given history again (the repair left each its head alone), that history lost,
# then the expiry two hours on, each table alone: its exit and its snapshots before and after (Iceberg's expiry commits
# before it reads any manifest list: does one that fails on them still cut?)
rpy touch-holds > /dev/null || die "the holds were not touched"
rpy touch-runs 3 > /dev/null || die "the run record was not touched"
rpy dangle "$ID" governance.run_records.holds governance.run_records.run_record > "$RP/dangle-runs.txt" || die "the dangle list failed"
while read -r key; do docker exec "$P-minio" mc rm --force "local/$key" > /dev/null || die "could not delete $key"; done < "$RP/dangle-runs.txt"
docker exec -i -w "/k2/releases/$ID/platform/docker/lake" "$SPARK" python3 - "$ID" > "$RP/expiry.out" 2> "$RP/expiry.err" <<'PY4'
import json
import sys
from datetime import timedelta

import connector as C
import maintain as M
from spark_conf import lake_session
p = json.load(open(f"/k2/releases/{sys.argv[1]}/compiled/products/governance.quality-results/pipeline.json"))
spark = lake_session("restore-path-expiry", key=M.PASS_KEYS["maintain"], catalogs=["governance_build"])
lake, at, out = M.MaintainLake(spark), C.now() + timedelta(hours=2), {}
for t in p["maintain"]["platform"]:
    before, error = lake.snapshot_count(t), None
    try:
        lake.run(M.statement(t, (at - M.IN_FLIGHT).strftime("%Y-%m-%d %H:%M:%S"), 1))
    except Exception as e:  # noqa: BLE001 - the outcome is the datum
        error = ("NoSuchKey " if "NoSuchKey" in str(e) else "") + f"{type(e).__name__}: {str(e).splitlines()[0][:160]}"
    out[t.rsplit(".", 1)[1]] = {"before": before, "after": lake.snapshot_count(t), "error": error}
spark.stop()
print(json.dumps(out))
PY4
echo "$P: the expiry two hours on: $(tail -1 "$RP/expiry.out")"

gone=$(rpy data-file fx_reference.ecb_fx_rates__base.gold_eur_rates_daily)
docker exec "$P-minio" mc rm --force "local/$gone" > /dev/null
BK=$B ran notwhole restore run
rpy state "$ID" notwhole
pclaim not-whole  # 18

rpy plant "$ID" k2.ecb_fx_rates.audit_checks
BK=$B ran planted restore run
rpy state "$ID" planted
pclaim refused-lake  # 19
pclaim canary-lost     # 20
pclaim canary-fail     # 21
pclaim canary-rebuilt  # 22
pclaim canary-served   # 23
pclaim history         # 24
pclaim maintained      # 25
pclaim resumed         # 26
pclaim repaired        # 27
finish
