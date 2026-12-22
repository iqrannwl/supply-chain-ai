# Local development environment (Prompt 7)

Docker Compose runs the shared infrastructure locally. Files: [infrastructure/docker/](../../infrastructure/docker/). Use it through the Makefile (`make help`), which always passes `--env-file .env`.

**This setup is for local development only.** The last section lists what changes for staging and production.

## What runs

| Service | Image | Host address (127.0.0.1 only) | Purpose |
|---|---|---|---|
| `postgres` | PostgreSQL 17 + pgvector (built locally, see below) | `:55432` | System of record (ADR-0002) |
| `redis` | `redis:8.4-alpine` | `:56379` | Cache, rate limits, short-lived state |
| `rabbitmq` | `rabbitmq:4.4-management-alpine` | AMQP `:55672`, UI http://127.0.0.1:15672 | Domain events (ADR-0003) |
| `minio` | Chainguard MinIO (digest-pinned) | S3 `:59000`, console http://127.0.0.1:59001 | Document and export storage (ADR-0007) |
| `temporal` | `temporalio/temporal` 1.11.0 CLI dev server (digest-pinned) | gRPC `:7233`, UI http://127.0.0.1:8233 | Durable workflows (ADR-0004) |
| `keycloak` | Keycloak 26.8 dev mode, synthetic realm | http://localhost:58080 (admin console: user `admin`, `SCAI_KEYCLOAK_ADMIN_PASSWORD`) | Local identity provider for sign-in (ADR-0009, [identity-and-access.md](identity-and-access.md)) |
| `rabbitmq-setup`, `minio-setup` | one-shot jobs | — | Create vhost, buckets and least-privilege app users |

Profile `apps` (`make stack-up`) adds the application containers: `migrate` (one-shot), `api` (:8000), `ai-engine` (:8100), `workflow-worker`, `document-worker` and `web` (:3000). Day to day, run the apps on the host with reload (`make dev-api`, `make dev-web`, …) against the containerised infrastructure, and use `stack-up` to check the images.

Ports that clash with something else on your machine can be changed in `.env` (`SCAI_*_HOST_PORT`). The defaults avoid 5432 and 6379 on purpose.

### Choices worth knowing

- **Images come from the AWS ECR Public mirror of Docker Official Images** (`public.ecr.aws/docker/library/...`). They are the same images as Docker Hub, but without Docker Hub's anonymous pull limit, which this setup hit during development.
- **Postgres is built locally** from the official `postgres:17` image plus the `postgresql-17-pgvector` package from the PostgreSQL project's apt repository. The `pgvector/pgvector` image is only on Docker Hub.
- **MinIO:** MinIO stopped publishing community images in 2025. Chainguard rebuilds MinIO from source and publishes it free. Its free tier only offers `:latest`, so the image is pinned by digest; update the digest deliberately. If the licence or availability becomes a problem, the alternatives are SeaweedFS, Garage or RustFS. The app only uses the S3 API, so swapping is a local-only change.
- **Temporal** uses the official CLI dev server (`temporal server start-dev`): one container with the UI built in, state in a SQLite file on a named volume, and the `scai` namespace pre-created. That is the setup Temporal documents for local development. Staging and production use Temporal Cloud (assumption AA-03), so a local multi-service Temporal cluster would only add weight.
- **Not here yet**, although listed in [architecture §10.1](../03-architecture/architecture.md): Keycloak (arrives with authentication, Prompt 9), ClamAV (document upload, Prompt 29), the outbox relay (Prompt 10), and OpenTelemetry/Grafana (Prompt 37). Each joins this compose file in the prompt that needs it.

## First start

```bash
make .env
```

```bash
make infra-up
```

```bash
make db-migrate
```

```bash
make infra-health
```

- `make .env` writes `.env` from `.env.example` with **fresh random passwords** for every service, file mode 600. It refuses to overwrite an existing `.env`. Nothing in the repo contains a usable credential.
- `make infra-up` builds the Postgres image (first run only) and starts the five services. It waits until each one passes its health check, then runs the two setup jobs. A clean start took about 50 seconds the first time, and 20 seconds once the images were cached.
- `make db-migrate` applies the Alembic migrations as `scai_migrator`.
- `make infra-health` prints one line per service.

Then run the apps on the host as usual (`make dev-api`, `make dev-web`). `.env` already points them at the containers.

## Everyday commands

