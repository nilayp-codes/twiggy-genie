"""Cart edits code makes by itself (D-42): a plain quantity change, and the dish picked after "Something
else". Pure: no I/O. The loop runs the tool calls.

Why code: a model answered "20 kar do" with "that quantity is not allowed" without calling any tool.
The most that comes of an edit here is a preview, which still needs its own "yes" (gate.py).
"""

import re
from dataclasses import dataclass, field
from typing import Any

from app.agent import blocked, gate, reading, render
from app.agent.state import ConversationState, PendingPick
from app.money import indian
from app.schemas import ProfileView, QuickReply
from app.services.cart import MAX_QTY


@dataclass(frozen=True)
class Edit:
    words: str = ""  # code's line above the preview, or the whole reply
    steps: list[tuple[str, dict[str, Any]]] = field(default_factory=list)  # tool calls, in order
    preview: bool = False
    ask: PendingPick | None = None  # `words` is a question about which dish
    drop_swap: bool = False
    then_model: bool = False  # the message also asks for something else: the model handles the rest


# ---- reading a quantity -------------------------------------------------------------------------

_NUMBER_WORDS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
    "twenty": 20, "fifty": 50, "ek": 1, "do": 2, "teen": 3, "char": 4, "chaar": 4, "paanch": 5, "panch": 5, "che": 6,
    "chhe": 6, "saat": 7, "aath": 8, "nau": 9, "das": 10, "bees": 20, "pachas": 50, "pachaas": 50, "एक": 1, "दो": 2,
    "तीन": 3, "चार": 4, "पांच": 5, "पाँच": 5, "छह": 6, "सात": 7, "आठ": 8, "नौ": 9, "दस": 10, "बीस": 20,
}  # fmt: skip
_N = r"(\d{1,4}|" + "|".join(sorted(_NUMBER_WORDS, key=len, reverse=True)) + ")"
_UNIT = r"(?: (?:plates?|portions?|प्लेट))"
_KAR = r"(?:(?:kar|kr) ?(?:do|dijiye|dijiyega|dena|dein|de)|कर (?:दो|दीजिए|दें|देना))"
_PRE = r"(?:(?:please|pls|ok|okay|actually|ab|arre|bhai|yaar|isko|ise|iski|usko|quantity|qty|i want|अब|इसे|इसको|भाई) )*"
_POST = r"(?: (?:please|pls|na|bhai|yaar|instead|ji|ना))*"
# The WHOLE clause must be one of these: "option 2 kar do" or "20 min mein kar do" are not a quantity.
_FORMS = tuple(
    re.compile(_PRE + form + _POST)
    for form in (
        rf"make (?:it|that|them|this|the quantity|quantity) (?:to )?{_N}{_UNIT}?",
        rf"(?:(?:change|set|increase|reduce|update) )?(?:it|the quantity|quantity|qty) (?:to|as) {_N}{_UNIT}?",
        rf"{_N}{_UNIT}?(?: ko)? {_KAR}",
        rf"{_N}{_UNIT}(?: (?:chahiye|chahie|चाहिए))?",
    )
)
_CLAUSES = re.compile(r"[,;.!\n।]+|\s+(?:aur|and|but|lekin|par|और|लेकिन)\s+")
# Words that ask for nothing ("aaj chalega", "thanks").
_NOISE = frozenset(
    """please pls thanks thank you ok okay theek thik hai na bhai yaar ji today aaj chalega just this once it
    is its it's fine for भाई आज चलेगा""".split()
)
_ADDS = re.compile(r"\b(add|daal|dal|mangao|mangwao|order|bhi|also|too)\b|जोड़|भी|मंगा", re.I)


def quantity_asked(text: str) -> tuple[int, list[str]] | None:
    """(the quantity, the other clauses) when the message OPENS with a plain quantity change."""
    clauses = [c for c in (" ".join(part.split()) for part in _CLAUSES.split(text.lower())) if c]
    for form in _FORMS:
        found = form.fullmatch(clauses[0]) if clauses else None
        if found:
            word = found.group(1)
            number = int(word) if word.isdigit() else _NUMBER_WORDS[word]
            return (number, clauses[1:]) if number >= 1 else None
    return None


def _rest_kind(rest: list[str], profile: ProfileView | None) -> str:
    """"code": nothing else to do. "after": it also asks to add something the profile allows.
    "model": the rest may be about the quantity itself, so the model reads the whole message."""
    others = [c for c in rest if not (set(c.split()) <= _NOISE or blocked.asked(c, profile))]
    if not others:
        return "code"
    return "after" if all(_ADDS.search(c) for c in others) else "model"


