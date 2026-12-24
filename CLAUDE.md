# SupplyChain AI — project context for coding agents

Source of truth for how to build: [docs/playbook/playbook-v1.0.txt](docs/playbook/playbook-v1.0.txt) (text of the Build Prompt Playbook v1.0, 22 Dec 2026). Work through it **one prompt at a time**; each stage needs human review before dependent work starts.

## Product (Prompt 0.1)

SupplyChain AI is a multi-tenant SaaS platform for wholesale and distribution companies. It connects procurement, inventory, suppliers, warehouse operations, documents, workflows, analytics, integrations and AI-assisted operations.

- **Commercial focus:** wholesale and distribution.
- **MVP focus:** SaaS foundation; product/supplier/warehouse master data; inventory ledger; procurement lifecycle; supplier collaboration; approval workflows; AI inventory/procurement assistance; document extraction; dashboard; one design-partner ERP connector.
- **Integrate with** existing ERP/WMS/accounting systems — do not try to replace them.
- **AI is assistant-first and controlled.** No LLM may bypass business services, tenant isolation, authorization, deterministic rules or approval gates. Recommendations are explainable, audited, and high-impact actions need human review. Outcomes must be measurable.

## Stack

| Layer | Choice |
|---|---|
| Frontend | Next.js + TypeScript + Tailwind + shadcn/ui |
| Backend | Python + FastAPI + SQLAlchemy 2 + Alembic |
| Data | PostgreSQL + pgvector, Redis, S3-compatible object storage (MinIO locally) |
| Messaging | RabbitMQ |
| Durable workflows | Temporal |
| AI orchestration | LangGraph behind a provider-independent model gateway |
| Testing | Pytest, Playwright |
| Observability | OpenTelemetry, Prometheus/Grafana, structured logs |
| Deployment | Docker; managed container services initially |

Monorepo layout, ownership and import rules: [docs/engineering/repository.md](docs/engineering/repository.md). Commands: `make help` (pnpm runs via corepack; Python via `uv run`). Before finishing any task run `make check`; after API changes run `make api-generate`. Local infrastructure: `make infra-up db-migrate`, then `make test-integration` (see [local-environment.md](docs/engineering/local-environment.md)). Security scans: `make scan`. CI/CD: [ci-cd.md](docs/engineering/ci-cd.md).

## Engineering rules

1. Inspect existing code before changing it.
2. Preserve established patterns unless a documented decision justifies a change.
3. Strict typing, validation, clear domain boundaries, small modules.
4. Every feature ships with migrations, tests, docs and observability.
5. UUIDs, tenant scoping, UTC timestamps, `NUMERIC`/decimal for quantities and money, explicit currency and UOM. Never floats for quantity or price.
6. Idempotency for retried commands; immutable stock ledger history.
7. Never expose secrets or sensitive data in logs, prompts or source.
8. AI orchestration never writes directly to domain tables.
9. AI uses scoped, typed tools that call authorized domain services.
10. A task is not complete until tests have run and results are reported.
11. All tenant-owned access is tenant-scoped **server-side**; frontend filtering is not security. Never trust a tenant ID supplied by the browser alone.
12. Use synthetic data for development and demos unless customer data is explicitly approved.
13. Do not deploy, merge, delete data or make irreversible changes without explicit human approval.
14. If requirements are ambiguous, ask one focused clarification instead of inventing business rules.

## Per-task process (Prompt 0.2)

1. Summarize the current implementation and reusable patterns.
2. Identify missing requirements and assumptions.
3. Propose a concise plan and file-level change list.
4. Wait for confirmation if the task touches architecture, data migrations, security boundaries or external systems.
5. Implement the smallest complete vertical slice.
6. Test happy path, validation, authorization, tenant isolation, concurrency and failure paths as relevant.
7. Update OpenAPI/API client types and docs.
8. Run tests, lint, type checks and formatting.
9. Review the diff for scope creep, insecure defaults and duplicate code.
10. Report: summary, files changed, migrations, tests run and results, risks, next step. Never mark tests passing unless they actually ran; never invent command output.

## Definition of done

Requirements linked · follows architecture/module ownership · input validation and server-side authz · tenant isolation tested · migrations and constraints · atomic and idempotent where needed · unit + integration tests pass, browser tests for user workflows · errors actionable and non-leaking · audit + observability · OpenAPI/shared types/docs updated · limitations recorded · human reviewer approves.

## Stage tracker

| Stage | Prompts | Status | Output |
|---|---|---|---|
| 0 | 0.1, 0.2 | Done (awaiting review) | this file |
| 1 | 1 Discovery | Accepted to proceed (open questions remain) | [docs/01-discovery/discovery-package.md](docs/01-discovery/discovery-package.md) |
| 1 | 2 PRD/SRS | Accepted to proceed (open questions remain) | [docs/02-prd-srs/prd-srs.md](docs/02-prd-srs/prd-srs.md) |
| 1 | 3 Architecture/ADRs | Accepted to proceed (assumptions AA-01..11 open) | [docs/03-architecture/architecture.md](docs/03-architecture/architecture.md), [ADRs](docs/03-architecture/adr/README.md) |
| 1 | 4 ERD/data dictionary | Accepted to proceed (choices C-01..14 open) | [docs/04-data-model/erd.md](docs/04-data-model/erd.md), [data dictionary](docs/04-data-model/data-dictionary.md) |
| 1 | 5 API/event standards | Accepted to proceed | [docs/05-api/api-standards.md](docs/05-api/api-standards.md), [endpoints](docs/05-api/endpoint-catalog.md), [events](docs/05-api/events.md), [OpenAPI common](docs/05-api/openapi/common.yaml) |
| 2 | 6 Monorepo bootstrap | Done (awaiting review) | [README](README.md), [repository.md](docs/engineering/repository.md) |
| 2 | 7 Docker local environment | Done (awaiting review) | [local-environment.md](docs/engineering/local-environment.md), migration M01 |
| 2 | 8 CI/CD and quality gates | Done (awaiting review; deploy target not implemented) | [ci-cd.md](docs/engineering/ci-cd.md), [.github/workflows](.github/workflows) |
| 3 | 9 Auth, tenant context, RBAC/ABAC | Done (awaiting review; production IdP open) | [identity-and-access.md](docs/engineering/identity-and-access.md), migrations M02, M03, M04a |
| 3 | 10 Audit and security events | Done (awaiting review) | [audit.md](docs/engineering/audit.md), migration M04b |
| 4 | 11 Product and SKU catalog | Done (awaiting review) | [catalog.md](docs/engineering/catalog.md), migration M07 |
| 4 | 12 Supplier management and onboarding | Done (awaiting review) | [suppliers.md](docs/engineering/suppliers.md), migration M08 |
| 4 | 13 Warehouses and locations | Done (awaiting review) | [warehouses.md](docs/engineering/warehouses.md), migration M09 |
| 4+ | 14–54 | Not started | — |

Update this table as stages pass their review gate.
