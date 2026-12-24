# Identity, tenant context and authorization (Prompt 9)

How a request becomes "this user, in this tenant, allowed to do this". It implements
[ADR-0009](../03-architecture/adr/0009-identity-oidc.md), [ADR-0010](../03-architecture/adr/0010-tenant-isolation.md),
[ADR-0013](../03-architecture/adr/0013-frontend-bff.md), architecture §4 and API standards §2.

## 1. Sign-in (web BFF)

```
browser ──/auth/login──▶ web ──Authorization Code + PKCE (S256), state, nonce──▶ IdP
browser ◀──httpOnly session cookie── web ◀──code exchange (client secret)── IdP
browser ──page request──▶ web ──Bearer access token──▶ api
```

- The web server (Next.js route handlers in `apps/web/src/app/auth/*`) is the only OIDC client.
  The library is `openid-client` v6.
- Tokens are kept **server-side in Redis** (`web:sess:<id>`, 10 h TTL). The browser gets only an
  opaque 256-bit session id:
  - cookie `scai_session`, or `__Host-scai_session` on https
  - `HttpOnly`, `SameSite=Lax`, and `Secure` on https
- The single-use login state (state, nonce, PKCE verifier, return path) is also in Redis, read with
  `GETDEL` so a callback can't be replayed.
- Post-login redirects accept same-app relative paths only.
- Access tokens are refreshed shortly before they expire. If the IdP refuses the refresh, the
  session ends.
- **Sign out** is a same-origin `POST /auth/logout`: delete the Redis session, clear the cookie,
  then redirect to the IdP's end-session endpoint.
- **Sign out everywhere** (`?everywhere=1`) first calls `POST /api/v1/me:revoke-sessions`.
- Redis access for the web tier is a separate ACL user, `scai_web`:
  - limited to `web:*` keys and to get/set/getdel/del/expire
  - in containers, `web` reaches Redis only over the `sessions` network.

## 2. Token validation (API)

`scai.platform.security.tokens.TokenVerifier` uses PyJWT with the provider's JWKS:
- Keys are cached for 5 minutes, and an unknown key id triggers a refresh.
- Asymmetric algorithms only (RS256 by default).
- Checks: signature, `iss`, `aud`, `exp`, `nbf`, and `iat` (required, at most 1 h old).
- Leeway is 30 s.

| Surface | Path | Audience | Membership kind |
|---|---|---|---|
| Internal app | `/api/v1` | `scai-api` | `internal` |
| Supplier portal | `/portal/v1` (from Prompt 12) | `scai-portal` | `supplier` |

An ID token, a portal token or another client's token is rejected on `/api/v1` because its
audience doesn't match.

## 3. Tenant context: from token to principal

`scai.identity.principals.resolve_principal` maps a token to exactly one membership:

1. `(iss, sub)` → `app_user`. The organization claim (`org_id`; the claim name is configurable with
   `SCAI_AUTH_ORG_CLAIM`) → `organization` → tenant.
2. That runs in the SECURITY DEFINER function `app_resolve_login(issuer, subject, org)`, because the
   tenant isn't known yet. The function returns only that one membership's status fields.
3. The request is refused with **401** when any of these is true:
   - the tenant isn't `active`
   - the user is disabled
   - the membership isn't `active`, or its kind doesn't match the surface
   - the token was issued at or before `membership.sessions_revoked_at`
   - the tenant requires MFA and the token's `amr` has no MFA method (`SCAI_AUTH_MFA_AMR_VALUES`)
4. `SET LOCAL app.tenant_id` (via `set_config(..., true)`) is set inside the request's transaction.
   Role assignments are then loaded into a `Principal` with permission → scopes.

The tenant never comes from a header, path or body. Request schemas forbid unknown fields, so
`tenant_id` in a body gets `400 UNKNOWN_FIELD`. A user in two tenants switches by signing in with
the other organization.

Every protected request runs in one transaction (`identity.dependencies.internal_context`, FastAPI
dependency with `scope="function"`). The steps are:
- Authenticate, then resolve the principal, then run the endpoint.
- **Commit before the response is sent**.
- Any error rolls the transaction back.
- A 403 is then audited as `authz.denied` in a separate transaction.

