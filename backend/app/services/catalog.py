"""Search, menu and name lookup (TRD §5). Reads only; never changes data.

Three rules hold in every function here:
- only the user's city is ever shown;
- a dish the user can't have (guardrails.dish_allowed) is never returned;
- restaurant names are never searched for cuisine or dishes (names lie, DATASET_NOTES).
"""

import re
import statistics
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from difflib import SequenceMatcher

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.errors import DomainError, ErrorCode
from app.models import Dish, Restaurant, User
from app.schemas import (
    CatalogSummary,
    DishView,
    MenuResult,
    NameLookup,
    OtherCityMatch,
    RestaurantCard,
    RestaurantRef,
    SampleDish,
    SearchHit,
    SearchResult,
)
from app.services.eta import eta_min, haversine_km
from app.services.guardrails import dish_allowed
from app.services.injection import display_description

DISHES_PER_HIT = 5  # how many matching dishes each search result lists
MAX_LIMIT = 50
SIMILAR_CUTOFF = 0.75  # name similarity (0-1) needed to be offered as "did you mean"
MAX_SUGGESTIONS = 5
SAMPLE_DISHES = 3  # shown by the signup steps


def _distance_km(user: User, restaurant: Restaurant) -> float:
    return haversine_km(user.lat, user.lng, restaurant.lat, restaurant.lng)


def _dish_view(d: Dish, km: float) -> DishView:
    return DishView(
        id=d.id,
        name=d.name,
        price=d.price,
        spice_level=d.spice_level,
        veg_type=d.veg_type,
        jain_friendly=d.jain_friendly,
        allergens=list(d.allergens),
        prep_minutes=d.prep_minutes,
        rating=d.rating,
        eta_min=eta_min(d.prep_minutes, km),
    )


def _ref_fields(r: Restaurant) -> dict[str, object]:
    return {"id": r.id, "name": r.name, "cuisine": r.cuisine, "rating": r.rating, "is_open": r.is_open}


def _ref(r: Restaurant) -> RestaurantRef:
    return RestaurantRef.model_validate(_ref_fields(r))


def _card_fields(r: Restaurant, eta: int | None) -> dict[str, object]:
    return {
        **_ref_fields(r),
        "open_hours": r.open_hours,
        "eta_min": eta,
        # Dataset free text: shown only under this name, and redacted if the detector flagged it.
        "untrusted_description": display_description(r.description, r.injection_flag),
    }


def _city_restaurants(db: Session, user: User) -> list[Restaurant]:
    return list(db.scalars(select(Restaurant).where(Restaurant.city == user.city).order_by(Restaurant.id)))


def _dishes_by_restaurant(db: Session, restaurant_ids: list[str]) -> dict[str, list[Dish]]:
    grouped: dict[str, list[Dish]] = {rid: [] for rid in restaurant_ids}
    for dish in db.scalars(select(Dish).where(Dish.restaurant_id.in_(restaurant_ids)).order_by(Dish.id)):
        grouped[dish.restaurant_id].append(dish)
    return grouped


def _median_eta(dishes: list[Dish], km: float) -> int | None:
    if not dishes:
        return None
    return statistics.median_low(eta_min(d.prep_minutes, km) for d in dishes)


# ---------------------------------------------------------------- search


def _tokens(query: str | None) -> list[str]:
    """Lowercase words of the query. A trailing "s" is dropped so "biryanis" finds "biryani"."""
    words = re.findall(r"[a-z0-9]+", (query or "").lower())
    return [w[:-1] if len(w) > 3 and w.endswith("s") else w for w in words]


@dataclass(frozen=True)
class _Filters:
    tokens: list[str]
    veg_only: bool
    max_price: int | None
    max_eta_min: int | None
    spice_min: int | None
    spice_max: int | None

    def accepts(self, dish: Dish, restaurant: Restaurant, km: float) -> bool:
        # The query is matched against the dish name and the cuisine field: never the restaurant name.
        text = f"{dish.name} {restaurant.cuisine}".lower()
        return (
            all(t in text for t in self.tokens)
            and (not self.veg_only or dish.veg_type == "veg")
            and (self.max_price is None or dish.price <= self.max_price)
            and (self.spice_min is None or dish.spice_level >= self.spice_min)
            and (self.spice_max is None or dish.spice_level <= self.spice_max)
            and (self.max_eta_min is None or eta_min(dish.prep_minutes, km) <= self.max_eta_min)
        )


