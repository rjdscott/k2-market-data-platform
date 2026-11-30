# Owned by phases 006 and 007, step B1-T1b (docs/development/phase-001-interfaces.md, "The data path as
# code", I-1, and its alignment note).
#
# make soak-diff runs scripts/verify/soak_diff.py on two releases under ${K2_RELEASES:-~/k2-releases}, in
# platform/k2gen's locked environment (its pinned PyYAML), read-only, no container. FROM defaults to the
# one id in <releases root>/soak-from, which make soak-from writes once, at B1-D1, in a tools one-shot of the
# live release: the releases root is written inside tools alone (ADR-058), as make product-verify runs one
# (the release's compose, the tools image pinned to its manifest's). K2_HOME and K2_COMPOSE_PROJECT as there.

SOAK_ROOT = $${K2_RELEASES:-$$HOME/k2-releases}
# A release id: never a path, so neither id can leave the releases root.
SOAK_ID = case "$$1" in "" | .* | */* ) echo "$@: ERROR $$2 is not a release id: '$$1'"; exit 2 ;; esac

.PHONY: soak-diff
soak-diff:  ## RELEASE=<id> [FROM=<id>, default the id in <releases root>/soak-from]: does RELEASE change the soaked data path? `soak-diff: data path SAME|CHANGED` and `serving SAME|CHANGED`; exit 0 SAME, 1 the data path changed, 2 an unclassified item or an input error (scripts/verify/soak_diff.py)
	@root=$(SOAK_ROOT); from="$(FROM)"; [ -n "$$from" ] || from=$$(cat "$$root/soak-from" 2>/dev/null); \
	  [ -n "$$from" ] || { echo "soak-diff: ERROR no FROM: give FROM=<id>, or record B1's release with make soak-from RELEASE=<id>"; exit 2; }; \
	  set -- "$(RELEASE)" RELEASE; $(SOAK_ID); set -- "$$from" FROM; $(SOAK_ID); \
	  uv run --project platform/k2gen --locked -q python scripts/verify/soak_diff.py "$$root/$(RELEASE)" "$$root/$$from"

.PHONY: soak-from
soak-from:  ## RELEASE=<id>: record <id> as soak-diff's default FROM in <releases root>/soak-from, once, at the soak's start (B1-D1), from a tools one-shot of the live release; K2_HOME=<checkout with the stack's .env>
	@root=$(SOAK_ROOT); set -- "$(RELEASE)" RELEASE; $(SOAK_ID); \
	  [ -f "$$root/$(RELEASE)/manifest.json" ] || { echo "soak-from: no release $(RELEASE) under $$root" >&2; exit 2; }; \
	  rel=$$(readlink -f "$$root/pointers/trino") && [ -f "$$rel/manifest.json" ] || \
	  { echo "soak-from: no release at pointers/trino (make deploy points it at one)" >&2; exit 2; }; \
	  pin=$$(mktemp) && trap 'rm -f "$$pin"' EXIT && \
	  python3 -c 'import json, sys; print(json.dumps({"services": {"tools": {"image": json.load(open(sys.argv[1]))["images"]["tools"]}}}))' \
	    "$$rel/manifest.json" > "$$pin" && \
	  docker compose $${K2_COMPOSE_PROJECT:+-p "$$K2_COMPOSE_PROJECT"} --project-directory "$${K2_HOME:-$(CURDIR)}" \
	    -f "$$rel/compose/docker-compose.yml" -f "$$pin" run --rm --no-deps --pull never --user "$$(id -u):$$(id -g)" \
	    tools sh -c 'printf "%s\n" "$$1" > /k2/releases/.soak-from.tmp && mv /k2/releases/.soak-from.tmp /k2/releases/soak-from' \
	    sh "$(RELEASE)" && echo "soak-from: $(RELEASE), in $$root/soak-from"
