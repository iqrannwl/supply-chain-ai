# ADR-0009 — Identity via standard OIDC; provider pluggable

**Status:** Proposed · **Date:** 2026-12-22

## Context
Enterprise distributors will ask for SSO; we must not store passwords (FR-TEN-03); supplier users are external.

## Decision
SupplyChain AI is an OIDC relying party only (Authorization Code + PKCE via the web BFF; JWT access tokens validated by the API via JWKS). Users map by `(issuer, subject)`; tenant comes from an organization claim validated against a membership row. Separate audiences/clients for internal app, supplier portal and AI on-behalf-of tokens. Local dev uses **Keycloak** in Docker.

Production provider is open **[CONFIRM AA-02]**. Selection criteria: organizations/multi-tenant model, per-tenant enterprise SSO (SAML + OIDC), MFA, SCIM later, token exchange or equivalent for on-behalf-of, data region, price per MAU. Shortlist to evaluate: a managed B2B identity provider (e.g. Auth0 Organizations, WorkOS, Microsoft Entra External ID) or self-hosted Keycloak.

## Consequences
App code depends only on standard OIDC/JWT libraries; switching providers is configuration plus claim mapping. Authorization (roles/scopes) is kept in our DB, not in the IdP.
