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

.env: ## Create .env from .env.example with fresh random local secrets
	python3 infrastructure/docker/scripts/make_env.py .env.example .env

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

## ---------- local infrastructure (Docker) ----------
COMPOSE := docker compose -f infrastructure/docker/compose.yaml --env-file .env

.PHONY: infra-up infra-down infra-ps infra-logs infra-health infra-reset db-migrate db-psql \
	db-seed env-update keycloak-reset stack-up stack-down test-integration test-e2e
env-update: .env ## Append settings added to .env.example since your .env was created
	python3 infrastructure/docker/scripts/make_env.py --add-missing

infra-up: .env ## Start Postgres, Redis, RabbitMQ, MinIO, Temporal and Keycloak, then wait until healthy
	$(COMPOSE) up -d --build --wait postgres redis rabbitmq minio temporal keycloak
	$(COMPOSE) up --no-log-prefix rabbitmq-setup minio-setup

infra-down: ## Stop containers (data volumes are kept)
	$(COMPOSE) --profile apps down

infra-ps: ## Show container status and health
	$(COMPOSE) --profile apps ps --all

infra-logs: ## Follow logs (one service: make infra-logs s=postgres)
	$(COMPOSE) --profile apps logs -f --tail=100 $(s)

infra-health: ## Check every local dependency and print one line each
	@$(COMPOSE) exec -T postgres pg_isready -q -U postgres -d scai && echo "postgres  ok" || echo "postgres  FAILING"
	@$(COMPOSE) exec -T redis redis-cli ping | grep -q PONG && echo "redis     ok" || echo "redis     FAILING"
	@$(COMPOSE) exec -T rabbitmq rabbitmq-diagnostics -q check_port_connectivity >/dev/null && echo "rabbitmq  ok" || echo "rabbitmq  FAILING"
	@$(COMPOSE) exec -T minio mc ready local >/dev/null && echo "minio     ok" || echo "minio     FAILING"
	@$(COMPOSE) exec -T temporal temporal operator namespace describe --namespace scai --address 127.0.0.1:7233 >/dev/null && echo "temporal  ok" || echo "temporal  FAILING"
	@$(COMPOSE) ps --format '{{.Health}}' keycloak | grep -q '^healthy$$' && echo "keycloak  ok" || echo "keycloak  FAILING"

infra-reset: ## DELETE all local data (volumes) and start again from scratch; asks first
	@read -p "Delete ALL local SupplyChain AI data (Postgres, Redis, RabbitMQ, MinIO, Temporal, Keycloak)? [y/N] " ans && [ "$$ans" = y ]
	$(COMPOSE) --profile apps down --volumes --remove-orphans
	$(MAKE) infra-up db-migrate

db-migrate: .env ## Apply database migrations (as scai_migrator)
	$(UV) run --env-file .env scai-migrate upgrade head

db-seed: .env ## Create the synthetic demo tenants and members that match the local Keycloak users
	$(UV) run --env-file .env scai-admin seed-dev

keycloak-reset: ## Re-import the local Keycloak realm (deletes Keycloak's local data only)
	$(COMPOSE) rm -sf keycloak
	docker volume rm -f scai_keycloak-data
	$(COMPOSE) up -d --wait keycloak

db-psql: ## Open psql in the local database as the runtime role (scai_app)
	$(COMPOSE) exec postgres sh -c 'psql "postgresql://scai_app:$$SCAI_DB_APP_PASSWORD@127.0.0.1/scai"'

APP_SERVICES := api ai-engine workflow-worker document-worker web

stack-up: infra-up ## Run infrastructure AND all apps in containers (builds images, runs migrations)
	$(COMPOSE) --profile apps build
	$(COMPOSE) --profile apps up -d --wait $(APP_SERVICES)

stack-down: ## Stop the containerised apps and infrastructure (data kept)
	$(COMPOSE) --profile apps down

test-integration: .env ## Integration tests against the local infrastructure (needs make infra-up db-migrate)
	$(UV) run --env-file .env pytest -m integration

test-e2e: .env ## Browser tests against the running stack (needs make stack-up db-seed)
	python3 tests/e2e/run.py

## ---------- security scans (same commands as CI; scanners run as pinned containers) ----------
TRIVY_IMAGE := ghcr.io/aquasecurity/trivy:0.77.0@sha256:6c905f47039ccead7e05e9c452b9a880e02d5a410d7eb6b70fa71fd9f7f54a36
GITLEAKS_IMAGE := ghcr.io/gitleaks/gitleaks:v8.30.1@sha256:c00b6bd0aeb3071cbcb79009cb16a60dd9e0a7c60e2be9ab65d25e6bc8abbb7f
TRIVY_FLAGS := --severity HIGH,CRITICAL --ignore-unfixed --exit-code 1 --no-progress

.PHONY: scan scan-secrets scan-deps scan-image
scan: scan-secrets scan-deps ## Secret scan (git history) + dependency/config vulnerability scan

scan-secrets: ## Scan the whole git history for committed secrets (Gitleaks)
	docker run --rm -v "$(CURDIR):/repo:ro" $(GITLEAKS_IMAGE) git /repo --redact --no-banner --exit-code 1

scan-deps: ## Scan lockfiles and Dockerfiles for HIGH/CRITICAL issues (Trivy)
	docker run --rm -v "$(CURDIR):/src:ro" -v scai-trivy-cache:/root/.cache/trivy $(TRIVY_IMAGE) fs \
		--scanners vuln,misconfig $(TRIVY_FLAGS) --ignorefile /src/.trivyignore.yaml \
		--skip-dirs node_modules --skip-dirs .venv --skip-dirs apps/web/.next /src

scan-image: ## Scan a built image: make scan-image IMAGE_REF=scai/api:dev
	@test -n "$(IMAGE_REF)" || { echo "set IMAGE_REF"; exit 2; }
	docker run --rm -v /var/run/docker.sock:/var/run/docker.sock -v scai-trivy-cache:/root/.cache/trivy \
		$(TRIVY_IMAGE) image --scanners vuln $(TRIVY_FLAGS) $(IMAGE_REF)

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
