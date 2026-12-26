"""More requests than database connections must queue, not fail (D-49)."""

import asyncio
from collections.abc import Iterator
from pathlib import Path

import anyio
import anyio.to_thread
import httpx2
import pytest
from sqlalchemy import create_engine

from app.db import POOL_RESERVE, SessionLocal, engine, init_db, request_slots
from app.main import create_app


@pytest.fixture
def two_connections() -> Iterator[None]:
    """The app's sessions on a pool of 2 that gives up after 2 s instead of 30."""
    init_db()
    small = create_engine(
        engine.url, pool_size=2, max_overflow=0, pool_timeout=2, connect_args={"check_same_thread": False}
    )
    SessionLocal.configure(bind=small)
    try:
        yield
    finally:
        SessionLocal.configure(bind=engine)
        small.dispose()


@pytest.mark.anyio
async def test_a_crowd_larger_than_the_pool_is_served(two_connections: None, tmp_path: Path) -> None:
    app = create_app()
    app.state.db_slots = anyio.Semaphore(1)
    limiter = anyio.to_thread.current_default_thread_limiter()
    before, limiter.total_tokens = limiter.total_tokens, 3  # few worker threads: the deadlock shows at once
    try:
        transport = httpx2.ASGITransport(app=app, raise_app_exceptions=False)
        async with httpx2.AsyncClient(transport=transport, base_url="http://localhost", timeout=60) as http:
            body = {"diet": "veg", "allergens": [], "city": "Pune"}
            token = (await http.post("/api/eval/token", json=body)).json()["token"]
            auth = {"Authorization": f"Bearer {token}"}
            replies = await asyncio.gather(*(http.get("/api/conversations", headers=auth) for _ in range(30)))
    finally:
        limiter.total_tokens = before
    assert [r.status_code for r in replies] == [200] * 30


def test_requests_leave_connections_for_the_rest(monkeypatch: pytest.MonkeyPatch) -> None:
    assert request_slots() == 5 + 10 - POOL_RESERVE
    from app import db

    monkeypatch.setattr(db._settings, "db_pool_size", 2)
    monkeypatch.setattr(db._settings, "db_max_overflow", 0)
    assert request_slots() == 1  # never zero: nothing could be served
