# ADR-0004 — Temporal for durable workflows

**Status:** Proposed · **Date:** 2026-12-22

## Context
Several processes wait on time or humans and have multiple retryable steps: RFQ due-date close, document pipeline with human review, ERP sync with cursors, scheduled reconciliation, approval reminders/escalation.

## Decision
Use Temporal (Python SDK) for those processes only. Workflows are deterministic orchestration; activities call domain services through idempotent commands with an explicit tenant context. Workflow IDs are derived from business IDs (e.g. `rfq:{id}`) to prevent duplicates. Local: Temporal dev server. Staging/prod: **Temporal Cloud [CONFIRM AA-03]**, self-hosted as fallback.

## Rule for choosing
- Needs to wait (timer/human), multi-step with compensation, or long-running with checkpoints → **Temporal**.
- Fire-and-forget reaction to an event → **RabbitMQ consumer**.
- Must be atomic with the business change → **same DB transaction**.

## Alternatives considered
| Option | Why not |
|---|---|
| Celery/RQ + cron | No durable timers or workflow state; retries and human waits become ad hoc tables |
| Hand-rolled state tables + scheduler | Re-implements Temporal poorly |
| Cloud-specific step functions | Ties workflows to one cloud; weaker local dev |

## Consequences
- Another system to run and learn; mitigated by managed hosting and a small number of workflows in MVP.
- Workflow code versioning rules must be documented (Prompt 44).
