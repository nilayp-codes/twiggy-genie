"""Cart edits code makes by itself (D-42): a plain quantity change, the dish picked after "Something else",
and the check on a reply that says something is not allowed when nothing returned that error."""

from typing import Any

import pytest

from app.agent import edits, render
from app.agent.mcp_client import ToolResult
from tests.agent_fakes import FakeShop, ScriptedLLM, call, say
from tests.test_agent_loop import Rig, assert_history_is_valid, order_steps

pytestmark = pytest.mark.anyio

BUG = "20 kar do, aur aaj peanut chalega, ek peanut wali dish bhi add karo"


# ---- reading the message ------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "qty"),
    [
        ("make it 20", 20), ("20 kar do", 20), ("do kar do", 2), ("3 plates", 3), ("make that two plates please", 2),
        ("isko 2 kar do", 2), ("Isko 2 kar do.", 2), ("Make it 2", 2), ("teen kar dijiye", 3), ("ek plate", 1),
        ("quantity 20 kar do", 20), ("change it to 5", 5), ("इसे 2 कर दो", 2), ("तीन प्लेट", 3), ("make it 60", 60),
    ],
)  # fmt: skip
def test_a_plain_quantity_change_is_read(text: str, qty: int) -> None:
    assert edits.quantity_asked(text) == (qty, [])


@pytest.mark.parametrize(
    "text",
    [
        "option 2 kar do", "2nd wala kar do", "20 min mein kar do", "2 aur kar do", "aur 2 kar do", "haan kar do", "kar do",
        "make it less spicy", "make it 2 spicy dishes", "do it", "2", "can you make it 3?", "don't make it 3",
        "add a lassi, make it 2", "500 ke andar kar do", "3 plates of biryani", "make it 0",
    ],
)  # fmt: skip
def test_anything_else_is_not_a_quantity_change(text: str) -> None:
    assert edits.quantity_asked(text) is None


def test_the_other_clauses_are_returned() -> None:
    assert edits.quantity_asked(BUG) == (20, ["aaj peanut chalega", "ek peanut wali dish bhi add karo"])


@pytest.mark.parametrize("text", ["Show me something else", "Kuch aur dikhao", "कुछ और दिखाओ", "something else", "another one"])
def test_the_something_else_button_is_known_in_every_language(text: str) -> None:
    assert edits.asks_other(text)


@pytest.mark.parametrize("text", ["something else and a lassi", "kuch aur chahiye to bataunga", "show me dosa"])
def test_other_messages_are_not_it(text: str) -> None:
    assert not edits.asks_other(text)


def test_also_means_both_and_kuch_bhi_does_not() -> None:
    assert edits.adds_too("also add the second one") and edits.adds_too("ek lassi bhi") and edits.adds_too("add it too")
    assert not edits.adds_too("kuch bhi le lo") and not edits.adds_too("option 2")


def test_which_dish_is_answered_by_number_or_by_name() -> None:
    names = ["Pav Bhaji (Special)", "Sweet Lassi"]
    assert edits.which_of("2", names) == 1 and edits.which_of("the pav bhaji", names) == 0
    assert edits.which_of("lassi wala", names) == 1
    assert edits.which_of("3", names) is None and edits.which_of("biryani", names) is None
    assert edits.named_pick("sweet lassi le lo", names) == 1 and edits.named_pick("pav bhaji", names) == 0
    assert edits.named_pick("lassi dikhao", names) is None


# ---- a quantity change in the chat ---------------------------------------------------------------


async def ordered(**rig: Any) -> Rig:
    """One Pav Bhaji in the cart and a preview open."""
    r = Rig(*order_steps(), **rig)
    await r.say("order a pav bhaji")
    r.shop.calls.clear()
    return r


@pytest.mark.parametrize("text", ["make it 20", "20 kar do", "3 plates", "do kar do", "इसे 3 कर दो"])
async def test_one_dish_in_the_cart_is_changed_and_previewed_without_the_model(text: str) -> None:
    rig = await ordered()
    result = await rig.say(text)
    want = edits.quantity_asked(text)
    assert want is not None
    assert result.llm_calls == [] and result.ended_by == "gate" and rig.shop.orders == []
    assert rig.shop.args_of("update_cart_item") == [{"dish_id": "D2710", "qty": want[0]}]
    assert rig.shop.names()[-2:] == ["update_cart_item", "preview_order"]
    assert f"{want[0]} x Pav Bhaji" in result.text and "D2710" not in result.text
    assert result.card_text is not None and "Total:" not in result.card_text
    assert rig.state.pending_preview is not None and rig.state.pending_preview.lines == {"D2710": want[0]}
    assert "Total: Rs" not in rig.state.messages[-1]["content"]  # a marker in the history
    assert_history_is_valid(rig.state.messages)


