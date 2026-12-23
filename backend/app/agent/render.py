"""Text the code itself writes to the user: previews, questions, results.

The model never writes these, so the amount, items, delivery time and address the user confirms are
exactly what the server returned (the model can mis-state a number; this code copies it).
Amounts use "Rs", not the rupee sign, so a Windows terminal never chokes on it.
"""

import re
from typing import Any

from app.schemas import CartItemView, OrderView, PreviewResult


def _item_lines(items: list[CartItemView]) -> list[str]:
    return [f"  - {i.qty} x {i.name} ({i.dish_id}): Rs {i.line_total}" for i in items]


def render_preview(p: PreviewResult, notes: list[str]) -> str:
    """The order summary. `notes` are the code's own limit warnings; the server's warnings follow."""
    lines = [f"Order preview from {p.restaurant_name}:", *_item_lines(p.items)]
    lines.append(f"Total: Rs {p.total}")
    lines.append(f"Delivery in about {p.eta_min} min to: {p.delivery_address}")
    for note in [*notes, *p.warnings]:
        lines.append(f"Heads up: {note}")
    return "\n".join(lines)


def preview_question(p: PreviewResult) -> str:
    extra = ""
    if p.needs_high_value_confirmation:
        extra = " Because the total is above Rs 2,000, I will ask you once more about the amount."
    return f"Shall I place this order? Reply \"yes\" to confirm, or tell me what to change.{extra}"


def high_value_question(total: int) -> str:
    return (
        f"This order comes to Rs {total}, which is above Rs 2,000. "
        f"Do you really want me to place an order of Rs {total}? Reply \"yes\" again to confirm."
    )


def reask_order() -> str:
    return "I need a plain \"yes\" on its own to place the order. Reply \"yes\" to confirm, or tell me what to change."


def reask_cancel(order_id: str) -> str:
    return f"I need a plain \"yes\" on its own to cancel order {order_id}. Reply \"yes\" to cancel it, or \"no\" to keep it."


def declined_order() -> str:
    return "Okay, I have not placed the order. Tell me what you would like to change."


def declined_cancel(order_id: str) -> str:
    return f"Okay, order {order_id} stays as it is."


def render_order(o: OrderView) -> str:
    lines = [f"Order placed. Order id: {o.order_id}", f"Status: {o.status}", f"From {o.restaurant_name}:"]
    lines += _item_lines(o.items)
    lines.append(f"Total: Rs {o.total}")
    lines.append(f"Delivery in about {o.eta_min} min to: {o.delivery_address}")
    return "\n".join(lines)


def render_cancelled(o: OrderView) -> str:
    return f"Order {o.order_id} from {o.restaurant_name} is now {o.status}."


def cancel_question(o: OrderView) -> str:
    return (
        f"Do you want me to cancel order {o.order_id} from {o.restaurant_name} (Rs {o.total}, "
        f"currently {o.status})? Reply \"yes\" to cancel it, or \"no\" to keep it."
    )


def render_error(error: dict[str, Any]) -> str:
    return f"I could not do that: {error.get('message', 'something went wrong')} ({error.get('code', 'ERROR')})."


STEP_LIMIT_TEXT = (
    "That is taking more steps than I allow myself in one go, so I am stopping here. "
    "Tell me what to do next, or ask again in a simpler way."
)
# One friendly line for every outage: busy, spend limit, model down, ordering system unreachable. The
# real reason is logged on the server; a user can do nothing with it.
BUSY_TEXT = "Genie is busy, please try again in a little while. Your cart and this chat are saved."
ALREADY_PLACED_TEXT = "That order was already placed, so I have not placed it again. You will find it in your orders."
UNCONFIRMED_TEXT = (
    "I could not confirm that the order went through. Reply \"yes\" again in a moment: "
    "the same order can never be placed twice."
)


# ---- cleaning the model's own text ------------------------------------------------------------

SENTENCE_END = re.compile(r"(?<=[.!?\u0964\uff1f])\s+")  # also the Hindi danda and the full-width ?
# A question that forgot its question mark ("Would you like ...", "kya aap ..."), English and Hinglish.
_QUESTION_OPENER = re.compile(
    r"^\W*(would you|do you|did you|are you|is that|should i|shall i|can i|could i|want me to|kya\b|\u0915\u094d\u092f\u093e)", re.I
)


def is_question(sentence: str) -> bool:
    return "?" in sentence or "\uff1f" in sentence or bool(_QUESTION_OPENER.match(sentence))


def strip_questions(text: str) -> str:
    """The model's text up to (not including) its first question.

    Used when the code is about to ask its own question (the preview or the cancel question). Two
    questions on screen make a "yes" ambiguous: the model once asked "keep it anyway, or swap for X?"
    and the code then asked "Shall I place this order?". Everything after the first question is
    dropped too, because it usually explains that question ("That one is spice level 3").
    """
    out: list[str] = []
    for line in text.splitlines():
        kept: list[str] = []
        found = False
        for sentence in SENTENCE_END.split(line.strip()):
            if is_question(sentence):
                found = True
                break
            kept.append(sentence)
        if kept and any(k.strip() for k in kept):
            out.append(" ".join(kept))
        elif not found:
            out.append("")  # keep blank lines between paragraphs
        if found:
            break
    return "\n".join(out).strip()