## 4. Authorization: RBAC + ABAC

- **Roles and permissions** live in the database (`role`, `permission`, `role_permission`), seeded
  by M03 from PRD §4.3. Each module's migration adds its own permission codes.
- `scai.platform.security.permissions.Permission` mirrors them, and a unit test keeps the two in
  sync.
- A **role assignment** has a scope: `tenant`, `legal_entity:<id>`, `site:<id>` or
  `warehouse:<id>`. Warehouse scopes are accepted from Prompt 13 for warehouses that exist in
  the tenant and are not archived ([warehouses.md](warehouses.md)).
- Every endpoint declares `x-permission`, `x-access` and `x-scope` in OpenAPI, and a test fails if
  one doesn't.

Responses follow API standards §2.3:

| Situation | Response |
|---|---|
| Caller has the permission nowhere | `403 FORBIDDEN` (doesn't depend on any record) |
| Record is in another tenant, or outside every scope the caller can read | `404 NOT_FOUND` |
| Record is visible, but the action isn't allowed in its scope | `403 FORBIDDEN`, audited |

- **Lists filter in SQL** with the caller's `ScopeFilter`, never by post-filtering.
- A site-scoped user also sees the legal entity that owns their site.
- Writes go through services (`*/service.py`) that authorize before they touch data.

Rules against privilege escalation (`identity/service.py`):
- Nobody changes their own roles or membership (`SELF_GRANT_FORBIDDEN`).
- `role:assign` must cover the scope being granted, so a legal-entity admin can't grant
  tenant-wide roles or roles elsewhere.
- Supplier roles can't be given to internal members, and the reverse.
- The tenant always keeps one active tenant-wide `tenant_admin`. Removing or deactivating the last
  one gives `409`.
- Creating legal entities and managing members need **tenant-wide** scope.
- A tenant admin has no implicit approval rights (PRD §4.1).

**Supplier portal (NFR-ISO-07).** A supplier principal must carry its one `supplier_id`, taken
from `membership.supplier_id` (added in M08, Prompt 12; there is no separate link table). Portal
code calls `authz.require_own_supplier()`, which gives 404 for any other supplier's record. A
portal member without a supplier, or whose supplier is archived, is refused at sign-in with 401
(`SUPPLIER_NOT_LINKED`, `SUPPLIER_ARCHIVED`). Supplier permissions and the portal boundary:
[suppliers.md](suppliers.md).

## 5. Database defence in depth (RLS)

Every tenant-owned table has `ENABLE ROW LEVEL SECURITY` and a `tenant_isolation` policy:
`tenant_id = app_current_tenant()`, both `USING` and `WITH CHECK`.
- `app_current_tenant()` **raises** when no tenant is set. Forgotten context fails loudly instead of
  returning nothing.
- Repositories also filter by tenant explicitly, so isolation doesn't rest on RLS alone.

| Table kind | Runtime role `scai_app` |
|---|---|
| Tenant-owned (`legal_entity`, `site`, `membership`, `role_assignment`, …) | read/write, always under RLS |
| Global reference (`tenant`, `role`, `permission`, `role_permission`) | read only |
| `app_user` | read; update only `email`, `display_name`, `last_login_at`, `updated_at` |
| `audit_event` | insert and read only (UPDATE/DELETE revoked, plus a trigger guard) |

Composite foreign keys `(tenant_id, x_id)` make it impossible to point a row at another tenant's
row.

## 6. Background jobs and workflows

`scai.shared.job_context`:
- **Sealing.** When the API enqueues work, it seals a `JobContext` (tenant, actor, on-behalf-of,
  correlation id, purpose, expiry) with HMAC-SHA256 using `SCAI_JOB_CONTEXT_KEY`.
- **Key rotation.** `SCAI_JOB_CONTEXT_PREVIOUS_KEY` stays accepted during rotation.
- **Opening.** A worker calls `open_envelope(envelope, keys, expected_purpose=...)`, then
  `database.tenant_transaction(engine, ctx.tenant_id)`. It never reads a tenant from other payload
  fields.
- **Rejection.** Envelopes that are tampered with, expired, malformed or for the wrong purpose are
  rejected; don't retry them.

The first real workflows (Prompt 17+) use this. The integration tests check that a worker reads
only the sealed tenant's rows even when the payload claims another tenant.

## 7. Audit (security-sensitive changes)

Prompt 9 writes `audit_event` rows in the **same transaction** as the change:

| Action | When |
|---|---|
| `org.legal_entity_created` / `_updated` / `_archived`, `org.site_*` | Org structure changes (changed field names only) |
| `role.assigned`, `role.removed` | Role grants (role, scope) |
| `membership.deactivated`, `membership.reactivated` | Member status |
| `auth.sessions_revoked` | Revoke own sessions or another member's |
| `authz.denied` | Any 403 (permission code, resource) |
| `tenant.provisioned`, `membership.created` | Operator CLI (`source='cli'`, `actor_type='system'`) |

Prompt 10 added rejected sign-ins, audited 404s, the platform audit log, reading, export and
retention. [audit.md](audit.md) covers the whole audit model, including what isn't captured.

## 8. Operator commands

`scai-admin` (runs as the schema owner, so operators only):
- `provision-tenant` creates an active tenant mapped to an IdP organization, plus its first
  tenant admin.
- `seed-dev` creates the synthetic demo tenants that match the local Keycloak users (`make
  db-seed`). It refuses to run outside `local`/`test`.

## 9. Local identity provider

Keycloak 26 runs in Docker on http://localhost:58080. The realm `scai` is imported from
[infrastructure/docker/keycloak](../../infrastructure/docker/keycloak/README.md) and has synthetic
users only.
- `KC_HOSTNAME` pins the token issuer to `http://localhost:58080/realms/scai`.
- Containers use the back-channel address `http://keycloak:8080` for discovery, token exchange and
  JWKS.
- The web BFF checks that the issuer in the discovered metadata is still the public one.

## 10. Tests

| Area | Where |
|---|---|
| Token rules, scope math, 403 vs 404, supplier guard, job context, permission sync, every route declares auth | `apps/api/tests/test_security_unit.py` |
| Missing, bad, other-key, wrong-audience and supplier tokens; cross-tenant reads/writes (404); IDOR across legal entities and sites; role escalation; last-admin rule; stale sessions; deactivation; MFA; tenant id in body; missing tenant context; RLS; global table grants; append-only audit; worker isolation; pooled-connection tenant leak | `apps/api/tests/integration/test_auth.py` |
| BFF settings, same-origin logout guard, open-redirect guard | `apps/web/src/lib/auth/config.test.ts` |

Browser tests (Playwright) for the sign-in flow arrive with the UI foundation (Prompt 15). Prompt 9
was checked by hand in a browser against the containerised stack.

## 11. Known limitations and production work

- **Production IdP is still open (AA-02).** Moving from Keycloak is configuration: issuer, JWKS,
  org claim name, audience mappers, `amr`.
- **Operator CLI uses the schema-owner connection.** A dedicated, audited `scai_platform` login role
  must replace it before production (Prompt 39/40).
- **Idempotency keys** are not enforced yet: `role-assignments` POST is idempotent by design, but
  the `idempotency_key` table arrives with Prompt 10.
- **Invitations and teams** have tables (M03) but no endpoints yet. Invitations need e-mail
  (Prompt 33); teams come with approvals (Prompt 20).
- **Session refresh** is de-duplicated per web process only. With several web replicas, two
  concurrent refreshes can race, and the loser signs the user out. A Redis lock comes when the web
  tier is scaled out.
- **Revoked sessions:** a new token issued in the same second as a revocation is also refused; the
  user retries.
- **Cursor pagination:** cursors are opaque but not signed. They only move within rows the caller's
  scope already allows.
- **Audit `ip_hash`** is taken from the TCP peer. Behind the web BFF that's the web server, so it
  stays coarse until the BFF forwards a signed client-IP header and the API trusts it only from the
  BFF (Prompt 39).
- **Back-channel logout** from the IdP to the BFF (session ended at the IdP ends the app session) is
  not wired. The BFF session still ends at its next token refresh.