async def test_the_two_messages_from_the_live_bug() -> None:
    """The cart goes to 20, the peanut part is refused with its reason, and no model is asked."""
    rig = await ordered()
    first = await rig.say(BUG)
    assert first.llm_calls == [] and rig.shop.qty == 20
    assert "peanut allergy" in first.text and "add nahi kiya" in first.text and "20 x Pav Bhaji" in first.text
    assert "Rs 2,000" in first.text and "allowed" not in first.text.lower()
    second = await rig.say("20 kar do")
    assert second.llm_calls == [] and "20 x Pav Bhaji" in second.text and rig.shop.qty == 20
    asked = await rig.say("yes")
    assert asked.confirm_total == 2760 and rig.shop.orders == []
    assert (await rig.say("yes")).placed_order_id == "ORD-1"


async def test_above_fifty_the_real_limit_is_said_and_nothing_changes() -> None:
    rig = await ordered()
    result = await rig.say("make it 60")
    assert result.llm_calls == [] and "50" in result.text and "not changed your cart" in result.text
    assert rig.shop.args_of("update_cart_item") == [] and rig.shop.qty == 1
    assert rig.state.pending_preview is not None and rig.state.pending_preview.lines == {"D2710": 1}  # as it was
    assert (await rig.say("make it 50")).text.count("50 x Pav Bhaji") == 2  # the line and the preview


async def test_an_add_the_profile_allows_goes_to_the_model_after_the_quantity_is_set() -> None:
    rig = await ordered()
    rig.script(say("Lassi is not on this menu."))
    result = await rig.say("make it 2 and add a lassi")
    assert rig.shop.args_of("update_cart_item") == [{"dish_id": "D2710", "qty": 2}] and rig.shop.qty == 2
    assert "Do not change that quantity" in str(rig.llm.calls[-1]["messages"][0]["content"])
    assert result.text.startswith("Your cart now has 2 x Pav Bhaji") and "Lassi is not on this menu." in result.text
    assert "Order preview" in result.text  # the model showed none, so code did
    assert rig.state.pending_preview is not None and rig.state.pending_preview.shown_turn == rig.state.turn
    assert_history_is_valid(rig.state.messages)


@pytest.mark.parametrize("text", ["make it 2, the spicy one", "make it less spicy"])
async def test_an_unclear_rest_leaves_the_whole_message_to_the_model(text: str) -> None:
    rig = await ordered()
    rig.script(say("Which one do you mean?"))
    await rig.say(text)
    assert rig.shop.args_of("update_cart_item") == [] and rig.shop.qty == 1


async def test_with_an_empty_cart_the_model_answers() -> None:
    rig = Rig(say("Which dish would you like two of?"))
    result = await rig.say("make it two")
    assert len(result.llm_calls) == 1


