# supply-chain-ai

SupplyChain AI is a multi-tenant SaaS platform for wholesale and distribution companies: procurement, inventory, suppliers, warehouse operations, documents, workflows and controlled AI assistance, integrated with the customer's existing ERP.

The repository is built stage by stage from the [build playbook](docs/playbook/playbook-v1.0.txt). Progress and engineering rules are in [CLAUDE.md](CLAUDE.md). Planning documents:

| Stage                                         | Document                                                         |
| --------------------------------------------- | ---------------------------------------------------------------- |
| Discovery                                     | [docs/01-discovery](docs/01-discovery/discovery-package.md)      |
| Requirements (PRD/SRS)                        | [docs/02-prd-srs](docs/02-prd-srs/prd-srs.md)                    |
| Architecture and ADRs                         | [docs/03-architecture](docs/03-architecture/architecture.md)     |
| Data model                                    | [docs/04-data-model](docs/04-data-model/erd.md)                  |
| API and event standards                       | [docs/05-api](docs/05-api/api-standards.md)                      |
| Repository layout, ownership and import rules | [docs/engineering/repository.md](docs/engineering/repository.md) |
| CI/CD, releases and rollback                  | [docs/engineering/ci-cd.md](docs/engineering/ci-cd.md)           |

## Current state

Stage 2 is in progress: the monorepo, tooling, app shells and the local Docker environment exist, plus the first database migration (roles, grants and tenant/append-only helpers). **No business modules are implemented yet.**

| App                 | Path                   | Port          | What it does today                                                                                                   |
| ------------------- | ---------------------- | ------------- | -------------------------------------------------------------------------------------------------------------------- |
| API (FastAPI)       | `apps/api`             | 8000          | `/healthz`, `/readyz` (checks the database), OpenAPI at `/api/v1/docs`, correlation IDs, RFC 9457 errors, migrations |
| AI engine (FastAPI) | `apps/ai-engine`       | 8100          | `/healthz`, `/readyz` (mock model provider only)                                                                     |
| Workflow worker     | `apps/workflow-worker` | 8091 (health) | Waits for shutdown; Temporal arrives later                                                                           |
| Document worker     | `apps/document-worker` | 8092 (health) | Waits for shutdown; extraction arrives in Prompt 29                                                                  |
| Web (Next.js 16)    | `apps/web`             | 3000          | Shell page showing API reachability, `/healthz`                                                                      |

## Prerequisites

- **Node.js 24** (see `.nvmrc`) with **corepack** (bundled with Node). pnpm is pinned in `package.json` and runs through corepack; you don't need a global pnpm. Optional: `corepack enable pnpm` to get a `pnpm` command.
- **uv** ≥ 0.12 ([install guide](https://docs.astral.sh/uv/getting-started/installation/)). uv downloads Python 3.13 automatically if needed (`.python-version`).
- **GNU Make** and **git**.
- **Docker** with Compose v2 (Docker Desktop is fine). Give it at least 4 GB of memory and 2 CPUs.

## First-time setup

```bash
make install
```

```bash
make .env
```

```bash
make infra-up
```

```bash
make db-migrate
```

- `make install` installs Python and Node dependencies and the git pre-commit hooks.
- `make .env` creates `.env` with fresh random local passwords. Never put real secrets or customer data in it.
- `make infra-up` starts PostgreSQL (pgvector), Redis, RabbitMQ, MinIO, Temporal and Keycloak (local sign-in) in Docker and waits until they are healthy.
- `make db-migrate` applies the database migrations.
- `make db-seed` creates synthetic demo tenants whose users match the local Keycloak realm (sign in as `admin@acme.example`, `buyer@acme.example`, `auditor@acme.example`, `catalog@acme.example` (catalog manager), `sourcing@acme.example` (buyer, tenant-wide), `approver@acme.example` or `admin@globex.example`; the password is `SCAI_KEYCLOAK_DEV_USER_PASSWORD` in `.env`). Existing checkouts run `make env-update` first to add the new settings.

Details, ports, reset and production differences: [docs/engineering/local-environment.md](docs/engineering/local-environment.md).

## Run locally

Use one terminal per process:

```bash
make dev-api
```

```bash
make dev-web
```

Then open http://localhost:3000. The page should say "API reachable (dev)". Optional processes: `make dev-ai`, `make dev-workflow-worker`, `make dev-document-worker`.

Health checks:

```bash
curl -s localhost:8000/healthz
```

```bash
curl -s localhost:3000/healthz
```

```bash
make infra-health
```

To run every app in containers instead: `make stack-up` (stop with `make stack-down`). `make infra-down` stops the infrastructure and keeps its data; `make infra-reset` deletes all local data and starts fresh.

## Quality checks

| Command                 | What it runs                                                                                 |
| ----------------------- | -------------------------------------------------------------------------------------------- |
| `make lint`             | ruff (lint + format check), import-linter module boundaries, ESLint, Prettier                |
| `make typecheck`        | mypy (strict) and TypeScript (`next typegen` + `tsc`)                                        |
| `make test`             | pytest (all Python apps) and vitest (TS packages)                                            |
| `make test-integration` | Integration tests against the local Docker infrastructure (after `make infra-up db-migrate`) |
| `make scan`             | Secret scan of git history (Gitleaks) and dependency/Dockerfile scan (Trivy)                 |
| `make build`            | Next.js production build                                                                     |
| `make check`            | All of the above. Run it before opening a pull request                                       |
| `make format`           | Auto-fix formatting and safe lint issues                                                     |
| `make api-generate`     | Export OpenAPI from the API and regenerate `@scai/api-client`                                |
| `make api-check`        | Fail if the committed OpenAPI document or TS client is stale                                 |

`make help` lists every target.

## Rules that apply to every change

See [CLAUDE.md](CLAUDE.md) and [docs/engineering/repository.md](docs/engineering/repository.md). The short version:

- tenant context comes from the server, never from the request
- money and quantities are exact decimals, never floats
- AI never writes business data directly
- every change ships with tests
- nothing merges or deploys without human review
