"""POST /api/chat (Server-Sent Events) and the saved conversations.

The turn runs in its own task (app/agent/web_turn.py) and writes into a queue; this module only turns
the queue into an SSE stream. Closing the stream does not stop the turn.
"""

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Any

from fastapi import APIRouter, Depends, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy.orm import Session

from app.agent import store
from app.agent.web_turn import ChatRuntime, WebTurn, run_web_turn
from app.db import SessionLocal, get_db
from app.models import User
from app.routes.deps import bearer, enforce, get_current_user
from app.schemas import ChatRequest, ConversationDetail, ConversationSummary

router = APIRouter(prefix="/api")

# no-cache and X-Accel-Buffering: no proxy may hold the stream back.
SSE_HEADERS = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
HEARTBEAT = ": ping\n\n"  # an SSE comment: ignored by the browser, keeps idle connections open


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


@router.post("/chat")
async def chat(
    body: ChatRequest,
    request: Request,
    user: User = Depends(get_current_user),
    credentials: HTTPAuthorizationCredentials = Depends(bearer),
) -> StreamingResponse:
    """Errors before the stream starts (401, 404, 409 busy, 422, 429) are ordinary JSON."""
    enforce(request.app.state.chat_limiter, user.id)
    runtime: ChatRuntime = request.app.state.chat
    start = await run_in_threadpool(_begin, user.id, body)
    queue: asyncio.Queue[str | None] = asyncio.Queue()  # unbounded: the turn never waits for the reader

    def send(event: str, data: dict[str, Any]) -> None:
        queue.put_nowait(sse(event, data))

    turn = WebTurn(user_id=user.id, token=credentials.credentials, message=body.message, start=start)
    runtime.start(run_web_turn(runtime, turn, send, lambda: queue.put_nowait(None)))
    return StreamingResponse(_stream(queue, runtime.heartbeat_s), media_type="text/event-stream", headers=SSE_HEADERS)


@router.get("/conversations")
def conversations(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> list[ConversationSummary]:
    return store.list_conversations(db, user.id)


@router.get("/conversations/{conversation_id}")
def conversation(
    conversation_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> ConversationDetail:
    return store.get_conversation(db, user.id, conversation_id)
