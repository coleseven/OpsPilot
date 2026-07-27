"""Engine/session construction with conservative transaction behavior."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker

from .base import Base

SessionFactory = sessionmaker[Session]


def create_engine_and_session_factory(
    database_url: str,
    *,
    echo: bool = False,
) -> tuple[Engine, SessionFactory]:
    """Create an engine and a non-expiring SQLAlchemy 2 session factory."""

    connect_args = (
        {
            "check_same_thread": False,
            # Python's legacy SQLite transaction mode can commit a SAVEPOINT
            # independently when no BEGIN was emitted for a preceding SELECT.
            # Disable it so nested claim savepoints remain inside the outer UoW.
            "autocommit": False,
        }
        if database_url.startswith("sqlite")
        else {}
    )
    engine = create_engine(database_url, echo=echo, connect_args=connect_args)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    return engine, factory


def create_all(engine: Engine) -> None:
    """Create all tables for unit tests and ephemeral local environments."""

    Base.metadata.create_all(engine)


@contextmanager
def session_scope(factory: SessionFactory) -> Iterator[Session]:
    """Commit a unit of work or roll it back atomically on any exception."""

    session = factory()
    try:
        yield session
        session.commit()
    except BaseException:
        session.rollback()
        raise
    finally:
        session.close()
