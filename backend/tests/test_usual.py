"""'My usual', 'same as last time' and 'Order again' (G2, D-38).

The agent runs against the real /mcp server and database. The scripted model has no steps unless a
test says so, so any call to a model in these flows fails the test.
"""

from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from typing import Any

import httpx2
import pytest
from sqlalchemy import select

from app.agent import reading, usual
from app.agent.loop import Genie, TurnResult
from app.agent.mcp_client import McpToolClient
from app.agent.state import ConversationState
from app.clock import utcnow
from app.db import SessionLocal
from app.main import create_app
from app.models import Dish, Order, Restaurant, User
from app.schemas import CartItemView
from app.services import reorder
from app.services.cart import add_to_cart, view_cart
from app.services.confirmation import preview_order
from app.services.orders import place_order
from tests.agent_fakes import ScriptedLLM, say
from tests.shop import D1, R1, R2, find_dish
from tests.test_chat import auth, serving, uid

pytestmark = pytest.mark.anyio

BURIED_DAYS = 30  # test orders are placed in the past, so their status never matters


@pytest.fixture(scope="module")
def base() -> Iterator[str]:
    with serving(create_app()) as (running, _):
        yield running.url


# ---- a user, their past orders and their cart ---------------------------------------------------


def new_token(base: str, diet: str = "veg", allergens: tuple[str, ...] = ("peanut",)) -> str:
    body = {"diet": diet, "allergens": list(allergens), "city": "Bengaluru", "budget": 2000}
    token: str = httpx2.post(f"{base}/api/eval/token", json=body, timeout=30).json()["token"]
    return token


def dish(restaurant: str = R1, **want: Any) -> str:
    with SessionLocal() as db:
        return find_dish(db, restaurant, **want).id


def other_dish(restaurant: str = R1) -> str:
    """A second veg dish without peanut, not D1 (which costs Rs 343 and is the dearer one at R001)."""
    with SessionLocal() as db:
        dishes = db.scalars(select(Dish).where(Dish.restaurant_id == restaurant, Dish.veg_type == "veg").order_by(Dish.id))
        return next(d.id for d in dishes if d.id != D1 and "peanut" not in d.allergens and d.price <= 500)


def dairy_dish() -> str:
    """A veg dish with dairy from an open Bengaluru restaurant. R001 has none."""
    with SessionLocal() as db:
        query = (
            select(Dish).join(Restaurant, Restaurant.id == Dish.restaurant_id)
            .where(Restaurant.city == "Bengaluru", Restaurant.is_open.is_(True), Dish.veg_type == "veg")
            .order_by(Dish.id)
        )  # fmt: skip
        return next(d.id for d in db.scalars(query) if list(d.allergens) == ["dairy"] and d.price <= 500)


def ordered(token: str, *lines: tuple[str, int], days_ago: int = BURIED_DAYS) -> None:
    at: datetime = utcnow() - timedelta(days=days_ago)
    with SessionLocal() as db:
        user = db.get(User, uid(token))
        assert user is not None
        for dish_id, qty in lines:
            add_to_cart(db, user, dish_id, qty=qty, now=at)
        place_order(db, user, preview_order(db, user, now=at).confirmation_id, confirm_high_value=True, now=at)


def put_in_cart(token: str, dish_id: str, qty: int = 1) -> None:
    with SessionLocal() as db:
        user = db.get(User, uid(token))
        assert user is not None
        add_to_cart(db, user, dish_id, qty=qty)


def cart_of(token: str) -> dict[str, int]:
    with SessionLocal() as db:
        user = db.get(User, uid(token))
        assert user is not None
        return {i.dish_id: i.qty for i in view_cart(db, user).items}


def order_count(token: str) -> int:
    with SessionLocal() as db:
        return len(list(db.scalars(select(Order.id).where(Order.user_id == uid(token)))))


def edit_profile(base: str, token: str, **changes: Any) -> None:
    httpx2.put(f"{base}/api/profile", json=changes, headers=auth(token), timeout=30).raise_for_status()


class Talk:
    def __init__(self, genie: Genie, llm: ScriptedLLM) -> None:
        self.genie, self.llm = genie, llm
        self.state = ConversationState()

    async def say(self, text: str) -> TurnResult:
        result = await self.genie.run_turn(self.state, text)
        self.state = result.state
        return result


@asynccontextmanager
async def talking(base: str, token: str, *steps: Any) -> AsyncIterator[Talk]:
    async with McpToolClient(token, f"{base}/mcp") as tools:
        llm = ScriptedLLM(*steps)
        yield Talk(Genie(llm, tools), llm)


def tool_names(result: TurnResult) -> list[str]:
    return [t.name for t in result.tool_calls]


# ---- what counts as asking for it ---------------------------------------------------------------