# ---- which dish is meant ------------------------------------------------------------------------

_WORD = re.compile(r"[a-z0-9']+|[\u0900-\u097f]+")
_FILLER = frozenset(
    """the a one wala wali vala vali please pls option number no for me it ka ki ko le lo lelo de do dedo add
    order take i'll ill will instead mangao mangwao replace kar karo wale that this वाला वाली""".split()
)


def _words(text: str) -> set[str]:
    return set(_WORD.findall(text.lower()))


def which_of(text: str, names: list[str]) -> int | None:
    """The answer to "which dish?": its number, or words that fit exactly one of the names."""
    number = reading.picked_number(text)
    if number is not None:
        return number - 1 if 1 <= number <= len(names) else None
    said = _words(text) - _FILLER
    hits = [i for i, name in enumerate(names) if said and said <= _words(name)]
    return hits[0] if len(hits) == 1 else None


def named_pick(text: str, names: list[str]) -> int | None:
    """"Veg Biryani le lo": one offered dish named in full, and nothing else asked."""
    low = " ".join(text.lower().split())
    for simple in (False, True):  # first the whole name, then without "(Large)"
        wanted = [re.sub(r"\s*\([^)]*\)$", "", n).lower() if simple else n.lower() for n in names]
        hits = [i for i, name in enumerate(wanted) if name in low and _words(low.replace(name, " ")) <= _FILLER]
        if hits:
            return hits[0] if len(hits) == 1 else None
    return None


# "Also add ...": the user wants it next to what is there. "kuch bhi" (anything) is not that.
_ALSO = re.compile(
    r"(?<!kuch )(?<!koi )\bbhi\b|\b(also|too|as well|along with|saath|in addition|both|dono|plus)\b|(?<!कुछ )भी|साथ|दोनों",
    re.I,
)
# The "Something else" button's messages, and the same thing typed. The whole message.
_OTHER = re.compile(
    r"(?:(?:please )?(?:show|give) (?:me )?)?something else(?: please)?|(?:show (?:me )?)?another(?: one| option| dish)?|"
    r"(?:isko )?kuch aur(?: (?:dikhao|dikha do|dikhaiye))?|koi (?:aur|doosra|dusra)(?: (?:dikhao|dikha do))?|"
    r"कुछ और(?: (?:दिखाओ|दिखाइए))?"
)


def adds_too(text: str) -> bool:
    return bool(_ALSO.search(text))


def asks_other(text: str) -> bool:
    return bool(_OTHER.fullmatch(gate.normalise(text)))


# ---- the plans ----------------------------------------------------------------------------------


def _name(st: ConversationState, dish_id: str) -> str:
    dish = st.dishes.get(dish_id)
    return dish.name if dish else dish_id


def _question(st: ConversationState, words: str, pick: PendingPick) -> Edit:
    """A numbered list of the cart's dishes under the question. The ids are hidden on screen."""
    rows = [
        f"{n}. {_name(st, k)} ({k}), Rs {indian(st.dishes[k].price)}" for n, k in enumerate(pick.dish_ids, 1) if k in st.dishes
    ]
    return Edit(words="\n".join([words, *rows]), ask=pick)


def quick_picks(st: ConversationState, pick: PendingPick) -> list[QuickReply]:
    """Buttons under "which dish?". None under "replace your whole cart?": a button is never a yes."""
    if pick.whole_cart:
        return []
    names = [_name(st, k) for k in pick.dish_ids]
    return [QuickReply(label=name, message=name if names.count(name) == 1 else str(n)) for n, name in enumerate(names, 1)][:4]


def _set_quantity(st: ConversationState, dish_id: str, qty: int, *, then_model: bool = False) -> Edit:
    words = render.say("qty_done", st.lang, qty=qty, name=_name(st, dish_id), id=dish_id)
    steps = [("update_cart_item", {"dish_id": dish_id, "qty": qty})]
    return Edit(words=words, steps=steps, preview=not then_model, then_model=then_model)


def _quantity(st: ConversationState, qty: int, rest: list[str]) -> Edit | None:
    kind = _rest_kind(rest, st.profile)
    if kind == "model" or (kind == "after" and len(st.cart_lines) > 1):
        return None
    if qty > MAX_QTY:
        # The order is shown again, unchanged: a "yes" that follows confirms what is on screen.
        words = render.say("qty_max", st.lang, max=MAX_QTY)
        return Edit(words=words, preview=kind == "code", then_model=kind == "after")
    if len(st.cart_lines) > 1:
        pick = PendingPick(asked_turn=st.turn, qty=qty, dish_ids=list(st.cart_lines))
        return _question(st, render.say("which_qty", st.lang, qty=qty), pick)
    return _set_quantity(st, next(iter(st.cart_lines)), qty, then_model=kind == "after")


