# Benchmarks

Dated snapshots of what the stack actually measured: throughput, latency
percentiles, resource use against the compose limits, storage growth, offload
lag, query timings, MTTR.

**Every number published anywhere in this repo (README, architecture docs, ADR
Outcome sections) must be traceable to a row in the dated file here that it cites,
and every row carries the exact command that produced it.** A number without a command is
a claim, and claims get audited out.

One file per measurement session, `YYYY-MM-DD.md`.

## Conventions

- Header records the commit, the stack uptime at measurement, the window, and
  the host. A cold-stack measurement is worthless; 24 h burn-in is the bar for
  anything quoted in the README.
- Percentiles always carry their sample size `n` and their window.
- Latency figures state plainly what they include — exchange-timestamp-based
  numbers include internet transit and exchange clock skew. This is not a
  trading-path latency measurement, and the file says so.
- A measurement that couldn't be taken reads "not measured". Numbers are never
  carried forward from an older file.
- Nothing is rounded to a nicer number. 15.1 CPU is not "about 15".
- **Snapshots are immutable.** A new measurement is a new dated file. If a
  published figure moved by more than ~10%, the new file's summary says so.
- Use the `/benchmark-report` skill; it has the commands.

## Index

| Date | Commit | Highlights |
|------|--------|------------|
| [2026-02-19](./2026-02-19-v2-baseline.md) | `c3fd668` | p99 170–197 ms exchange→Silver (n=12–13, **cold start**) · 6/6 failure modes, worst MTTR 32 s · 15.1 CPU / 21.875 GB declared · 236 K rows/s offload. Retro-compiled 2026-08-26 |
| [2026-08-27](./2026-08-27.md) | `8ee3289` | First v3 numbers, a 6 h 30 min capture window, short of the 24 h bar · exchange→receive p99 from the capture histogram 206.8 ms Binance, 459.1 ms Kraken, 438.7 ms Coinbase book snapshots (its trade p99 reads the venue's subscribe-time snapshot) · four lake faults recovered in 37 to 42 s · host disk runway ≈ 60 days. The header names `d5f5d52`, a branch commit not reachable from `main`; `8ee3289` is the merge on `main` that carries the file (#96) |
| [2026-11-26](./2026-11-26-product-run-cost.md) | `64a07c2` | one product run 6.51 s of Spark, median of n = 5 (max 6.60 s, the p90 at n = 5) · dbt build 3.50 s median, n = 6 · per-product Spark sessions stay · delete-file bound 288 per five-minute silver table between daily compactions |
| [2026-11-27](./2026-11-27-ecb-fx-run-times.md) | `167b93a` | ECB FX DAG run on an unchanged file 31.2 / 32.63 / 34.8 s min / mean / max, n = 20 · one run with a new file end to end 121.7 s, n = 1 · the product's timeout set to 10 minutes from it |
