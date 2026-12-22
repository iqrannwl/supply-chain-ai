# infrastructure/docker

Local development environment (Docker Compose) and the container images for every app.
Guide: [docs/engineering/local-environment.md](../../docs/engineering/local-environment.md).

| File                | Purpose                                                             |
| ------------------- | ------------------------------------------------------------------- |
| `compose.yaml`      | Infrastructure services plus the `apps` profile                     |
| `python.Dockerfile` | One recipe for every Python service (`--build-arg APP_PACKAGE=...`) |
| `web.Dockerfile`    | Next.js standalone server                                           |
| `postgres/`         | Postgres 17 + pgvector image and the role/database init script      |
| `minio/`            | Bucket and app-user setup and the app-user policy                   |
| `scripts/`          | RabbitMQ setup and the `.env` generator                             |
