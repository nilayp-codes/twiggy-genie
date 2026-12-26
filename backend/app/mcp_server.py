"""MCP server (Streamable HTTP). The tools live in mcp_tools.py (D-8, D-9, D-20)."""

import json
import logging
from typing import Any
from urllib.parse import urlparse

import anyio.to_thread
from mcp.server import MCPServer
from mcp.server.auth.provider import AccessToken, TokenVerifier
from mcp.server.auth.settings import AuthSettings
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import CallToolResult, TextContent
from pydantic import AnyHttpUrl, ValidationError
from starlette.applications import Starlette

from app.auth import decode_token
from app.config import get_settings
from app.db import SessionLocal
from app.errors import DomainError, ErrorCode
from app.guards import NUL_MESSAGE, has_nul
from app.mcp_tools import TOOLS, WORKFLOW
from app.models import User

logger = logging.getLogger(__name__)


class JWTVerifier(TokenVerifier):
    """Called by the SDK on every /mcp request. None means 401."""

    async def verify_token(self, token: str) -> AccessToken | None:
        user_id = decode_token(token)
        if user_id is None:
            return None
        # The agent runs in this same process and shares this event loop. A database call made
        # directly here would freeze every other request while it waits, so it runs on a worker
        # thread (the same way the SDK runs our sync tools).
        if not await anyio.to_thread.run_sync(user_exists, user_id):  # a deleted user's token is not valid
            return None
        return AccessToken(token=token, client_id=user_id, scopes=[], subject=user_id)


def user_exists(user_id: str) -> bool:
    with SessionLocal() as db:
        return db.get(User, user_id) is not None


def error_payload(exc: ToolError) -> dict[str, Any]:
    """{code, message, details} for any tool failure. Never contains a stack trace or SQL."""
    cause = exc.__cause__
    if isinstance(cause, DomainError):
        return cause.to_dict()
    if isinstance(cause, ValidationError):
        problems = [
            {"field": ".".join(str(p) for p in e["loc"]), "problem": e["msg"]}
            for e in cause.errors(include_url=False, include_context=False, include_input=False)
        ]
        text = "; ".join(f"{p['field']}: {p['problem']}" for p in problems)
        return {"code": "INVALID_INPUT", "message": f"Invalid arguments. {text}", "details": {"problems": problems}}
    if isinstance(cause, PermissionError):
        return {"code": "UNAUTHENTICATED", "message": "The bearer token does not match a user.", "details": {}}
    if cause is None:  # e.g. an unknown tool name: the SDK's own message is safe to show
        return {"code": "TOOL_ERROR", "message": str(exc), "details": {}}
    logger.error("tool crashed", exc_info=cause)
    return {"code": "INTERNAL_ERROR", "message": "Unexpected server error. Nothing was changed by this call.", "details": {}}


class TwiggyServer(MCPServer):
    """MCPServer whose tool failures are `isError` results holding plain JSON (D-20).

    The SDK's own error text is prefixed ("Error executing tool x: ..."), so it would not be JSON.
    """

    async def call_tool(self, name: str, arguments: dict[str, Any], *args: Any, **kwargs: Any) -> Any:
        if has_nul(arguments):  # before any tool: Postgres would turn it into INTERNAL_ERROR
            return _failed(DomainError(ErrorCode.INVALID_INPUT, NUL_MESSAGE).to_dict())
        try:
            return await super().call_tool(name, arguments, *args, **kwargs)
        except ToolError as exc:
            return _failed(error_payload(exc))


def _failed(payload: dict[str, Any]) -> CallToolResult:
    return CallToolResult(content=[TextContent(type="text", text=json.dumps(payload))], is_error=True)


def _allowed_hosts() -> list[str]:
    host = urlparse(get_settings().public_base_url).hostname or "localhost"
    names = {host, "localhost", "127.0.0.1"}
    # Without this list the SDK answers 421 to any non-localhost Host header.
    return [h for n in sorted(names) for h in (n, f"{n}:*")]


def create_mcp_app() -> tuple[MCPServer, Starlette]:
    """Build a fresh server + ASGI app (a factory so tests get independent session managers)."""
    base = get_settings().public_base_url.rstrip("/")
    mcp = TwiggyServer(
        "Twiggy Genie",
        instructions=WORKFLOW,
        token_verifier=JWTVerifier(),
        auth=AuthSettings(
            # Required by the SDK even though we issue no OAuth tokens (D-9).
            issuer_url=AnyHttpUrl(base),
            resource_server_url=AnyHttpUrl(f"{base}/mcp"),
            validate_token_resource=False,
        ),
    )
    for fn, annotations in TOOLS:
        mcp.add_tool(fn, annotations=annotations)
    app = mcp.streamable_http_app(
        streamable_http_path="/mcp",
        stateless_http=True,  # no session state in process memory (CLAUDE.md rule 3)
        transport_security=TransportSecuritySettings(allowed_hosts=_allowed_hosts()),
    )
    return mcp, app
