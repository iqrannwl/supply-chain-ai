# ADR-0005 — LangGraph orchestrator in a separate ai-engine; tools executed only by the API

**Status:** Proposed · **Date:** 2026-12-22

## Context
AI must be useful but must never bypass authorization, tenant isolation, business rules or approvals (Prompt 0.1, FR-AI-08). Model calls are slow and failure-prone and should not tie up API workers.

## Decision
- `ai-engine` is a separate deployable and codebase using LangGraph with an explicit typed state, bounded budgets, and checkpointing to its own `ai_runtime` schema (tenant id on every row, RLS).
- It has **no dependency on domain code and no credentials for business tables**. It calls the API's `POST /api/v1/ai/tools/{tool}:execute` with an on-behalf-of token for the user.
- The API's `ai_tools` module owns the agent and tool registries, validates arguments against registered schemas, runs the **policy layer** (allow/deny/needs_approval), executes the tool by calling the same domain services as the UI, and records `ToolExecution` + `PolicyDecision` + audit.
- MVP registers only `read` and `draft` risk tools.

## Alternatives considered
| Option | Why not |
|---|---|
| Agents inside the API process with direct service access | Easier, but a bug or prompt injection path is one function call away from domain writes; long model calls block API workers |
| Agents generate SQL / call arbitrary endpoints | Violates rules 8–9 of the engineering rules |
| No framework (hand-written loop) | Possible, but LangGraph gives checkpoints, interrupts for human approval and tracing hooks we would otherwise build |

## Consequences
- An extra network hop per tool call (acceptable: tool p95 budget 10 s).
- Clear security boundary that is testable: adversarial tests target the API endpoint directly.
- LangGraph is replaceable because tools and policy live in the API.
