# ADR-0012 — Redis limited to cache and rate limiting

**Status:** Proposed · **Date:** 2026-12-22

## Decision
Redis is used for authz/permission cache (TTL 60 s, invalidated on role change), rate-limit counters, short-lived read caches keyed by tenant, and pub/sub for streaming UI updates. It is **not** used for idempotency keys, stock locks, sessions that must survive restart, or queues — those need Postgres transactions or durable systems.

## Consequences
Redis loss degrades performance but never correctness. Permission changes take effect within 60 s in the worst case (deactivation also revokes sessions directly).
