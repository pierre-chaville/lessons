import logging
import os

from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import SQLAlchemyError
from sqlmodel import Session, create_engine

from app.core.settings import BACKEND_DIR

logger = logging.getLogger(__name__)

DATABASE_URL = os.getenv("DATABASE_URL") or os.getenv("DATBASE_URL")
if not DATABASE_URL:
    raise RuntimeError("DATABASE_URL is not set (or DATBASE_URL). Check your .env.")


def database_url(value: str) -> URL:
    """Name the driver of a plain `postgresql://` URL: SQLAlchemy 2.1 uses psycopg 3 by default, we install psycopg2."""
    url = make_url(value)
    return url.set(drivername="postgresql+psycopg2") if url.drivername == "postgresql" else url


# Create engine
engine = create_engine(database_url(DATABASE_URL), echo=False)


def check_schema_version() -> bool:
    """Log an error when the migrations of this version have not been applied. Never changes the schema."""
    expected = set(ScriptDirectory(str(BACKEND_DIR / "alembic")).get_heads())
    try:
        with engine.connect() as connection:
            current = set(MigrationContext.configure(connection).get_current_heads())
    except SQLAlchemyError:
        logger.exception("Could not read the schema version of the database")
        return False
    if current == expected:
        return True
    logger.error(
        "The database schema is at version %s but this code expects %s. Run 'alembic upgrade head' in backend/.",
        ", ".join(sorted(current)) or "none",
        ", ".join(sorted(expected)),
    )
    return False


def get_session():
    """Get database session"""
    with Session(engine) as session:
        yield session
