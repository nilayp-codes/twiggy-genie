"""The confirmation gate: pure functions that decide when an order is placed or cancelled.

No LLM, no I/O, no clock of its own (`now` is passed in). Nothing here asks a model whether the
user said yes: consent is an exact match against a fixed list (D-23).

Rules:
  * An order is placed only if a preview was shown in an EARLIER turn and the WHOLE current message
    is a clear yes. "yes but make it two", "yes?" and a bare "ok" are not a yes.
  * A total above Rs 2,000 needs a second clear yes in a later turn.
  * Cancelling follows the same pattern: the model asks via `request_cancel`, code asks the user,
    only a clear yes runs `cancel_order`.
"""

import re
from datetime import datetime
from typing import Literal

from pydantic import BaseModel

from app.agent.state import ConversationState, Limits, PendingPreview
from app.clock import as_utc
from app.money import indian
from app.services.cart import OVER_BUDGET

Reply = Literal["yes", "no", "unclear"]

# The whole message, lower-cased and without . , ! ; : must equal one of these.
YES_PHRASES = frozenset(
    {
        "yes", "yes please", "yes pls", "yeah", "yep", "yup", "confirm", "confirmed", "yes confirm",
        "i confirm", "confirm it", "confirm order", "confirm the order", "place it", "place order",
        "place the order", "yes place it", "yes place order", "yes place the order", "go ahead",
        "yes go ahead", "do it", "yes do it", "book it", "order it",
        # Hinglish
        "haan", "han", "haa", "ha", "haan ji", "ji haan", "haan kar do", "han kar do", "kar do",
        "kardo", "haan kardo", "haan karo", "karo", "haan confirm", "confirm kar do", "place kar do",
        "order kar do", "yes kar do", "theek hai", "thik hai", "haan theek hai", "theek hai kar do",
        # Devanagari
        "हाँ", "हां", "कर दो", "हाँ कर दो", "हां कर दो", "ठीक है",
    }
)  # fmt: skip
NO_PHRASES = frozenset(
    {
        "no", "nope", "nah", "no thanks", "no thank you", "dont", "don't", "do not", "stop",
        "never mind", "nevermind", "nahi", "nahin", "nahi chahiye", "mat karo", "ruko", "नहीं", "रुको",
    }
)  # fmt: skip
# Words that show someone is trying to agree. Said alone (<= 3 words) without being a clear yes,
# they get a re-ask instead of a model turn.
CONSENT_WORDS = frozenset(
    {"yes", "yeah", "yep", "y", "ok", "okay", "k", "kk", "sure", "fine", "alright", "haan", "han", "ha",
     "ji", "hmm", "confirm", "go", "please", "pls", "theek", "thik"}
)  # fmt: skip

_PUNCT = re.compile(r"[.,!;:]")


def normalise(text: str) -> str:
    return " ".join(_PUNCT.sub(" ", text.lower()).split())


def classify_reply(text: str) -> Reply:
    """yes / no / unclear. A question mark anywhere makes it unclear ("yes?")."""
    if "?" in text:
        return "unclear"
    norm = normalise(text)
    if norm in YES_PHRASES:
        return "yes"
    if norm in NO_PHRASES:
        return "no"
    return "unclear"


def is_bare_consent_attempt(text: str) -> bool:
    """A short message that sounds like agreement but is not a clear yes ("ok", "yes?", "sure")."""
    tokens = normalise(text.replace("?", " ")).split()
    return 0 < len(tokens) <= 3 and any(t in CONSENT_WORDS for t in tokens)


DecisionKind = Literal[
    "model",  # nothing for the gate to do: let the model answer
    "place",  # place the pending order
    "ask_high_value",  # first yes on a total above Rs 2,000: ask again, stating the amount
    "refresh_preview",  # the preview expired: make a new one and ask again
    "decline_order",  # the user said no to the preview
    "reask_order",  # "ok" / "yes?": ask for a plain yes
    "cancel",  # run cancel_order
    "decline_cancel",
    "reask_cancel",
]


class Decision(BaseModel):
    kind: DecisionKind
    confirm_high_value: bool = False  # for "place"
    drop_pending: bool = False  # for "model": the message was not an answer, so forget the open question


def is_expired(preview: PendingPreview, now: datetime) -> bool:
    return as_utc(preview.expires_at) <= as_utc(now)


