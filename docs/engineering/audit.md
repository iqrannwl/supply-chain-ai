# Audit and security events (Prompt 10)

What the platform records about who did what, where it goes, who can read it, and what it does
**not** guarantee. It implements PRD BR-GLB-10 and §11.2–11.3, and data dictionary `audit_event` /
`platform_audit_event`. How sign-in and permissions work is in
[identity-and-access.md](identity-and-access.md).

## 1. Two logs

| Log | Table | Holds | Who reads it |
|---|---|---|---|
| Tenant audit log | `audit_event` (row-level security) | Everything that happens inside one tenant, including denied attempts and rejected sign-ins of its members | `tenant_admin` and `auditor` with **tenant-wide** `audit:read`, via the API |
| Platform audit log | `platform_audit_event` (global) | Security events with no tenant (a genuine token from an unknown organization), and every operator action (tenant provisioning, retention purge) | Platform security only, directly in the database. The app can insert, never read |

Each record has:
- tenant, time and actor: actor type, actor id, and the on-behalf-of user for AI
- action, resource type and resource id
- outcome (`success`, `denied`, `failed`) and a reason code
- correlation id (matches the `X-Correlation-Id` response header and the logs)
- source (`web`, `api`, `portal`, `worker`, `integration`, `ai`, `cli`)
- salted IP hash
- a small, redacted `change_summary`

## 2. Recording: one service for every module

`scai.audit.recorder` is the only way to write audit events:

| Function | Use for | Actor |
|---|---|---|
| `record(ctx, action, ...)` | Requests by signed-in users | `user` or `supplier_user`, from the verified principal |
| `record_for_job(conn, job_context, ...)` | Background workers, AI runs, integrations | From the HMAC-signed `JobContext`: `system`, `ai_agent`, `integration`, plus `on_behalf_of_user_id` |
| `record_platform(conn, ...)` | Events with no tenant | Usually `system` |

Rules:
- **Same transaction.** An audited change and its audit record commit or roll back together.
  Denied attempts and rejected sign-ins are written in their own short transaction after the
  request's transaction has rolled back, so the denial is kept.
- **Catalogue.** The action must be listed in `scai.audit.catalog`; anything else raises an error.
  The catalogue already lists the actions planned for suppliers, inventory, requisitions, approvals,
  POs, document review, AI tools and integrations, each with the prompt that will start recording
  it. A unit test fails if code records an action that isn't catalogued.
- **Redaction.** Every `change_summary` passes through `scai.audit.redaction.safe_summary`:
  - values under secret-sounding keys (password, token, secret, API key, cookie, credential,
    private key, authorization, OTP/PIN) become `[redacted]`
  - values that look like a JWT or a PEM private key are redacted too
  - depth, number of keys and list items, and string length are capped, and the whole summary is
    at most 4 KB

  This is a safety net. Callers still pass only field names, ids and non-sensitive old/new
  values.

## 3. What is captured

