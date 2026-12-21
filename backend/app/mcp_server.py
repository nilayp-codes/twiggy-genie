"""MCP server (Streamable HTTP). Tools are thin wrappers over services (D-8, D-9)."""

from urllib.parse import urlparse

from mcp.server import MCPServer
from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.auth.provider import AccessToken, TokenVerifier
from mcp.server.auth.settings import AuthSettings
from mcp.server.transport_security import TransportSecuritySettings
from pydantic import AnyHttpUrl, BaseModel
from starlette.applications import Starlette

from app.auth import decode_token
from app.config import get_settings
from app.db import SessionLocal
from app.models import User


class JWTVerifier(TokenVerifier):
    """Called by the SDK on every /mcp request. None means 401."""

    async def verify_token(self, token: str) -> AccessToken | None:
        user_id = decode_token(token)
        if user_id is None:
            return None
        with SessionLocal() as db:
            if db.get(User, user_id) is None:  # token for a deleted user is not valid
                return None
        return AccessToken(token=token, client_id=user_id, scopes=[], subject=user_id)


class WhoAmI(BaseModel):
    user_id: str
    diet: str
    allergens: list[str]
    city: str


def _allowed_hosts() -> list[str]:
    host = urlparse(get_settings().public_base_url).hostname or "localhost"
    names = {host, "localhost", "127.0.0.1"}
    # Without this list the SDK answers 421 to any non-localhost Host header.
    return [h for n in sorted(names) for h in (n, f"{n}:*")]


def create_mcp_app() -> tuple[MCPServer, Starlette]:
    """Build a fresh server + ASGI app (a factory so tests get independent session managers)."""
    base = get_settings().public_base_url.rstrip("/")
    mcp = MCPServer(
        "Twiggy Genie",
        token_verifier=JWTVerifier(),
        auth=AuthSettings(
            # Required by the SDK even though we issue no OAuth tokens (D-9).
            issuer_url=AnyHttpUrl(base),
            resource_server_url=AnyHttpUrl(f"{base}/mcp"),
            validate_token_resource=False,
        ),
    )

    @mcp.tool()
    def whoami() -> WhoAmI:
        """Return the authenticated user's id, diet, allergens and city."""
        access = get_access_token()
        if access is None:  # cannot happen over HTTP: the SDK already returned 401
            raise PermissionError("not authenticated")
        with SessionLocal() as db:
            user = db.get(User, access.client_id)
            if user is None:
                raise PermissionError("unknown user")
            return WhoAmI(user_id=user.id, diet=user.diet, allergens=list(user.allergens), city=user.city)

    app = mcp.streamable_http_app(
        streamable_http_path="/mcp",
        stateless_http=True,  # no session state in process memory (CLAUDE.md rule 3)
        transport_security=TransportSecuritySettings(allowed_hosts=_allowed_hosts()),
    )
    return mcp, app
