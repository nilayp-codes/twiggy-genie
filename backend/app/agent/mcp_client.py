"""The agent's tool client: our own /mcp server, called as the signed-in user (D-3, D-10).

The bearer token is used for exactly one thing, the Authorization header of the HTTP client below.
It is never stored in state, put in a prompt, an event or a log line, and `repr()` hides it.
Every failure comes back as a ToolResult with an error payload, so the model can recover.
"""

import json
import logging
from types import TracebackType
from typing import Any, Protocol

import anyio
import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client
from mcp.types import TextContent
from pydantic import BaseModel, Field

from app.config import Settings, get_settings

logger = logging.getLogger(__name__)

TOOL_TIMEOUT_S = 30.0


class McpConnectionError(Exception):
    """The /mcp handshake failed: wrong or expired token, server down, or wrong AGENT_MCP_URL."""


class ToolSpec(BaseModel):
    name: str
    description: str
    input_schema: dict[str, Any]


class ToolResult(BaseModel):
    ok: bool
    data: dict[str, Any]  # the structured result, or the error JSON {code, message, details}
    text: str = Field(default="")  # `data` as compact JSON: this is what the model reads

    @classmethod
    def success(cls, data: dict[str, Any]) -> "ToolResult":
        return cls(ok=True, data=data, text=json.dumps(data, ensure_ascii=False))

    @classmethod
    def failure(cls, code: str, message: str, details: dict[str, Any] | None = None) -> "ToolResult":
        data = {"code": code, "message": message, "details": details or {}}
        return cls(ok=False, data=data, text=json.dumps(data, ensure_ascii=False))


class ToolClient(Protocol):
    """What the agent needs from the ordering system. Tests pass a fake."""

    async def list_tools(self) -> list[ToolSpec]: ...

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> ToolResult: ...


def default_mcp_url(settings: Settings | None = None) -> str:
    """AGENT_MCP_URL, or this same process on its own port (the agent runs next to /mcp)."""
    s = settings or get_settings()
    return s.agent_mcp_url or f"http://127.0.0.1:{s.port}/mcp"


class McpToolClient:
    """Use as `async with McpToolClient(token) as tools:`. One instance per user."""

    def __init__(self, token: str, url: str | None = None) -> None:
        self._token = token
        self._url = url or default_mcp_url()
        self._http: httpx2.AsyncClient | None = None
        self._client: Client | None = None
        self._specs: list[ToolSpec] = []

    def __repr__(self) -> str:  # never show the token
        return f"McpToolClient(url={self._url!r})"

    async def __aenter__(self) -> "McpToolClient":
        # D-10: a static Bearer header goes on our own httpx2 client; its default 5 s timeout is too short.
        self._http = httpx2.AsyncClient(
            headers={"Authorization": f"Bearer {self._token}"}, timeout=httpx2.Timeout(30.0, read=300.0)
        )
        self._client = Client(streamable_http_client(self._url, http_client=self._http))
        try:
            await self._client.__aenter__()
            # Listed here, once: the SDK needs the output schemas before its first tool call and would
            # otherwise list the tools itself, on top of the agent's own listing (two round trips a turn).
            result = await self._client.list_tools()
            self._specs = [ToolSpec(name=t.name, description=t.description or "", input_schema=dict(t.input_schema)) for t in result.tools]
        except BaseException as exc:  # the SDK raises an ExceptionGroup; keep the detail out of the message
            await self._http.aclose()
            if isinstance(exc, (KeyboardInterrupt, SystemExit)):
                raise
            logger.warning("could not connect to %s: %s", self._url, type(exc).__name__)
            raise McpConnectionError(f"could not connect to the ordering system at {self._url} (token or URL wrong, or the server is down)") from None
        return self

    async def __aexit__(self, exc_type: type[BaseException] | None, exc: BaseException | None, tb: TracebackType | None) -> None:
        if self._client is not None:
            await self._client.__aexit__(exc_type, exc, tb)
        if self._http is not None:
            await self._http.aclose()

    async def list_tools(self) -> list[ToolSpec]:
        assert self._client is not None, "use `async with`"
        return self._specs

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> ToolResult:
        assert self._client is not None, "use `async with`"
        try:
            with anyio.fail_after(TOOL_TIMEOUT_S):
                result = await self._client.call_tool(name, arguments)
        except TimeoutError:
            return ToolResult.failure("TOOL_TIMEOUT", f"{name} did not answer in {TOOL_TIMEOUT_S:.0f} s.")
        except Exception as exc:  # network trouble, protocol error: tell the model, never crash the turn
            logger.warning("tool call %s failed: %s", name, type(exc).__name__)
            return ToolResult.failure("TOOL_UNAVAILABLE", "The ordering system did not answer. Try again in a moment.")
        text = next((b.text for b in result.content if isinstance(b, TextContent)), "")
        if result.is_error:
            return _error_result(text)
        data = result.structured_content
        if data is None:
            data = _parse_object(text) or {"text": text}
        return ToolResult.success(data)


def _parse_object(text: str) -> dict[str, Any] | None:
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        return None
    return parsed if isinstance(parsed, dict) else None


def _error_result(text: str) -> ToolResult:
    """Our server's errors are JSON {code, message, details} (D-20); anything else is wrapped."""
    data = _parse_object(text)
    if data is not None and "code" in data:
        return ToolResult(ok=False, data=data, text=json.dumps(data, ensure_ascii=False))
    return ToolResult.failure("TOOL_ERROR", text[:300] or "The tool failed.")
