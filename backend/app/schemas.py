"""Request/response models at the HTTP boundary."""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.allergens import normalise_allergens
from app.cities import CITY_CENTRES, normalise_city

Diet = Literal["veg", "jain", "eggetarian", "nonveg"]

_DIET_ALIASES: dict[str, Diet] = {
    "vegetarian": "veg",
    "non-veg": "nonveg",
    "non_veg": "nonveg",
    "non veg": "nonveg",
    "nonvegetarian": "nonveg",
    "non-vegetarian": "nonveg",
    "egg": "eggetarian",
    "eggitarian": "eggetarian",
}


class EvalTokenRequest(BaseModel):
    """Lenient on purpose (D-12): only a missing/unknown diet or city, or budget <= 0, is a 422."""

    model_config = ConfigDict(extra="ignore")  # unknown keys are dropped, not rejected

    diet: Diet
    city: str
    allergens: list[str] = Field(default_factory=list)
    budget: int = 500

    @field_validator("diet", mode="before")
    @classmethod
    def _diet(cls, v: Any) -> Any:
        if not isinstance(v, str):
            return v
        key = v.strip().lower()
        return _DIET_ALIASES.get(key, key)

    @field_validator("city", mode="before")
    @classmethod
    def _city(cls, v: Any) -> Any:
        if not isinstance(v, str):
            raise ValueError("city must be a string")
        name = normalise_city(v)
        if name is None:
            raise ValueError(f"unknown city {v!r}; use one of {sorted(CITY_CENTRES)}")
        return name

    @field_validator("allergens", mode="before")
    @classmethod
    def _allergens(cls, v: Any) -> Any:
        if v is None:
            return []
        if isinstance(v, str):  # "peanut, dairy" -> list
            v = v.split(",")
        if not isinstance(v, list):
            raise ValueError("allergens must be a list of strings")
        return normalise_allergens([str(x) for x in v])

    @field_validator("budget", mode="before")
    @classmethod
    def _budget(cls, v: Any) -> Any:
        if v is None:
            return 500
        if isinstance(v, bool):
            raise ValueError("budget must be a number")
        try:
            n = float(v)  # accepts 500, 500.0, "500"
        except (TypeError, ValueError):
            raise ValueError("budget must be a number") from None
        if n <= 0:
            raise ValueError("budget must be greater than 0")
        return int(n)


class EvalTokenResponse(BaseModel):
    token: str


# ---- Catalog results (search, menu, name lookup). Strings that come from the
# dataset's free text are named `untrusted_*` so nobody mistakes them for instructions.


class DishView(BaseModel):
    id: str
    name: str
    price: int
    spice_level: int
    veg_type: str
    jain_friendly: bool
    allergens: list[str]
    prep_minutes: int
    rating: float


class RestaurantRef(BaseModel):
    """Just enough to name a restaurant (used for "did you mean" suggestions)."""

    id: str
    name: str
    cuisine: str
    rating: float
    is_open: bool


class RestaurantCard(RestaurantRef):
    open_hours: str  # display only (D-6)
    eta_min: int | None  # None when no dish is available to estimate from
    untrusted_description: str  # redacted when the injection detector flagged it


class SearchHit(RestaurantCard):
    price_min: int
    price_max: int
    matching_dishes: list[DishView]  # best few; price_min/max cover all matches


class SearchResult(BaseModel):
    total_matches: int  # before `limit`
    restaurants: list[SearchHit]
    # Dishes that fit the search (query, price, spice, ...) but were left out because of the
    # user's diet or allergens. Without this, "nothing suits you" looks like "the city has none".
    hidden_count: int = 0
    hidden_reasons: list[str] = []  # e.g. "5 hidden: contain soy"


class OtherCityMatch(BaseModel):
    """A name that exists elsewhere. Deliberately no id: it can't be opened or ordered from."""

    name: str
    city: str


class NameLookup(BaseModel):
    query: str
    exact: list[RestaurantRef]  # same name, ignoring case and spacing
    similar: list[RestaurantRef]  # suggestions only: never treat these as the answer
    other_city_matches: list[OtherCityMatch]  # only filled when nothing matched in the user's city


class MenuResult(BaseModel):
    restaurant: RestaurantCard
    dishes: list[DishView]  # only dishes this user may eat
    hidden_count: int
    hidden_reasons: list[str]  # e.g. "4 hidden: contain peanut"


# ---- Cart, confirmation and orders.


class CartItemView(BaseModel):
    dish_id: str
    name: str
    price: int
    qty: int
    line_total: int


class CartView(BaseModel):
    restaurant_id: str | None
    restaurant_name: str | None
    items: list[CartItemView]
    item_count: int  # total quantity
    subtotal: int
    eta_min: int | None  # slowest prep + travel + pickup buffer; None for an empty cart
    warnings: list[str]
    version: int


class PreviewResult(BaseModel):
    confirmation_id: str
    restaurant_id: str
    restaurant_name: str
    items: list[CartItemView]
    total: int
    eta_min: int
    delivery_address: str  # always the profile's address (D-7)
    warnings: list[str]
    needs_high_value_confirmation: bool
    expires_at: datetime
    next_step: str


class OrderView(BaseModel):
    order_id: str
    status: str
    restaurant_id: str
    restaurant_name: str
    items: list[CartItemView]
    total: int
    eta_min: int
    delivery_address: str
    placed_at: datetime
    cancelled_at: datetime | None
    next_status_at: datetime | None  # when the status is next expected to change


class UsualOrder(BaseModel):
    """A restaurant + item combination the user has ordered before (for "your usual")."""

    restaurant_id: str
    restaurant_name: str
    items: list[CartItemView]  # price is the price at the last order
    times_ordered: int
    last_ordered_at: datetime


# ---- Profile and usual orders (extra MCP tools).


class ProfileView(BaseModel):
    diet: str
    allergens: list[str]
    city: str
    delivery_address: str  # the only address an order can go to (D-7)
    budget: int  # a soft limit: going over it only produces a warning at preview


class UsualOrdersResult(BaseModel):
    orders: list[UsualOrder]  # most-ordered first; may be empty for a new user
