# SupplyChain AI — common developer commands. Run `make help`.
# pnpm runs through corepack (pinned in package.json "packageManager"); override with PNPM=pnpm.

SHELL := /bin/bash
.DEFAULT_GOAL := help

PNPM ?= COREPACK_ENABLE_DOWNLOAD_PROMPT=0 corepack pnpm
UV ?= uv
ENV_FILE := $(wildcard .env)
UV_RUN := $(UV) run $(if $(ENV_FILE),--env-file .env,)
LOAD_ENV := $(if $(ENV_FILE),set -a && . ./.env && set +a &&,)

.PHONY: help
help: ## Show this help
	@grep -hE '^[a-zA-Z0-9_.-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-22s\033[0m %s\n", $$1, $$2}'

## ---------- setup ----------
.PHONY: install
install: ## Install Python and Node dependencies and git hooks
	$(UV) sync --all-packages
	$(PNPM) install --frozen-lockfile
	$(UV) run pre-commit install

.env: ## Create .env from .env.example (placeholders only)
	cp .env.example .env

## ---------- run locally (each in its own terminal) ----------
.PHONY: dev-api dev-ai dev-web dev-workflow-worker dev-document-worker
dev-api: ## Run the API on :8000 with reload
	$(UV_RUN) uvicorn scai.main:create_app --factory --reload --host 127.0.0.1 --port 8000

dev-ai: ## Run the AI engine on :8100 with reload
	$(UV_RUN) uvicorn scai_ai_engine.main:create_app --factory --reload --host 127.0.0.1 --port 8100

dev-web: ## Run the web app on :3000
	$(LOAD_ENV) $(PNPM) --filter @scai/web dev

dev-workflow-worker: ## Run the workflow worker (health on :8091)
	$(UV_RUN) workflow-worker

dev-document-worker: ## Run the document worker (health on :8092)
	$(UV_RUN) document-worker

## ---------- API contract ----------
.PHONY: api-generate api-check
api-generate: ## Export OpenAPI from the API and regenerate the TypeScript client
	$(UV) run scai-export-openapi apps/api/openapi.json
	$(PNPM) --filter @scai/api-client run generate
	$(PNPM) exec prettier --write packages/api-client/src/schema.d.ts > /dev/null

api-check: api-generate ## Fail if the committed OpenAPI document or TS client is stale
	@git diff --quiet --exit-code -- apps/api/openapi.json packages/api-client/src/schema.d.ts \
		|| { echo "API contract changed: commit apps/api/openapi.json and the regenerated client"; exit 1; }
	@echo "API contract is up to date"

## ---------- quality gates ----------
.PHONY: lint lint-py lint-ts format typecheck typecheck-py typecheck-ts test test-py test-ts build check
lint: lint-py lint-ts ## Lint, format check and module-boundary check

lint-py:
	$(UV) run ruff check .
	$(UV) run ruff format --check .
	$(UV) run lint-imports

lint-ts:
	$(PNPM) -r --if-present run lint
	$(PNPM) exec prettier --check .

format: ## Auto-fix formatting and safe lint fixes
	$(UV) run ruff check --fix .
	$(UV) run ruff format .
	$(PNPM) exec prettier --write .

typecheck: typecheck-py typecheck-ts ## Type-check Python (mypy strict) and TypeScript

typecheck-py:
	$(UV) run mypy

typecheck-ts:
	$(PNPM) -r --if-present run typecheck

test: test-py test-ts ## Run unit tests

test-py:
	$(UV) run pytest

test-ts:
	$(PNPM) -r --if-present run test

build: ## Production build of the web app
	NEXT_TELEMETRY_DISABLED=1 $(PNPM) --filter @scai/web build

check: lint typecheck test build ## Everything CI will run (wired into CI in Prompt 8)