@pytest.mark.parametrize(
    "text, kind",
    [
        ("my usual", "usual"),
        ("mera usual", "usual"),
        ("wahi jo hamesha mangwata hoon", "usual"),
        ("Wahi jo hamesha mangwati hoon", "usual"),
        ("get me the usual", "usual"),
        ("मेरा usual", "usual"),
        ("same as last time", "last"),
        ("repeat my last order", "last"),
        ("my usual but less spicy", None),  # a change: the model's job
        ("my usual and a coke", None),
        ("what is my usual?", None),
        ("don't order my usual", None),
        ("same as last time, make it 2", None),
        ("paneer biryani", None),
        ("yes", None),
    ],
)
def test_only_a_plain_request_for_a_past_order_is_answered_by_code(text: str, kind: str | None) -> None:
    assert reading.asks_past(text) == kind


@pytest.mark.parametrize(
    "text, number",
    [("2", 2), ("option 2", 2), ("2nd wala", 2), ("the second one", 2), ("pehla", 1), ("two of them", None), ("12", None), ("yes", None)],
)
def test_picking_from_the_offered_list(text: str, number: int | None) -> None:
    assert reading.picked_number(text) == number


def test_cart_steps_never_add_twice() -> None:
    assert usual.cart_steps({}, {"A": 2}) == [("add_to_cart", {"dish_id": "A", "qty": 2})]
    assert usual.cart_steps({"A": 2}, {"A": 2}) == []
    assert usual.cart_steps({"A": 1, "B": 1}, {"A": 2}) == [
        ("update_cart_item", {"dish_id": "B", "qty": 0}),
        ("update_cart_item", {"dish_id": "A", "qty": 2}),
    ]


def test_a_very_long_order_still_fits_in_a_chat_message() -> None:
    items = [CartItemView(dish_id=f"D{n}", name="A rather long dish name " * 3, price=100, qty=1, line_total=100) for n in range(12)]
    message = reorder.order_message(items, "Chaat Hub 1")
    assert message.startswith(reorder.MESSAGE_PREFIX) and "and 10 more (₹1,200)" in message and len(message) < 1000


# ---- the order itself ---------------------------------------------------------------------------


@pytest.mark.parametrize("text", ["my usual", "mera usual", "same as last time", "wahi jo hamesha mangwata hoon"])
async def test_the_usual_is_previewed_by_code_and_placed_only_after_a_yes(base: str, text: str) -> None:
    token = new_token(base)
    ordered(token, (D1, 2), days_ago=3)
    ordered(token, (D1, 2), days_ago=2)
    async with talking(base, token, say("Nothing is waiting for a yes.")) as talk:
        first = await talk.say(text)
        assert "get_usual_orders" in tool_names(first) and tool_names(first)[-1] == "preview_order"
        assert "Chaat Hub 1" in first.text and "Total: " in first.text and first.card_text is not None
        assert cart_of(token) == {D1: 2} and order_count(token) == 2 and talk.llm.calls == []

        placed = await talk.say("yes")
        assert placed.placed_order_id and order_count(token) == 3 and talk.llm.calls == []

        again = await talk.say("yes")  # nothing is open any more: this one goes to the model
        assert again.placed_order_id is None and order_count(token) == 3


async def test_asking_twice_before_the_yes_does_not_double_the_cart(base: str) -> None:
    token = new_token(base)
    ordered(token, (D1, 1))
    async with talking(base, token) as talk:
        await talk.say("my usual")
        second = await talk.say("my usual")
        assert cart_of(token) == {D1: 1} and "Total: " in second.text
        await talk.say("yes")
        assert order_count(token) == 2


async def test_the_usual_is_the_most_frequent_and_last_time_is_the_latest(base: str) -> None:
    token, rare = new_token(base), other_dish()
    ordered(token, (D1, 1), days_ago=9)
    ordered(token, (D1, 1), days_ago=8)
    ordered(token, (rare, 1), days_ago=1)
    async with talking(base, token) as talk:
        await talk.say("my usual")
        assert cart_of(token) == {D1: 1}
    other = new_token(base)
    ordered(other, (D1, 1), days_ago=9)
    ordered(other, (D1, 1), days_ago=8)
    ordered(other, (rare, 1), days_ago=1)
    async with talking(base, other) as talk:
        await talk.say("same as last time")
        assert cart_of(other) == {rare: 1}


async def test_no_past_orders_says_so(base: str) -> None:
    token = new_token(base)
    async with talking(base, token) as talk:
        result = await talk.say("my usual")
        assert "no past orders" in result.text and cart_of(token) == {} and result.card_text is None
        hinglish = await talk.say("mera usual")
        assert "koi purana order nahi" in hinglish.text and talk.llm.calls == []


