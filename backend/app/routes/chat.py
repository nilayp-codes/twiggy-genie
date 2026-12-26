"""POST /api/chat (Server-Sent Events) and the saved conversations.

The turn runs in its own task (app/agent/web_turn.py) and writes into a queue; this module only turns
the queue into an SSE stream. Closing the stream does not stop the turn.
"""

import asyncio
import json
from collections.abc import AsyncIterator, Coroutine
from typing import Any

from fastapi import APIRouter, Depends, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy.orm import Session

from app.agent import render, store
from app.agent.web_turn import ChatRuntime, WebTurn, run_web_turn
from app.db import SessionLocal, get_db
from app.errors import DomainError, ErrorCode
from app.models import User
from app.ratelimit import Slots
from app.routes.deps import bearer, get_current_user, get_streaming_user, limit_chat
from app.schemas import ChatRequest, ConversationDetail, ConversationSummary

router = APIRouter(prefix="/api")

# no-cache and X-Accel-Buffering: no proxy may hold the stream back.
SSE_HEADERS = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
HEARTBEAT = ": ping\n\n"  # an SSE comment: ignored by the browser, keeps idle connections open
BUSY_RETRY_S = 30


def sse(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


async def _stream(queue: "asyncio.Queue[str | None]", heartbeat_s: float) -> AsyncIterator[str]:
    while True:
        try:
            item = await asyncio.wait_for(queue.get(), heartbeat_s)
        except TimeoutError:
            yield HEARTBEAT
            continue
        if item is None:  # the turn is over
            return
        yield item


def _begin(user_id: str, body: ChatRequest) -> store.TurnStart:
    with SessionLocal() as db:
        return store.begin_turn(db, user_id, body.conversation_id, body.message)


async def _then_release(work: Coroutine[Any, Any, None], slots: Slots) -> None:
    """The turn's place is held until the turn ends, however it ends. A closed tab does not end it (D-31)."""
    try:
        await work
    finally:
        slots.release()


async def _start_turn(
    runtime: ChatRuntime, slots: Slots, user_id: str, token: str, body: ChatRequest
) -> StreamingResponse:
    """Save the message and start the turn as its own task, which owns the place from here on."""
    start = await run_in_threadpool(_begin, user_id, body)
    queue: asyncio.Queue[str | None] = asyncio.Queue()  # unbounded: the turn never waits for the reader

    def send(event: str, data: dict[str, Any]) -> None:
        queue.put_nowait(sse(event, data))

    turn = WebTurn(user_id=user_id, token=token, message=body.message, start=start)
    work = run_web_turn(runtime, turn, send, lambda: queue.put_nowait(None))
    runtime.start(_then_release(work, slots))
    return StreamingResponse(_stream(queue, runtime.heartbeat_s), media_type="text/event-stream", headers=SSE_HEADERS)


@router.post("/chat")
async def chat(
    body: ChatRequest,
    request: Request,
    user: User = Depends(get_streaming_user),
    credentials: HTTPAuthorizationCredentials = Depends(bearer),
) -> StreamingResponse:
    """Errors before the stream starts (401, 404, 409 busy, 422, 429, 503) are ordinary JSON."""
    slots: Slots = request.app.state.chat_slots
    if slots.full():  # checked first: a message turned away for lack of room is not counted
        raise DomainError(ErrorCode.GENIE_BUSY, render.BUSY_TEXT, {"retry_after_s": BUSY_RETRY_S})
    limit_chat(request, user.id)
    slots.take()  # no await since full(), so two requests cannot both take the last place
    try:
        return await _start_turn(request.app.state.chat, slots, user.id, credentials.credentials, body)
    except BaseException:  # 404, 409, a database error, a cancelled request: no task will give it back
        slots.release()
        raise


@router.get("/conversations")
def conversations(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> list[ConversationSummary]:
    return store.list_conversations(db, user.id)


@router.get("/conversations/{conversation_id}")
def conversation(
    conversation_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> ConversationDetail:
    return store.get_conversation(db, user.id, conversation_id)