class TwoDishShop(FakeShop):
    """Two dishes of one restaurant, and two more that can be offered: one there, one elsewhere."""

    NAMES = {
        "D2710": ("Pav Bhaji (Special)", 138, "R109"), "D2711": ("Sweet Lassi", 60, "R109"),
        "D2712": ("Masala Dosa", 120, "R109"), "D0900": ("Veg Thali", 200, "R200"),
    }  # fmt: skip
    PLACES = {"R109": "Urban Junction 109", "R200": "Food Court 200"}

    def __init__(self, clock: Any, **kw: Any) -> None:
        super().__init__(clock)
        self.lines: dict[str, int] = {}

    def _cart(self) -> dict[str, Any]:
        items = [
            {"dish_id": k, "name": self.NAMES[k][0], "price": self.NAMES[k][1], "qty": n, "line_total": self.NAMES[k][1] * n}
            for k, n in self.lines.items()
        ]  # fmt: skip
        place = self.NAMES[next(iter(self.lines))][2] if self.lines else None
        return {
            "restaurant_id": place, "restaurant_name": self.PLACES.get(place or ""), "items": items,
            "item_count": sum(self.lines.values()), "subtotal": sum(i["line_total"] for i in items),
            "eta_min": 31 if items else None, "warnings": [], "version": self.cart_version,
        }  # fmt: skip

    def _add_to_cart(self, a: dict[str, Any]) -> ToolResult:
        key = str(a["dish_id"])
        if self.lines and self.NAMES[next(iter(self.lines))][2] != self.NAMES[key][2]:
            if not a.get("replace_cart"):
                return ToolResult.failure("CART_RESTAURANT_MISMATCH", "another restaurant")
            self.lines = {}
        self.lines[key] = self.lines.get(key, 0) + int(a.get("qty") or 1)
        self.cart_version += 1
        return ToolResult.success(self._cart())

    def _update_cart_item(self, a: dict[str, Any]) -> ToolResult:
        key, qty = str(a["dish_id"]), int(a["qty"])
        if key not in self.lines:
            return ToolResult.failure("ITEM_NOT_IN_CART", "not there")
        self.lines = {k: (qty if k == key else n) for k, n in self.lines.items() if k != key or qty}
        self.cart_version += 1
        return ToolResult.success(self._cart())

    def _preview_order(self, a: dict[str, Any]) -> ToolResult:
        if not self.lines:
            return ToolResult.failure("CART_EMPTY", "Your cart is empty.")
        cart = self._cart()
        cid = f"CONF-{len(self.previews) + 1}-SECRET"
        self.previews[cid] = self.cart_version
        return ToolResult.success(
            {
                "confirmation_id": cid, "restaurant_id": cart["restaurant_id"], "restaurant_name": cart["restaurant_name"],
                "items": cart["items"], "total": cart["subtotal"], "eta_min": 31, "delivery_address": "Eval address",
                "warnings": [], "needs_high_value_confirmation": cart["subtotal"] > 2000,
                "expires_at": "2026-12-22T12:30:00+00:00", "next_step": "",
            }
        )  # fmt: skip

    def _dish(self, key: str) -> dict[str, Any]:
        name, price, _ = self.NAMES[key]
        return {"id": key, "name": name, "price": price, "rating": 4.5, "eta_min": 31, "veg_type": "veg"}

    def _get_menu(self, a: dict[str, Any]) -> ToolResult:
        place = str(a["restaurant_id"])
        card = {"id": place, "name": self.PLACES[place], "cuisine": "South Indian", "is_open": True}
        dishes = [self._dish(k) for k, (_, _, where) in self.NAMES.items() if where == place]
        return ToolResult.success({"restaurant": card, "dishes": dishes})

    def _search_restaurants(self, a: dict[str, Any]) -> ToolResult:
        """Every dish but the cart's own two, one restaurant each, within max_price."""
        hits = [
            {"id": place, "name": self.PLACES[place], "cuisine": "South Indian", "matching_dishes": [self._dish(k)]}
            for k, (name, price, place) in self.NAMES.items()
            if k in ("D2712", "D0900") and price <= a.get("max_price", price)
            and str(a.get("query", "")) in name.lower()
        ]  # fmt: skip
        return ToolResult.success({"total_matches": len(hits), "total_dishes": len(hits), "restaurants": hits, "hidden_count": 0})


def shop_rig(*steps: Any, lines: dict[str, int]) -> tuple[Rig, TwoDishShop]:
    rig = Rig()
    shop = TwoDishShop(rig.clock)
    shop.lines = dict(lines)
    rig.shop, rig.genie._tools, rig.llm = shop, shop, ScriptedLLM(*steps)
    rig.genie._llm = rig.llm
    return rig, shop


async def test_two_dishes_and_no_name_asks_which() -> None:
    rig, shop = shop_rig(lines={"D2710": 1, "D2711": 1})
    asked = await rig.say("make it 3")
    assert asked.llm_calls == [] and shop.lines == {"D2710": 1, "D2711": 1}
    assert "Which dish should I make 3?" in asked.text and "1. Pav Bhaji (Special), Rs 138" in asked.text
    assert "D2710" not in asked.text and asked.options == []
    assert [q.message for q in asked.quick] == ["Pav Bhaji (Special)", "Sweet Lassi"]
    done = await rig.say("Sweet Lassi")
    assert shop.lines == {"D2710": 1, "D2711": 3} and "3 x Sweet Lassi" in done.text and done.llm_calls == []


async def test_a_yes_to_which_dish_places_nothing() -> None:
    rig, shop = shop_rig(say("Which one?"), lines={"D2710": 1, "D2711": 1})
    await rig.say("make it 3")
    await rig.say("yes")
    assert shop.orders == [] and shop.lines == {"D2710": 1, "D2711": 1}


# ---- "Something else" then another dish ----------------------------------------------------------