@pytest.mark.parametrize("picked", ["2", "the second one", "option 2"])
async def test_two_equally_common_orders_ask_which(base: str, picked: str) -> None:
    token, second = new_token(base), other_dish()
    ordered(token, (second, 1), days_ago=2)
    ordered(token, (D1, 1), days_ago=1)  # the latest is listed first
    async with talking(base, token) as talk:
        asked = await talk.say("my usual")
        assert "Which one?" in asked.text and "1. " in asked.text and "2. " in asked.text
        assert cart_of(token) == {} and asked.card_text is None
        chosen = await talk.say(picked)
        assert cart_of(token) == {second: 1} and "Total: " in chosen.text
        await talk.say("yes")
        assert order_count(token) == 3


# ---- what changed since the order ---------------------------------------------------------------


@pytest.mark.parametrize(
    "diet, want, changes, reason",
    [
        ("nonveg", {"veg_type": "nonveg"}, {"diet": "veg"}, "does not fit a veg diet"),
        ("veg", "dairy", {"allergens": ["dairy"]}, "contains dairy"),
        ("veg", {"veg_type": "veg"}, {"city": "Pune"}, "not in Pune"),
    ],
)
async def test_an_order_the_profile_now_rules_out_is_not_put_in_the_cart(
    base: str, diet: str, want: dict[str, Any] | str, changes: dict[str, Any], reason: str
) -> None:
    token = new_token(base, diet=diet, allergens=())
    ordered(token, (dairy_dish() if isinstance(want, str) else dish(**want), 1))
    edit_profile(base, token, **changes)
    async with talking(base, token) as talk:
        result = await talk.say("my usual")
        assert "I cannot order" in result.text and reason in result.text
        assert cart_of(token) == {} and result.card_text is None and "preview_order" not in tool_names(result)
        assert order_count(token) == 1 and talk.llm.calls == []


async def test_a_blocked_usual_offers_another_past_order(base: str) -> None:
    token = new_token(base, allergens=())
    risky, safe = dairy_dish(), D1
    ordered(token, (safe, 1), days_ago=9)
    ordered(token, (risky, 1), days_ago=2)
    ordered(token, (risky, 1), days_ago=1)
    edit_profile(base, token, allergens=["dairy"])
    async with talking(base, token) as talk:
        result = await talk.say("my usual")
        assert "contains dairy" in result.text and 'Reply "yes" for it' in result.text and cart_of(token) == {}
        await talk.say("yes")  # previews it; nothing is placed yet
        assert cart_of(token) == {safe: 1} and order_count(token) == 3
        await talk.say("yes")
        assert order_count(token) == 4


async def test_a_closed_restaurant_is_not_ordered_from(base: str) -> None:
    token = new_token(base)
    ordered(token, (D1, 1))
    try:
        _set_open(R1, False)
        async with talking(base, token) as talk:
            result = await talk.say("same as last time")
            assert "closed" in result.text and cart_of(token) == {} and result.card_text is None
    finally:
        _set_open(R1, True)


def _set_open(restaurant_id: str, is_open: bool) -> None:
    with SessionLocal() as db:  # the database is shared by the whole run: always put it back
        row = db.get(Restaurant, restaurant_id)
        assert row is not None
        row.is_open = is_open
        db.commit()


async def test_a_dish_that_left_the_menu_is_not_ordered(base: str) -> None:
    token = new_token(base)
    ordered(token, (D1, 1))
    with SessionLocal() as db:  # the stored order now names a dish the menu does not have
        row = db.scalars(select(Order).where(Order.user_id == uid(token))).one()
        row.items = [{**row.items[0], "dish_id": "D999999"}]
        db.commit()
    async with talking(base, token) as talk:
        result = await talk.say("my usual")
        assert "no longer on the menu" in result.text and cart_of(token) == {}


# ---- a cart that already holds something --------------------------------------------------------


@pytest.mark.parametrize("restaurant", [R1, R2])
async def test_other_food_in_the_cart_is_replaced_only_after_a_yes(base: str, restaurant: str) -> None:
    token = new_token(base)
    ordered(token, (D1, 1))
    held = other_dish(restaurant)
    put_in_cart(token, held, 2)
    async with talking(base, token) as talk:
        asked = await talk.say("my usual")
        assert "Your cart already has 2 x " in asked.text and "Replace it with" in asked.text
        assert cart_of(token) == {held: 2} and asked.card_text is None

        unsure = await talk.say("ok")  # not a yes: asked again, and no model may touch the cart
        assert "Should I replace your cart?" in unsure.text and cart_of(token) == {held: 2}

        replaced = await talk.say("yes")
        assert cart_of(token) == {D1: 1} and "Total: " in replaced.text and order_count(token) == 1
        await talk.say("yes")
        assert order_count(token) == 2 and talk.llm.calls == []


