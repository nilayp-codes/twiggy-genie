"""GET /health: liveness, catalog state, database kind and memory, so a deploy can be checked from outside.
GET /ping: liveness only, for the pingers that run all day."""

import logging
import re
from pathlib import Path

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.db import get_db
from app.seed import table_counts

log = logging.getLogger(__name__)
router = APIRouter()
PROC_STATUS = Path("/proc/self/status")  # Linux only: the free host kills the service above 512 MB


def memory_mb(field: str, status: Path = PROC_STATUS) -> int | None:
    """This process's VmRSS (now) or VmHWM (peak since it started) in MB; None where there is no /proc."""
    try:
        text = status.read_text()
    except OSError:
        return None
    found = re.search(rf"^{field}:\s+(\d+) kB", text, re.M)
    return int(found.group(1)) // 1024 if found else None


class HealthResponse(BaseModel):
    ok: bool
    seeded: bool  # both tables have rows
    restaurants: int | None  # None = the database could not be read
    dishes: int | None
    database: str  # "postgresql" on the live site; "sqlite" is the local default
    memory_mb: int | None
    peak_memory_mb: int | None


class PingResponse(BaseModel):
    ok: bool


# The host's health check and the keep-alive pinger call this every few seconds or minutes. It never
# touches the database, so they cannot keep a free Neon database awake. `async`: it answers even when
# every worker thread is busy.
@router.get("/ping")
async def ping() -> PingResponse:
    return PingResponse(ok=True)


@router.get("/health")
def health(db: Session = Depends(get_db)) -> HealthResponse:
    # Always 200 while the process is up: a database blip must not make Render restart us.
    restaurants: int | None = None
    dishes: int | None = None
    try:
        restaurants, dishes = table_counts(db)
    except SQLAlchemyError:
        log.exception("health: cannot read table counts")
    return HealthResponse(
        ok=True, seeded=bool(restaurants and dishes), restaurants=restaurants, dishes=dishes,
        database=db.get_bind().dialect.name, memory_mb=memory_mb("VmRSS"), peak_memory_mb=memory_mb("VmHWM"),
    )  # fmt: skip
