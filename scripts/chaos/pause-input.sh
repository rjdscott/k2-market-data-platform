#!/usr/bin/env bash
# W2-17 and W3-11: plan 004's exit "a paused input makes the derived product partial" (Verification:
# "pause-input.sh kraken-trades: canonical-trades runs and shows partial") and plan 005's "pausing
# ecb-fx-rates gives rate_missing rows and a partial badge". On ONE throwaway lake with a Redpanda
# (prefix pause-input, K2_THROWAWAY_REDPANDA=1) from <release>: the products the derived product
# reads, then the derived product built on a release of this tree with <input> paused (status
# paused, a lifecycleChange). Each task the release's own, in the DAG factory's shape
# (scripts/lib/run-path-lib.sh); frames synthetic.
#
#   bash scripts/chaos/pause-input.sh <input> <release dir>     # KEEP=1 keeps the scratch directory
#
# <input>: kraken-trades, which canonical-trades reads (run-path.sh claim 16's case), or
# ecb-fx-rates, which candles-eur reads (claims 21 and 22's case).
# Claims, one PASS or FAIL line each, then `<n> PASS, <m> FAIL`; a FAIL stops the run.
# kraken-trades:
#   1 to 3 the chain's first cycle: kraken-instruments, security-master, kraken-trades with
#     canonical-trades and candles (run-path.sh claims 10 to 12)
#   4 canonical-trades builds on the paused release (exit 0), its started rows under that release,
#     its input read as paused with no snapshot, no row added or changed, and k2runs.state
#     `partial: market-capture.kraken-trades.silver_trade`
# ecb-fx-rates:
#   1 to 3 calendars, then ECB's good fixture loaded, audited, published and built: gold holds the
#     fixture's rates (run-path.sh claims 1 to 3)
#   4 to 6 the chain's first cycle, as above
#   7 after the currency list and the security master again (USD and EUR fiat), trade frames on two
#     of the ECB fixture's days (a dollar, a euro and a stablecoin quote) and two days and eight
#     after its newest (a dollar each: rp_chain_files' eur.jsonl), candles-eur built on the release
#     (the dollar candles priced but the last), and one more euro trade a day later: candles-eur
#     builds on the paused release (exit 0), its started rows under that release, the rates read as
#     paused with no snapshot and its three other inputs at one, the seven days to its newest row
#     rate_missing but the euro quotes', the rows before them as they were (dollar candles valued
#     among them), and k2runs.state, the catalog site's badge,
#     `partial: fx-reference.ecb-fx-rates.gold_eur_rates_daily` (run-path.sh claim 21)
#   8 one more euro trade a day later, candles-eur on the release with the rates back: every row
#     the pause turned rate_missing valued again, one of them now before the build's seven days,
#     and complete (run-path.sh claim 22)
# One container job (run-path-lib.sh's guards); a killed run leaves the lake to
# `bash scripts/lib/throwaway-lake.sh down pause-input`.
set -uo pipefail
# shellcheck source=scripts/lib/run-path-lib.sh
. "$(dirname "$0")/../lib/run-path-lib.sh"
INPUT=${1:-}
case $INPUT in
  kraken-trades) PLANT=$PLANT_PAUSED N=4 ;;
  ecb-fx-rates) PLANT=$PLANT_PAUSED_ECB N=8 ;;
  *) echo "usage: $0 kraken-trades|ecb-fx-rates <release dir> (the input to pause)" >&2; exit 2 ;;
esac
rp_start pause-input "${2:-}" "$N"
rp_fail_release "$PLANT" paused
IDP=$IDF RP_MORE=paused IDF=
rp_image
export K2_THROWAWAY_REDPANDA=1
rp_lake
rp_chain_files
# ECB's first, as on run-path.sh's lake: claim good wants k2-landing to hold its file alone
[ "$INPUT" = ecb-fx-rates ] && { rp_calendars; rp_good; rp_build; }  # 1 to 3
rp_chain                                                         # kraken-trades 1 to 3, ecb-fx-rates 4 to 6
case $INPUT in
  kraken-trades)
    build "$IDP" "$CT" ct-5; probe chain-state paused
    claim paused "$ID" "$IDP" ca-1 ;;                            # 4, against the chain after ca-1
  ecb-fx-rates)  # run-path.sh claims 20 to 22's steps; ce-2 to ce-4 the labels claims eur-paused and eur-resumed read
    cp domains/reference-data/tests/fixtures/iso4217-synthetic.xml "$RP/iso.xml"
    probe seed "$ID" iso.xml cm-2 "$CM"
    for t in load audit publish; do TP=$CM task "$ID" cm-2 "$t"; done
    build "$ID" "$CM" cm-2; build "$ID" "$SM" sm-2
    kseed "$RP/eur.jsonl"; trades kt-2; build "$ID" "$CT" ct-2; build "$ID" "$CA" ca-2
    build "$ID" "$CE" ce-2; probe chain-state ce-2 enriched
    kseed "$RP/eur-paused.jsonl"; trades kt-3; build "$ID" "$CT" ct-3; build "$ID" "$CA" ca-3
    build "$IDP" "$CE" ce-3; probe chain-state ce-3 enriched
    claim eur-paused "$ID" "$IDP"                                # 7
    kseed "$RP/eur-resumed.jsonl"; trades kt-4; build "$ID" "$CT" ct-4; build "$ID" "$CA" ca-4
    build "$ID" "$CE" ce-4; probe chain-state ce-4 enriched
    claim eur-resumed "$ID" ;;                                   # 8
esac
finish
