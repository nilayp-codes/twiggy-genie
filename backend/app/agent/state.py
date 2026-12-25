"""Everything the agent remembers between turns, as one serialisable object.

`run_turn(state, text)` takes a ConversationState and returns a new one. There are no module
globals, so the same code serves the CLI, the evals and the chat route, and the object can be
stored as JSON (a `conversations` row later) and loaded on any server instance.

This object holds the confirmation id of a shown preview. It must stay on the server: never send
it to the browser or put it in a prompt.
"""

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from app.agent.reading import Lang
from app.schemas import ProfileView, UsualOrder


class Limits(BaseModel):
    """What the user asked for in the latest search (D-23). Checked in code at preview time."""

    max_price: int | None = None  # rupees; applies to the whole cart total
    max_eta_min: int | None = None


class SeenDish(BaseModel):
    """What a tool said about one dish. The code writes option lines and checks price claims from this."""

    name: str
    price: int
    restaurant: str = ""
    eta_min: int | None = None  # this dish ordered alone
    rating: float | None = None
    spice_level: int | None = None
    veg_type: str | None = None


class PendingPreview(BaseModel):
    """A preview the user has seen and has not yet answered."""

    confirmation_id: str
    total: int
    eta_min: int
    needs_high_value: bool  # total above Rs 2,000: a second yes is needed
    expires_at: datetime
    shown_turn: int  # the turn in which it was shown; a yes only counts in a LATER turn
    lines: dict[str, int] = Field(default_factory=dict)  # dish id -> quantity it showed; empty in older saved chats


class PendingCancel(BaseModel):
    order_id: str
    asked_turn: int


class PendingUsual(BaseModel):
    """Past orders code offered in its last reply. Picking one only previews it, so this is not consent."""

    options: list[UsualOrder]  # a number picks one; "yes" picks it when there is only one
    asked_turn: int
    replace: bool = False  # the cart holds other food and the question was whether to replace it


class PendingSwap(BaseModel):
    """"Something else" was asked: the next offered dish the user picks replaces one in the cart."""

    old_ids: list[str]  # the cart's dishes it was offered against
    offered: list[str] = Field(default_factory=list)  # the options listed since


class PendingPick(BaseModel):
    """Code asked which dish is meant. Only the very next message answers it."""

    asked_turn: int
    dish_ids: list[str]  # the cart's dishes, in the order listed
    qty: int = 0  # the quantity asked for
    new_id: str = ""  # or the dish that is to replace one of them
    whole_cart: bool = False  # new_id is from another restaurant: a yes replaces everything


class ConversationState(BaseModel):
    turn: int = 0
    messages: list[dict[str, Any]] = Field(default_factory=list)  # OpenAI-style, without the system prompt
    profile: ProfileView | None = None
    lang: Lang = "en"  # of the latest message that had one: "yes" or "2" keep it (reading.py)
    limits: Limits = Field(default_factory=Limits)
    pending_preview: PendingPreview | None = None
    high_value_asked: bool = False  # the "are you sure about this amount?" question was asked
    pending_cancel: PendingCancel | None = None
    pending_usual: PendingUsual | None = None  # answered only by the very next message
    pending_pick: PendingPick | None = None  # answered only by the very next message
    swap: PendingSwap | None = None
    offered_ids: list[str] = Field(default_factory=list)  # dishes offered as options in the last reply
    cart_items: int = 0  # items in the cart as of the last cart result; an empty cart means a new request starts
    seen_dish_ids: set[str] = Field(default_factory=set)  # every dish id a tool returned in this conversation
    seen_dish_names: set[str] = Field(default_factory=set)  # and every dish name (lower-case, no "(Large)")
    dishes: dict[str, SeenDish] = Field(default_factory=dict)  # by dish id
    restaurants: dict[str, str] = Field(default_factory=dict)  # restaurant id -> name
    shown_ids: list[str] = Field(default_factory=list)  # dishes named in the last reply ("cheaper" than these)
    cart_ids: list[str] = Field(default_factory=list)  # dishes in the cart as of the last cart result
    cart_lines: dict[str, int] = Field(default_factory=dict)  # the same with quantities
    cart_edited: bool = False  # changed outside this chat (the cart's buttons), and no cart tool has told the model yet
    cart_restaurant: str = ""  # name; a cart holds one restaurant
    cart_restaurant_id: str = ""

    def set_cart(self, data: dict[str, Any]) -> None:
        """Take over what a cart result says."""
        self.cart_lines = {str(i["dish_id"]): int(i["qty"]) for i in data.get("items", [])}
        self.cart_ids = list(self.cart_lines)
        self.cart_items = int(data.get("item_count", 0))
        self.cart_restaurant = str(data.get("restaurant_name") or "")
        self.cart_restaurant_id = str(data.get("restaurant_id") or "")

    def forget_open_questions(self) -> None:
        """Nothing is waiting for a yes any more."""
        self.pending_preview = None
        self.pending_cancel = None
        self.pending_usual = None
        self.high_value_asked = False
