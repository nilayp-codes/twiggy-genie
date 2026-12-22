"""verify_token must not do its database work on the event-loop thread (the agent shares that loop)."""

import threading
import time
from typing import Any

import pytest

from app import mcp_server
from app.auth import create_token

pytestmark = pytest.mark.anyio


async def test_user_lookup_runs_on_a_worker_thread(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[int] = []

    def fake_lookup(user_id: str) -> bool:
        seen.append(threading.get_ident())
        return True

    monkeypatch.setattr(mcp_server, "user_exists", fake_lookup)
    access = await mcp_server.JWTVerifier().verify_token(create_token("u-1"))
    assert access is not None and access.client_id == "u-1"
    assert seen and seen[0] != threading.get_ident()


async def test_deleted_user_and_bad_token_are_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(mcp_server, "user_exists", lambda _id: False)
    verifier = mcp_server.JWTVerifier()
    assert await verifier.verify_token(create_token("u-2")) is None
    assert await verifier.verify_token("not-a-token") is None


async def test_the_loop_stays_free_while_the_lookup_is_slow(monkeypatch: pytest.MonkeyPatch) -> None:
    """A slow lookup must not stop other coroutines (this is what blocking the loop would do)."""
    import anyio

    release = threading.Event()

    def slow_lookup(user_id: str) -> bool:
        release.wait(5)
        return True

    monkeypatch.setattr(mcp_server, "user_exists", slow_lookup)
    ticks: list[int] = []
    results: list[Any] = []

    async def verify() -> None:
        results.append(await mcp_server.JWTVerifier().verify_token(create_token("u-3")))

    async def ticker() -> None:
        for i in range(5):
            await anyio.sleep(0.01)
            ticks.append(i)
        release.set()

    started = time.monotonic()
    async with anyio.create_task_group() as tg:
        tg.start_soon(verify)
        tg.start_soon(ticker)
    # Blocked loop: the lookup would sit out its full 5 s wait because the ticker could not run.
    assert time.monotonic() - started < 2
    assert len(ticks) == 5 and results and results[0] is not None