| Command | What it does |
|---|---|
| `make infra-up` | Start the infrastructure (idempotent; re-runs the setup jobs) |
| `make infra-down` | Stop everything. **Data is kept** in named volumes |
| `make infra-ps` | Status and health of every container |
| `make infra-logs` / `make infra-logs s=postgres` | Follow logs for all services or one |
| `make infra-health` | One-line health check per service |
| `make db-migrate` | Apply migrations |
| `make db-seed` | Create the synthetic demo tenants and members matching the Keycloak users (idempotent) |
| `make env-update` | Add settings introduced since your `.env` was created (new random secrets; existing values untouched) |
| `make keycloak-reset` | Re-import the Keycloak realm (deletes Keycloak's local data only) |
| `make db-psql` | psql in the local database as the runtime role `scai_app` |
| `make test-integration` | Integration tests against this environment (after `db-migrate`) |
| `make stack-up` / `make stack-down` | Infrastructure plus all apps in containers |
| `make infra-reset` | **Delete all local data** (every volume), then start again and migrate. Asks for confirmation |

## Database roles and migrations

The init script [postgres/10-roles-and-database.sh](../../infrastructure/docker/postgres/10-roles-and-database.sh) runs once, when the Postgres volume is first created. It creates:

| Role | Can log in | Used for | Key limits |
|---|---|---|---|
| `scai_migrator` | yes | Migrations only (`SCAI_MIGRATION_DATABASE_URL`) | Owns the `scai` database and schema; no superuser |
| `scai_app` | yes | Every running service (`SCAI_DATABASE_URL`) | No superuser, no `BYPASSRLS`, no CREATE on the schema; 30 s statement timeout |
| `scai_platform` | no | Reserved for audited cross-tenant operator jobs; the `scai-admin` CLI uses `scai_migrator` until it exists | — |

It also creates the `vector` and `pg_trgm` extensions, which need superuser.

Migrations live in `apps/api/src/scai/migrations/` and run through `scai-migrate`, a small wrapper around Alembic:

```bash
uv run --env-file .env scai-migrate current
```

```bash
uv run --env-file .env scai-migrate revision -m "add supplier table" --rev-id 0002
```

```bash
uv run --env-file .env scai-migrate downgrade -1
```

Safeguards built into the runner:
- **It refuses to run as a superuser or as `scai_app`.** Tables must be owned by `scai_migrator`, so that `scai_app` stays subject to row-level security.
- **It takes a Postgres advisory lock,** so two migrators starting at once (for example two containers) can't run together.
- **It sets a 10-second lock timeout.**

Migration **M01** (`0001`) sets the default grants for future tables and adds two helpers:
- `app_current_tenant()` returns the tenant from `app.tenant_id`, and raises an error if it isn't set: it fails closed.
- `app_forbid_update_delete()` is the trigger function for append-only tables.

The integration tests check each of these properties against the real database.

If the database was created by an older version of the init script, run `make infra-reset`; the init script only runs on an empty volume.

## Object storage and messaging

- **MinIO buckets:** `scai-documents` and `scai-exports`. Both are private and versioned, and anonymous requests get 403. The app user (`SCAI_S3_ACCESS_KEY_ID`) can only list, read, write and delete objects in those two buckets ([policy](../../infrastructure/docker/minio/app-policy.json)). It can't create buckets or use the admin API. The root user is only for the console.
- **RabbitMQ:** vhost `scai`. The app user `scai_app` has permissions only on that vhost. `scai_admin` is for the management UI. Permission patterns are `.*` within the vhost for now; they get tightened to the exchange and queue naming from [events.md](../05-api/events.md) when the outbox relay lands (Prompt 10).

## Networks

| Network | Members | Why |
|---|---|---|
| `data` | infrastructure, `api`, `migrate`, workers | Everything that needs databases or brokers |
| `edge` | `web`, `api`, `keycloak` | The web tier reaches the API and the identity provider; it can't resolve `postgres` |
| `sessions` | `web`, `redis` | Web sessions only, through the `scai_web` Redis ACL user limited to `web:*` keys |
| `ai` | `ai-engine`, `api` | The AI engine has no route to any data store (ADR-0005). It reaches business data only through the API |

Every published port is bound to `127.0.0.1`, so nothing is reachable from your network.

## Resources

Measured with the full stack running and idle: about **770 MB of RAM** in total. MinIO uses about 320 MB, RabbitMQ about 125 MB, Temporal about 85 MB, and each app 30–65 MB.

Every container has a memory limit; the limits add up to about 5 GB. Give Docker Desktop **at least 4 GB of memory and 2 CPUs**, and about **3 GB of disk** for images (Postgres 0.7 GB, each app image about 0.3 GB) plus your data. Logs rotate at 3 × 10 MB per container.

## Troubleshooting

- **"port is already allocated":** another program uses that port. Change the matching `SCAI_*_HOST_PORT` in `.env`.
- **"run make .env first":** compose was started without `.env`. Run `make .env`.
- **Docker Hub "toomanyrequests":** all images here come from ECR Public, GHCR or Chainguard, so only third-party base images you add later could hit this. Use `docker login`, or the ECR mirror.
- **Migration error "roles scai_app and scai_platform must exist":** the database wasn't created by the init script, for example an old volume. Run `make infra-reset`.

## What must change for production

| Area | Local (this file) | Staging / production (Prompt 8, ADR-0008) |
|---|---|---|
| Secrets | Random values in `.env` on the developer's machine | Secrets manager, injected at runtime; rotated; never in images, env files or logs |
| Postgres | Container, self-built image, init script creates roles | Managed Postgres (RDS) with TLS required, encryption at rest, automated backups and PITR, Multi-AZ. Roles and extensions created by infrastructure as code |
| Redis | `--requirepass` on the command line (visible in `docker inspect`) | Managed Redis with TLS and AUTH/ACL users |
| RabbitMQ | Single node, admin UI on localhost | Managed broker (Amazon MQ) with TLS. Permission patterns narrowed to the `scai.*` exchanges and queues. No default admin in apps |
| Object storage | MinIO, no TLS, root user exists | S3 with KMS encryption, Block Public Access, bucket policies, versioning and lifecycle rules. Access via IAM roles, not static keys |
| Identity | Keycloak dev mode, H2, http, synthetic users | Managed OIDC provider (AA-02) over https; MFA/SSO per tenant; `SCAI_AUTH_ISSUER` must be https (enforced) |
| Temporal | Dev server, SQLite, no auth | Temporal Cloud with mTLS and a namespace per environment |
| Network | Ports on 127.0.0.1, plain HTTP | Private subnets, TLS everywhere, load balancer + WAF in front of `web`/`api` only |
| App settings | `SCAI_ENVIRONMENT=local`, docs on, text logs | `staging`/`production`: JSON logs, a real `SCAI_RELEASE`, `SCAI_EXPOSE_API_DOCS=false` in production (enforced at startup), `SCAI_DATABASE_URL` required |
| Images | Built locally, `:dev` tags | Built in CI, scanned, signed, pushed by digest; base images pinned by digest |
| Resources | Memory limits only | CPU/memory requests and limits, autoscaling, health-check-driven rollout |
