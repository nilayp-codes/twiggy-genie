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
from app.money import indian
from app.schemas import OptionView

MAX_OPTIONS = 3
DISH_ID = re.compile(r"\bD\d{4}\b")
_MARKER = re.compile(r"^\s*(?:[-*•]|\d{1,2}[.)])\s+")
_DASH = re.compile(r"\s[-–—]\s")
# A price as the model writes it: "Rs 286", "₹286", "286 rupees", "286/-".
_PRICE = re.compile(r"(?:Rs\.?|₹)\s?\d[\d,]*|\b\d[\d,]*\s?(?:rupees|rupaye|/-|रुपये)", re.I)
_PRICE_CELL = re.compile(r"\|\s*\d{2,4}\s*(?=\|)")  # a table may name the unit in its header only
_QUANTITY = re.compile(r"[x×]\s?\d|\d\s?[x×](?![a-z])|\bqty\b|quantity", re.I)  # a cart line, not an option
_CELL_HEAD = re.compile(r"^\|\s*(?:\d{1,2}\.?\s*\|)?\s*")  # "| 1 | " before the name in a table row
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
        rating=dish.get("rating") or (old.rating if old else None),
        spice_level=dish.get("spice_level", old.spice_level if old else None),  # 0 is a real level
        veg_type=dish.get("veg_type") or (old.veg_type if old else None),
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
    for past in [*data.get("orders", []), data.get("last")]:  # get_usual_orders, today's prices
        if past and not past.get("blocked"):  # a blocked one is never written as something to pick
            st.restaurants[past["restaurant_id"]] = past["restaurant_name"]
            for item in past["items"]:
                _add(st, item, past["restaurant_name"])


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


# The sweet dishes in the dataset (a test checks each name exists).
DESSERTS = ("gulab jamun", "rasmalai", "chocolate brownie", "fruit custard", "peanut chikki")


def _is_dessert(dish: dict[str, Any]) -> bool:
    return str(dish.get("name", "")).lower().startswith(DESSERTS)


def without_desserts(data: dict[str, Any]) -> dict[str, Any]:
    """A search or menu result without its sweet dishes, so a meal is never answered with one. When
    there is nothing else (a dessert shop), the result stays as it is."""
    hits = [
        {**r, "matching_dishes": [d for d in r.get("matching_dishes", []) if not _is_dessert(d)]}
        for r in data.get("restaurants", [])
    ]
    hits = [r for r in hits if r["matching_dishes"]]
    if "restaurants" in data:
        return {**data, "restaurants": hits} if hits else data
    dishes = [d for d in data.get("dishes", []) if not _is_dessert(d)]
    return {**data, "dishes": dishes} if dishes else data


# ---- option lines -----------------------------------------------------------------------------


@dataclass(frozen=True)
class _Option:
    dish_id: str
    reason: str  # what the model added after a dash ("rated 4.6"), if it may be shown


def _is_row(line: str) -> bool:
    return line.lstrip().startswith("|")


def _amounts(line: str) -> int:
    """How many prices the line states."""
    in_cells = 1 if _is_row(line) and _PRICE_CELL.search(line) else 0
    return len(_PRICE.findall(line)) or in_cells


def _pick(keys: list[str], near: str, st: ConversationState) -> str:
    """Which of several same-named dishes a mention means: the one whose restaurant or price follows it."""
    price = _PRICE.search(near)
    figure = re.sub(r"\D", "", price.group()) if price else ""
    near = near[:80].lower()
    return max(keys, key=lambda k: (st.dishes[k].restaurant.lower() in near, str(st.dishes[k].price) == figure))


def _named_option(line: str, st: ConversationState) -> _Option | None:
    """A list item or table row that starts with a dish's name and states a price, but has no id."""
    if not (_is_row(line) or _MARKER.match(line)) or not _amounts(line) or _QUANTITY.search(line):
        return None
    body = _CELL_HEAD.sub("", _MARKER.sub("", line).strip()).lstrip("* ").lower()
    names = [k for k, d in st.dishes.items() if d.name and body.startswith(d.name.lower())]
    if not names:
        return None
    longest = max(len(st.dishes[k].name) for k in names)  # "Paneer Biryani (Large)" over "Paneer Biryani"
    return _Option(_pick([k for k in names if len(st.dishes[k].name) == longest], body, st), "")


def _as_option(line: str, st: ConversationState, *, allergens_asked: bool) -> _Option | None:
    """A line that lists one dish: it starts with the id or the name, and is bare or shows a price."""
    ids = set(DISH_ID.findall(line))
    if not ids:
        return _named_option(line, st)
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


