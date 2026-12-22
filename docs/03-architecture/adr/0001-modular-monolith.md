# ADR-0001 — Modular monolith with separately deployed workers

**Status:** Proposed · **Date:** 2026-12-22

## Context
MVP must be delivered in 90 days by a small team. Inventory and procurement need atomic cross-module transactions (receipt posting updates PO lines and the stock ledger together). AI, document extraction and ERP sync have very different load and failure profiles from CRUD APIs.

## Decision
One FastAPI application (`api`) containing all business modules with strict boundaries (ADR-0011). Long-running or failure-prone work runs in separate processes from the same codebase (`workflow-worker`, `document-worker`, `outbox-relay`). The AI engine is a separate codebase (ADR-0005).

## Alternatives considered
| Option | Pros | Cons |
|---|---|---|
| **Modular monolith + workers (chosen)** | One deploy, shared transactions, simple local dev, easy refactoring while the domain is still being learned | Discipline required to keep boundaries; whole API scales together |
| Microservices per domain | Independent scaling/deploys | Distributed transactions for receiving/PO; much more infra and contract work; premature for a 90-day MVP |
| Single process incl. AI/workers | Simplest | Provider latency and OCR CPU would starve API workers; poor failure isolation |

## Consequences
- Cross-module transactions are allowed through public interfaces only.
- Extraction criteria are documented (architecture §12).
- Import rules must be enforced in CI from Prompt 6 onward.
