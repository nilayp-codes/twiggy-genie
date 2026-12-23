"""FastAPI entrypoint: REST routes plus the MCP app mounted at /mcp."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import get_settings
from app.db import init_db
from app.mcp_server import create_mcp_app
from app.ratelimit import RateLimiter
from app.routes import auth, cart, eval_token, health, orders, profile, restaurants
from app.routes.errors import install_error_handlers
from app.seed import seed_if_empty


logging.basicConfig(level=logging.INFO)  # so the startup seed's timing line shows in Render logs


def create_app() -> FastAPI:
    mcp, mcp_app = create_mcp_app()

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        init_db()
        seed_if_empty()  # fresh Render + Neon deploy seeds itself
        # A mounted sub-app's own lifespan never runs, so we start the session manager here.
        async with mcp.session_manager.run():
            yield

    settings = get_settings()
    app = FastAPI(title="Twiggy Genie", lifespan=lifespan)
    app.state.auth_limiter = RateLimiter(settings.rate_limit_auth_per_min)
    app.state.eval_limiter = RateLimiter(settings.rate_limit_eval_token_per_min)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,  # never "*"
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Authorization", "Content-Type"],
    )
    install_error_handlers(app)

    for module in (health, eval_token, auth, profile, restaurants, cart, orders):
        app.include_router(module.router)
    app.mount("/", mcp_app)  # last: Mount("/") matches every path, so routes above go first
    return app


app = create_app()
