# PostgreSQL 17 + pgvector, built from the official image (pulled from the AWS ECR Public mirror of
# Docker Official Images to avoid Docker Hub's anonymous pull limits). pgvector comes from the
# PostgreSQL project's own apt repository, which the official image already trusts.
FROM public.ecr.aws/docker/library/postgres:17

RUN apt-get update \
 && apt-get install -y --no-install-recommends "postgresql-${PG_MAJOR}-pgvector" \
 && rm -rf /var/lib/apt/lists/*

# Run as the unprivileged postgres user from the start (the entrypoint supports this).
USER postgres
