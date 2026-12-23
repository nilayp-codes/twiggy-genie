"""GET /api/catalog/summary: public counts for the signup steps. Catalog data only, no user data."""

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy.orm import Session

from app.allergens import KNOWN_ALLERGENS, normalise_allergens
from app.cities import normalise_city
from app.db import get_db
from app.errors import DomainError, ErrorCode
from app.routes.deps import limit_summary
from app.schemas import CatalogSummary, Diet
from app.services import catalog

router = APIRouter(prefix="/api/catalog", dependencies=[Depends(limit_summary)])

CACHE_ENTRIES = 500  # then start again: the price is part of the key, so the keys have no natural bound
MAX_PRICE = 100_000


@router.get("/summary")
def summary(
    request: Request,
    response: Response,
    diet: Diet = "nonveg",
    city: str = "",
    allergens: str = Query(default="", max_length=200),  # comma separated
    max_price: int | None = Query(default=None, ge=1, le=MAX_PRICE),
    db: Session = Depends(get_db),
) -> CatalogSummary:
    name = normalise_city(city) if city else None
    if city and name is None:
        raise DomainError(ErrorCode.INVALID_INPUT, "Unknown city.")
    # A tag no dish carries cannot change the answer; dropping it keeps the cache keys few.
    tags = sorted(set(normalise_allergens(allergens.split(","))) & set(KNOWN_ALLERGENS))
    # The catalog never changes while the server runs, so an answer stays right until a restart.
    cache: dict[tuple[object, ...], CatalogSummary] = request.app.state.summary_cache
    key = (diet, name, tuple(tags), max_price)
    found = cache.get(key)
    if found is None:
        if len(cache) >= CACHE_ENTRIES:
            cache.clear()
        found = cache[key] = catalog.catalog_summary(db, diet, tags, name, max_price)
    response.headers["Cache-Control"] = "public, max-age=300"
    return found