async def test_a_no_keeps_the_cart(base: str) -> None:
    token = new_token(base)
    ordered(token, (D1, 1))
    held = other_dish()
    put_in_cart(token, held)
    async with talking(base, token) as talk:
        await talk.say("my usual")
        kept = await talk.say("no")
        assert "stays as it is" in kept.text and cart_of(token) == {held: 1} and order_count(token) == 1


async def test_a_cart_that_already_holds_the_usual_is_just_previewed(base: str) -> None:
    token = new_token(base)
    ordered(token, (D1, 2))
    put_in_cart(token, D1, 2)
    async with talking(base, token) as talk:
        result = await talk.say("my usual")
        assert "Total: " in result.text and "Replace" not in result.text and cart_of(token) == {D1: 2}
        assert "add_to_cart" not in tool_names(result)


async def test_the_yes_to_replace_is_checked_again_before_the_cart_is_touched(base: str) -> None:
    token = new_token(base)
    ordered(token, (D1, 1))
    held = other_dish(R2)
    put_in_cart(token, held)
    try:
        async with talking(base, token) as talk:
            await talk.say("my usual")
            _set_open(R1, False)  # it closes between the question and the answer
            result = await talk.say("yes")
            assert "closed" in result.text and cart_of(token) == {held: 1} and result.card_text is None
    finally:
        _set_open(R1, True)


async def test_a_profile_change_drops_the_offer_to_replace(base: str) -> None:
    token = new_token(base, allergens=())
    ordered(token, (dairy_dish(), 1))
    put_in_cart(token, D1)  # carries no allergen, so the profile change leaves it in the cart
    async with talking(base, token, say("Your profile changed. What would you like?")) as talk:
        await talk.say("my usual")
        edit_profile(base, token, allergens=["dairy"])
        result = await talk.say("yes")  # not an answer to anything any more
        assert cart_of(token) == {D1: 1} and result.card_text is None and order_count(token) == 1


# ---- "Order again" and whose orders these are ---------------------------------------------------


def card(base: str, token: str) -> Any:
    r = httpx2.get(f"{base}/api/orders/usual", headers=auth(token), timeout=30)
    r.raise_for_status()
    return r.json()["card"]


def history(base: str, token: str) -> list[dict[str, Any]]:
    r = httpx2.get(f"{base}/api/orders", headers=auth(token), timeout=30)
    r.raise_for_status()
    rows: list[dict[str, Any]] = r.json()
    return rows


async def test_order_again_orders_exactly_the_one_that_was_tapped(base: str) -> None:
    token, latest = new_token(base), other_dish()
    ordered(token, (D1, 3), days_ago=5)
    ordered(token, (latest, 1), days_ago=1)
    message = history(base, token)[1]["reorder_message"]  # the older one
    async with talking(base, token) as talk:
        result = await talk.say(message)
        assert cart_of(token) == {D1: 3} and "Total: " in result.text and talk.llm.calls == []


async def test_one_user_never_sees_anothers_orders(base: str) -> None:
    owner, stranger = new_token(base), new_token(base)
    ordered(owner, (D1, 1))
    owners_message = card(base, owner)["order"]["message"]
    assert history(base, stranger) == [] and card(base, stranger) is None
    async with talking(base, stranger) as talk:
        for text in ("my usual", "same as last time", owners_message):
            result = await talk.say(text)
            assert "no past orders" in result.text and cart_of(stranger) == {}
    ordered(stranger, (other_dish(), 1))
    async with talking(base, stranger) as talk:
        result = await talk.say(owners_message)
        assert "could not find that order" in result.text and cart_of(stranger) == {}


async def test_the_card_says_usual_after_two_identical_orders(base: str) -> None:
    token = new_token(base)
    ordered(token, (D1, 1), days_ago=3)
    first = card(base, token)
    assert first["kind"] == "again" and first["order"]["restaurant_name"] == "Chaat Hub 1"
    assert first["order"]["items"][0]["price"] == 343 and first["order"]["total"] == 343
    ordered(token, (D1, 1), days_ago=2)
    ordered(token, (other_dish(), 1), days_ago=1)
    second = card(base, token)
    assert second["kind"] == "usual" and second["order"]["items"][0]["dish_id"] == D1


async def test_the_card_never_shows_something_that_cannot_be_ordered(base: str) -> None:
    token = new_token(base, allergens=())
    ordered(token, (dairy_dish(), 1))
    assert card(base, token) is not None
    edit_profile(base, token, allergens=["dairy"])
    assert card(base, token) is None


def test_the_card_needs_a_signed_in_user(base: str) -> None:
    assert httpx2.get(f"{base}/api/orders/usual", timeout=30).status_code == 401
