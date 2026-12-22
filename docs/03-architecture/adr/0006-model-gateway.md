# ADR-0006 — Provider-independent model gateway

**Status:** Proposed · **Date:** 2026-12-22

## Context
Tenants may approve different providers; costs and capabilities change quickly; customer data must not reach an unapproved provider (FR-AI-01/02).

## Decision
A `model_gateway` Python package inside the `ai-engine` repo area (also used by `document-worker` through the ai-engine internal API) exposes `chat`, `structured_output`, `embed` interfaces. It provides: provider adapters, a capability registry (context size, tool use, structured output, region), selection by task + tenant policy + availability, timeouts/retries/rate limits, redaction hooks, prompt template versioning, and usage reporting (tokens, latency, cost, error) to the API. A **mock provider** is the default in dev and tests. No agent imports a provider SDK directly.

## Alternatives considered
| Option | Why not |
|---|---|
| Call one provider SDK directly | Lock-in, no per-tenant policy point |
| Third-party hosted gateway | Possible later; adds a data processor that each customer must approve. Keep the internal interface so a hosted gateway can become one adapter |

## Consequences
- Lowest-common-denominator interface; provider-specific features are added through capability flags, not leaks into agent code.
- Tenant AI policy is checked by the gateway on every call (deny by default).
