# tests/e2e

Playwright browser tests for user workflows, run against the Docker stack.

```bash
make stack-up        # API, web, Keycloak and the rest, with demo data (make db-seed)
make test-e2e        # signs in as the demo users and runs the specs
```

- Users and their password are the synthetic demo users in
  `infrastructure/docker/keycloak/realm-scai.json`; `make test-e2e` reads the password from `.env`.
- `E2E_BASE_URL` defaults to `http://localhost:3000`; set it when the web app runs elsewhere.
- `E2E_CHANNEL=chrome` uses an installed Google Chrome instead of Playwright's own Chromium
  (`pnpm --filter @scai/e2e exec playwright install chromium`).
- Specs: `specs/catalog.spec.ts` (Prompt 11) — create, find, edit and deactivate a product; field
  errors; read-only users see no change controls.
