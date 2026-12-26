"""Checks on the raw request, in front of every route and /mcp.

Plain ASGI on purpose: a BaseHTTPMiddleware would sit between the app and its streamed replies (chat
and order SSE, MCP). Here only the request body is read; responses go straight out.
"""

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
    headers = {"Connection": "close"} if status == 413 else {}  # do not keep taking in the rest of it
    await JSONResponse(error.to_dict(), status_code=status, headers=headers)(scope, receive, send)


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
