"""The order status stream: its timing on a fake clock, and ownership and clean-up over real HTTP."""

import asyncio
import json
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta
from typing import Any

import httpx2
import pytest
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import SessionLocal, engine
from app.main import create_app
from app.models import Order, User
from app.routes import orders_stream
from app.routes.orders_stream import StreamRuntime, StreamSlots, status_events
from app.schemas import OrderView
from app.services.cart import add_to_cart
from app.services.confirmation import preview_order
from app.services.orders import cancel_order, place_order, track_order
from tests.shop import D1, T0, new_user
from tests.test_chat import Server, auth, new_token, serving, uid

# ---- the timing, with a clock that jumps when the stream sleeps ------------------------------


class FakeClock:
    def __init__(self) -> None:
        self.t = T0
        self.sleeps: list[float] = []
        self.on_sleep: Callable[[], None] = lambda: None

    def now(self) -> datetime:
        return self.t

    async def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.t += timedelta(seconds=seconds)
        self.on_sleep()

    def offset(self) -> float:
        return (self.t - T0).total_seconds()


def placed_at_t0(db: Session, prep: int = 20, ride: int = 15) -> tuple[User, str]:
    user = new_user(db)
    add_to_cart(db, user, D1, now=T0)
    order = place_order(db, user, preview_order(db, user, now=T0).confirmation_id, now=T0)
    row = db.get(Order, order.order_id)
    assert row is not None
    row.prep_min, row.travel_min = prep, ride
    db.commit()
    return user, order.order_id


def follow(db: Session, user: User, order_id: str, clock: FakeClock) -> tuple[list[tuple[float, str]], list[float]]:
    """Runs the stream to its end. Returns ((seconds, status or "ping"), ...) and when it read the row."""
    reads: list[float] = []

    async def read(now: datetime) -> OrderView:
        reads.append((now - T0).total_seconds())
        db.expire_all()  # a fresh session per read, as in the app
        return track_order(db, user, order_id, now=now)

    async def run() -> list[tuple[float, str]]:
        seen = []
        async for piece in status_events(read, StreamRuntime(now=clock.now, sleep=clock.sleep)):
            what = "ping" if piece.startswith(":") else json.loads(piece.split("data: ")[1])["order"]["status"]
            seen.append((clock.offset(), what))
        return seen

    return asyncio.run(run()), reads


def gaps(times: list[float]) -> list[float]:
    return [b - a for a, b in zip(times, times[1:])]


def test_sends_each_status_when_it_is_due_then_closes(shop: Session) -> None:
    user, order_id = placed_at_t0(shop)
    seen, reads = follow(shop, user, order_id, FakeClock())
    statuses = [(t, what) for t, what in seen if what != "ping"]
    assert [what for _, what in statuses] == ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"]
    for (at, _), due in zip(statuses, [0, 60, 180, 20 * 60, 35 * 60]):
        assert due <= at < due + 0.2
    assert seen[-1][1] == "DELIVERED"  # nothing after the end
    assert max(gaps([t for t, _ in seen])) <= 15.01  # never silent for longer than a heartbeat
    assert max(gaps(reads)) <= 10.01  # a cancellation is seen within 10 s
    assert len(reads) < 35 * 60 / 6  # about two reads in 15 s; polling every 2 s would be over 1000


def test_sim_speed_moves_the_wake_times_too(shop: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "sim_speed", 10.0)
    user, order_id = placed_at_t0(shop)
    seen, _ = follow(shop, user, order_id, FakeClock())
    at, last = seen[-1]
    assert last == "DELIVERED" and abs(at - (3 + 32 / 10) * 60) < 0.2


def test_a_cancellation_while_streaming_is_sent_and_ends_the_stream(shop: Session) -> None:
    user, order_id = placed_at_t0(shop)
    clock = FakeClock()

    def cancel_at_70_seconds() -> None:
        if clock.offset() >= 70 and track_order(shop, user, order_id, now=clock.now()).status != "CANCELLED":
            cancel_order(shop, user, order_id, now=clock.now())

    clock.on_sleep = cancel_at_70_seconds
    seen, _ = follow(shop, user, order_id, clock)
    assert [what for _, what in seen if what != "ping"] == ["PLACED", "ACCEPTED", "CANCELLED"]
    assert seen[-1][1] == "CANCELLED" and seen[-1][0] <= 80.1


def test_a_finished_order_is_one_event_and_no_waiting(shop: Session) -> None:
    user, order_id = placed_at_t0(shop)
    clock = FakeClock()
    clock.t = T0 + timedelta(days=1)
    seen, _ = follow(shop, user, order_id, clock)
    assert [what for _, what in seen] == ["DELIVERED"] and clock.sleeps == []


