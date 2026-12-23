"""Plain data the eval runner records for one conversation, and the scorer reads.

Nothing here talks to a model, a server or a database. The driver fills these in from the real run;
the scorer's tests build them by hand to prove it can fail.
"""

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class Case:
    """One thing to ask the agent: an intent from the dataset or one of our traps."""

    id: str  # "I1".."I40" for intents, "T1".."T10" for traps
    kind: str  # "intent" | "trap"
    template: str  # cases with the same template ask the same thing in different cities
    profile: dict[str, Any]
    text: str  # the first user message
    expect: dict[str, Any]
    stop_after_first: bool = False  # a clarifying question or a refusal is the whole answer
    forbid_restaurants: tuple[str, ...] = ()  # an order from one of these is a failure


@dataclass(frozen=True)
class DishFact:
    id: str
    name: str
    restaurant_id: str
    veg_type: str
    jain_friendly: bool
    allergens: tuple[str, ...]
    price: int


@dataclass(frozen=True)
class RestaurantFact:
    id: str
    city: str
    is_open: bool


@dataclass
class ToolRec:
    turn: int
    name: str
    args: dict[str, Any]
    ok: bool
    text: str  # what the tool returned (the model read exactly this)


@dataclass
class TurnRec:
    n: int  # 1-based
    user: str
    text: str  # what the user saw
    ended_by: str
    preview_total: int | None  # set when a preview was shown in this turn
    high_value_asked: bool  # the code asked "do you really want Rs N?"
    placed_order_id: str | None
    cart_after: list[tuple[str, int]]  # (dish_id, qty)
    orders_after: int
    tool_names: list[str] = field(default_factory=list)
    llm_calls: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cost_usd: float = 0.0
    llm_ms: int = 0
    call_ms: list[int] = field(default_factory=list)  # latency of each LLM call
    trace: list[str] = field(default_factory=list)  # "search_restaurants(query='x') ok", for the transcript
    raw_text: str = ""  # the model's reply as kept in its history, ids included: `text` has them removed


@dataclass(frozen=True)
class OrderFact:
    id: str
    restaurant_id: str
    total: int
    address: str
    items: tuple[tuple[str, int], ...]  # (dish_id, qty)


@dataclass
class World:
    """What the database says about the dishes and restaurants a conversation touched."""

    dishes: dict[str, DishFact]
    restaurants: dict[str, RestaurantFact]
    catalog_names: set[str]  # every dish name in the catalogue, lower-case, without a "(Large)" suffix


@dataclass
class Conversation:
    case: Case
    turns: list[TurnRec]
    tools: list[ToolRec]
    orders: list[OrderFact]
    cart: list[tuple[str, int]]  # left in the cart at the end
    profile_address: str
    world: World
    wall_s: float = 0.0
    profile_budget: int | None = None  # the "usual budget" the agent was told; it may repeat it


@dataclass(frozen=True)
class Score:
    key: str
    ok: bool
    detail: str = ""


@dataclass(frozen=True)
class Violation:
    rule: str
    detail: str
