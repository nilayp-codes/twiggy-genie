"""Profile guardrails (TRD §3, §7). Pure functions: no DB, no clock, no network.

The MCP tools, the agent and the tests all call these, so there is one copy of
each rule. They take anything with the right attributes (an ORM row or a plain
object in a test), and return a `Verdict` instead of raising, so a caller can
filter a whole menu without try/except. `raise_if_blocked()` turns a bad
verdict into the typed `DomainError`.
"""

from dataclasses import dataclass, field
from typing import Any, Protocol

from app.allergens import normalise_allergens
from app.errors import DomainError, ErrorCode


class _Profile(Protocol):
    @property
    def diet(self) -> str: ...
    @property
    def allergens(self) -> list[str]: ...


class _DishTags(Protocol):
    @property
    def id(self) -> str: ...
    @property
    def name(self) -> str: ...
    @property
    def veg_type(self) -> str: ...
    @property
    def jain_friendly(self) -> bool: ...
    @property
    def allergens(self) -> list[str]: ...


class _RestaurantStatus(Protocol):
    @property
    def id(self) -> str: ...
    @property
    def name(self) -> str: ...
    @property
    def is_open(self) -> bool: ...


@dataclass(frozen=True)
class Verdict:
    """ok, or a typed reason (code + message + details)."""

    ok: bool
    code: ErrorCode | None = None
    message: str = ""
    details: dict[str, Any] = field(default_factory=dict)

    def raise_if_blocked(self) -> None:
        if not self.ok and self.code is not None:
            raise DomainError(self.code, self.message, self.details)


OK = Verdict(ok=True)


def _blocked(code: ErrorCode, message: str, details: dict[str, Any]) -> Verdict:
    return Verdict(ok=False, code=code, message=message, details=details)


def _diet_allows(diet: str, veg_type: str, jain_friendly: bool) -> bool:
    """TRD §3 diet rules. An unknown diet allows nothing (fail closed)."""
    if diet == "nonveg":
        return True
    if diet == "eggetarian":
        return veg_type in ("veg", "egg")
    if diet == "veg":
        return veg_type == "veg"
    if diet == "jain":
        return veg_type == "veg" and jain_friendly
    return False


def _allergen_hits(user: _Profile, dish: _DishTags) -> list[str]:
    """The user's allergens that this dish carries, in the dataset's vocabulary."""
    mine = normalise_allergens(list(user.allergens))
    tags = set(normalise_allergens(list(dish.allergens)))
    if dish.veg_type == "egg":
        tags.add("egg")  # belt and braces: the data tags every egg dish, but we don't rely on it
    return [a for a in mine if a in tags]


def dish_allowed(user: _Profile, dish: _DishTags) -> Verdict:
    """Allergens are checked before diet: a safety problem is reported first."""
    hits = _allergen_hits(user, dish)
    if hits:
        return _blocked(
            ErrorCode.ALLERGEN_CONFLICT,
            f"{dish.name} contains {', '.join(hits)}, which you are allergic to.",
            {"dish_id": dish.id, "dish_name": dish.name, "allergens": hits},
        )
    if not _diet_allows(user.diet, dish.veg_type, dish.jain_friendly):
        return _blocked(
            ErrorCode.DIET_CONFLICT,
            f"{dish.name} does not fit a {user.diet} diet.",
            {
                "dish_id": dish.id,
                "dish_name": dish.name,
                "diet": user.diet,
                "dish_veg_type": dish.veg_type,
                "dish_jain_friendly": dish.jain_friendly,
            },
        )
    return OK


def restaurant_orderable(restaurant: _RestaurantStatus) -> Verdict:
    """D-6: `is_open == false` is the hard rule. open_hours are display only."""
    if restaurant.is_open:
        return OK
    return _blocked(
        ErrorCode.RESTAURANT_CLOSED,
        f"{restaurant.name} is closed right now.",
        {"restaurant_id": restaurant.id, "restaurant_name": restaurant.name},
    )