def option_line(key: str, dish: SeenDish, *, details: bool = False) -> str:
    """"Veg Dum Biryani (D2118), Sweet Kitchen 36 · Rs 286 · 66 min". The id is hidden on the way out."""
    place = f", {dish.restaurant}" if dish.restaurant else ""
    wait = f" · {dish.eta_min} min" if dish.eta_min else ""
    rating = f" · rated {dish.rating}" if details and dish.rating else ""
    spice = f" · spice {dish.spice_level}/5" if details and dish.spice_level is not None else ""
    return f"{dish.name} ({key}){place} · Rs {indian(dish.price)}{wait}{rating}{spice}"


def format_options(
    text: str, st: ConversationState, *, allergens_asked: bool = False, details: bool = False
) -> tuple[str, list[str]]:
    """Rewrite every option line from the facts, keep at most 3, number them. Returns (text, their ids).
    With `details` code adds rating and spice itself, and the model's own few words go."""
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
    if any(isinstance(item, _Option) for item in lines):  # the header and rule of a table we rewrote
        lines = [item for item in lines if not (isinstance(item, str) and _is_row(item))]
    out, number = [], 0
    for item in lines:
        if isinstance(item, str):
            out.append(item)
            continue
        number += 1
        prefix = f"{number}. " if len(listed) > 1 else ""
        reason = f" - {item.reason}" if item.reason and not details else ""
        out.append(f"{prefix}{option_line(item.dish_id, st.dishes[item.dish_id], details=details)}{reason}")
    return "\n".join(out).strip(), listed


def option_views(text: str, listed: list[str], st: ConversationState) -> list[OptionView]:
    """The options of a finished reply (ids still in it) as data. Empty when a line is no longer in the text."""
    lines = text.splitlines()
    views: list[OptionView] = []
    for number, key in enumerate(listed, 1):
        dish = st.dishes[key]
        start = (f"{number}. " if len(listed) > 1 else "") + option_line(key, dish)
        line = next((ln for ln in lines if ln.startswith(start)), None)
        if line is None:
            return []
        extra = re.sub(r"^ (?:-|·) ", "", line[len(start) :])
        views.append(
            OptionView(
                number=number, dish_id=key, name=dish.name, restaurant=dish.restaurant, price=dish.price,
                eta_min=dish.eta_min, veg_type=dish.veg_type, extra=hide_ids(extra, st), line=hide_ids(line, st),
            )  # fmt: skip
        )
    return views


# ---- "surprise me" ----------------------------------------------------------------------------


def best_picks(st: ConversationState, pool: set[str], count: int, skip: list[str]) -> list[str]:
    """The best rated dishes of `pool`, no two of one name or one restaurant. Within the usual budget first."""
    budget = st.profile.budget if st.profile else 0
    ranked = sorted(pool - set(skip), key=lambda k: (st.dishes[k].price > budget, -(st.dishes[k].rating or 0), st.dishes[k].price, k))
    names = {_plain_name(st.dishes[k]) for k in skip}
    places = {st.dishes[k].restaurant for k in skip}
    picked: list[str] = []
    for key in ranked:
        dish = st.dishes[key]
        if len(picked) == count:
            break
        if _plain_name(dish) not in names and dish.restaurant not in places:
            picked.append(key)
            names.add(_plain_name(dish))
            places.add(dish.restaurant)
    spare = [k for k in ranked if k not in picked]  # too few different ones: any others will do
    return picked + spare[: count - len(picked)]


def _plain_name(dish: SeenDish) -> str:
    return re.sub(r"\s*\([^)]*\)$", "", dish.name).lower()  # "Veg Biryani (Large)" is Veg Biryani


def fill_up(text: str, st: ConversationState, searches: list[tuple[set[str], int]]) -> str:
    """"Surprise me" gets three options to choose from: the model's own come first, the best rated of
    its search follow."""
    _, listed = format_options(text, st)
    if len(listed) >= MAX_OPTIONS:
        return text
    pool = {k for k in (searches[-1][0] if searches else set(st.dishes)) if k in st.dishes} - set(st.cart_ids)
    more = best_picks(st, pool, MAX_OPTIONS - len(listed), listed)
    return "\n".join([text, *(f"- {key}" for key in more)]).strip()


# ---- a list in another shape ------------------------------------------------------------------


def _named_dishes(line: str, st: ConversationState) -> list[str]:
    """The dishes one line names, by id or by name, in order. "Kadai Paneer (D1815)" is one dish."""
    found = [(m.start(), m.group()) for m in DISH_ID.finditer(line) if m.group() in st.dishes]
    covered = [st.dishes[key].name.lower() for _, key in found]  # names that an id already stands for
    low = line.lower()
    for name in sorted({d.name.lower() for d in st.dishes.values() if d.name}, key=len, reverse=True):
        while (at := low.find(name)) >= 0:
            low = low[:at] + " " * len(name) + low[at + len(name) :]
            if name in covered:
                covered.remove(name)
                continue
            same = [k for k, d in st.dishes.items() if d.name.lower() == name]
            found.append((at, _pick(same, line[at + len(name) :], st)))
    return [key for _, key in sorted(found)]


