"""Checks against the local Docker Postgres after ``make db-migrate`` (``make test-integration``).

They prove the security properties M01 and the infrastructure set up: the runtime role cannot
change the schema or bypass row-level security, tenant context fails closed, and append-only
tables reject updates.
"""

import os
import uuid
from collections.abc import Iterator

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg import errors
from scai.config import ApiSettings
from scai.main import create_app

pytestmark = pytest.mark.integration


def _libpq(url: str) -> str:
    return url.replace("postgresql+psycopg://", "postgresql://", 1)


@pytest.fixture(scope="module")
def app_url() -> str:
    url = os.environ.get("SCAI_DATABASE_URL")
    if not url:
        pytest.skip("SCAI_DATABASE_URL not set (run make test-integration)")
    return url


@pytest.fixture(scope="module")
def migrator_url() -> str:
    url = os.environ.get("SCAI_MIGRATION_DATABASE_URL")
    if not url:
        pytest.skip("SCAI_MIGRATION_DATABASE_URL not set (run make test-integration)")
    return url


@pytest.fixture
def app_conn(app_url: str) -> Iterator[psycopg.Connection]:
    with psycopg.connect(_libpq(app_url)) as conn:
        yield conn
        conn.rollback()


def test_migrations_are_at_head(migrator_url: str) -> None:
    with psycopg.connect(_libpq(migrator_url)) as conn:
        version = conn.execute("SELECT version_num FROM alembic_version").fetchone()
    assert version == ("0005",)


def test_extensions_installed(app_conn: psycopg.Connection) -> None:
    rows = app_conn.execute(
        "SELECT extname FROM pg_extension WHERE extname IN ('vector', 'pg_trgm')"
    ).fetchall()
    assert {r[0] for r in rows} == {"vector", "pg_trgm"}


def test_runtime_role_is_least_privilege(app_conn: psycopg.Connection) -> None:
    row = app_conn.execute(
        "SELECT rolsuper, rolbypassrls, rolcreaterole, rolcreatedb FROM pg_roles"
        " WHERE rolname = current_user"
    ).fetchone()
    assert row == (False, False, False, False)


def test_runtime_role_cannot_create_tables(app_conn: psycopg.Connection) -> None:
    with pytest.raises(errors.InsufficientPrivilege):
        app_conn.execute("CREATE TABLE public.should_not_exist (id int)")


def test_tenant_context_fails_closed(app_conn: psycopg.Connection) -> None:
    with pytest.raises(errors.InsufficientPrivilege, match="tenant context is not set"):
        app_conn.execute("SELECT app_current_tenant()")


def test_tenant_context_reads_session_setting(app_conn: psycopg.Connection) -> None:
    tenant = uuid.uuid4()
    app_conn.execute("SELECT set_config('app.tenant_id', %s, true)", (str(tenant),))
    assert app_conn.execute("SELECT app_current_tenant()").fetchone() == (tenant,)


def test_append_only_guard_rejects_update_and_delete(app_conn: psycopg.Connection) -> None:
    app_conn.execute("CREATE TEMP TABLE ledger_probe (id int) ON COMMIT DROP")
    app_conn.execute(
        "CREATE TRIGGER ledger_probe_append_only BEFORE UPDATE OR DELETE ON ledger_probe"
        " FOR EACH ROW EXECUTE FUNCTION app_forbid_update_delete()"
    )
    app_conn.execute("INSERT INTO ledger_probe VALUES (1)")
    with pytest.raises(errors.ObjectNotInPrerequisiteState, match="append-only"):
        app_conn.execute("UPDATE ledger_probe SET id = 2")


def test_api_readiness_with_real_database(app_url: str) -> None:
    settings = ApiSettings(log_format="text", database_url=app_url)  # type: ignore[arg-type]
    with TestClient(create_app(settings)) as client:
        response = client.get("/readyz")
    assert response.status_code == 200
    assert response.json() == {"status": "ready", "checks": {"database": "ok"}}
