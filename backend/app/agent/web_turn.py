"""One chat message from the web, run as its own task (D-31).

The route streams what this module sends; the task does not depend on anyone listening. If the browser
goes away, the turn still finishes, is saved and releases its busy marker.

Order of events: conversation, tool_start/tool_end (live), cart (after a cart change), then, when the
turn is over: order, preview, options, quick, token..., done (or error). The reply is sent only after its grounding
check, so it is never streamed from the model: a sentence the check would cut must not reach the screen
first. The conversation is free again BEFORE the last event, so the next message can follow it at once.
"""

import asyncio
import logging
import re
import traceback
from collections.abc import Callable, Coroutine
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, field
from typing import Any

import anyio
import anyio.to_thread

from app.agent import render, store
from app.agent.events import AgentEvent, PreviewShown, ToolEnd, ToolStart
from app.agent.loop import ChatModel, Genie, TurnResult
from app.agent.mcp_client import ToolClient
from app.agent.tools import CART_CHANGING
from app.config import get_settings
from app.db import SessionLocal
from app.models import User
from app.schemas import ToolTrace
from app.services import cart as cart_service
from app.services import orders

logger = logging.getLogger(__name__)

Send = Callable[[str, dict[str, Any]], None]  # (event name, JSON payload)
CHUNK_CHARS = 24
# After one of these succeeds the browser's cart may be out of date: placing empties it, and a preview
# can show a cart changed somewhere else (an MCP client, another tab).
CART_TOOLS = CART_CHANGING | {"place_order", "preview_order"}
NOT_SAVED_TEXT = "This reply could not be saved. Check your cart and orders before trying again."


@dataclass
class ChatRuntime:
    """What every chat turn shares. One per process, on `app.state`."""

    llm: ChatModel
    tool_client: Callable[[str], AbstractAsyncContextManager[ToolClient]]  # token -> MCP client
    heartbeat_s: float = 15.0
    turn_timeout_s: float = 150.0  # below store.BUSY_STALE, so a live turn never loses its marker
    tasks: set[asyncio.Task[None]] = field(default_factory=set)

    def start(self, work: Coroutine[Any, Any, None]) -> None:
        task = asyncio.create_task(work)
        self.tasks.add(task)  # asyncio only keeps a weak reference: without this it could be collected
        task.add_done_callback(self.tasks.discard)

    async def drain(self, timeout_s: float) -> None:
        """At shutdown: give running turns a chance to save."""
        if self.tasks:
            await asyncio.wait(set(self.tasks), timeout=timeout_s)


@dataclass(frozen=True)
class WebTurn:
    user_id: str
    token: str  # the user's own bearer token, for /mcp. In memory only.
    message: str
    start: store.TurnStart


def chunks(text: str, size: int = CHUNK_CHARS) -> list[str]:
    """Small pieces at word boundaries that join back to exactly `text`."""
    out: list[str] = []
    piece = ""
    for word in re.findall(r"\s*\S+\s*|\s+", text):
        piece += word
        if len(piece) >= size:
            out.append(piece)
            piece = ""
    return [*out, piece] if piece else out


def _where(exc: BaseException) -> str:
    """file:line of the failure, without the message (provider errors can carry request details)."""
    frames = traceback.extract_tb(exc.__traceback__)
    return f"{frames[-1].filename}:{frames[-1].lineno}" if frames else "?"


def _read_cart(user_id: str) -> dict[str, Any] | None:
    with SessionLocal() as db:
        user = db.get(User, user_id)
        return cart_service.view_cart(db, user).model_dump(mode="json") if user else None


def _read_order(user_id: str, order_id: str) -> dict[str, Any] | None:
    with SessionLocal() as db:
        user = db.get(User, user_id)
        return orders.track_order(db, user, order_id).model_dump(mode="json") if user else None


async def _send_view(send: Send, name: str, read: Callable[..., dict[str, Any] | None], *args: str) -> None:
    """Send a cart or order card. Losing one is not worth losing the turn."""
    try:
        view = await anyio.to_thread.run_sync(read, *args)
    except Exception as exc:
        logger.warning("could not read the %s for the chat: %s", name, type(exc).__name__)
        return
    if view is not None:
        send(name, {name: view})


def _card(shown: PreviewShown) -> dict[str, Any]:
    """The preview card's data."""
    return {"preview": shown.preview, "notes": shown.notes}


class _Watcher:
    """The agent's event callback: forwards tool events live and keeps what the reply needs."""

    def __init__(self, turn: WebTurn, send: Send) -> None:
        self.turn = turn
        self.send = send
        self.trace: list[ToolTrace] = []
        self.preview: dict[str, Any] | None = None
        self._args: dict[str, Any] = {}

    async def __call__(self, event: AgentEvent) -> None:
        if isinstance(event, ToolStart):
            self._args = event.args
            self.send("tool_start", {"name": event.name, "args": event.args})
        elif isinstance(event, ToolEnd):
            self.trace.append(ToolTrace(name=event.name, args=self._args, ok=event.ok, ms=event.ms, summary=event.summary))
            self.send("tool_end", {"name": event.name, "ok": event.ok, "summary": event.summary, "ms": event.ms})
            if event.ok and event.name in CART_TOOLS:
                await _send_view(self.send, "cart", _read_cart, self.turn.user_id)
        elif isinstance(event, PreviewShown):
            self.preview = _card(event)


