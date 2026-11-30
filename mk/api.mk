# Owned by phases 006 and 007, steps W3-4a and W3-6c: a key's revocation and api-verify
# (docs/development/phase-001-interfaces.md, "REST complete", I-5). PRINCIPAL, given on make's command
# line, reaches the recipe as an environment variable, never spliced into it. PRINCIPAL_SECRET is
# mk/principals.mk's.

.PHONY: api-key-revoke
api-key-revoke:  ## PRINCIPAL=<id>: remove the principal's k2-api key alone (its sha256 in ${K2_SECRETS}/api/keys.json, its api-keys/<id>.key); its password and every other file untouched; exit 1 when it has none
	@$(PRINCIPAL_SECRET) api-key --revoke --principal "$$PRINCIPAL"
