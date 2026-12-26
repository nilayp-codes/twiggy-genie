"""GET /api/orders/{id}/stream: one order's status as Server-Sent Events (G3, D-37).

A "status" event at once and on every change, a heartbeat every 15 s, and the stream closes when the
order is DELIVERED or CANCELLED. The status is a pure function of time (services/simulator.py), so the
stream sleeps until the next change instead of asking the database every few seconds. It still reads
the row at least every 10 s, because a cancellation can come at any moment. A database session lives
only for one read: nothing is held while the stream waits.
"""

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime

from fastapi import APIRouter, Depends, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse
from starlette.types import Receive, Scope, Send

from app.clock import utcnow
from app.db import SessionLocal
from app.errors import DomainError, ErrorCode
from app.models import User
from app.routes.chat import HEARTBEAT, SSE_HEADERS, sse
from app.routes.deps import get_streaming_user
from app.schemas import OrderView
from app.services import orders
from app.services.simulator import OrderStatus

router = APIRouter(prefix="/api/orders")

FINAL = frozenset({OrderStatus.DELIVERED, OrderStatus.CANCELLED})
REREAD_S = 10.0  # the longest a cancellation can go unnoticed
HEARTBEAT_S = 15.0
MIN_SLEEP_S = 0.05  # never spin, whatever the rounding of a boundary does
STREAMS_PER_USER = 5
STREAMS_TOTAL = 200  # for the whole server: one user per demo token must not be able to fill the memory
RETRY_AFTER_S = 30


class StreamSlots:
    """How many streams are open, per user and in all. Kept in process memory like the rate limits
    (D-28): it counts live connections, which end with the process anyway. Used only on the event loop."""

    def __init__(self, per_user: int = STREAMS_PER_USER, total: int = STREAMS_TOTAL) -> None:
        self.per_user = per_user
        self.total = total
        self.open: dict[str, int] = {}

    def take(self, user_id: str) -> bool:
        if self.open.get(user_id, 0) >= self.per_user or sum(self.open.values()) >= self.total:
            return False
        self.open[user_id] = self.open.get(user_id, 0) + 1
        return True

    def release(self, user_id: str) -> None:
        left = self.open.get(user_id, 0) - 1
        if left > 0:
            self.open[user_id] = left
        else:
            self.open.pop(user_id, None)


@dataclass
class StreamRuntime:
    """What the streams share, on `app.state`. Tests put a fake clock in `now` and `sleep`."""

    now: Callable[[], datetime] = utcnow
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep
    slots: StreamSlots = field(default_factory=StreamSlots)


def wait_seconds(next_change: datetime | None, now: datetime, last_write: datetime) -> float:
    """Until the next thing to do: the next status change, the next read or the next heartbeat."""
    waits = [REREAD_S, HEARTBEAT_S - (now - last_write).total_seconds()]
    if next_change is not None:
        waits.append((next_change - now).total_seconds() + 0.01)  # just past the boundary
    return max(MIN_SLEEP_S, min(waits))


async def status_events(
    read: Callable[[datetime], Awaitable[OrderView]], runtime: StreamRuntime
) -> AsyncIterator[str]:
    """`read(now)` gives the order as it is at `now`."""
    sent: str | None = None
    last_write = runtime.now()
    while True:
        now = runtime.now()
        order = await read(now)
        if order.status != sent:
            sent, last_write = order.status, now
            yield sse("status", {"order": order.model_dump(mode="json")})
        elif (now - last_write).total_seconds() >= HEARTBEAT_S:
            last_write = now
            yield HEARTBEAT
        if order.status in FINAL:
            return
        await runtime.sleep(wait_seconds(order.next_status_at, now, last_write))


def _read_order(user_id: str, order_id: str, now: datetime) -> OrderView:
    with SessionLocal() as db:  # opened and closed for this one read
        user = db.get(User, user_id)
        if user is None:
            raise DomainError(ErrorCode.ORDER_NOT_FOUND, f"No order {order_id} found.")
        return orders.track_order(db, user, order_id, now=now)


class _SlotStream(StreamingResponse):
    """Gives the slot back when the response is over, however it ends: finished, the browser gone, or
    the server shutting down."""

    def __init__(self, content: AsyncIterator[str], release: Callable[[], None]) -> None:
        super().__init__(content, media_type="text/event-stream", headers=SSE_HEADERS)
        self._release = release

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            self._release()


@router.get("/{order_id}/stream")
async def stream(order_id: str, request: Request, user: User = Depends(get_streaming_user)) -> StreamingResponse:
    """Errors before the stream starts (401, 404, 429) are ordinary JSON."""
    runtime: StreamRuntime = request.app.state.order_streams
    user_id = user.id

    async def read(now: datetime) -> OrderView:
        return await run_in_threadpool(_read_order, user_id, order_id, now)

    await read(runtime.now())  # 404 for an unknown order and for another user's, alike
    if not runtime.slots.take(user_id):
        raise DomainError(
            ErrorCode.RATE_LIMITED, "Too many live order updates are open.", {"retry_after_s": RETRY_AFTER_S}
        )
    return _SlotStream(status_events(read, runtime), lambda: runtime.slots.release(user_id))
