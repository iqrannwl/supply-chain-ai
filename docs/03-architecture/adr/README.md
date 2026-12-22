# Architecture Decision Records

Format: Context · Decision · Alternatives considered · Consequences · Confirmation needed. Status values: Proposed → Accepted → Superseded. All are **Proposed** until the Prompt 3 review gate passes.

| ADR | Title | Status |
|---|---|---|
| [0001](0001-modular-monolith.md) | Modular monolith with separately deployed workers | Proposed |
| [0002](0002-postgresql.md) | PostgreSQL as system of record (with pgvector) | Proposed |
| [0003](0003-rabbitmq-outbox.md) | RabbitMQ with transactional outbox for domain events | Proposed |
| [0004](0004-temporal.md) | Temporal for durable workflows | Proposed |
| [0005](0005-langgraph-ai-engine.md) | LangGraph orchestrator in a separate ai-engine; tools executed only by the API | Proposed |
| [0006](0006-model-gateway.md) | Provider-independent model gateway | Proposed |
| [0007](0007-object-storage.md) | S3-compatible object storage | Proposed |
| [0008](0008-deployment.md) | Containers on managed cloud services | Proposed |
| [0009](0009-identity-oidc.md) | Identity via standard OIDC; provider pluggable | Proposed |
| [0010](0010-tenant-isolation.md) | Tenant isolation: shared schema, app-layer scoping + RLS | Proposed |
| [0011](0011-repo-layout-and-module-rules.md) | Repository layout and enforced module rules | Proposed |
| [0012](0012-redis-scope.md) | Redis limited to cache and rate limiting | Proposed |
| [0013](0013-frontend-bff.md) | Next.js frontend with server-side BFF; supplier portal in same app | Proposed |
