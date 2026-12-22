"""Database engine for the API process.

The API connects as `scai_app` (no superuser, no BYPASSRLS, no DDL). Migrations run separately as
`scai_migrator` via ``scai-migrate``. Every query on tenant-owned tables runs inside
``tenant_transaction`` so PostgreSQL row-level security applies (ADR-0010).
"""

import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from sqlalchemy import MetaData, Row, text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, create_async_engine

from scai.platform.health import ReadinessCheck


def create_engine(url: str, *, application_name: str = "scai-api") -> AsyncEngine:
    return create_async_engine(
        url,
        pool_pre_ping=True,
        pool_size=5,
        max_overflow=10,
        pool_timeout=5,
        connect_args={"connect_timeout": 3, "application_name": application_name},
    )


def readiness_check(engine: AsyncEngine) -> ReadinessCheck:
    async def check() -> bool:
        async with engine.connect() as connection:
            await connection.execute(text("SELECT 1"))
        return True

    return check


metadata = MetaData()


@asynccontextmanager
async def tenant_transaction(
    engine: AsyncEngine, tenant_id: uuid.UUID
) -> AsyncIterator[AsyncConnection]:
    """One transaction with the tenant set for row-level security (``SET LOCAL`` semantics: the
    setting ends with the transaction, so a pooled connection never leaks it to the next user)."""
    async with engine.begin() as connection:
        await set_tenant(connection, tenant_id)
        yield connection


async def set_tenant(connection: AsyncConnection, tenant_id: uuid.UUID) -> None:
    await connection.execute(
        text("SELECT set_config('app.tenant_id', :tenant, true)"), {"tenant": str(tenant_id)}
    )


# A result row of any shape (SQLAlchemy 2.1 types rows with a variadic tuple of column types).
type DbRow = Row[*tuple[Any, ...]]
