"""No request body over 64 KB is taken in, on any route or /mcp."""

import socket
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.guards import MAX_BODY_BYTES, BodyLimit
from app.main import create_app
from tests.conftest import make_token
from tests.mcp_http import HEADERS, rpc
from tests.test_chat import serving

CHUNK = 16 * 1024


async def drive(app: Any, path: str, chunks: int, content_length: int | None) -> tuple[list[dict[str, Any]], int]:
    """Call an ASGI app with a body of `chunks` pieces; return what it sent and how many pieces it took."""
    headers = [(b"host", b"localhost"), (b"content-type", b"application/json")]
    if content_length is not None:
        headers.append((b"content-length", str(content_length).encode()))
    scope = {
        "type": "http", "method": "POST", "path": path, "raw_path": path.encode(), "query_string": b"",
        "headers": headers, "scheme": "http", "server": ("localhost", 80), "client": ("127.0.0.1", 1), "root_path": "",
    }  # fmt: skip
    taken = 0
    sent: list[dict[str, Any]] = []

    async def receive() -> dict[str, Any]:
        nonlocal taken
        taken += 1
        return {"type": "http.request", "body": b"a" * CHUNK, "more_body": taken < chunks}

    async def send(message: dict[str, Any]) -> None:
        sent.append(message)

    await app(scope, receive, send)
    return sent, taken


async def never(scope: Any, receive: Any, send: Any) -> None:
    raise AssertionError("the app must not see an oversized request")


@pytest.mark.anyio
async def test_a_declared_length_over_the_limit_is_refused_without_reading_a_byte() -> None:
    sent, taken = await drive(BodyLimit(never), "/api/chat", 10_000, content_length=200 * 1024 * 1024)
    assert sent[0]["status"] == 413 and taken == 0


@pytest.mark.anyio
async def test_a_chunked_body_is_cut_off_as_soon_as_it_passes_the_limit() -> None:
    sent, taken = await drive(BodyLimit(never), "/mcp", 10_000, content_length=None)
    assert sent[0]["status"] == 413
    assert taken == MAX_BODY_BYTES // CHUNK + 1  # 5 pieces of 16 KB, not all 10,000


@pytest.mark.anyio
async def test_the_app_gets_a_small_body_whole_and_then_the_connection() -> None:
    seen: list[Any] = []

    async def echo(scope: Any, receive: Any, send: Any) -> None:
        seen.append(await receive())
        seen.append((await receive())["type"])  # later calls reach the real connection (disconnects)

    await drive(BodyLimit(echo), "/x", 3, content_length=None)
    assert seen[0] == {"type": "http.request", "body": b"a" * (3 * CHUNK), "more_body": False}
    assert seen[1] == "http.request"


@pytest.mark.anyio
async def test_a_client_that_leaves_mid_body_reaches_nothing() -> None:
    messages = iter([{"type": "http.request", "body": b"{", "more_body": True}, {"type": "http.disconnect"}])

    async def receive() -> dict[str, Any]:
        return next(messages)

    async def send(message: dict[str, Any]) -> None:
        raise AssertionError("nobody is listening")

    await BodyLimit(never)({"type": "http", "headers": []}, receive, send)


def big_body() -> Iterator[bytes]:
    for _ in range(MAX_BODY_BYTES // 1024 + 1):
        yield b"x" * 1024


@pytest.mark.parametrize("path", ["/api/auth/login", "/api/eval/token", "/api/chat", "/mcp", "/no/such/route"])
@pytest.mark.parametrize("chunked", [False, True])
def test_every_route_and_mcp_answer_413(client: TestClient, path: str, chunked: bool) -> None:
    token = make_token(client)
    content: Any = big_body() if chunked else b"x" * (MAX_BODY_BYTES + 1)
    r = client.post(path, content=content, headers={**HEADERS, "Authorization": f"Bearer {token}"})
    assert r.status_code == 413
    assert r.json()["code"] == "BODY_TOO_LARGE"


def test_the_browser_may_read_the_refusal(client: TestClient) -> None:
    origin = {"Origin": "http://localhost:3000", "Content-Type": "application/json"}
    r = client.post("/api/chat", content=b"x" * (MAX_BODY_BYTES + 1), headers=origin)
    assert r.headers["access-control-allow-origin"] == "http://localhost:3000"


def test_a_body_at_the_limit_still_works(client: TestClient) -> None:
    token = make_token(client)
    body = rpc("tools/list", {}).encode()
    body += b" " * (MAX_BODY_BYTES - len(body))  # JSON allows trailing space
    r = client.post("/mcp", content=body, headers={**HEADERS, "Authorization": f"Bearer {token}"})
    assert r.status_code == 200


@pytest.mark.parametrize("chunked", [False, True])
def test_a_client_still_sending_gets_to_read_the_413(chunked: bool) -> None:
    """Over a real socket: closing the connection here would reset the sender before it read anything."""
    piece, size = b"a" * 65536, 8 * 1024 * 1024
    frame = f"{len(piece):x}\r\n".encode() + piece + b"\r\n" if chunked else piece
    length = "Transfer-Encoding: chunked" if chunked else f"Content-Length: {size}"
    head = f"POST /api/chat HTTP/1.1\r\nHost: localhost\r\n{length}\r\n\r\n".encode()
    with serving(create_app()) as (running, _):
        with socket.create_connection(("127.0.0.1", int(running.url.rsplit(":", 1)[1])), timeout=30) as sock:
            sock.sendall(head)
            for _ in range(size // len(piece)):
                sock.sendall(frame)
            assert sock.recv(100).startswith(b"HTTP/1.1 413")
