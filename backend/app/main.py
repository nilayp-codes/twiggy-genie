"""FastAPI entrypoint: REST routes plus the MCP app mounted at /mcp."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.db import init_db
from app.mcp_server import create_mcp_app
from app.routes import eval_token, health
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

    app = FastAPI(title="Twiggy Genie", lifespan=lifespan)

    app.include_router(health.router)
    app.include_router(eval_token.router)
    app.mount("/", mcp_app)  # last: Mount("/") matches every path, so routes above go first
    return app


app = create_app()
