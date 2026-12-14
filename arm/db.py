from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, declarative_base, scoped_session, sessionmaker

Base = declarative_base()

_engine: Engine | None = None
_session_factory: scoped_session | None = None


def _attach_sqlite_pragmas(engine: Engine) -> None:
    """Configure SQLite WAL mode, busy timeout, and foreign keys on connect."""

    @event.listens_for(engine, "connect")
    def _set_sqlite_pragmas(dbapi_connection, _connection_record) -> None:
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute("PRAGMA journal_mode=WAL;")
            cursor.execute("PRAGMA busy_timeout=5000;")
            cursor.execute("PRAGMA foreign_keys=ON;")
        finally:
            cursor.close()


def init_db(db_url: str) -> Engine:
    """Initialize the module-level SQLAlchemy engine and scoped session factory."""
    global _engine, _session_factory

    if _session_factory is not None:
        try:
            _session_factory.remove()
        except RuntimeError:
            # Flask-SQLAlchemy's scoped_session raises outside an app context
            pass
    if _engine is not None:
        _engine.dispose()

    is_sqlite = db_url.startswith("sqlite")
    connect_args = {"check_same_thread": False} if is_sqlite else {}
    engine = create_engine(db_url, connect_args=connect_args)
    if is_sqlite:
        _attach_sqlite_pragmas(engine)

    _engine = engine
    _session_factory = scoped_session(sessionmaker(bind=engine, autoflush=False))
    return engine


def get_engine() -> Engine:
    """Return the initialized SQLAlchemy engine."""
    if _engine is None:
        raise RuntimeError("Database not initialized. Call init_db() first.")
    return _engine


def get_session() -> scoped_session:
    """Return the initialized SQLAlchemy scoped_session registry."""
    if _session_factory is None:
        raise RuntimeError("Database not initialized. Call init_db() first.")
    return _session_factory


@contextmanager
def session_scope() -> Iterator[Session]:
    """Provide a transactional scope around a series of operations."""
    factory = get_session()
    session = factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        factory.remove()


def run_migrations(db_url: str, migrations_dir: str | Path) -> None:
    """Upgrade the target database to Alembic head without requiring Flask."""
    cfg = Config()
    cfg.set_main_option("script_location", str(migrations_dir))
    cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(cfg, "head")


def get_db_revision(db_url: str) -> str | None:
    """Return the current Alembic revision applied to the target database."""
    engine = create_engine(db_url)
    try:
        with engine.connect() as conn:
            return MigrationContext.configure(conn).get_current_revision()
    finally:
        engine.dispose()


def get_head_revision(migrations_dir: str | Path) -> str | None:
    """Return the head Alembic revision from the migrations directory."""
    cfg = Config()
    cfg.set_main_option("script_location", str(migrations_dir))
    script = ScriptDirectory.from_config(cfg)
    return script.get_current_head()
