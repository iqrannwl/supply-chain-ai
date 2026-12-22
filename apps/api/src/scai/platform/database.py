"""Database engine for the API process.

The API connects as `scai_app` (no superuser, no BYPASSRLS, no DDL). Migrations run separately as
`scai_migrator` via ``scai-migrate``. Sessions, tenant context and repositories arrive in Prompt 9.
"""

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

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
