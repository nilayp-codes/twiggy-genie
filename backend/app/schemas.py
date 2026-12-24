"""Request/response models at the HTTP boundary."""

import math
import re
from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import AfterValidator, BaseModel, BeforeValidator, ConfigDict, Field, StringConstraints, model_validator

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


# The profile fields are cleaned the same way wherever they arrive (eval token, signup, PUT profile).
def _clean_diet(v: Any) -> Any:
    if not isinstance(v, str):
        return v
    key = v.strip().lower()
    return _DIET_ALIASES.get(key, key)


def _clean_city(v: Any) -> str:
    if not isinstance(v, str):
        raise ValueError("city must be a string")
    name = normalise_city(v)
    if name is None:
        raise ValueError(f"unknown city {v!r}; use one of {sorted(CITY_CENTRES)}")
    return name


def _clean_allergens(v: Any) -> list[str]:
    if v is None:
        return []
    if isinstance(v, str):  # "peanut, dairy" -> list
        v = v.split(",")
    if not isinstance(v, list):
        raise ValueError("allergens must be a list of strings")
    return normalise_allergens([str(x) for x in v])


def _clean_budget(v: Any) -> int:
    if v is None:
        return 500
    if isinstance(v, bool):
        raise ValueError("budget must be a number")
    try:
        n = float(v)  # accepts 500, 500.0, "500"
    except (TypeError, ValueError):
        raise ValueError("budget must be a number") from None
    if not math.isfinite(n) or n <= 0:
        raise ValueError("budget must be a number greater than 0")
    return int(n)


DietField = Annotated[Diet, BeforeValidator(_clean_diet)]
CityField = Annotated[str, BeforeValidator(_clean_city)]
AllergenField = Annotated[list[str], BeforeValidator(_clean_allergens)]
BudgetField = Annotated[int, BeforeValidator(_clean_budget)]


class EvalTokenRequest(BaseModel):
    """Lenient on purpose (D-12): only a missing/unknown diet or city, or budget <= 0, is a 422."""

    model_config = ConfigDict(extra="ignore")  # unknown keys are dropped, not rejected

    diet: DietField
    city: CityField
    allergens: AllergenField = Field(default_factory=list)
    budget: BudgetField = 500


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
    eta_min: int | None = None  # this dish ordered alone: prep + travel + pickup. Quote this, not prep_minutes.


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
    total_matches: int  # matching RESTAURANTS, before `limit`
    restaurants: list[SearchHit]
    total_dishes: int = 0  # matching dishes the user may eat, across all of them (not only those listed)
    # Dishes that fit the search (query, price, spice, ...) but were left out because of the
    # user's diet or allergens. Without this, "nothing suits you" looks like "the city has none".
    hidden_count: int = 0
    hidden_reasons: list[str] = []  # e.g. "5 hidden: contain soy"


class SampleDish(BaseModel):
    name: str
    price: int
    restaurant: str
    city: str


class CatalogSummary(BaseModel):
    """Counts for someone who has not signed up yet: catalog facts only, nothing about any user."""

    dish_count: int
    restaurant_count: int  # open restaurants with at least one dish counted above
    samples: list[SampleDish]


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
    veg_type: str | None = None  # veg | egg | nonveg; None only for a dish that is gone from the menu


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
    allergens: list[str] = []  # every allergen tag of every dish in this order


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
    minutes_left: int | None = None  # until delivery, in real minutes; None once it is over
    sim_speed: float = 1.0  # above 1 the demo's deliveries run faster than real time


class UsualOrder(BaseModel):
    """A restaurant + item combination the user has ordered before (for "your usual")."""

    restaurant_id: str
    restaurant_name: str
    items: list[CartItemView]  # today's prices
    times_ordered: int
    last_ordered_at: datetime
    total: int  # of `items`
    blocked: str | None  # why it cannot be ordered now (city, closed, diet, allergen); None: it can
    message: str  # saying this in the chat orders exactly this again


class UsualCard(BaseModel):
    """What an empty chat offers a user who has ordered before."""

    kind: Literal["usual", "again"]
    order: UsualOrder


class UsualCardResult(BaseModel):
    card: UsualCard | None


class OrderHistoryItem(OrderView):
    """REST only: an order in the list, with the chat message that orders it again."""

    reorder_message: str


# ---- Profile and usual orders (extra MCP tools).


class ProfileView(BaseModel):
    diet: str
    allergens: list[str]
    city: str
    delivery_address: str  # the only address an order can go to (D-7)
    budget: int  # a soft limit: going over it only produces a warning at preview


class UsualOrdersResult(BaseModel):
    orders: list[UsualOrder]  # most-ordered first; may be empty for a new user
    last: UsualOrder | None = None  # the most recent one, however often it was ordered