def _hit(r: Restaurant, matches: list[Dish], km: float) -> SearchHit:
    best = sorted(matches, key=lambda d: (-d.rating, d.price, d.id))[:DISHES_PER_HIT]
    prices = [d.price for d in matches]
    return SearchHit.model_validate(
        {
            **_card_fields(r, _median_eta(matches, km)),
            "price_min": min(prices),
            "price_max": max(prices),
            "matching_dishes": [_dish_view(d, km) for d in best],
        }
    )


def search_restaurants(
    db: Session,
    user: User,
    *,
    query: str | None = None,
    cuisine: str | None = None,
    veg_only: bool = False,
    max_price: int | None = None,
    min_rating: float | None = None,
    max_eta_min: int | None = None,
    spice_min: int | None = None,
    spice_max: int | None = None,
    include_closed: bool = False,
    limit: int = 10,
) -> SearchResult:
    filters = _Filters(_tokens(query), veg_only, max_price, max_eta_min, spice_min, spice_max)
    candidates = [
        r
        for r in _city_restaurants(db, user)
        if (include_closed or r.is_open)
        and (min_rating is None or r.rating >= min_rating)
        and (not cuisine or cuisine.strip().lower() in r.cuisine.lower())
    ]
    dishes = _dishes_by_restaurant(db, [r.id for r in candidates])
    hits: list[SearchHit] = []
    hidden: list[Dish] = []
    total_dishes = 0
    for r in candidates:
        km = _distance_km(user, r)
        fitting = [d for d in dishes[r.id] if filters.accepts(d, r, km)]  # matches the search
        matches = [d for d in fitting if dish_allowed(user, d).ok]
        hidden += [d for d in fitting if not dish_allowed(user, d).ok]  # matched, but not for this user
        if matches:  # a restaurant with nothing the user may eat is not a result
            hits.append(_hit(r, matches, km))
            total_dishes += len(matches)
    hits.sort(key=lambda h: (-h.rating, h.eta_min or 0, h.id))
    return SearchResult(
        total_matches=len(hits),
        total_dishes=total_dishes,
        restaurants=hits[: max(1, min(limit, MAX_LIMIT))],
        hidden_count=len(hidden),
        hidden_reasons=_summarise_hidden(user, hidden),
    )


# ---------------------------------------------------------------- name lookup


def _norm(name: str) -> str:
    return " ".join(name.lower().split())


def find_restaurants_by_name(db: Session, user: User, name: str) -> NameLookup:
    """Exact (case/space-insensitive) and "did you mean" matches within the user's city.

    Similarity is judged on the whole name, so sharing only a number ("Spice House 7"
    vs "Dosa Junction 7") scores far below the cutoff. Suggestions are never auto-picked.
    """
    exact, similar = _match_names(_city_restaurants(db, user), name)
    other: list[OtherCityMatch] = []
    if not exact and not similar:
        # Say the name exists elsewhere (name + city only, no id) so the agent can explain
        # "that one is in Hyderabad" without being able to open or order from it.
        elsewhere = db.scalars(select(Restaurant).where(Restaurant.city != user.city).order_by(Restaurant.id))
        found_exact, found_similar = _match_names(list(elsewhere), name)
        other = [OtherCityMatch(name=r.name, city=r.city) for r in found_exact + found_similar]
    return NameLookup(
        query=name,
        exact=[_ref(r) for r in exact],
        similar=[_ref(r) for r in similar],
        other_city_matches=other,
    )


