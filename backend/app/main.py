"""FastAPI entrypoint: REST routes plus the MCP app mounted at /mcp."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import anyio
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.agent.llm import LLMClient
from app.agent.mcp_client import McpToolClient
from app.agent.web_turn import ChatRuntime
from app.config import get_settings, require_real_jwt_secret
from app.db import init_db, request_slots
from app.guards import BodyLimit, RejectNulls
from app.mcp_server import create_mcp_app
from app.ratelimit import RateLimiter, Slots
from app.routes import auth, cart, catalog, chat, eval_token, health, orders, orders_stream, profile, restaurants
from app.routes.errors import install_error_handlers
from app.seed import seed_if_empty


logging.basicConfig(level=logging.INFO)  # so the startup seed's timing line shows in Render logs


def create_app() -> FastAPI:
    settings = get_settings()
    require_real_jwt_secret(settings)
    mcp, mcp_app = create_mcp_app()
    # One LLM client for every user: the request throttle and the quota memory must be shared.
    runtime = ChatRuntime(llm=LLMClient(settings), tool_client=McpToolClient)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        init_db()
        seed_if_empty()  # fresh Render + Neon deploy seeds itself
        # A mounted sub-app's own lifespan never runs, so we start the session manager here.
        async with mcp.session_manager.run():
            yield
            await runtime.drain(20.0)  # let running chat turns save before the server goes

    app = FastAPI(title="Twiggy Genie", lifespan=lifespan)
    app.state.chat = runtime
    app.state.db_slots = anyio.Semaphore(request_slots())
    app.state.order_streams = orders_stream.StreamRuntime()
    app.state.login_limiter = RateLimiter(settings.rate_limit_login_fail_per_min)
    app.state.chat_limiter = RateLimiter(settings.rate_limit_chat_per_min)
    app.state.chat_ip_limiter = RateLimiter(settings.rate_limit_chat_ip_per_min)
    app.state.chat_day_limiter = RateLimiter(settings.rate_limit_chat_ip_per_day, window_s=24 * 3600)
    app.state.chat_slots = Slots(settings.max_chat_turns)
    app.state.auth_limiter = RateLimiter(settings.rate_limit_auth_per_min)
    app.state.summary_limiter = RateLimiter(settings.rate_limit_summary_per_min)
    app.state.summary_cache = {}
    app.state.eval_limiter = RateLimiter(settings.rate_limit_eval_token_per_min)
    # The last middleware added runs first: CORS stays outside, so the browser can read a refusal.
    app.add_middleware(RejectNulls)
    app.add_middleware(BodyLimit)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,  # never "*"
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Authorization", "Content-Type"],
    )
    install_error_handlers(app)

    for module in (health, eval_token, auth, profile, restaurants, catalog, cart, orders, orders_stream, chat):
        app.include_router(module.router)
    app.mount("/", mcp_app)  # last: Mount("/") matches every path, so routes above go first
    return app


app = create_app()
