# CI/CD and quality gates (Prompt 8)

Workflows: [.github/workflows/ci.yml](../../.github/workflows/ci.yml) and [deploy.yml](../../.github/workflows/deploy.yml). CI calls the same Makefile targets developers run locally, so a green `make check`, `make test-integration` and `make scan` locally predicts a green pipeline.

## CI pipeline

Runs on every pull request, on pushes to `main`, and on release tags `vX.Y.Z`.

| Job | What it does | Local equivalent |
|---|---|---|
| `python` | `uv sync` from the lockfile (`UV_FROZEN=1`, never re-resolves); ruff lint and format check; import-linter boundaries; mypy strict; pytest with JUnit and coverage reports | `make lint-py typecheck-py test-py` |
| `typescript` | `pnpm install --frozen-lockfile`; ESLint; Prettier; `tsc`; vitest; Next.js build | `make lint-ts typecheck-ts test-ts build` |
| `contract` | Regenerates `openapi.json` and the TS client; fails if either differs from the commit | `make api-check` |
| `integration` | Starts the real Docker services (Postgres + pgvector, Redis, RabbitMQ, MinIO, Temporal) with throwaway credentials; runs the migration checks below; runs integration tests | `make infra-up db-migrate test-integration` |
| `e2e` | Builds and starts the whole stack with throwaway credentials, seeds the synthetic demo data, installs Playwright's Chromium (version from the lockfile) and runs the browser tests; uploads the Playwright report and traces | `make stack-up db-seed test-e2e` |
| `security` | Gitleaks over the **full git history**; Trivy over `uv.lock`, `pnpm-lock.yaml` and Dockerfiles (HIGH/CRITICAL with a fix available fail the build); optional GitHub dependency review on PRs | `make scan` |
| `images` | Builds all five app images and scans each with Trivy. On `main` and release tags only: pushes to GHCR with an SBOM, BuildKit provenance and a **signed GitHub build-provenance attestation** | `make scan-image IMAGE_REF=…` |
| `ci-ok` | Passes only if every job above passed. **Make this the single required status check** | — |

**Reports** (kept 14 days as workflow artifacts):
- `python-reports`: `pytest-unit.xml` and `coverage.xml`
- `integration-reports`: `pytest-integration.xml` and `migrations.sql`, the exact SQL the pending migrations will run, for review

Image digests are listed in each run's summary.

**Integrity of the pipeline itself:**
- Every third-party action is pinned to a full commit SHA, with the release noted in a comment.
- Scanners run as digest-pinned containers, not as third-party actions.
- The default `GITHUB_TOKEN` is read-only. Only the `images` job may write packages and attestations.
- Checkouts don't keep credentials.
- Dependabot ([.github/dependabot.yml](../../.github/dependabot.yml)) proposes weekly updates for actions, uv, pnpm, Dockerfiles and compose images.

### Migration checks (on every PR)

1. **Exactly one Alembic head.** Two branches that both add a migration must be rebased into a line.
2. **Round trip:** upgrade to head, downgrade to base, upgrade again, on a fresh database. Every migration must have a working downgrade.
3. **The SQL is rendered** to `migrations.sql` for the reviewer.
4. **Integration tests** confirm the security properties: role limits, tenant context and the append-only guard.
5. **The runner refuses to run as a superuser or as the app role.** It takes an advisory lock, so two deploys can't migrate at once.

Rules that reviewers enforce (not automated yet):
- **Migrations must be backward compatible with the previous release** (expand/contract). Add before you use; stop using before you drop.
- **Destructive steps** (drop or rename a column or table, a type change that rewrites data) go in a *later* release than the code change that stops using them.
- **Index creation on large tables** uses `CREATE INDEX CONCURRENTLY` in its own migration.

## Publishing

Images are published **only** from a push to `main` or a `vX.Y.Z` tag, never from pull requests:

| Image | Tags |
|---|---|
| `ghcr.io/<owner>/scai-{api,ai-engine,workflow-worker,document-worker,web}` | `sha-<full commit>`, `main` (latest main build), `X.Y.Z` (releases) |

Deployments refer to images by digest. Verify an image's provenance with:

```bash
gh attestation verify oci://ghcr.io/<owner>/scai-api:1.0.0 --repo <owner>/supply-chain-ai
```

The Postgres image in `infrastructure/docker/postgres` is for local development and CI only, and is not published.

## Deployment

[deploy.yml](../../.github/workflows/deploy.yml) runs after CI succeeds:

| Trigger | Environment | Approval |
|---|---|---|
| CI passed on `main` | `staging` | Automatic |
| CI passed on tag `vX.Y.Z` | `production` | **Required reviewer** on the `production` environment |
| Manual run (environment + version) | either | Same rules as above; used for rollback |