| Area | Actions | Since |
|---|---|---|
| Sign-in | `auth.login_rejected` when a genuine token grants no access. Reason codes: `NO_ORG_CLAIM`, `NO_MEMBERSHIP`, `TENANT_INACTIVE`, `USER_DISABLED`, `MEMBERSHIP_INACTIVE`, `WRONG_SURFACE`, `SESSION_REVOKED`, `MFA_REQUIRED`, `SUPPLIER_NOT_LINKED`. Written to the tenant log when the tenant is known, otherwise to the platform log | 10 |
| Sessions | `auth.sessions_revoked` | 9 |
| Authorization | `authz.denied` (every 403, with the missing permission) and `authz.not_visible` (every 404 for a record the caller can't see: missing, out of scope, or in another tenant; TC-SEC-01) | 9 / 10 |
| Tenant | `tenant.provisioned` (also platform log), `tenant.settings_updated` (old and new values) | 9 / 10 |
| Org structure | `org.legal_entity_*`, `org.site_*` (changed field names) | 9 |
| Members and roles | `membership.created/deactivated/reactivated`, `role.assigned/removed` | 9 |
| Audit log | `audit.exported` (format, row count, filters), `audit.purged` (rows deleted; also platform log) | 10 |
| Catalog, suppliers, inventory, procurement, approvals, documents, AI, integrations | Listed in the catalogue; recorded from the prompt that builds each module | 11–35 |

## 4. What is **not** captured

- **Successful sign-ins.** These happen at the identity provider and are kept in its event log.
  The API updates `app_user.last_login_at` at most every 5 minutes.
- **Forged, expired or malformed tokens.** These are written to the application log
  (`scai.security`, `security_event=token_rejected`) without the token, not to the database.
  Anyone can send garbage tokens, and storing them would let an attacker fill the database.
- **Repeated identical rejections.** The same subject rejected for the same reason is recorded at
  most once a minute per API process, so an open browser tab of a deactivated user doesn't write a
  row per request.
- **Reads.** Ordinary reads, including reads of the audit log, aren't audited; exports are.
- **Payloads.** Request and response bodies, tokens, passwords and secrets are never stored. IP
  addresses are kept only as a salted HMAC. Behind the web BFF, that is the BFF's address until
  Prompt 39 forwards the client IP.

## 5. Reading and exporting

| Endpoint | Permission | Notes |
|---|---|---|
| `GET /api/v1/audit-events` | tenant-wide `audit:read` | Newest first, cursor paging (≤ 200 per page). Filters: `actor_id`, `action` (exact, or prefix such as `auth.*`), `resource_type`, `resource_id`, `outcome`, `source`, `occurred_from` / `occurred_to` (with a timezone; `to` is exclusive) |
| `GET /api/v1/audit-events/{id}` | tenant-wide `audit:read` | Another tenant's id returns 404, which is itself recorded |
| `GET /api/v1/audit-events:export` | tenant-wide `audit:read` | CSV (default) or `format=ndjson`, as an attachment, with the same filters. `occurred_from` and `occurred_to` are required; at most 366 days and 50,000 rows. Cells that would start a spreadsheet formula are prefixed with `'`. Every export is audited |

Larger exports and the full tenant data export on exit come with Prompts 40/43, as an asynchronous
export to object storage.

## 6. Retention

- `tenant_settings.audit_retention_days` defaults to 2,555 days (7 years). The database enforces
  365–36,500.
- Tenant admins read it with `GET /api/v1/tenant/settings` and change it with
  `PATCH /api/v1/tenant/settings` (`tenant:configure`, tenant-wide, `If-Match` required). Changes
  are audited with old and new values.
- **Purging.** `scai-admin audit-purge` is an operator command and runs nothing automatically:
  - `scai-admin audit-purge --tenant <slug>` counts expired events (dry run).
  - `scai-admin audit-purge --all-tenants --apply` deletes them in batches through
    `app_purge_expired_audit()`, and records `audit.purged` in both logs.
- Scheduling the purge (a Temporal schedule) is left for operations (Prompt 37). Until then
  nothing is ever deleted unless an operator runs `--apply`.

## 7. Tamper resistance (what is actually enforced)

Enforced by the database and covered by integration tests:

| Who | Can | Cannot |
|---|---|---|
| Runtime role `scai_app` | Insert audit events **for its current tenant only** (RLS `WITH CHECK`); read its tenant's events; insert platform events | Update, delete or truncate `audit_event`; read, update or delete `platform_audit_event`; disable or drop the trigger; run the purge; bypass the trigger by setting the purge flag |
| Schema owner `scai_migrator` | Delete events **older than the tenant's retention period**, and only while the purge flag is set (the purge function sets it) | Update any audit event; delete any event still inside retention, even with the purge flag |

**This is not cryptographic immutability.** The schema owner, or a database superuser, could drop
the trigger or edit rows; nothing chains or signs the records. Protection against a compromised
database administrator needs external controls: restricted owner credentials (the CLI moves to a
dedicated `scai_platform` role before production), database activity logging, and shipping audit
events to write-once storage (S3 Object Lock). Those are decided in Prompts 39–40 and aren't
claimed here.

## 8. Tests

| What | Where |
|---|---|
| Catalogue format and coverage, refusing unknown actions, redaction rules and limits, CSV formula escaping, auditable 404s | `apps/api/tests/test_audit_unit.py` |
| Who may read (incl. scoped `audit:read` refused), tenant isolation of reads, filters and paging, bad filters, cross-tenant 404 audited (TC-SEC-01), rejected sign-ins (tenant and platform log, throttling), forged tokens not stored, retention setting (validation, `If-Match`, permission, audit), export (CSV, NDJSON, limits, audited), tamper resistance for both roles, purge (dry run, only expired rows, recorded), worker/AI actor with on-behalf-of and redaction | `apps/api/tests/integration/test_audit.py` |
