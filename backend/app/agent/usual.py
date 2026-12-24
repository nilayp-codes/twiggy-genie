""""My usual", "same as last time" and "Order again", answered by code (D-38). Pure: no I/O.

No model is asked: which order is meant, whether it can be ordered and what goes in the cart are all
decided here from what get_usual_orders returned. The loop runs the tool calls. The most that can come
of this is a preview, which still needs its own "yes" (gate.py).
"""

from dataclasses import dataclass, field
from typing import Any

from app.agent import gate, reading, render
from app.agent.reading import Lang
from app.agent.state import ConversationState
from app.money import indian
from app.schemas import CartItemView, UsualOrder, UsualOrdersResult
from app.services.reorder import MESSAGE_PREFIX

ALL = 100  # combinations to ask the tool for: the one meant may be far down the list
MAX_CHOICES = 3


@dataclass(frozen=True)
class Job:
    kind: str  # usual | last | again | picked | declined | reask
    message: str = ""  # for "again": the whole message, which names the order
    order: UsualOrder | None = None  # for "picked" and "reask"
    replace: bool = False  # for "picked": the user agreed to replace the cart


@dataclass(frozen=True)
class Choice:
    words: str  # what to say (before the preview, when there is a pick)
    pick: UsualOrder | None = None  # preview this one
    offer: list[UsualOrder] = field(default_factory=list)  # or wait for one of these to be picked


def job_for(st: ConversationState, text: str) -> Job | None:
    """What code should do with this message about past orders, or None for the model."""
    pending = st.pending_usual
    if pending is not None and pending.asked_turn == st.turn - 1:
        number = reading.picked_number(text)
        if number is not None and 1 <= number <= len(pending.options):
            return Job("picked", order=pending.options[number - 1], replace=pending.replace)
        reply = gate.classify_reply(text)
        if reply == "yes" and len(pending.options) == 1:
            return Job("picked", order=pending.options[0], replace=pending.replace)
        if reply == "no":
            return Job("declined")
        # "ok" is not a yes, and the model must not be left to change the cart on the strength of it.
        if pending.replace and gate.is_bare_consent_attempt(text):
            return Job("reask", order=pending.options[0])
    if text.startswith(MESSAGE_PREFIX):
        return Job("again", message=text)
    kind = reading.asks_past(text)
    return Job(kind) if kind else None


def dishes_label(items: list[CartItemView], joiner: str = " + ") -> str:
    return joiner.join(i.name if i.qty == 1 else f"{i.qty} x {i.name}" for i in items)


def _offer(orders: list[UsualOrder], intro_key: str, lang: Lang) -> Choice:
    """One order to say yes to, or a numbered list (the web app makes its rows tappable)."""
    if len(orders) == 1:
        only = orders[0]
        words = render.say(
            "usual_offer_one", lang, what=dishes_label(only.items), name=only.restaurant_name, total=indian(only.total)
        )
        return Choice(words, offer=orders)
    lines = [
        f"{n}. {dishes_label(o.items)}, {o.restaurant_name} · Rs {indian(o.total)}" for n, o in enumerate(orders, 1)
    ]
    return Choice(render.say(intro_key, lang) + "\n" + "\n".join(lines), offer=orders)


def _blocked_words(order: UsualOrder, lang: Lang) -> str:
    what = dishes_label(order.items)
    return render.say("usual_blocked", lang, what=what, name=order.restaurant_name, reason=order.blocked)


def _one(order: UsualOrder, orders: list[UsualOrder], intro_key: str, lang: Lang) -> Choice:
    """The order that was meant: preview it, or say why not and offer what can be ordered instead."""
    if order.blocked is None:
        return Choice(render.say(intro_key, lang, name=order.restaurant_name), pick=order)
    others = [o for o in orders if o.blocked is None][:MAX_CHOICES]
    if not others:
        return Choice(_blocked_words(order, lang))
    offer = _offer(others, "usual_offer", lang)
    return Choice(f"{_blocked_words(order, lang)}\n\n{offer.words}", offer=others)


def _contents(order: UsualOrder) -> tuple[str, list[tuple[str, int]]]:
    return order.restaurant_id, sorted((i.dish_id, i.qty) for i in order.items)


def choose(job: Job, past: UsualOrdersResult, lang: Lang) -> Choice:
    orders = past.orders
    if not orders:
        return Choice(render.say("usual_none", lang))
    if job.order is not None:  # picked from our own offer: look it up again, the profile may have changed
        picked = next((o for o in orders if _contents(o) == _contents(job.order)), None)
        if picked is None:
            return Choice(render.say("usual_missing", lang))
        return _one(picked, orders, "again_intro", lang)
    if job.kind == "again":
        wanted = " ".join(job.message.lower().split())
        match = next((o for o in orders if " ".join(o.message.lower().split()) == wanted), None)
        if match is None:
            return Choice(render.say("usual_missing", lang))
        return _one(match, orders, "again_intro", lang)
    if job.kind == "last" and past.last is not None:
        return _one(past.last, orders, "last_intro", lang)
    # The usual: the most often ordered. Equally common ones that can all be ordered: ask.
    tied = [o for o in orders if o.times_ordered == orders[0].times_ordered]
    allowed = [o for o in tied if o.blocked is None]
    if len(allowed) > 1:
        return _offer(allowed[:MAX_CHOICES], "usual_which", lang)
    choice = _one(allowed[0] if allowed else tied[0], orders, "usual_intro", lang)
    skipped = [_blocked_words(o, lang) for o in tied if o.blocked] if allowed else []
    return Choice("\n\n".join([*skipped, choice.words]), pick=choice.pick, offer=choice.offer)


def cart_steps(have: dict[str, int], want: dict[str, int]) -> list[tuple[str, dict[str, Any]]]:
    """The tool calls that turn the cart `have` into exactly `want` ({dish_id: qty}). Nothing is added
    twice: saying "my usual" again leaves the same cart."""
    steps: list[tuple[str, dict[str, Any]]] = [
        ("update_cart_item", {"dish_id": dish, "qty": 0}) for dish in have if dish not in want
    ]
    for dish, qty in want.items():
        if dish not in have:
            steps.append(("add_to_cart", {"dish_id": dish, "qty": qty}))
        elif have[dish] != qty:
            steps.append(("update_cart_item", {"dish_id": dish, "qty": qty}))
    return steps


def replace_question(cart: dict[str, Any], order: UsualOrder, lang: Lang) -> str:
    have = dishes_label([CartItemView.model_validate(i) for i in cart["items"]], ", ")
    return render.say(
        "usual_replace", lang, have=have, what=dishes_label(order.items), name=order.restaurant_name
    )


def history_note(order: UsualOrder) -> str:
    """For the model's history, with ids (hidden from the screen), so a later "make it two" works."""
    dishes = ", ".join(f"{i.qty} x {i.name} ({i.dish_id})" for i in order.items)
    return f"The cart now holds this past order from {order.restaurant_name}: {dishes}."