def test_slots_are_limited_per_user_and_in_all() -> None:
    slots = StreamSlots(per_user=2, total=3)
    assert slots.take("a") and slots.take("a") and not slots.take("a")
    assert slots.take("b") and not slots.take("c")
    slots.release("a")
    assert slots.take("c")
    for user in ("a", "b", "c"):
        slots.release(user)
    assert slots.open == {}


# ---- over real HTTP ------------------------------------------------------------------------


@pytest.fixture(scope="module")
def _running() -> Iterator[Server]:
    with serving(create_app()) as (running, _):
        yield running


@pytest.fixture
def server(_running: Server) -> Server:
    _running.app.state.order_streams = StreamRuntime()
    return _running


def order_for(token: str, at: datetime | None = None) -> str:
    """Places one dosa for this token's user, through the services (no model, no chat)."""
    with SessionLocal() as db:
        user = db.get(User, uid(token))
        assert user is not None
        add_to_cart(db, user, D1, now=at)
        return place_order(db, user, preview_order(db, user, now=at).confirmation_id, now=at).order_id


def open_streams(server: Server) -> dict[str, int]:
    runtime: StreamRuntime = server.app.state.order_streams
    return runtime.slots.open


def until(check: Callable[[], bool], seconds: float = 5.0) -> None:
    deadline = time.time() + seconds
    while not check():
        assert time.time() < deadline, "still not true"
        time.sleep(0.02)


@contextmanager
def streaming(server: Server, token: str, order_id: str) -> Iterator[Iterator[dict[str, Any]]]:
    """The status events of one open stream, as they arrive."""
    url = f"{server.url}/api/orders/{order_id}/stream"
    with httpx2.stream("GET", url, headers=auth(token), timeout=30) as r:
        assert r.status_code == 200, r.read()
        yield (json.loads(line[len("data: ") :])["order"] for line in r.iter_lines() if line.startswith("data: "))


def get_stream(server: Server, token: str | None, order_id: str) -> httpx2.Response:
    headers = auth(token) if token else {}
    return httpx2.get(f"{server.url}/api/orders/{order_id}/stream", headers=headers, timeout=30)


def test_only_the_owner_can_stream_an_order(server: Server) -> None:
    mine, theirs = new_token(server), new_token(server)
    order_id = order_for(mine)
    assert get_stream(server, None, order_id).status_code == 401
    for token, wanted in ((theirs, order_id), (mine, "no-such-order")):
        r = get_stream(server, token, wanted)
        assert r.status_code == 404 and r.json()["code"] == "ORDER_NOT_FOUND"
    assert open_streams(server) == {}


def test_a_delivered_order_sends_one_event_and_the_server_closes(server: Server) -> None:
    token = new_token(server)
    order_id = order_for(token, at=T0 - timedelta(days=30))
    r = get_stream(server, token, order_id)  # returns only because the server ends the response
    assert r.headers["content-type"].startswith("text/event-stream") and r.headers["x-accel-buffering"] == "no"
    assert r.text.count("event: status") == 1 and '"status": "DELIVERED"' in r.text
    until(lambda: open_streams(server) == {})


def test_an_open_stream_holds_no_database_connection_and_is_cleaned_up(server: Server) -> None:
    token = new_token(server)
    order_id = order_for(token)
    with streaming(server, token, order_id) as events:
        assert next(events)["status"] == "PLACED"
        assert open_streams(server) == {uid(token): 1}
        until(lambda: engine.pool.checkedout() == 0)  # type: ignore[attr-defined]  # while it waits
    until(lambda: open_streams(server) == {})  # the browser went away


def test_cancelling_reaches_an_open_stream(server: Server, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(orders_stream, "REREAD_S", 0.2)
    token = new_token(server)
    order_id = order_for(token)
    with streaming(server, token, order_id) as events:
        assert next(events)["status"] == "PLACED"
        httpx2.post(f"{server.url}/api/orders/{order_id}/cancel", headers=auth(token), timeout=30).raise_for_status()
        assert next(events)["status"] == "CANCELLED"
        assert list(events) == []  # and then it ends
    until(lambda: open_streams(server) == {})


def test_too_many_open_streams_are_refused(server: Server) -> None:
    server.app.state.order_streams = StreamRuntime(slots=StreamSlots(per_user=1))
    token, other = new_token(server), new_token(server)
    order_id, theirs = order_for(token), order_for(other)
    with streaming(server, token, order_id) as events:
        next(events)
        refused = get_stream(server, token, order_id)
        assert refused.status_code == 429 and refused.json()["code"] == "RATE_LIMITED"
        assert refused.headers["retry-after"] == "30"
        with streaming(server, other, theirs) as more:  # another user has their own
            next(more)
    until(lambda: open_streams(server) == {})
    with streaming(server, token, order_id) as events:
        assert next(events)["order_id"] == order_id
