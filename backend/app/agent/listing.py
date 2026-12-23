"""The parts of a reply that code writes from the tools' own facts.

The model chooses WHICH dishes to offer (a line starting with a dish id); code writes the line, so the
name, restaurant, price and delivery time on screen are never the model's numbers. Code also counts
the matches and takes every dish and restaurant id out of the text the user reads.
"""

import re
from dataclasses import dataclass
from typing import Any

from app.agent.reading import Lang
from app.agent.state import ConversationState, SeenDish

MAX_OPTIONS = 3
DISH_ID = re.compile(r"\bD\d{4}\b")
_MARKER = re.compile(r"^\s*(?:[-*•]|\d{1,2}[.)])\s+")
_DASH = re.compile(r"\s[-–—]\s")
_MONEY = re.compile(r"(?:Rs\.?|₹)\s?\d", re.I)
_FIGURES = re.compile(r"(?:Rs\.?|₹)\s?\d|\d\s?(?:min|mins|minutes|मिनट)", re.I)
_ALLERGEN_WORDS = re.compile(r"allerg|contains?\b|peanut|tree.?nut|dairy|gluten|\bsoy\b|shellfish|एलर्जी", re.I)


# ---- remembering what the tools said ----------------------------------------------------------


def _add(st: ConversationState, dish: dict[str, Any], restaurant: str) -> None:
    key = dish.get("dish_id") or dish.get("id")
    if not isinstance(key, str):
        return
    old = st.dishes.get(key)
    st.dishes[key] = SeenDish(
        name=str(dish.get("name", "")),
        price=int(dish.get("price", 0)),
        restaurant=restaurant or (old.restaurant if old else ""),
        eta_min=dish.get("eta_min") or (old.eta_min if old else None),  # cart lines carry none
    )


def remember(st: ConversationState, data: dict[str, Any]) -> None:
    """Keep the dishes and restaurant names of one successful tool result (search, menu, cart, order)."""
    for r in [*data.get("restaurants", []), *data.get("exact", []), *data.get("similar", [])]:
        st.restaurants[r["id"]] = r["name"]
        for dish in r.get("matching_dishes", []):
            _add(st, dish, r["name"])
    menu_of = data.get("restaurant")
    if isinstance(menu_of, dict) and "name" in menu_of:
        st.restaurants[menu_of["id"]] = menu_of["name"]
        for dish in data.get("dishes", []):
            _add(st, dish, menu_of["name"])
    if data.get("restaurant_id") and data.get("restaurant_name"):
        st.restaurants[data["restaurant_id"]] = data["restaurant_name"]
    for item in data.get("items", []):
        _add(st, item, str(data.get("restaurant_name") or ""))


def matched(data: dict[str, Any]) -> tuple[set[str], int]:
    """(dish ids this search or menu returned, how many dishes matched it)."""
    ids = {d["id"] for r in data.get("restaurants", []) for d in r.get("matching_dishes", [])}
    ids |= {d["id"] for d in data.get("dishes", [])}
    return ids, int(data.get("total_dishes", 0)) or len(data.get("dishes", []))


def for_model(data: dict[str, Any]) -> dict[str, Any]:
    """A search or menu result without prep_minutes: the model once quoted prep time as the wait.
    eta_min on each dish is the number to quote."""

    def clean(value: Any) -> Any:
        if isinstance(value, dict):
            return {k: clean(v) for k, v in value.items() if k != "prep_minutes"}
        return [clean(v) for v in value] if isinstance(value, list) else value

    cleaned: dict[str, Any] = clean(data)
    return cleaned


# ---- option lines -----------------------------------------------------------------------------


@dataclass(frozen=True)
class _Option:
    dish_id: str
    reason: str  # what the model added after a dash ("rated 4.6"), if it may be shown


def _as_option(line: str, st: ConversationState, *, allergens_asked: bool) -> _Option | None:
    """A line that lists one dish: it starts with the id or the name, and is bare or shows a price."""
    ids = set(DISH_ID.findall(line))
    if len(ids) != 1 or not ids <= st.dishes.keys():
        return None
    key = ids.pop()
    body = _MARKER.sub("", line).strip().lstrip("*")
    name = st.dishes[key].name.lower()
    if not (body.startswith(key) or body.lower().startswith(name)):
        return None
    after = body[body.index(key) + len(key) :]
    dash = _DASH.search(after)
    head, reason = (after[: dash.start()], after[dash.end() :].strip()) if dash else (after, "")
    bare = not head.strip(" )]*.:,")
    if not (bare or _MONEY.search(body) or "·" in body):
        return None  # a sentence that merely begins with a dish: leave it as prose
    if _FIGURES.search(reason) or (not allergens_asked and _ALLERGEN_WORDS.search(reason)):
        reason = ""
    return _Option(key, reason.strip(" *"))


