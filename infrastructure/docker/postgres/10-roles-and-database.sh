#!/bin/sh
# Runs once, when the Postgres data volume is first created (docker-entrypoint-initdb.d).
# Creates the roles and database from ADR-0010 / ERD M01. Schema objects (functions, grants)
# are created by the Alembic migration M01, running as scai_migrator.
#   scai_migrator — owns the schema; used only by migrations.
#   scai_app      — runtime role: no superuser, no BYPASSRLS, no CREATE on the schema.
#   scai_platform — cross-tenant maintenance; NOLOGIN until its use is defined (Prompt 9).
# Extensions that need superuser are created here; in managed Postgres the platform team does it.
set -eu

: "${SCAI_DB_MIGRATOR_PASSWORD:?missing}"
: "${SCAI_DB_APP_PASSWORD:?missing}"

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname postgres \
  -v migrator_pw="$SCAI_DB_MIGRATOR_PASSWORD" -v app_pw="$SCAI_DB_APP_PASSWORD" <<'SQL'
CREATE ROLE scai_migrator LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS PASSWORD :'migrator_pw';
CREATE ROLE scai_app LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS PASSWORD :'app_pw'
  CONNECTION LIMIT 100;
CREATE ROLE scai_platform NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE;
CREATE DATABASE scai OWNER scai_migrator ENCODING 'UTF8' TEMPLATE template0;
REVOKE ALL ON DATABASE scai FROM PUBLIC;
GRANT CONNECT, TEMPORARY ON DATABASE scai TO scai_app;
GRANT CONNECT ON DATABASE scai TO scai_platform;
ALTER ROLE scai_app SET statement_timeout = '30s';
ALTER ROLE scai_app SET idle_in_transaction_session_timeout = '60s';
SQL

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname scai <<'SQL'
ALTER SCHEMA public OWNER TO scai_migrator;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pg_trgm;
SQL

echo "scai roles, database and extensions created"
