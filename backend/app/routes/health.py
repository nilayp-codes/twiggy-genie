"""GET /health: liveness plus the catalog state, so seeding can be checked from outside."""

import logging

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.db import get_db
from app.seed import table_counts

log = logging.getLogger(__name__)
router = APIRouter()


class HealthResponse(BaseModel):
    ok: bool
    seeded: bool  # both tables have rows
    restaurants: int | None  # None = the database could not be read
    dishes: int | None


@router.get("/health")
def health(db: Session = Depends(get_db)) -> HealthResponse:
    # Always 200 while the process is up: a database blip must not make Render restart us.
    try:
        restaurants, dishes = table_counts(db)
    except SQLAlchemyError:
        log.exception("health: cannot read table counts")
        return HealthResponse(ok=True, seeded=False, restaurants=None, dishes=None)
    return HealthResponse(ok=True, seeded=bool(restaurants and dishes), restaurants=restaurants, dishes=dishes)
