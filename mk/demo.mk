# Owned by phase 007 steps W4-6a to W4-7f: the demo, its baseline record and its reset (scripts/demo.py,
# docs/development/phase-001-interfaces.md I-8). Variables given on make's command line reach the
# recipes as environment variables ($$RELEASE), never spliced into them. The script runs in
# platform/k2gen's locked environment, as scripts/deploy.py does: it uses deploy's own context,
# Trino client, container lookup and Airflow command path.

DEMO = uv run --project platform/k2gen --locked -q --with bcrypt==5.0.0 python scripts/demo.py

.PHONY: demo
demo:  ## The four demo moments on whatever release is live, one PASS or FAIL line each: (a) the products beyond the recorded baseline, each one's newest audited run under the live release and its catalog page; (b) the canary's page, its rows by SQL and REST as p.canary-full, equal; (c) the live access suite's canary rows; (d) the two chaos scripts on throwaway lakes of the live release (holds the container slot) and candles-eur's lineage; exit 0 when all four hold (scripts/demo.py)
	@$(DEMO) demo

.PHONY: demo-baseline
demo-baseline:  ## RELEASE=<live release id> [ONBOARDED=<product id>]: record the release make demo-reset returns to, ${K2_RELEASES}/demo-baseline, written in a tools one-shot; refused (exit 2) unless every pointer names RELEASE and ONBOARDED is a product of it
	@$(DEMO) baseline "$$RELEASE" $${ONBOARDED:+--onboarded "$$ONBOARDED"}

.PHONY: demo-reset
demo-reset:  ## [PROJECT=<compose project>] Remove what the live release holds beyond the recorded baseline, then redeploy the baseline: make backup; each such product's DAG paused and its running tasks waited for; make drop of its namespaces and landing prefix; make principal-remove of its builder and publisher; make deploy RELEASE=<baseline>; the DAG deleted, its fetch spool cleared; make release-verify with no DRIFT or LEFT line of it, and SHOW CATALOGS as svc.catalog. Every backup it takes copies the baseline's backup set; rerun it after any failed step, never make rollback. Refused (exit 2) without a baseline, for a product the baseline holds, or a PROJECT whose containers do not all carry its label and name (scripts/demo.py)
	@$(DEMO) reset $${PROJECT:+--project "$$PROJECT"}
