"""SQLAlchemy engine and session helpers (sync, per TRD §1)."""

from collections.abc import AsyncIterator

import anyio
import anyio.to_thread
from fastapi import Request
from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import get_settings

# Connections kept free for code that opens its own session and closes it within one worker-thread job
# (MCP tools, chat saves, order stream reads).
POOL_RESERVE = 5

_settings = get_settings()
_url = _settings.database_url
# SQLite needs this flag because FastAPI runs sync code in worker threads.
_args: dict[str, object] = {}
if _url.startswith("sqlite"):
    _args = {"check_same_thread": False}
else:
    # Neon's pooled endpoint is pgbouncer; turn off psycopg's server-side prepared statements.
    _args = {"prepare_threshold": None}
engine = create_engine(
    _url, connect_args=_args, pool_pre_ping=True,
    pool_size=_settings.db_pool_size, max_overflow=_settings.db_max_overflow,
)  # fmt: skip
SessionLocal = sessionmaker(engine, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


def request_slots() -> int:
    """How many REST requests may hold a session at once."""
    return max(1, _settings.db_pool_size + _settings.db_max_overflow - POOL_RESERVE)


async def get_db(request: Request) -> AsyncIterator[Session]:
    """The request's session, once there is room for it (D-49).

    FastAPI keeps a `def` route's session, and so its connection, until the reply has been built, and
    building it needs a worker thread. With more requests than connections, every thread ends up waiting
    for a connection and none is left to finish the requests that hold one. So a request waits here, on
    the event loop, holding neither.
    """
    async with request.app.state.db_slots:
        session = SessionLocal()
        try:
            yield session
        finally:
            with anyio.CancelScope(shield=True):  # its own limiter: closing must not queue for a thread
                await anyio.to_thread.run_sync(session.close, limiter=anyio.CapacityLimiter(1))


def init_db() -> None:
    # No Alembic (TRD §1): create_all is enough for a 6-day build.
    from app import models  # noqa: F401  (registers tables on Base)

    Base.metadata.create_all(engine)
