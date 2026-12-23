"""GET /api/restaurants (the same filters as the MCP search_restaurants) and a restaurant's menu."""

from dataclasses import dataclass

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import User
from app.routes.deps import get_current_user
from app.schemas import MenuResult, SearchResult
from app.services import catalog

router = APIRouter(prefix="/api/restaurants")


@dataclass
class SearchFilters:
    """The query string, one field per MCP search argument."""

    query: str | None = None
    cuisine: str | None = None
    veg_only: bool = False
    max_price: int | None = None
    min_rating: float | None = None
    max_eta_min: int | None = None
    spice_min: int | None = None
    spice_max: int | None = None
    include_closed: bool = False
    limit: int = 10


@router.get("")
def search(
    filters: SearchFilters = Depends(), user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> SearchResult:
    return catalog.search_restaurants(db, user, **vars(filters))


@router.get("/{restaurant_id}/menu")
def menu(restaurant_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> MenuResult:
    return catalog.get_menu(db, user, restaurant_id)
