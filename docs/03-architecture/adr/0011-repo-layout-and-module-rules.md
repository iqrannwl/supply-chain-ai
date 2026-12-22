# ADR-0011 — Repository layout and enforced module rules

**Status:** Proposed · **Date:** 2026-12-22

## Decision
Monorepo with a **pnpm workspace** (TypeScript) and a **uv workspace** (Python).

```
apps/web                Next.js app + supplier portal + BFF
apps/api                FastAPI app; contains package `scai` (all domain modules)
apps/workflow-worker    Temporal worker entry point; depends on `scai`
apps/document-worker    Extraction worker; depends on `scai` (documents module interface)
apps/ai-engine          LangGraph + model gateway; depends only on generated Python API client
packages/ui             shadcn/ui-based components
packages/api-client     TypeScript client generated from OpenAPI
packages/shared-types   Shared TS types not generated from OpenAPI
packages/config         eslint/tsconfig/tailwind presets
infrastructure/docker   Compose files and images
monitoring/ deployment/ docs/ tests/ (cross-app E2E)
```

Module structure inside `scai/<module>/`: `api.py` (public interface), `domain/`, `services/`, `repository.py`, `router.py`, `events.py`, `models.py` (SQLAlchemy), `schemas.py` (Pydantic). Rules enforced by `import-linter`: modules import other modules only via `scai.<module>.api`; `ai-engine` cannot import `scai`; routers cannot import repositories of other modules.

## Consequences
Outbox relay runs as an `scai` entry point (no separate app folder needed). Shared kernel stays in `scai/shared`.