# ---- REST accounts, profile and cart (the web app; MCP has its own tool arguments).

MAX_PASSWORD_BYTES = 72  # bcrypt silently ignores (or refuses) anything longer
MIN_PASSWORD_CHARS = 8
_EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")  # shape only: we never send mail


def _clean_email(v: str) -> str:
    email = v.strip().lower()
    if len(email) > 255 or not _EMAIL.fullmatch(email):
        raise ValueError("not a valid email address")
    return email


def _check_password(v: str) -> str:
    if len(v) < MIN_PASSWORD_CHARS or len(v.encode()) > MAX_PASSWORD_BYTES:
        raise ValueError(f"password must be at least {MIN_PASSWORD_CHARS} characters and at most {MAX_PASSWORD_BYTES} bytes")
    return v


def _short_allergens(v: list[str]) -> list[str]:
    if len(v) > 20 or any(len(a) > 40 for a in v):
        raise ValueError("at most 20 allergens of 40 characters each")
    return v


Email = Annotated[str, AfterValidator(_clean_email)]
Name = Annotated[str, Field(max_length=100)]
Address = Annotated[str, Field(max_length=255)]
ShortAllergens = Annotated[AllergenField, AfterValidator(_short_allergens)]
SaneBudget = Annotated[BudgetField, Field(ge=1, le=1_000_000)]


class SignupRequest(BaseModel):
    """diet and city are required: no default is safe to guess for them."""

    model_config = ConfigDict(extra="forbid")

    email: Email
    password: Annotated[str, AfterValidator(_check_password)]
    diet: DietField
    city: CityField
    name: Name = ""
    address: Address = ""
    allergens: ShortAllergens = Field(default_factory=list)
    budget: SaneBudget = 500


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # No format or length rules here: a wrong login always gets the same INVALID_CREDENTIALS.
    email: str = Field(max_length=300)
    password: str = Field(max_length=300)


class TokenResponse(BaseModel):
    token: str


class ProfileUpdate(BaseModel):
    """Only the fields you send change. `"allergens": []` clears them; leaving the field out (or null) keeps them."""

    model_config = ConfigDict(extra="forbid")

    name: Name | None = None
    city: CityField | None = None
    address: Address | None = None
    diet: DietField | None = None
    allergens: ShortAllergens | None = None
    budget: SaneBudget | None = None

    @model_validator(mode="before")
    @classmethod
    def _null_means_unchanged(cls, data: Any) -> Any:
        # Drop nulls before the field cleaners run (the allergen cleaner would turn null into "none").
        return {k: v for k, v in data.items() if v is not None} if isinstance(data, dict) else data


class AccountProfile(BaseModel):
    email: str
    name: str
    city: str
    address: str
    diet: str
    allergens: list[str]
    budget: int


class ProfileUpdateResult(AccountProfile):
    removed_from_cart: list[str] = []  # dish names the new diet, allergens or city took out of the cart


class AddItemRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dish_id: str = Field(max_length=10)
    qty: int = 1  # the service checks the range (INVALID_QUANTITY)
    replace_cart: bool = False


class UpdateItemRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    qty: int


class PlaceOrderRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    confirmation_id: str | None = None  # optional on purpose: the service answers CONFIRMATION_REQUIRED
    confirm_high_value: bool = False


# ---- Chat.


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    conversation_id: str | None = Field(default=None, max_length=36)  # None starts a new conversation
    message: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]


class ToolTrace(BaseModel):
    name: str
    args: dict[str, Any]
    ok: bool
    ms: int
    summary: str


class OptionView(BaseModel):
    """One dish offered in a reply, for a screen that draws it as a row."""

    number: int
    dish_id: str
    name: str
    restaurant: str
    price: int
    eta_min: int | None
    veg_type: str | None
    extra: str  # "rated 4.5 · spice 2/5" or the short reason; "" when there is none
    line: str  # the line of the reply's text that this row replaces


class QuickReply(BaseModel):
    """A button under the newest reply. Tapping it sends `message` as an ordinary chat message."""

    label: str
    message: str


class MessageView(BaseModel):
    id: int
    role: str
    text: str
    tools: list[ToolTrace]
    preview: dict[str, Any] | None
    confirm_total: int | None = None  # this reply asked for the second "yes" on this amount
    options: list[OptionView] = []
    quick: list[QuickReply] = []
    created_at: datetime


class ConversationSummary(BaseModel):
    id: str
    title: str
    updated_at: datetime
    busy: bool  # a reply is still being written


class ConversationDetail(ConversationSummary):
    messages: list[MessageView]
    lang: str = "en"  # en | hinglish | hi: the language of the lines the web app writes itself
    price_limit: int | None = None  # stated in this chat: the cart panel warns about this one