def _match_names(restaurants: list[Restaurant], name: str) -> tuple[list[Restaurant], list[Restaurant]]:
    """Split restaurants into (same name, similar name best-first, at most MAX_SUGGESTIONS)."""
    wanted = _norm(name)
    exact: list[Restaurant] = []
    scored: list[tuple[float, Restaurant]] = []
    for r in restaurants:
        if _norm(r.name) == wanted:
            exact.append(r)
            continue
        score = SequenceMatcher(None, wanted, _norm(r.name)).ratio()
        if score >= SIMILAR_CUTOFF:
            scored.append((score, r))
    scored.sort(key=lambda s: (-s[0], s[1].id))
    return exact, [r for _, r in scored[:MAX_SUGGESTIONS]]


# ---------------------------------------------------------------- menu


def _hidden_reason(user: User, dish: Dish) -> str:
    verdict = dish_allowed(user, dish)
    if verdict.code == ErrorCode.ALLERGEN_CONFLICT:
        return "contain " + ", ".join(verdict.details["allergens"])
    return f"not suitable for a {user.diet} diet"


def _summarise_hidden(user: User, hidden: Iterable[Dish]) -> list[str]:
    counts = Counter(_hidden_reason(user, d) for d in hidden)
    return [f"{n} hidden: {reason}" for reason, n in counts.most_common()]


def get_menu(db: Session, user: User, restaurant_id: str) -> MenuResult:
    restaurant = db.get(Restaurant, restaurant_id)
    if restaurant is None or restaurant.city != user.city:
        # Same answer for "doesn't exist" and "other city": we don't reveal what exists elsewhere.
        raise DomainError(
            ErrorCode.RESTAURANT_NOT_FOUND,
            f"No restaurant {restaurant_id} in {user.city}.",
            {"restaurant_id": restaurant_id, "city": user.city},
        )
    all_dishes = _dishes_by_restaurant(db, [restaurant.id])[restaurant.id]
    allowed = [d for d in all_dishes if dish_allowed(user, d).ok]
    hidden = [d for d in all_dishes if not dish_allowed(user, d).ok]
    km = _distance_km(user, restaurant)
    return MenuResult(
        restaurant=RestaurantCard.model_validate(_card_fields(restaurant, _median_eta(allowed, km))),
        dishes=[_dish_view(d, km) for d in allowed],
        hidden_count=len(hidden),
        hidden_reasons=_summarise_hidden(user, hidden),
    )


# ---------------------------------------------------------------- summary (no user)


@dataclass(frozen=True)
class _Eater:
    """The two things dish_allowed reads. Nobody has signed up yet."""

    diet: str
    allergens: list[str]


def _samples(dishes: list[Dish], restaurants: dict[str, Restaurant]) -> list[SampleDish]:
    """The best-rated few, no two with the same name or from the same restaurant."""
    picked: list[Dish] = []
    for d in sorted(dishes, key=lambda d: (-d.rating, -d.price, d.id)):
        if all(d.name != p.name and d.restaurant_id != p.restaurant_id for p in picked):
            picked.append(d)
        if len(picked) == SAMPLE_DISHES:
            break
    return [
        SampleDish(name=d.name, price=d.price, restaurant=restaurants[d.restaurant_id].name, city=restaurants[d.restaurant_id].city)
        for d in picked
    ]


def catalog_summary(
    db: Session, diet: str, allergens: list[str], city: str | None = None, max_price: int | None = None
) -> CatalogSummary:
    """What someone with this diet and these allergies could order: the same rule as search
    (dish_allowed, price), open restaurants only. `city` None means all six."""
    query = select(Restaurant).where(Restaurant.is_open)
    if city:
        query = query.where(Restaurant.city == city)
    restaurants = {r.id: r for r in db.scalars(query)}
    eater = _Eater(diet, allergens)
    allowed = [
        d
        for d in db.scalars(select(Dish).where(Dish.restaurant_id.in_(list(restaurants))))
        if (max_price is None or d.price <= max_price) and dish_allowed(eater, d).ok
    ]
    return CatalogSummary(
        dish_count=len(allowed),
        restaurant_count=len({d.restaurant_id for d in allowed}),
        samples=_samples(allowed, restaurants),
    )
