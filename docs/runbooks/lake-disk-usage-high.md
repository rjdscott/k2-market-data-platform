# Runbook: Host disk above 80 %: the lake is filling it (archived)

This runbook answered the two lake disk alerts, read from the v3 lake's metrics exporter, with a
capacity decision rather than a deletion. It was archived on 2026-11-26 with the v3 lake ingest
pipeline it operated, and is kept unchanged at
[`legacy/v3-lake-ingest/docs/runbooks/lake-disk-usage-high.md`](../../legacy/v3-lake-ingest/docs/runbooks/lake-disk-usage-high.md);
its alerts were removed and its commands read tables, DAGs and scripts that no longer exist, so do
not follow it against this stack. No lake disk alert replaced them: phase
004 ([ADR-056](../adr/ADR-056-unified-data-product-platform.md)) brought per-product run alerts
(`ProductRunFailed_<dag>`, `ProductStale_<dag>`, `ProductRunSlow_<dag>`, [observability.md](../operations/observability.md)),
none of which reads a disk. Today `DockerDiskUsageHigh` and `DockerDiskUsageCritical` watch the disk the volumes share, MinIO's
included ([docker-desktop-disk.md](./docker-desktop-disk.md) section 2), and `df -h /` on the host
is the check for a bloated Docker disk image (the same runbook, section 1).
