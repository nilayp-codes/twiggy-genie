"""Checks on the raw request, in front of every route and /mcp.

Plain ASGI on purpose: a BaseHTTPMiddleware would sit between the app and its streamed replies (chat
and order SSE, MCP). Here only the request body is read; responses go straight out.
"""

import json

from starlette.requests import ClientDisconnect
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.errors import DomainError, ErrorCode

# The biggest honest request is a chat message of 1,000 characters; MCP calls are smaller still.
MAX_BODY_BYTES = 64 * 1024


def _declared_length(scope: Scope) -> int:
    for name, value in scope["headers"]:
        if name == b"content-length" and value.isdigit():
            return int(value)
    return 0  # chunked bodies declare none: they are counted as they arrive


async def read_body(receive: Receive, limit: int) -> bytes | None:
    """The whole body, or None as soon as it passes `limit` (the rest is never read)."""
    body = bytearray()
    while True:
        message = await receive()
        if message["type"] != "http.request":
            raise ClientDisconnect()  # half a body must not reach the app as if it were whole
        body += message.get("body", b"")
        if len(body) > limit:
            return None
        if not message.get("more_body"):
            return bytes(body)


def replay(body: bytes, receive: Receive) -> Receive:
    """Hand the app the body we already read, then the connection itself (it waits for disconnects)."""
    sent = False

    async def next_message() -> Message:
        nonlocal sent
        if sent:
            return await receive()
        sent = True
        return {"type": "http.request", "body": body, "more_body": False}

    return next_message


async def refuse(error: DomainError, status: int, scope: Scope, receive: Receive, send: Send) -> None:
    # The connection stays open on purpose: uvicorn throws away whatever still arrives, without keeping
    # it. Closing here resets a client that is still sending, and it never gets to read the refusal.
    await JSONResponse(error.to_dict(), status_code=status)(scope, receive, send)


NUL_MESSAGE = "Text may not contain the null character."


def has_nul(value: object) -> bool:
    """Is there a null character in any string or key of this JSON value? Postgres cannot store one, so
    letting it through ends as a 500. A loop, not recursion: the value may be nested very deeply."""
    todo = [value]
    while todo:
        item = todo.pop()
        if isinstance(item, str) and "\x00" in item:
            return True
        if isinstance(item, dict):
            todo.extend(item.keys())
            todo.extend(item.values())
        elif isinstance(item, list):
            todo.extend(item)
    return False


def _json_has_nul(body: bytes) -> bool:
    if b"\\u0000" not in body and b"\x00" not in body:  # nearly every request: no need to parse
        return False
    try:
        return has_nul(json.loads(body))
    except (ValueError, RecursionError):
        return False  # not JSON: the route gives its own refusal


class RejectNulls:
    """422 for a null character in the path, the query string or a JSON body. /mcp bodies are left to
    the tool call, which answers with a tool error that a model can read (mcp_server.py)."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        query = scope["query_string"]
        found = "\x00" in scope["path"] or b"%00" in query or b"\x00" in query
        if not found and scope["path"].rstrip("/") != "/mcp":
            try:
                body = await read_body(receive, MAX_BODY_BYTES)
            except ClientDisconnect:
                return
            body = body or b""  # None cannot happen: BodyLimit runs first
            found = _json_has_nul(body)
            receive = replay(body, receive)
        if found:
            return await refuse(DomainError(ErrorCode.INVALID_INPUT, NUL_MESSAGE), 422, scope, receive, send)
        await self.app(scope, receive, send)


class BodyLimit:
    """413 for any body over 64 KB, before the app buffers it."""

    def __init__(self, app: ASGIApp, max_bytes: int = MAX_BODY_BYTES) -> None:
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        try:
            body = None if _declared_length(scope) > self.max_bytes else await read_body(receive, self.max_bytes)
        except ClientDisconnect:
            return
        if body is None:
            error = DomainError(ErrorCode.BODY_TOO_LARGE, f"The request body is over {self.max_bytes // 1024} KB.")
            return await refuse(error, 413, scope, receive, send)
        await self.app(scope, replay(body, receive), send)
