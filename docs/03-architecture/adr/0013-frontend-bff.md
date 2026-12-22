# ADR-0013 — Next.js frontend with server-side BFF; supplier portal in the same app

**Status:** Proposed · **Date:** 2026-12-22

## Decision
Next.js (App Router, TypeScript, Tailwind, shadcn/ui). Tokens stay on the server: the Next.js server holds the session (httpOnly cookie) and calls the API with the user's access token; the browser never sees access tokens. Server Components fetch via the generated client; mutations via server actions/route handlers with CSRF protection. The supplier portal is a separate route group (`/portal`) with its own OIDC client, cookie name, layout and rate limits; it uses only portal API endpoints. AI chat streams via a route handler that proxies to `ai-engine` with an on-behalf-of token.

## Alternatives considered
Separate SPA calling the API directly (tokens in browser; weaker CSRF/XSS posture) · separate portal app (duplicated design system and pipeline; can split later if needed).

## Consequences
Authoritative calculations (balances, comparisons, KPIs) always come from the API; the UI only formats them.
