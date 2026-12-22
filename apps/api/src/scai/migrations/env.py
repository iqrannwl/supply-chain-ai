"""Alembic environment. Invoked through ``scai-migrate``, which supplies the database URL."""

from alembic import context
from sqlalchemy import Connection, create_engine, pool, text

LOCK_KEY = "scai-migrations"


def _guard_role(connection: Connection) -> None:
    """Refuse to migrate as a superuser or the runtime role: objects must be owned by
    scai_migrator so that scai_app stays subject to row-level security."""
    row = connection.execute(
        text("SELECT current_user, rolsuper FROM pg_roles WHERE rolname = current_user")
    ).one()
    if row.rolsuper or row.current_user == "scai_app":
        raise RuntimeError(
            f"refusing to run migrations as {row.current_user!r}; use the scai_migrator role"
        )


def run_migrations_offline() -> None:
    context.configure(
        url=context.config.attributes["database_url"],
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    engine = create_engine(context.config.attributes["database_url"], poolclass=pool.NullPool)
    with engine.connect() as connection:
        _guard_role(connection)
        connection.execute(text("SET lock_timeout = '10s'"))
        # SQLAlchemy 2 autobegins on the queries above; end that transaction so Alembic opens
        # (and commits) its own. Otherwise Alembic joins it and the work is rolled back on close.
        connection.commit()
        context.configure(connection=connection, target_metadata=None)
        with context.begin_transaction():
            # One migrator at a time (e.g. two containers starting together).
            connection.execute(
                text("SELECT pg_advisory_xact_lock(hashtext(:key))"), {"key": LOCK_KEY}
            )
            context.run_migrations()
    engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