Before rolling out, the job verifies that every image has a signed provenance attestation from this repository. Then `deployment/scripts/deploy.sh` runs the release procedure:
1. pin the images to their digests
2. run migrations as a one-off task
3. do a rolling update gated on `/readyz`
4. smoke test
5. record the deployment

**Status:** deployment is **switched off**. The cloud platform is still an open decision (Q-05; AWS ECS is the documented default), so `deploy.sh` exits with an error instead of pretending. The workflow only runs once the repository variable `DEPLOY_ENABLED` is `true`. Implement `deploy.sh` for the chosen platform first.

## Release and rollback

**Release:**
1. Merge to `main`; staging deploys automatically.
2. Verify staging.
3. Tag the commit: `git tag -s vX.Y.Z && git push origin vX.Y.Z`.
4. CI rebuilds and attests the release images.
5. A reviewer approves the production deployment in GitHub.

**Rollback**, in order of preference:
1. **Redeploy the previous version.** Run *Deploy* manually with the previous `X.Y.Z` (or `sha-…`). Images are immutable and already exist, so this takes minutes. Expand/contract migrations mean the previous version still works with the current schema, so **the database stays as it is**.
2. **Turn the feature off** with a feature flag (flags arrive with tenant settings in Prompt 9+), when only one feature is at fault.
3. **Roll forward** with a fix through the normal pipeline, when the problem is in data rather than code.
4. **Database downgrade:** only by a deliberate, reviewed `scai-migrate downgrade`, and never automatically. Point-in-time recovery is the last resort for data damage; it loses writes made after the restore point, so it needs an incident decision.

The ECS deployment circuit breaker (or the platform's equivalent) automatically rolls a service back if its new tasks fail their health checks during a rollout.

## Repository settings to apply (by an admin)

**Branch protection for `main`** (a ruleset is preferred):
- Require a pull request, with **1 approving review** (2 once the team grows). Dismiss stale approvals on new commits. Require review from CODEOWNERS.
- Require the status check **`ci-ok`**, with branches up to date before merging.
- Require linear history. Block force pushes and deletion. Include administrators.
- Require conversation resolution.
- Optional: require signed commits.

**Tag protection:** only maintainers may create `v*` tags.

**Environments:**
- `staging`: deployment branch `main` only.
- `production`: deployment tags `v*` only; **required reviewers** (at least one person other than the author once possible); a 5-minute wait timer.

**Security features:**
- Dependabot alerts and security updates.
- Secret scanning with push protection: free for public repos; for private repos it needs GitHub Advanced Security, and the Gitleaks job covers it meanwhile.
- Private vulnerability reporting.

**Actions settings:**
- Allow only actions pinned to a full SHA, or a selected list.
- Default workflow permissions: **read**.
- Don't let Actions approve pull requests.
- Require approval to run workflows from outside contributors.

## Secrets and variables (names only, never values)

CI needs **no secrets**. It uses the automatic `GITHUB_TOKEN` and generates throwaway infrastructure credentials per run, which are masked in logs.

Deployment uses short-lived OIDC credentials, never stored cloud keys:

| Name | Kind | Scope | Purpose |
|---|---|---|---|
| `DEPLOY_ENABLED` | variable | repository | `true` turns the Deploy workflow on |
| `ENABLE_DEPENDENCY_REVIEW` | variable | repository | `true` turns on GitHub dependency review for PRs (public repo or Advanced Security) |
| `AWS_DEPLOY_ROLE_ARN` | variable | per environment | IAM role assumed through GitHub OIDC (no access keys) |
| `AWS_REGION` | variable | per environment | Region of the environment |

Application runtime secrets live in the cloud secrets manager, are injected into containers at start, and are **never** stored in GitHub:
- `SCAI_DATABASE_URL` (the `scai_app` role) and `SCAI_MIGRATION_DATABASE_URL` (the `scai_migrator` role, for the migration task only)
- `SCAI_REDIS_URL`
- `SCAI_AMQP_URL`
- `SCAI_S3_*` (replaced by an IAM task role in AWS)
- Temporal Cloud mTLS certificate and key
- OIDC client secret (Prompt 9)
- Model provider keys (Prompt 21)

## Not done yet

- **Deployment target:** waits on the cloud decision. Infrastructure as code for it belongs in `deployment/`.
- **End-to-end browser tests (Playwright)** join CI with the first user workflows (Prompt 15).
- **Coverage threshold:** reported but not enforced until there is business code to measure.
- **SAST** (CodeQL or Semgrep): CodeQL is free for public repos. To add when visibility is decided.
