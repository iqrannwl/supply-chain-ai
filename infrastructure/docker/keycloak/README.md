# Local Keycloak realm (development only)

`realm-scai.json` is imported on first start (`--import-realm`). It holds **synthetic** users only
(CLAUDE.md rule 12). Secrets are not in the file: `${SCAI_...}` placeholders are filled from `.env`
by Keycloak at import time.

| User (username / email)               | Organization (`org_id` claim) | Role in the seeded tenant    |
| ------------------------------------- | ----------------------------- | ---------------------------- |
| `admin` / admin@acme.example          | acme                          | tenant_admin (tenant)        |
| `buyer` / buyer@acme.example          | acme                          | buyer (legal entity ACME-US) |
| `auditor` / auditor@acme.example      | acme                          | auditor (tenant)             |
| `globex-admin` / admin@globex.example | globex                        | tenant_admin (tenant)        |

All use the password in `SCAI_KEYCLOAK_DEV_USER_PASSWORD`. Their Keycloak user ids are fixed so that
`scai-admin seed-dev` can create matching memberships.

Clients: `scai-web` (confidential, Authorization Code + PKCE S256, access tokens carry
`aud=scai-api`, `org_id` and `amr`) and `scai-portal` (supplier portal, `aud=scai-portal`; no portal
users until the supplier module exists). Changing the realm file only takes effect after
`make keycloak-reset`.