async def _run_agent(runtime: ChatRuntime, turn: WebTurn, watcher: _Watcher) -> TurnResult | None:
    """None means the turn broke (ordering system unreachable, timeout, bug): the saved state stays."""
    try:
        async with runtime.tool_client(turn.token) as tools:
            genie = Genie(runtime.llm, tools, max_rounds=get_settings().agent_max_rounds)
            with anyio.fail_after(runtime.turn_timeout_s):
                return await genie.run_turn(turn.start.state, turn.message, watcher)
    except Exception as exc:
        logger.error("chat turn failed: %s at %s", type(exc).__name__, _where(exc))
        return None


def _log_usage(turn: WebTurn, result: TurnResult) -> None:
    """Cost and tokens go to the server log, never to the browser."""
    calls = result.llm_calls
    logger.info(
        "chat turn conversation=%s ended_by=%s llm_calls=%d tools=%d in=%d out=%d cost=$%.5f models=%s",
        turn.start.conversation_id, result.ended_by, len(calls), len(result.tool_calls),
        sum(c.prompt_tokens for c in calls), sum(c.completion_tokens for c in calls),
        sum(c.cost_usd for c in calls), ",".join(sorted({c.model for c in calls})) or "-",
    )  # fmt: skip


def _save_sync(turn: WebTurn, result: TurnResult | None, reply: store.Reply) -> None:
    with SessionLocal() as db:
        store.finish_turn(db, turn.start, result.state if result else None, reply)


async def _save(turn: WebTurn, result: TurnResult | None, reply: store.Reply) -> bool:
    for attempt in (1, 2):  # one retry: a sleeping database often answers the second time
        try:
            await anyio.to_thread.run_sync(_save_sync, turn, result, reply)
            return True
        except Exception as exc:
            logger.error("saving the chat turn failed (attempt %d): %s", attempt, type(exc).__name__)
    return False


def _release_sync(turn: WebTurn) -> None:
    with SessionLocal() as db:
        store.release(db, turn.start)


def _still_waiting(result: TurnResult) -> bool:
    """Was a preview opened in this turn and is it still the open question?"""
    pending = result.state.pending_preview
    return pending is not None and pending.shown_turn == result.state.turn


Last = tuple[str, dict[str, Any]]  # the final event, sent once the conversation is free again


def _name_the_order(trace: list[ToolTrace], order_id: str | None) -> None:
    """place_order is called with a confirmation id, so its trace does not say which order it made.
    A reload needs that to draw the order card again."""
    for step in trace:
        if order_id and step.name == "place_order" and step.ok:
            step.args = {**step.args, "order_id": order_id}


async def _answer(turn: WebTurn, watcher: _Watcher, result: TurnResult, send: Send) -> Last:
    _log_usage(turn, result)
    _name_the_order(watcher.trace, result.placed_order_id)
    for order_id in (result.placed_order_id, result.cancelled_order_id):
        if order_id:
            await _send_view(send, "order", _read_order, turn.user_id, order_id)
    # A preview that a later cart change voided is not shown: the screen offers only what a yes would place.
    preview = watcher.preview if _still_waiting(result) else None
    # With a preview card on screen, the item list in the text would show the same order twice.
    text = result.card_text if preview is not None and result.card_text is not None else result.text
    confirm = result.confirm_total
    reply = store.Reply(
        text=text, tools=watcher.trace, preview=preview, confirm_total=confirm, options=result.options, quick=result.quick
    )
    saved = await _save(turn, result, reply)
    if preview is not None:
        send("preview", preview)  # saved and sent in the same shape
    if confirm is not None:
        send("confirm", {"total": confirm})  # the second question above Rs 2,000 gets its own buttons
    # Both are extra to the text: a client that ignores them still shows the whole reply.
    for name, rows in (("options", result.options), ("quick", result.quick)):
        if rows:
            send(name, {name: [row.model_dump(mode="json") for row in rows]})
    for piece in chunks(text):
        send("token", {"text": piece})
    if not saved:
        return "error", {"code": "NOT_SAVED", "message": NOT_SAVED_TEXT}
    ended_by = "busy" if result.ended_by in ("budget", "llm_down") else result.ended_by
    # lang: for the lines code adds later. price_limit: stated in this chat, for the cart panel.
    return "done", {"ended_by": ended_by, "lang": result.state.lang, "price_limit": result.state.limits.max_price}


async def _release(turn: WebTurn) -> bool:
    try:
        await anyio.to_thread.run_sync(_release_sync, turn)
        return True
    except Exception as exc:  # the marker then expires by itself after 3 minutes
        logger.error("could not release the conversation: %s", type(exc).__name__)
        return False


async def run_web_turn(runtime: ChatRuntime, turn: WebTurn, send: Send, close: Callable[[], None]) -> None:
    released = False
    try:
        send("conversation", {"conversation_id": turn.start.conversation_id})
        watcher = _Watcher(turn, send)
        result = await _run_agent(runtime, turn, watcher)
        if result is None:
            await _save(turn, None, store.Reply(text=render.BUSY_TEXT, tools=watcher.trace))
            last: Last = ("error", {"code": "GENIE_BUSY", "message": render.BUSY_TEXT})
        else:
            last = await _answer(turn, watcher, result, send)
        released = await _release(turn)
        send(*last)
    finally:
        if not released:  # the turn broke before it got that far
            await _release(turn)
        close()