def cart_moved(state: ConversationState) -> bool:
    """Does the cart hold something else than the open preview showed? (changed with the cart's buttons)"""
    preview = state.pending_preview
    return preview is not None and bool(preview.lines) and preview.lines != state.cart_lines


def decide(state: ConversationState, text: str, now: datetime) -> Decision:
    """What to do with the user's message. `state.turn` is already the number of THIS turn."""
    reply = classify_reply(text)
    bare = is_bare_consent_attempt(text) and reply == "unclear"
    cancel = state.pending_cancel
    if cancel is not None and cancel.asked_turn < state.turn:
        if reply == "yes":
            return Decision(kind="cancel")
        if reply == "no":
            return Decision(kind="decline_cancel")
        return Decision(kind="reask_cancel") if bare else Decision(kind="model", drop_pending=True)
    preview = state.pending_preview
    if preview is not None and preview.shown_turn < state.turn:
        if reply == "yes":
            return _decide_yes(state, preview, now)
        if reply == "no":
            return Decision(kind="decline_order")
        return Decision(kind="reask_order") if bare else Decision(kind="model", drop_pending=True)
    return Decision(kind="model")


def _decide_yes(state: ConversationState, preview: PendingPreview, now: datetime) -> Decision:
    if cart_moved(state) and not state.cart_lines:
        # Emptied, or this very order was placed and saving the reply failed. place_order knows which, and
        # refuses either way: the id is used, or the cart no longer matches it.
        return Decision(kind="place")
    if is_expired(preview, now) or cart_moved(state):  # before the Rs 2,000 question: it would name the old total
        return Decision(kind="refresh_preview")
    if preview.needs_high_value and not state.high_value_asked:
        return Decision(kind="ask_high_value")
    return Decision(kind="place", confirm_high_value=preview.needs_high_value)


def limit_warnings(limits: Limits, total: int, eta_min: int | None) -> list[str]:
    """Plain-language notes when a cart or preview breaks what the user asked for. A warning, never a block."""
    notes: list[str] = []
    if limits.max_price is not None and total > limits.max_price:
        notes.append(f"Rs {indian(total)}, over your Rs {indian(limits.max_price)} budget")
    if limits.max_eta_min is not None and eta_min is not None and eta_min > limits.max_eta_min:
        notes.append(f"{eta_min} min, over your {limits.max_eta_min} min limit")
    return notes


def one_budget(warnings: list[str], limits: Limits) -> list[str]:
    """One budget at a time: once the user states a limit in the chat, the profile's usual budget is
    not warned about as well."""
    if limits.max_price is None:
        return list(warnings)
    return [w for w in warnings if OVER_BUDGET not in w]


def limits_note(limits: Limits) -> str | None:
    """The limits the user has set, so the model keeps passing them to every search (swaps included)."""
    parts = []
    if limits.max_price is not None:
        parts.append(f"max_price {limits.max_price} (the whole cart)")
    if limits.max_eta_min is not None:
        parts.append(f"max_eta_min {limits.max_eta_min}")
    if not parts:
        return None
    return "Limits the user set earlier in this conversation: " + ", ".join(parts) + ". Keep passing them to every search unless the user changes them."


def cart_note(state: ConversationState) -> str | None:
    """The cart, when it was changed outside this chat. Ids only: names are data and stay out of the prompt."""
    if not state.cart_edited:
        return None
    holds = ", ".join(f"{dish} x {qty}" for dish, qty in state.cart_lines.items()) or "nothing, it is empty"
    return (
        f"The user changed the cart outside this chat. It now holds: {holds}. This is the current cart, whatever "
        "earlier messages say. Call view_cart if you need the names."
    )


def state_note(state: ConversationState) -> str | None:
    """Lines for the system prompt: the active limits, and a warning when a question to the user is still open."""
    notes = [limits_note(state.limits), cart_note(state)]
    if state.pending_cancel is not None:
        notes.append(
            f"The user was asked to confirm cancelling order {state.pending_cancel.order_id}. Their last "
            "message was not a clear yes, so nothing was cancelled. Never say it was."
        )
    elif state.pending_preview is not None:
        notes.append(
            "A preview was shown to the user and still awaits their explicit yes. Nothing has been placed. "
            "If their message changes the cart, change it and call preview_order again. Never say an order "
            "was placed."
        )
    joined = "\n".join(n for n in notes if n)
    return joined or None
