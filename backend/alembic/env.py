"""Alembic environment: runs the migrations on the database of DATABASE_URL."""

import logging
from logging.config import fileConfig

from alembic import context
from sqlalchemy import text
from sqlmodel import SQLModel

import app.models  # noqa: F401  (registers the tables in SQLModel.metadata)
from app.core.database import engine

# Any fixed number: two migrations started together run one after the other.
MIGRATION_LOCK_ID = 7_264_001

# Tables used through SQL only, without a model: autogenerate must not drop them.
TABLES_WITHOUT_MODEL = {"lesson_chunk"}

if context.config.config_file_name:
    fileConfig(context.config.config_file_name, disable_existing_loggers=False)

logger = logging.getLogger("alembic.env")


def include_name(name: str | None, type_: str, _parent_names: dict) -> bool:
    return not (type_ == "table" and name in TABLES_WITHOUT_MODEL)


def run_migrations() -> None:
    """Run the migrations in one transaction: if one fails, nothing changes."""
    logger.info("Database: %s on %s", engine.url.database, engine.url.host)
    with engine.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=SQLModel.metadata,
            include_name=include_name,
        )
        with context.begin_transaction():
            if connection.dialect.name == "postgresql":
                connection.execute(text("SELECT pg_advisory_xact_lock(:id)"), {"id": MIGRATION_LOCK_ID})
            context.run_migrations()


if context.is_offline_mode():
    raise RuntimeError("--sql is not supported: the baseline needs to read the database.")
run_migrations()
