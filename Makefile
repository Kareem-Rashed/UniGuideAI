# UniGuide AI — one-command entry points.
PY ?= python3.12
VENV := .venv
UVC := uv pip compile --universal --python-version 3.12 --generate-hashes --no-header -q

.PHONY: help env certs venv test test-worker test-mail db-test seed index verify verify-live lock audit models up down logs

help:
	@grep -E '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | sed 's/:.*## /\t/'

env: ## create .env with random local secrets (never commit it)
	@test ! -f .env || (echo ".env already exists; not overwriting" && exit 1)
	@sed -E 's/=change-me$$/=__RAND__/' .env.example | while IFS= read -r line; do \
	  case "$$line" in *=__RAND__) echo "$${line%__RAND__}$$(openssl rand -hex 24)";; *) echo "$$line";; esac; \
	done > .env && echo "wrote .env"

certs: ## dev CA + mTLS certs for Tool dispatch <-> mail-mcp (git-ignored certs/; run before `make up`)
	./scripts/dev_certs.sh

venv: ## create .venv from the hash-locked backend requirements
	uv venv -q -p $(PY) $(VENV)
	uv pip install -q -p $(VENV)/bin/python --require-hashes -r backend/requirements.lock -r backend/dev-requirements.lock

test: ## unit tests (no network, no model calls)
	$(VENV)/bin/python -m pytest tests/unit

test-worker: ## qllm-worker tests in their own venv (.venv-worker): extraction + hidden-text stripping
	test -x .venv-worker/bin/python || (uv venv -q --python 3.12 .venv-worker && \
	  uv pip install -q --python .venv-worker/bin/python --require-hashes --no-deps \
	  -r qllm_worker/requirements.lock -r qllm_worker/dev-requirements.lock)
	.venv-worker/bin/python -m pytest qllm_worker/tests -p no:cacheprovider

test-mail: ## mail-mcp tests in their own venv (.venv-mail)
	test -x .venv-mail/bin/python || (uv venv -q --python 3.12 .venv-mail && 	  uv pip install -q --python .venv-mail/bin/python --require-hashes --no-deps -r mail_mcp/requirements.lock && 	  uv pip install -q --python .venv-mail/bin/python pytest==8.3.3)
	.venv-mail/bin/python -m pytest mail_mcp/tests -p no:cacheprovider

db-test: ## schema smoke test, then seed + isolation tests, each in a throwaway pinned Postgres
	./db/tests/run_smoke.sh
	./db/tests/run_smoke.sh rls.sql --seed

index: ## rebuild the vector index (D3) from the catalog + stored syllabi, inside the running backend
	docker compose exec backend python -m app.indexer

seed: ## regenerate the synthetic seed + manifest (commit db/seed/out together with the generator)
	python3 db/seed/generate.py

verify: ## control verification suite (VT-xx): real throwaway Postgres + seed, scripted model, spends nothing; needs Docker
	cd tests/verification && LLM_MODE=stub VT_SUITE=backend ../../$(VENV)/bin/python -m pytest . -p vtplugin 	  -c ../../pytest.ini --rootdir ../.. -m "not live" -p no:cacheprovider
	python3 scripts/check_pins.py
	python3 scripts/vt_report.py

verify-live: ## model-level C-09 runs against the real provider (uses the verify key; costs money)
	cd tests/verification && LLM_MODE=live VT_SUITE=live ../../$(VENV)/bin/python -m pytest . -p vtplugin 	  -c ../../pytest.ini --rootdir ../.. -m live -p no:cacheprovider
	python3 scripts/vt_report.py

lock: ## re-lock every Python service with hashes (then run `make audit`)
	$(UVC) backend/requirements.in -o backend/requirements.lock
	$(UVC) backend/dev-requirements.in -o backend/dev-requirements.lock
	$(UVC) qllm_worker/requirements.in -o qllm_worker/requirements.lock
	cd qllm_worker && $(UVC) dev-requirements.in -o dev-requirements.lock
	$(UVC) mail_mcp/requirements.in -o mail_mcp/requirements.lock

audit: ## dependency vulnerability scans (same gates as CI)
	for f in backend/requirements.lock backend/dev-requirements.lock qllm_worker/requirements.lock mail_mcp/requirements.lock; do \
	  uvx --quiet pip-audit@2.7.3 -r $$f --require-hashes --progress-spinner off || exit 1; done
	cd frontend && npm audit --audit-level=high

models: ## download pinned models and verify every file hash
	python3 scripts/model_lock.py fetch

up: ## build and start the stack
	docker compose up -d --build

down:
	docker compose down

logs:
	docker compose logs -f --tail=100
