"""Column factories for SQLAlchemy Core tables that mirror the hand-written migrations."""

from sqlalchemy import Column, DateTime, Integer, Uuid


def standard_columns() -> list[Column[object]]:
    return [
        Column("created_at", DateTime(timezone=True), nullable=False),
        Column("created_by", Uuid, nullable=True),
        Column("updated_at", DateTime(timezone=True), nullable=False),
        Column("updated_by", Uuid, nullable=True),
        Column("version", Integer, nullable=False),
    ]