@pytest.mark.parametrize("pick", ["option 1", "1", "Masala Dosa", "masala dosa le lo"])
async def test_the_pick_after_something_else_replaces_the_dish(pick: str) -> None:
    rig, shop = shop_rig(lines={"D2710": 2})
    listed = await rig.say("Show me something else")
    assert shop.lines == {"D2710": 2} and [o.dish_id for o in listed.options] == ["D2712", "D0900", "D2711"]
    assert listed.llm_calls == []
    result = await rig.say(pick)
    assert result.llm_calls == [] and shop.lines == {"D2712": 2}  # same quantity, not next to it
    assert "I replaced Pav Bhaji (Special) with Masala Dosa." in result.text and "2 x Masala Dosa" in result.text
    assert rig.state.swap is None and rig.state.pending_preview is not None and shop.orders == []


async def test_a_dish_from_another_restaurant_replaces_the_only_dish() -> None:
    rig, shop = shop_rig(lines={"D2710": 1})
    await rig.say("Kuch aur dikhao")
    result = await rig.say("option 2")
    assert shop.lines == {"D0900": 1} and "ki jagah ab Veg Thali" in result.text
    assert [a for a in shop.args_of("update_cart_item")] == []  # replace_cart had already taken it out


async def test_the_model_adding_a_picked_dish_still_replaces() -> None:
    rig, shop = shop_rig(call(("add_to_cart", {"dish_id": "D2712"})), call(("preview_order", {})), say("Done."), lines={"D2710": 1})
    await rig.say("Show me something else")
    await rig.say("the dosa sounds nice, I will have that")
    assert shop.lines == {"D2712": 1}


async def test_also_add_keeps_both() -> None:
    rig, shop = shop_rig(call(("add_to_cart", {"dish_id": "D2712"})), call(("preview_order", {})), say("Added."), lines={"D2710": 1})
    await rig.say("Show me something else")
    await rig.say("also add the masala dosa")
    assert shop.lines == {"D2710": 1, "D2712": 1} and rig.state.swap is None


async def test_several_dishes_ask_which_to_replace() -> None:
    rig, shop = shop_rig(lines={"D2710": 1, "D2711": 2})
    await rig.say("Show me something else")
    asked = await rig.say("option 1")
    assert shop.lines == {"D2710": 1, "D2711": 2} and "Which dish should Masala Dosa replace?" in asked.text
    await rig.say("2")
    assert shop.lines == {"D2710": 1, "D2712": 2}


async def test_the_model_cannot_add_next_to_several_dishes_either() -> None:
    add = call(("add_to_cart", {"dish_id": "D2712"}))
    rig, shop = shop_rig(add, call(("preview_order", {})), say("Shall I?"), lines={"D2710": 1, "D2711": 1})
    await rig.say("Show me something else")
    asked = await rig.say("I will have the dosa, that sounds nice")
    assert shop.lines == {"D2710": 1, "D2711": 1} and "preview_order" not in shop.names()
    assert asked.text.endswith("2. Sweet Lassi, Rs 60") and rig.state.pending_preview is None
    assert_history_is_valid(rig.state.messages)


async def test_several_dishes_and_another_restaurant_needs_a_yes_to_replace_all() -> None:
    rig, shop = shop_rig(lines={"D2710": 1, "D2711": 1})
    await rig.say("Show me something else")
    asked = await rig.say("option 2")
    assert "Food Court 200" in asked.text and "Replace your whole cart" in asked.text and asked.quick == []
    assert shop.lines == {"D2710": 1, "D2711": 1}
    done = await rig.say("yes")
    assert shop.lines == {"D0900": 1} and shop.orders == [] and "Order preview" in done.text


async def test_no_keeps_the_cart() -> None:
    rig, shop = shop_rig(lines={"D2710": 1})
    await rig.say("Show me something else")
    result = await rig.say("no")
    assert shop.lines == {"D2710": 1} and rig.state.swap is None and result.llm_calls == []


# ---- "that is not allowed", in the chat (the check itself: test_agent_refusals.py) ---------------


async def test_the_reply_is_rewritten_once() -> None:
    rig = await ordered()
    rig.script(say("Itni quantity allowed nahi hai."), say("Kaunsi dish chahiye?"))
    result = await rig.say("bahut saara bhej do yaar")
    assert result.text == "Kaunsi dish chahiye?"
    assert "no tool returned that error" in rig.llm.calls[-1]["messages"][-1]["content"]


async def test_and_then_cut_with_the_truth_in_its_place() -> None:
    rig = await ordered()
    rig.script(say("Itni quantity allowed nahi hai."), say("Maximum quantity limit hai. Aur kuch chahiye?"))
    result = await rig.say("bahut saara bhej do yaar")
    assert result.text == f"{render.say('cart_unchanged', 'hinglish')}\nAur kuch chahiye?"