def _replace(st: ConversationState, old: str, new: str, qty: int) -> Edit:
    """Add the new dish first: if it is refused, the cart is as it was. With one dish in the cart,
    replace_cart also covers a dish from another restaurant (the old one is then already gone)."""
    add = {"dish_id": new, "qty": qty, **({"replace_cart": True} if len(st.cart_lines) == 1 else {})}
    words = render.say("replaced", st.lang, old=_name(st, old), name=_name(st, new), id=new)
    steps = [("add_to_cart", add), ("update_cart_item", {"dish_id": old, "qty": 0})]
    return Edit(words=words, steps=steps, preview=True, drop_swap=True)


def replacement(st: ConversationState, new: str, qty: int = 0) -> Edit | None:
    """The plan for putting `new` in the place of what it was offered against. None: nothing to replace."""
    if not st.cart_lines or new not in st.dishes:
        return None
    if new in st.cart_lines:
        words = render.say("already_in", st.lang, name=_name(st, new), id=new)
        return Edit(words=words, preview=True, drop_swap=True)
    old = [k for k in (st.swap.old_ids if st.swap else []) if k in st.cart_lines] or list(st.cart_lines)
    place = st.dishes[new].restaurant
    if len(st.cart_lines) > 1 and place and place != st.cart_restaurant:
        have = ", ".join(f"{n} x {_name(st, k)}" for k, n in st.cart_lines.items())
        pick = PendingPick(asked_turn=st.turn, qty=qty or 1, new_id=new, dish_ids=list(st.cart_lines), whole_cart=True)
        return Edit(words=render.say("replace_all", st.lang, name=_name(st, new), place=place, have=have), ask=pick)
    if len(old) > 1:
        pick = PendingPick(asked_turn=st.turn, new_id=new, dish_ids=old)
        return _question(st, render.say("which_replace", st.lang, name=_name(st, new)), pick)
    return _replace(st, old[0], new, qty or st.cart_lines[old[0]])


def _answer(st: ConversationState, pick: PendingPick, text: str) -> Edit | None:
    """The message after code asked which dish. None: it is about something else."""
    if pick.whole_cart:
        reply = gate.classify_reply(text)
        if reply == "no":
            return Edit(words=render.say("usual_kept", st.lang), drop_swap=True)
        if reply != "yes":
            return None
        words = render.say("qty_done", st.lang, qty=pick.qty, name=_name(st, pick.new_id), id=pick.new_id)
        steps = [("add_to_cart", {"dish_id": pick.new_id, "qty": pick.qty, "replace_cart": True})]
        return Edit(words=words, steps=steps, preview=True, drop_swap=True)
    if any(k not in st.cart_lines for k in pick.dish_ids):
        return None  # the cart changed under the question
    index = which_of(text, [_name(st, k) for k in pick.dish_ids])
    if index is None:
        return None
    old = pick.dish_ids[index]
    return _replace(st, old, pick.new_id, st.cart_lines[old]) if pick.new_id else _set_quantity(st, old, pick.qty)


def _swap_pick(st: ConversationState, offered: list[str], text: str) -> Edit | None:
    """A pick from the options shown after "Something else": a number, a full name, or yes to the only one."""
    if not offered or not st.cart_lines:
        return None
    reply = gate.classify_reply(text)
    if reply == "no":
        return Edit(words=render.say("usual_kept", st.lang), drop_swap=True)
    number = reading.picked_number(text)
    if number is not None:
        index = number - 1 if 1 <= number <= len(offered) else None
    else:
        index = named_pick(text, [_name(st, k) for k in offered])
    if index is None and reply == "yes" and len(offered) == 1:
        index = 0
    return None if index is None else replacement(st, offered[index])


def job_for(st: ConversationState, text: str) -> Edit | None:
    """What code should do with this message about the cart, or None for the model."""
    pick = st.pending_pick
    if pick is not None and pick.asked_turn == st.turn - 1 and (job := _answer(st, pick, text)):
        return job
    if st.swap is not None and (job := _swap_pick(st, st.swap.offered, text)):
        return job
    asked = quantity_asked(text)
    # After a list of options "2 plates" could mean one of them: the model's job.
    if asked and st.cart_lines and not st.offered_ids:
        return _quantity(st, *asked)
    return None
