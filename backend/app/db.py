"""Database engine and session dependency."""
from __future__ import annotations

from collections.abc import Iterator

from sqlmodel import Session, SQLModel, create_engine

from .config import settings

_connect_args = {"check_same_thread": False} if settings.database_url.startswith("sqlite") else {}
engine = create_engine(settings.database_url, connect_args=_connect_args)


def init_db() -> None:
    """Create all tables (use Alembic migrations for production PostgreSQL)."""
    from . import models  # noqa: F401  (register tables)

    SQLModel.metadata.create_all(engine)


def get_db() -> Iterator[Session]:
    """FastAPI dependency yielding a DB session."""
    with Session(engine, expire_on_commit=False) as session:
        yield session
