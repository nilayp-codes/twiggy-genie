"""SQLAlchemy engine and session helpers (sync, per TRD §1)."""

from collections.abc import Iterator

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import get_settings

_url = get_settings().database_url
# SQLite needs this flag because FastAPI runs sync code in worker threads.
_args: dict[str, object] = {}
if _url.startswith("sqlite"):
    _args = {"check_same_thread": False}
else:
    # Neon's pooled endpoint is pgbouncer; turn off psycopg's server-side prepared statements.
    _args = {"prepare_threshold": None}
engine = create_engine(_url, connect_args=_args, pool_pre_ping=True)
SessionLocal = sessionmaker(engine, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


def get_db() -> Iterator[Session]:
    with SessionLocal() as session:
        yield session


def init_db() -> None:
    # No Alembic (TRD §1): create_all is enough for a 6-day build.
    from app import models  # noqa: F401  (registers tables on Base)

    Base.metadata.create_all(engine)