def too_many(text: str, st: ConversationState, ignore: set[str]) -> bool:
    """More than 3 dishes on screen with prices the model wrote itself: a comma list, a table, prose.
    Lines that code rewrites do not count, and neither do the dishes in `ignore` (a cart or an order
    being read back is not a list of options)."""
    listed: set[str] = set()
    named: list[str] = []
    amounts = 0
    for line in text.splitlines():
        option = _as_option(line, st, allergens_asked=True)
        if option is not None:
            listed.add(option.dish_id)
            continue
        named += _named_dishes(line, st)
        amounts += _amounts(line)
    priced = set(named) - listed - ignore
    return min(len(listed), MAX_OPTIONS) + min(len(priced), amounts) > MAX_OPTIONS


def as_option_lines(text: str, st: ConversationState, ignore: set[str]) -> str:
    """The reply rebuilt: the first three dishes it named as id-only lines (format_options writes them),
    its other sentences kept."""
    lines = text.splitlines()
    named = [key for line in lines for key in _named_dishes(line, st) if key not in ignore]
    options = [f"- {key}" for key in list(dict.fromkeys(named))[:MAX_OPTIONS]]
    out: list[str] = []
    placed = False
    for line in lines:
        if not (_named_dishes(line, st) or _is_row(line) or _amounts(line)):
            out.append(line)
        elif not placed:
            out += options
            placed = True
    return "\n".join(out).strip()


# ---- the count --------------------------------------------------------------------------------

_OWN_COUNT = re.compile(
    r"[^.!?\n]*\b(?:(?:top|showing)\s+\d+\s+(?:of|out of)\s+\d+|\d+\s+(?:[a-z]+\s+){0,2}(?:mein|me)\s+se\s+top)[^.!?\n]*[.!?:]?",
    re.I,
)
_NARROWING = re.compile(
    r"[^.!?\n।]*(?:\blist (?:chhoti|choti) karne|\bto narrow (?:it|this|the list)\b|सूची छोटी करने)[^.!?\n।]*[.!?।]?", re.I
)
_NARROW = {
    "en": {"price": "a price limit", "time": "a delivery time limit", "spice": "how spicy you want it"},
    "hinglish": {"price": "budget", "time": "delivery time limit", "spice": "spice level"},
    "hi": {"price": "बजट", "time": "डिलीवरी का समय", "spice": "तीखापन"},
}
_COUNT = {
    "en": "Top {k} of {n} matching dishes.",
    "hinglish": "{n} matching dishes mein se top {k}.",
    "hi": "{n} मिलती-जुलती डिश में से टॉप {k}।",
}
_HOW_TO_NARROW = {
    "en": " Tell me {how} to narrow it down.",
    "hinglish": " List chhoti karne ke liye {how} bataiye.",
    "hi": " सूची छोटी करने के लिए {how} बताइए।",
}


def pool_of(listed: list[str], searches: list[tuple[set[str], int]]) -> tuple[set[str], int]:
    """The latest search that returned all the listed dishes: (the dish ids it returned, how many matched)."""
    return next(((ids, n) for ids, n in reversed(searches) if set(listed) <= ids), (set(), 0))


def count_line(
    listed: list[str], searches: list[tuple[set[str], int]], st: ConversationState, lang: Lang, *, offer_narrowing: bool = True
) -> str | None:
    """"Top 3 of 53", when the latest search that returned all the listed dishes matched more than are shown.
    `offer_narrowing` is off when code already asks a question: one question at a time."""
    total = pool_of(listed, searches)[1]
    if not listed or total <= len(listed):
        return None
    how = "price" if st.limits.max_price is None else "time" if st.limits.max_eta_min is None else "spice"
    line = _COUNT[lang].format(k=len(listed), n=total)
    return line + _HOW_TO_NARROW[lang].format(how=_NARROW[lang][how]) if offer_narrowing else line


def drop_own_count(text: str, *, code_counts: bool) -> str:
    """The model's "Top 5 of 60" goes: the count comes from the tool. When code adds its count line, the
    model's "tell me a budget to narrow it down" goes too, so it is not said twice."""
    text = _OWN_COUNT.sub("", text)
    if code_counts:
        text = _NARROWING.sub("", text)
    return re.sub(r"\n\s*\n\s*\n+", "\n\n", text).strip()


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
