"""What "Something else" offers (D-43): dishes like the ones in the cart. Pure: no I/O.

Like means the same kind of dish (a dosa for a dosa) or the same cuisine, then a similar price. Every
candidate comes from a tool result, so diet and allergens are already applied; the limits the user
gave are applied here. Only when nothing alike fits is anything else offered.
"""

import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

COUNT = 3

# The dataset's dish names by kind (a test checks every name has one). A dish can be of two kinds.
KINDS: dict[str, tuple[str, ...]] = {
    "south indian": ("masala dosa", "mysore masala dosa", "idli sambar", "medu vada", "rava upma"),
    "biryani": (
        "veg dum biryani", "paneer biryani", "egg biryani", "hyderabadi chicken biryani", "mutton biryani",
    ),  # fmt: skip
    "rice": ("jeera rice", "lemon rice", "egg fried rice", "schezwan fried rice", "millet khichdi"),
    "chinese": (
        "veg hakka noodles", "schezwan fried rice", "egg fried rice", "veg manchurian", "chilli paneer",
        "kung pao chicken",
    ),  # fmt: skip
    "curry": (
        "butter chicken", "chettinad chicken", "kadai paneer", "paneer butter masala", "dal makhani",
        "rogan josh", "prawn curry", "crab masala",
    ),  # fmt: skip
    "north indian bread": ("aloo paratha", "chole bhature"),
    "street food": ("bhel puri", "pani puri", "dabeli", "vada pav", "pav bhaji", "sprouts chaat", "chicken kathi roll"),
    "bowl": ("paneer tikka salad", "quinoa salad", "grilled chicken bowl", "sprouts chaat", "millet khichdi"),
    "seafood": ("fish fry", "prawn curry", "crab masala"),
    "thali": ("veg thali",),
    "sweet": ("gulab jamun", "rasmalai", "chocolate brownie", "fruit custard", "peanut chikki"),
}
# Where a kind of dish is at home. A dosa can be on a menu filed under "Desserts": restaurant names and
# cuisines are loose in this data, and its own kitchen has the idli and vada that are like it.
HOME: dict[str, str] = {
    "south indian": "South Indian", "biryani": "Biryani", "chinese": "Chinese", "curry": "North Indian",
    "north indian bread": "North Indian", "street food": "Street Food", "bowl": "Healthy", "seafood": "Seafood",
}  # fmt: skip


@dataclass(frozen=True)
class Candidate:
    dish_id: str
    name: str
    price: int
    eta_min: int | None
    veg_type: str | None
    rating: float
    cuisine: str
    restaurant_id: str


@dataclass(frozen=True)
class Wanted:
    """What is being replaced, and what a replacement must keep to."""

    names: list[str]  # the cart's dishes
    prices: list[int]
    veg: bool  # every one of them is veg
    cuisine: str  # of the cart's restaurant, "" when unknown
    restaurant_id: str
    skip: frozenset[str]  # dish ids in the cart or offered a moment ago
    max_price: int | None = None  # per dish, from a limit given in the chat
    max_eta_min: int | None = None
    budget: int = 0  # the profile's usual budget: a preference, not a limit


def plain_name(name: str) -> str:
    return re.sub(r"\s*\([^)]*\)", "", name).strip().lower()  # "Veg Thali (Coastal) (Special)" is Veg Thali


def kinds_of(name: str) -> set[str]:
    base = plain_name(name)
    return {kind for kind, names in KINDS.items() if base in names}


def candidates(data: dict[str, Any]) -> list[Candidate]:
    """The dishes of one search result, or of one menu."""
    groups = [(r, r.get("matching_dishes", [])) for r in data.get("restaurants", [])]
    menu_of = data.get("restaurant")
    if isinstance(menu_of, dict) and menu_of.get("is_open", True):
        groups.append((menu_of, data.get("dishes", [])))
    return [
        Candidate(
            dish_id=str(d["id"]), name=str(d["name"]), price=int(d["price"]), eta_min=d.get("eta_min"),
            veg_type=d.get("veg_type"), rating=float(d.get("rating") or 0),
            cuisine=str(r.get("cuisine") or ""), restaurant_id=str(r["id"]),
        )  # fmt: skip
        for r, dishes in groups
        for d in dishes
    ]


def _fits(c: Candidate, w: Wanted) -> bool:
    if c.dish_id in w.skip or plain_name(c.name) in {plain_name(n) for n in w.names}:
        return False  # the same dish from another restaurant is not "something else"
    if w.max_price is not None and c.price > w.max_price:
        return False
    return w.max_eta_min is None or (c.eta_min is not None and c.eta_min <= w.max_eta_min)


def _best(found: Iterable[Candidate], w: Wanted) -> list[str]:
    """Up to 3 different dishes: same kind first, then the closest price."""
    kinds = set().union(*(kinds_of(n) for n in w.names))
    several = len(w.names) > 1  # then a dish of another restaurant would replace the whole cart

    def rank(c: Candidate) -> tuple[bool, bool, bool, bool, int, float, str]:
        return (
            not kinds_of(c.name) & kinds,
            several and c.restaurant_id != w.restaurant_id,
            w.veg and c.veg_type != "veg",
            c.price > w.budget > 0,
            min(abs(c.price - price) for price in w.prices),
            -c.rating,
            c.dish_id,
        )

    picked: dict[str, str] = {}  # name -> dish id, so no two options read alike
    for c in sorted(found, key=rank):
        if len(picked) < COUNT:
            picked.setdefault(plain_name(c.name), c.dish_id)
    return list(picked.values())


def _without_sweets(found: list[Candidate], w: Wanted) -> list[Candidate]:
    """A meal is not swapped for a dessert."""
    if any("sweet" in kinds_of(n) for n in w.names):
        return found
    return [c for c in found if "sweet" not in kinds_of(c.name)]


def cuisines(w: Wanted) -> list[str]:
    """The cart restaurant's cuisine, then where each dish in the cart is at home."""
    homes = [HOME[k] for n in w.names for k in sorted(kinds_of(n)) if k in HOME]
    return [c for c in dict.fromkeys([w.cuisine, *homes]) if c and c != "Desserts"][:2]


def alike(pool: list[Candidate], w: Wanted) -> list[str]:
    kinds = set().union(*(kinds_of(n) for n in w.names))
    near = set(cuisines(w))
    found = [c for c in pool if _fits(c, w) and (kinds_of(c.name) & kinds or c.cuisine in near)]
    return _best(_without_sweets(found, w), w)


def anything(pool: list[Candidate], w: Wanted) -> list[str]:
    found = [c for c in pool if _fits(c, w)]
    return _best(_without_sweets(found, w) or found, w)


def search_words(names: list[str]) -> list[str]:
    """The last word of each name ("dosa", "biryani"): a search on it finds the same dish type."""
    words = [plain_name(n).split()[-1] for n in names if plain_name(n)]
    return list(dict.fromkeys(words))[:2]  # two searches are enough, and each is a step on screen


def price_cap(limit: int | None, lines: dict[str, int], prices: dict[str, int]) -> int | None:
    """The most one portion of a replacement may cost so the cart stays within `limit`, whichever
    dish it replaces (it takes over that dish's quantity)."""
    if limit is None or not lines:
        return limit
    subtotal = sum(prices[k] * qty for k, qty in lines.items())
    return min((limit - (subtotal - prices[k] * qty)) // qty for k, qty in lines.items())
