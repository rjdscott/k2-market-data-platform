# Owned by phases 006 and 007, steps W3-4a and W3-6c: a key's revocation and api-verify
# (docs/development/phase-001-interfaces.md, "REST complete", I-5). PRINCIPAL, RELEASE, LIVE and PREFIX,
# given on make's command line, reach the recipes as environment variables, never spliced into them.
# PRINCIPAL_SECRET is mk/principals.mk's.
#
#   make api-verify [RELEASE=<release dir>]  scripts/api_verify.py on a throwaway lake (scripts/lib/throwaway-lake.sh)
#                                            started from a copy of the release (default the live one,
#                                            ${K2_RELEASES}/pointers/k2-api) holding one planted retired product,
#                                            staged as make access-verify stages it; the copy lives in the lake's
#                                            <state>, so `down` removes both
#   make api-verify LIVE=1                   the same checks from the host against the running k2-api
#                                            (127.0.0.1:${K2_API_PORT:-8095}) and Trino, with the passwords and key
#                                            files the platform holds under ${K2_SECRETS}; nothing planted or written
#
# Exit 0 every check passed or was skipped with a reason, 1 one failed, 2 a usage error or an unreachable k2-api or Trino.

API_LAKE := scripts/lib/throwaway-lake.sh
API_PY := uv run --project platform/k2gen --locked -q python

.PHONY: api-key-revoke
api-key-revoke:  ## PRINCIPAL=<id>: remove the principal's k2-api key alone (its sha256 in ${K2_SECRETS}/api/keys.json, its api-keys/<id>.key); its password and every other file untouched; exit 1 when it has none
	@$(PRINCIPAL_SECRET) api-key --revoke --principal "$$PRINCIPAL"

.PHONY: api-verify
api-verify:  ## [RELEASE=<release dir>, default the live release]: k2-api's every route, REST equal to SQL per `via: rest` row, a planted retired product's 410, a cursor walk and as_of, on a throwaway lake; LIVE=1: the same on the running k2-api, planting nothing
	@set -eu; \
	if [ "$${LIVE:-}" = 1 ]; then \
	  rel=$${RELEASE:-$${K2_RELEASES:-$$HOME/k2-releases}/pointers/k2-api}; \
	  [ -f "$$rel/manifest.json" ] || { echo "api-verify: no release at $$rel (deploy points pointers/k2-api at one)" >&2; exit 2; }; \
	  K2_API_URL=$${K2_API_URL:-http://127.0.0.1:$${K2_API_PORT:-8095}} \
	    $(API_PY) scripts/api_verify.py run --scope live --release "$$(realpath "$$rel")"; \
	else \
	  RELEASE=$${RELEASE:-$${K2_RELEASES:-$$HOME/k2-releases}/pointers/k2-api}; \
	  [ -f "$$RELEASE/manifest.json" ] || { echo "api-verify: $$RELEASE is not a compiled release" >&2; exit 2; }; \
	  rel=$$(realpath "$$RELEASE"); id=$$(basename "$$rel"); p=$${PREFIX:-api-verify}; \
	  planted=$$(bash $(API_LAKE) state "$$p")/planted; \
	  bash $(API_LAKE) down "$$p" >/dev/null; trap 'bash $(API_LAKE) down "$$p" >/dev/null' EXIT; \
	  $(API_PY) scripts/api_verify.py plant "$$rel" "$$planted"; \
	  bash $(API_LAKE) up "$$p" "$$planted/$$id"; \
	  bash $(API_LAKE) py "$$p" scripts/access_verify.py stage --release "/work/releases/$$id" --env /work/env.json; \
	  bash $(API_LAKE) py "$$p" scripts/api_verify.py run --scope release --release "/work/releases/$$id" --env /work/env.json; \
	fi
