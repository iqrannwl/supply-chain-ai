# ADR-0002 — PostgreSQL as the system of record (with pgvector)

**Status:** Proposed · **Date:** 2026-12-22

## Context
Requirements need ACID transactions, row locks for stock, exact decimal arithmetic, check/unique constraints, row-level security, JSON for flexible attributes, and some vector similarity for AI product matching.

## Decision
PostgreSQL 16+ is the single system of record. Use `NUMERIC` for quantities/money, `timestamptz` for time, `uuid` keys (UUIDv7 generated in the app for index locality), `jsonb` only for genuinely variable attributes, RLS on tenant-owned tables, and the `pgvector` extension for tenant-filtered embeddings. SQLAlchemy 2 + Alembic for access and migrations.

## Alternatives considered
| Option | Why not (for MVP) |
|---|---|
| Separate vector database | Extra system and a second place to enforce tenant isolation; pgvector is sufficient at pilot scale |
| Document DB (e.g. MongoDB) | Weaker multi-row transactional guarantees and constraints for ledger/approvals |
| Event-sourced store for inventory | Ledger + projection in Postgres gives the needed audit trail without a new paradigm |

## Consequences
- Managed Postgres must support pgvector (RDS does) **[CONFIRM with AA-01]**.
- Large append-only tables (ledger, audit) will need monthly partitioning later.
- One DB means a noisy tenant can affect others → per-tenant rate limits and query timeouts.
