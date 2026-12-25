"""What "Something else" offers (D-43): dishes like the one in the cart, within the user's limits."""

import json
from pathlib import Path
from typing import Any

import pytest

from app.agent import similar
from tests.agent_fakes import say
from tests.test_agent_edits import shop_rig

pytestmark = pytest.mark.anyio

DATA = Path(__file__).parents[1] / "seed_data"


def test_every_dish_name_in_the_dataset_has_a_kind() -> None:
    dishes = json.loads((DATA / "dishes.json").read_text(encoding="utf-8"))
    rows: list[dict[str, Any]] = dishes if isinstance(dishes, list) else dishes["dishes"]
    assert [d["name"] for d in rows if not similar.kinds_of(d["name"])] == []


def dish(dish_id: str, name: str, price: int, cuisine: str = "South Indian", place: str = "R1", **kw: Any) -> similar.Candidate:
    fields = {"eta_min": 30, "veg_type": "veg", "rating": 4.0, **kw}
    return similar.Candidate(dish_id=dish_id, name=name, price=price, cuisine=cuisine, restaurant_id=place, **fields)


def wanted(**kw: Any) -> similar.Wanted:
    fields: dict[str, Any] = {
        "names": ["Masala Dosa"], "prices": [120], "veg": True, "cuisine": "South Indian",
        "restaurant_id": "R1", "skip": frozenset({"D1"}), **kw,
    }  # fmt: skip
    return similar.Wanted(**fields)


POOL = [
    dish("D1", "Masala Dosa", 120),
    dish("D2", "Masala Dosa", 110, place="R2"),
    dish("D3", "Mysore Masala Dosa", 190),
    dish("D4", "Idli Sambar", 115),
    dish("D5", "Rava Upma", 135),
    dish("D6", "Gulab Jamun", 120),
    dish("D7", "Veg Thali", 122, cuisine="North Indian"),
]


def test_the_same_kind_and_cuisine_come_first_by_closest_price() -> None:
    assert similar.alike(POOL, wanted()) == ["D4", "D5", "D3"]  # 5, 15 and 70 rupees away


def test_the_same_name_elsewhere_and_sweets_are_never_offered() -> None:
    offered = similar.alike(POOL, wanted()) + similar.anything(POOL, wanted())
    assert not {"D1", "D2", "D6"} & set(offered)


def test_the_limits_the_user_gave_hold() -> None:
    assert similar.alike(POOL, wanted(max_price=130)) == ["D4"]
    slow = [dish("D4", "Idli Sambar", 115, eta_min=50), dish("D5", "Rava Upma", 135, eta_min=None)]
    assert similar.alike(slow, wanted(max_eta_min=40)) == []


def test_a_veg_dish_is_not_swapped_for_chicken_first() -> None:
    pool = [dish("D8", "Egg Fried Rice", 120, veg_type="egg"), dish("D9", "Lemon Rice", 160)]
    assert similar.alike(pool, wanted(names=["Jeera Rice"])) == ["D9", "D8"]


def test_with_two_dishes_the_carts_restaurant_comes_first() -> None:
    pool = [dish("D4", "Idli Sambar", 120, place="R2"), dish("D5", "Rava Upma", 200)]
    assert similar.alike(pool, wanted(names=["Masala Dosa", "Medu Vada"], prices=[120, 80])) == ["D5", "D4"]


def test_a_dosa_from_a_dessert_shop_is_still_like_south_indian_food() -> None:
    w = wanted(cuisine="Desserts")
    assert similar.cuisines(w) == ["South Indian"]
    assert similar.alike([dish("D4", "Idli Sambar", 115)], w) == ["D4"]


def test_nothing_alike_leaves_anything_that_fits() -> None:
    pool = [dish("D7", "Veg Thali", 200, cuisine="North Indian")]
    assert similar.alike(pool, wanted()) == [] and similar.anything(pool, wanted()) == ["D7"]


@pytest.mark.parametrize(
    "limit, lines, cap",
    [(None, {"a": 2}, None), (300, {"a": 2}, 150), (500, {"a": 1, "b": 1}, 300), (100, {"a": 1, "b": 1}, -100)],
)
def test_the_price_cap_keeps_the_whole_cart_within_the_limit(limit: int | None, lines: dict[str, int], cap: int | None) -> None:
    assert similar.price_cap(limit, lines, {"a": 100, "b": 200}) == cap


def test_the_search_words_are_the_dish_types() -> None:
    assert similar.search_words(["Masala Dosa", "Veg Biryani (Large)", "Lemon Rice"]) == ["dosa", "biryani"]


# ---- in the chat ----------------------------------------------------------------------------------


async def test_something_else_asks_no_model_and_searches_the_cuisine_and_the_dish_type() -> None:
    rig, shop = shop_rig(lines={"D2710": 1})
    result = await rig.say("Show me something else")
    assert result.llm_calls == [] and result.ended_by == "gate"
    assert [n for n in shop.names() if n != "view_cart"][-4:] == ["get_menu", *["search_restaurants"] * 3]
    searches = shop.args_of("search_restaurants")  # the restaurant's cuisine, the dish's home, the dish type
    assert searches == [{"cuisine": "South Indian", "limit": 50}, {"cuisine": "Street Food", "limit": 50}, {"query": "bhaji", "limit": 50}]
    assert result.text.startswith("Close to Pav Bhaji (Special):") and result.text.endswith("Pick one and I will swap it in.")
    assert "D2712" not in result.text and [o.number for o in result.options] == [1, 2, 3]
    assert shop.lines == {"D2710": 1}


async def test_the_older_preview_cannot_be_placed_by_a_yes_under_the_new_list() -> None:
    rig, shop = shop_rig(say("Which one?"), lines={"D2710": 1})
    await rig.say("See updated order")
    assert rig.state.pending_preview is not None
    await rig.say("Show me something else")
    assert rig.state.pending_preview is None
    await rig.say("yes")
    assert shop.orders == [] and shop.lines == {"D2710": 1}


async def test_the_chats_budget_limits_what_is_offered() -> None:
    rig, shop = shop_rig(lines={"D2710": 1})
    rig.state.limits.max_price = 150
    rig.state.cart_items = 1
    result = await rig.say("Show me something else")
    assert [o.dish_id for o in result.options] == ["D2712", "D2711"]  # the thali costs 200
    assert all(a["max_price"] == 150 for a in shop.args_of("search_restaurants"))
    assert rig.state.limits.max_price == 150


async def test_when_nothing_fits_the_user_is_told_and_the_cart_stays() -> None:
    rig, shop = shop_rig(lines={"D2710": 1})
    rig.state.limits.max_price = 10
    rig.state.cart_items = 1
    result = await rig.say("Show me something else")
    assert result.text == "I found no other dish that fits. Your cart is as it was."
    assert result.options == [] and rig.state.swap is None and shop.lines == {"D2710": 1}
