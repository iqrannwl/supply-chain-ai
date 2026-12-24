# Repository layout, ownership and import rules (Prompt 6)

Implements [ADR-0011](../03-architecture/adr/0011-repo-layout-and-module-rules.md). Commands are in the [README](../../README.md).

## Layout

```
apps/
  api/                 FastAPI modular monolith — package `scai` (all business rules and writes)
    src/scai/shared/   shared kernel: settings, errors, correlation ids, logging, worker helpers
    src/scai/platform/ cross-cutting HTTP (errors, correlation), health, database engine; later identity/tenancy/authz/audit
    src/scai/migrations/ Alembic migrations, run with `scai-migrate` as scai_migrator
    src/scai/<module>/ modules: identity, tenancy, audit (Prompts 9–10); business modules from Prompt 11
    openapi.json       committed, generated API contract (make api-generate)
  workflow-worker/     Temporal worker process — package `scai_workflow_worker`, depends on `scai`
  document-worker/     extraction worker process — package `scai_document_worker`, depends on `scai`
  ai-engine/           LangGraph orchestrator + model gateway — package `scai_ai_engine`; must NOT import `scai`
  web/                 Next.js app, supplier portal (later) and server-side BFF — `@scai/web`
packages/
  api-client/          `@scai/api-client` — TS types generated from apps/api/openapi.json + typed fetch client
  shared-types/        `@scai/shared-types` — hand-written shared TS types (DecimalString, Problem)
  ui/                  `@scai/ui` — shared UI components (shadcn/ui design system in Prompt 15)
  config/              `@scai/config` — shared tsconfig
infrastructure/docker/ Docker Compose dev environment and app images (docs/engineering/local-environment.md)
monitoring/            dashboards and alert rules (Prompt 37)
deployment/            infrastructure as code and deploy config (Prompt 8 / ADR-0008)
tests/e2e/             Playwright browser tests against the Docker stack (from Prompt 11; make test-e2e)
docs/                  planning documents, ADRs, engineering docs
```

Tooling: **uv workspace** for Python (root `pyproject.toml`, single `uv.lock`) and **pnpm workspace** for TypeScript (root `package.json`, `pnpm-workspace.yaml`, single `pnpm-lock.yaml`).

## Import rules

Python rules are enforced by import-linter (`uv run lint-imports`, in `make lint` and the pre-commit hook). Contracts live in the root `pyproject.toml`.

| # | Rule | Enforced by |
|---|---|---|
| 1 | `scai_ai_engine` must not import `scai` or the worker packages. It reaches business data only through the API's AI tool endpoint (ADR-0005). | import-linter (forbidden) |
| 2 | `scai` must not import worker or ai-engine packages. | import-linter (forbidden) |
| 3 | `scai_workflow_worker` and `scai_document_worker` are independent of each other. | import-linter (independence) |
| 4 | `scai.shared` must not import `scai.platform` or `scai.main` (shared kernel has no upward dependencies). | import-linter (forbidden) |
| 5 | Business modules import each other only through `scai.<module>.api`; routers never import another module's repository. | import-linter (`protected`, from Prompt 12): `scai.catalog`, `scai.suppliers` and `scai.warehouses` may be imported only through their `api` modules. Add each new business module to the contract. |
| 6 | Browser code never calls the internal API directly or holds access tokens; `@scai/api-client` is used from server code only. `apps/web/src/lib/env.ts` and `api.ts` import `server-only`. | `server-only` build error + review |
| 7 | Quantities and money are never converted with `Number()`; use `DecimalString` and `decimal.js` helpers from `@scai/shared-types`. | Review (lint rule considered in Prompt 15) |
| 8 | Generated files (`apps/api/openapi.json`, `packages/api-client/src/schema.d.ts`) are never hand-edited. | `make api-check` |

## Ownership

The playbook asks for one human owner per domain. Until the team grows, the founder owns everything. [CODEOWNERS](../../.github/CODEOWNERS) mirrors this table, so update both together.

| Area | Paths | Owner |
|---|---|---|
| Identity, tenancy, authz, audit | `apps/api/src/scai/platform/`, later `scai/identity`, `scai/tenancy`, `scai/authz`, `scai/audit` | Founder (TBD: security owner) |
| Inventory | `scai/inventory`, `scai/warehouses` | Founder (TBD) |
| Procurement and approvals | `scai/procurement`, `scai/approvals`, `scai/suppliers`, `scai/catalog` | Founder (TBD) |
| AI | `apps/ai-engine`, `scai/ai_tools` | Founder (TBD) |
| Documents | `apps/document-worker`, `scai/documents` | Founder (TBD) |
| Frontend | `apps/web`, `packages/ui`, `packages/shared-types` | Founder (TBD) |
| Integrations | `scai/integrations`, `apps/workflow-worker` | Founder (TBD) |
| Release, infrastructure, CI | `infrastructure/`, `deployment/`, `monitoring/`, `.github/`, `Makefile` | Founder (TBD) |
| API contract | `apps/api/openapi.json`, `packages/api-client`, `docs/05-api` | Founder (integration owner) |

Shared files that two people or agents must not edit in parallel: authentication/tenancy code, Alembic migrations, `pyproject.toml`/`package.json` workspace roots, `apps/api/openapi.json`, `docs/05-api/openapi/common.yaml`.
