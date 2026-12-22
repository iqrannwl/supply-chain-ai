# ADR-0003 — RabbitMQ with a transactional outbox for domain events

**Status:** Proposed · **Date:** 2026-12-22

## Context
Notifications, analytics projections and integration outbound sync must react to business changes without coupling into command transactions, and must not lose events if the broker is down.

## Decision
Commands write events into an `outbox` table in the same transaction. An `outbox-relay` publishes them to a RabbitMQ topic exchange (`domain.events`, routing key = event type) with publisher confirms. Consumers use an `inbox` table to deduplicate by `event_id`, retry with backoff, and route to a dead-letter queue after 5 attempts (proposed). Event envelope per PRD API-10.

## Alternatives considered
| Option | Pros | Cons |
|---|---|---|
| **RabbitMQ (chosen, playbook stack)** | Mature routing, DLQ, low ops on managed offering | Not a replayable log |
| Kafka / Redpanda | Replayable log, high throughput | Heavier ops; throughput not needed at pilot scale |
| Postgres-only (LISTEN/NOTIFY or polling consumers) | No extra infra | Weaker fan-out and retry semantics; would grow ad hoc |
| Temporal for everything | One system | Event fan-out to many consumers is not its strength |

## Consequences
- At-least-once delivery → every consumer must be idempotent.
- Event replay relies on the outbox table (retain 30 days, proposed), not the broker.