def option_line(key: str, dish: SeenDish) -> str:
    """"Veg Dum Biryani (D2118), Sweet Kitchen 36 · Rs 286 · 66 min". The id is hidden on the way out."""
    place = f", {dish.restaurant}" if dish.restaurant else ""
    wait = f" · {dish.eta_min} min" if dish.eta_min else ""
    return f"{dish.name} ({key}){place} · Rs {dish.price}{wait}"


def format_options(text: str, st: ConversationState, *, allergens_asked: bool = False) -> tuple[str, list[str]]:
    """Rewrite every option line from the facts, keep at most 3, number them. Returns (text, their ids)."""
    lines: list[str | _Option] = []
    listed: list[str] = []
    seen: set[str] = set()
    for line in text.splitlines():
        found = _as_option(line, st, allergens_asked=allergens_asked)
        if found is None:
            lines.append(line)
            continue
        same = option_line("", st.dishes[found.dish_id])  # two ids the user could not tell apart
        if same not in seen and len(listed) < MAX_OPTIONS:
            seen.add(same)
            listed.append(found.dish_id)
            lines.append(found)
    out, number = [], 0
    for item in lines:
        if isinstance(item, str):
            out.append(item)
            continue
        number += 1
        prefix = f"{number}. " if len(listed) > 1 else ""
        reason = f" - {item.reason}" if item.reason else ""
        out.append(f"{prefix}{option_line(item.dish_id, st.dishes[item.dish_id])}{reason}")
    return "\n".join(out).strip(), listed


# ---- the count --------------------------------------------------------------------------------

_OWN_COUNT = re.compile(
    r"[^.!?\n]*\b(?:(?:top|showing)\s+\d+\s+(?:of|out of)\s+\d+|\d+\s+(?:[a-z]+\s+){0,2}(?:mein|me)\s+se\s+top)[^.!?\n]*[.!?:]?",
    re.I,
)
_NARROW = {
    "en": {"price": "a price limit", "time": "a delivery time limit", "spice": "how spicy you want it"},
    "hinglish": {"price": "budget", "time": "delivery time limit", "spice": "spice level"},
    "hi": {"price": "बजट", "time": "डिलीवरी का समय", "spice": "तीखापन"},
}
_COUNT = {
    "en": "Top {k} of {n} matching dishes. Tell me {how} to narrow it down.",
    "hinglish": "{n} matching dishes mein se top {k}. List chhoti karne ke liye {how} bataiye.",
    "hi": "{n} मिलती-जुलती डिश में से टॉप {k}। सूची छोटी करने के लिए {how} बताइए।",
}


def count_line(listed: list[str], searches: list[tuple[set[str], int]], st: ConversationState, lang: Lang) -> str | None:
    """"Top 3 of 53", when the latest search that returned all the listed dishes matched more than are shown."""
    total = next((n for ids, n in reversed(searches) if set(listed) <= ids), 0)
    if not listed or total <= len(listed):
        return None
    how = "price" if st.limits.max_price is None else "time" if st.limits.max_eta_min is None else "spice"
    return _COUNT[lang].format(k=len(listed), n=total, how=_NARROW[lang][how])


def drop_own_count(text: str) -> str:
    """The model's "Top 5 of 60" goes: the count comes from the tool."""
    return _OWN_COUNT.sub("", text).strip()


# ---- ids never reach the screen ---------------------------------------------------------------

_ID = r"(?:[Dd]\d{4}|[Rr]\d{3})"
_LABEL = r"(?:(?:(?:[Dd]ish|[Rr]estaurant)\s+)?(?:[Ii][Dd]|ID)\s*:?\s*)?"
_BRACKETED = re.compile(rf"[ \t]*[(\[]\s*{_LABEL}{_ID}(?:\s*[,/&]\s*{_LABEL}{_ID})*\s*[)\]]")
_BARE = re.compile(rf"\b{_LABEL}({_ID})\b")


def _name_for(match: re.Match[str], st: ConversationState) -> str:
    key = match.group(1).upper()
    dish = st.dishes.get(key)
    name = dish.name if dish else st.restaurants.get(key, "")
    if name and match.string[: match.start()].rstrip(" ,:-").lower().endswith(name.lower()):
        return ""  # "Kadai Paneer D1815": the name is already there
    if dish and dish.restaurant and sum(d.name == name for d in st.dishes.values()) > 1:
        return f"{name} from {dish.restaurant}"  # two dishes of that name: say which
    return name


def hide_ids(text: str, st: ConversationState) -> str:
    """"(D2118)" disappears; a bare "D2118" or "R001" becomes its name (or disappears)."""
    out = []
    for line in text.split("\n"):
        clean = _BARE.sub(lambda m: _name_for(m, st), _BRACKETED.sub("", line))
        if clean != line:
            indent = line[: len(line) - len(line.lstrip(" "))]
            clean = re.sub(r"[ \t]{2,}", " ", re.sub(r"[ \t]+([,.;:!?])", r"\1", clean)).strip()
            clean = indent + re.sub(r"^[:,]\s*", "", clean)
        out.append(clean)
    return "\n".join(out)
