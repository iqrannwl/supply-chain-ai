# ADR-0010 — Tenant isolation: shared schema, app-layer scoping + RLS

**Status:** Proposed · **Date:** 2026-12-22

## Decision
Shared database and schema with `tenant_id` on every tenant-owned row. Primary control: `RequestContext` → tenant-scoped repositories (base repository adds the filter; raw queries require review). Defence in depth: PostgreSQL RLS policies `USING (tenant_id = current_setting('app.tenant_id')::uuid)` on tenant-owned tables; the app DB role has no `BYPASSRLS`; tenant is set with `SET LOCAL` inside each transaction. Composite foreign keys `(tenant_id, id)` prevent cross-tenant references. Caches, object keys, queue messages and vector queries all include the tenant.

## Alternatives considered
| Option | Why not (MVP) |
|---|---|
| Database per tenant | Strongest isolation but heavy migrations/ops for many tenants; offer later as an enterprise tier if required |
| Schema per tenant | Migration fan-out and connection pool complexity |
| App-layer only | One missed filter leaks data |

## Consequences
Every new table needs RLS + tests (part of definition of done). Cross-tenant platform jobs use a separate audited role.
