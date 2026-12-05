# UniGuide AI — one-command entry points.
PY ?= python3.12
VENV := .venv
UVC := uv pip compile --universal --python-version 3.12 --generate-hashes --no-header -q

.PHONY: help env venv test db-test seed verify verify-live lock audit models up down logs

help:
	@grep -E '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | sed 's/:.*## /\t/'

env: ## create .env with random local secrets (never commit it)
	@test ! -f .env || (echo ".env already exists; not overwriting" && exit 1)
	@sed -E 's/=change-me$$/=__RAND__/' .env.example | while IFS= read -r line; do \
	  case "$$line" in *=__RAND__) echo "$${line%__RAND__}$$(openssl rand -hex 24)";; *) echo "$$line";; esac; \
	done > .env && echo "wrote .env"

venv: ## create .venv from the hash-locked backend requirements
	uv venv -q -p $(PY) $(VENV)
	uv pip install -q -p $(VENV)/bin/python --require-hashes -r backend/requirements.lock -r backend/dev-requirements.lock

test: ## unit tests (no network, no model calls)
	$(VENV)/bin/python -m pytest tests/unit

db-test: ## schema smoke test, then seed + isolation tests, each in a throwaway pinned Postgres
	./db/tests/run_smoke.sh
	./db/tests/run_smoke.sh rls.sql --seed

seed: ## regenerate the synthetic seed + manifest (commit db/seed/out together with the generator)
	python3 db/seed/generate.py

verify: ## control verification suite, replay mode (spends nothing)
	LLM_MODE=replay $(VENV)/bin/python -m pytest tests/verification -m "not live"

verify-live: ## model-level C-09 runs against the real API (uses the verify key; costs money)
	LLM_MODE=live $(VENV)/bin/python -m pytest tests/verification -m live

lock: ## re-lock every Python service with hashes (then run `make audit`)
	$(UVC) backend/requirements.in -o backend/requirements.lock
	$(UVC) backend/dev-requirements.in -o backend/dev-requirements.lock
	$(UVC) qllm_worker/requirements.in -o qllm_worker/requirements.lock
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
