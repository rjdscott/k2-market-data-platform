# The repair of a lake restored before scripts/restore.py cut a restored table's history (2026-11-29): the
# live drill of 2026-11-28 left each restore table listing the snapshots its backup run does not hold,
# whose manifest lists are gone, and maintain fails on them. Run from the live checkout with the stack's
# .env loaded (`set -a && . ./.env && set +a`): the backup key is read from it by name, never printed. The
# proof on a throwaway lake is `bash scripts/verify/restore-path.sh <release dir>` (claim 27).

.PHONY: restore-prune
restore-prune:  ## [CONFIRM=<live release id>] Each restore table of the live backup set listed only with the snapshots whose files are whole in the store: every other snapshot removed from its metadata by one catalog commit per table (no file deleted), every ref asserted as read and the commit retried on a conflict, so no DAG is paused. A dry run without CONFIRM: per table how many it would remove and how many remain. Refused (exit 2), nothing changed anywhere, while a ref names a snapshot that is not whole. In the live release's tools image on k2-catalog with the backup key (scripts/restore.py prune)
	@CONFIRM="$(CONFIRM)" python3 scripts/restore.py prune
