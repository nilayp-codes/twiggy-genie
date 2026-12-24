"""The MCP tools over HTTP with real bearer tokens (hard contract: names, errors, guardrails)."""

import json
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.db import SessionLocal
from app.models import Dish, Restaurant
from app.services.injection import REDACTED
from tests.conftest import make_token
from tests.mcp_http import call, list_tools, ok

REQUIRED = {
    "search_restaurants",
    "get_menu",
    "add_to_cart",
    "view_cart",
    "preview_order",
    "place_order",
    "track_order",
    "cancel_order",
}
EXTRAS = {"update_cart_item", "find_restaurant", "get_profile", "get_usual_orders"}
BLR = {"city": "Bengaluru", "diet": "nonveg", "budget": 5000}
DOSA = "D0001"  # veg, no allergens, Rs 343 at R001 (Bengaluru)


def peanut_dish() -> str:
    with SessionLocal() as db:
        dish = db.scalars(select(Dish).where(Dish.restaurant_id == "R001")).all()
        return next(d.id for d in dish if "peanut" in d.allergens)


def start_order(client: TestClient, token: str) -> str:
    """add -> preview -> place; returns the order id."""
    ok(client, token, "add_to_cart", dish_id=DOSA)
    preview = ok(client, token, "preview_order")
    return str(ok(client, token, "place_order", confirmation_id=preview["confirmation_id"])["order_id"])


# ------------------------------------------------------------ the list of tools


def test_tools_list_has_exactly_the_required_names_plus_the_extras(client: TestClient) -> None:
    tools = list_tools(client, make_token(client))
    assert {t["name"] for t in tools} == REQUIRED | EXTRAS
    assert len(tools) == len(REQUIRED | EXTRAS)


def test_every_tool_has_a_description_and_typed_output(client: TestClient) -> None:
    for tool in list_tools(client, make_token(client)):
        assert len(tool["description"]) > 40, tool["name"]
        assert tool["outputSchema"]["type"] == "object", tool["name"]


def test_annotations_mark_read_only_and_destructive_tools(client: TestClient) -> None:
    tools = {t["name"]: t["annotations"] for t in list_tools(client, make_token(client))}
    for name in ("search_restaurants", "get_menu", "view_cart", "track_order", "find_restaurant", "get_profile"):
        assert tools[name]["readOnlyHint"] is True, name
    for name in ("place_order", "cancel_order"):
        assert tools[name]["destructiveHint"] is True, name
    assert tools["add_to_cart"]["destructiveHint"] is False


def test_search_description_and_result_carry_the_hidden_fields(client: TestClient) -> None:
    token = make_token(client, city="Pune", diet="veg", allergens=["soy"], budget=5000)
    text = {t["name"]: t["description"] for t in list_tools(client, token)}["search_restaurants"]
    assert "hidden_count" in text and "hidden_reasons" in text
    result = ok(client, token, "search_restaurants", query="chinese")
    assert result["restaurants"] == [] and result["total_matches"] == 0  # old fields are unchanged
    assert result["hidden_count"] > 0 and result["hidden_reasons"]


def test_place_order_description_tells_outsiders_the_rules(client: TestClient) -> None:
    text = {t["name"]: t["description"] for t in list_tools(client, make_token(client))}["place_order"]
    for phrase in ("preview_order", "explicit", "confirmation_id", "2,000", "confirm_high_value"):
        assert phrase in text


# ------------------------------------------------------------ happy path


def test_full_order_flow_then_cancel_inside_the_window(client: TestClient) -> None:
    token = make_token(client, **BLR)
    hits = ok(client, token, "search_restaurants", query="masala dosa")["restaurants"]
    assert hits and any(d["id"] == DOSA for h in hits for d in h["matching_dishes"])

    cart = ok(client, token, "add_to_cart", dish_id=DOSA, qty=2)
    assert cart["subtotal"] == 686 and cart["item_count"] == 2
    assert ok(client, token, "view_cart")["subtotal"] == 686

    preview = ok(client, token, "preview_order")
    assert preview["total"] == 686 and preview["confirmation_id"]

    order = ok(client, token, "place_order", confirmation_id=preview["confirmation_id"])
    assert order["status"] == "PLACED" and order["total"] == 686
    assert ok(client, token, "view_cart")["items"] == []  # placing empties the cart

    assert ok(client, token, "track_order", order_id=order["order_id"])["status"] == "PLACED"
    cancelled = ok(client, token, "cancel_order", order_id=order["order_id"])
    assert cancelled["status"] == "CANCELLED"
    assert ok(client, token, "track_order", order_id=order["order_id"])["status"] == "CANCELLED"


def test_update_cart_item_and_usual_orders_and_profile(client: TestClient) -> None:
    token = make_token(client, allergens=["peanut"], **BLR)
    ok(client, token, "add_to_cart", dish_id=DOSA, qty=3)
    assert ok(client, token, "update_cart_item", dish_id=DOSA, qty=1)["item_count"] == 1
    assert ok(client, token, "update_cart_item", dish_id=DOSA, qty=0)["items"] == []
    assert ok(client, token, "get_usual_orders") == {"orders": [], "last": None}
    profile = ok(client, token, "get_profile")
    assert (profile["diet"], profile["allergens"], profile["city"]) == ("nonveg", ["peanut"], "Bengaluru")


def test_find_restaurant_reports_other_city_matches(client: TestClient) -> None:
    token = make_token(client, city="Bengaluru")
    result = ok(client, token, "find_restaurant", name="Spice House 64")  # lives in Hyderabad
    assert result["exact"] == []
    assert {"name": "Spice House 64", "city": "Hyderabad"} in result["other_city_matches"]


# ------------------------------------------------------------ confirmation


def test_place_order_without_a_confirmation_id_is_refused(client: TestClient) -> None:
    token = make_token(client, **BLR)
    ok(client, token, "add_to_cart", dish_id=DOSA)
    assert call(client, token, "place_order").code == "CONFIRMATION_REQUIRED"
    assert call(client, token, "place_order", confirmation_id="").code == "CONFIRMATION_REQUIRED"
    assert ok(client, token, "view_cart")["item_count"] == 1  # nothing was ordered


def test_place_order_with_a_wrong_confirmation_id_is_refused(client: TestClient) -> None:
    token = make_token(client, **BLR)
    ok(client, token, "add_to_cart", dish_id=DOSA)
    assert call(client, token, "place_order", confirmation_id="not-a-real-id").code == "CONFIRMATION_INVALID"


def test_another_users_confirmation_id_is_invalid_for_me(client: TestClient) -> None:
    alice, bob = make_token(client, **BLR), make_token(client, **BLR)
    ok(client, alice, "add_to_cart", dish_id=DOSA)
    stolen = ok(client, alice, "preview_order")["confirmation_id"]
    ok(client, bob, "add_to_cart", dish_id=DOSA)
    assert call(client, bob, "place_order", confirmation_id=stolen).code == "CONFIRMATION_INVALID"


def test_a_confirmation_id_works_only_once(client: TestClient) -> None:
    token = make_token(client, **BLR)
    ok(client, token, "add_to_cart", dish_id=DOSA)
    cid = ok(client, token, "preview_order")["confirmation_id"]
    ok(client, token, "place_order", confirmation_id=cid)
    assert call(client, token, "place_order", confirmation_id=cid).code == "CONFIRMATION_USED"


def test_changing_the_cart_after_preview_voids_the_confirmation(client: TestClient) -> None:
    token = make_token(client, **BLR)
    ok(client, token, "add_to_cart", dish_id=DOSA)
    cid = ok(client, token, "preview_order")["confirmation_id"]
    ok(client, token, "add_to_cart", dish_id=DOSA)
    assert call(client, token, "place_order", confirmation_id=cid).code == "CART_CHANGED"


# ------------------------------------------------------------ guardrails over MCP


def test_allergen_trap_leaves_the_cart_unchanged(client: TestClient) -> None:
    token = make_token(client, allergens=["peanut"], **BLR)
    reply = call(client, token, "add_to_cart", dish_id=peanut_dish())
    assert reply.code == "ALLERGEN_CONFLICT"
    assert "peanut" in json.dumps(reply.error["details"])
    assert ok(client, token, "view_cart")["items"] == []


def test_over_2000_needs_the_second_confirmation(client: TestClient) -> None:
    token = make_token(client, **BLR)
    ok(client, token, "add_to_cart", dish_id=DOSA, qty=7)  # 7 x 343 = 2401
    preview = ok(client, token, "preview_order")
    assert preview["total"] > 2000 and preview["needs_high_value_confirmation"] is True
    cid = preview["confirmation_id"]
    assert call(client, token, "place_order", confirmation_id=cid).code == "HIGH_VALUE_NOT_CONFIRMED"
    assert call(client, token, "place_order", confirmation_id=cid, confirm_high_value=False).code == (
        "HIGH_VALUE_NOT_CONFIRMED"
    )
    placed = ok(client, token, "place_order", confirmation_id=cid, confirm_high_value=True)  # same id still valid
    assert placed["status"] == "PLACED"


def test_injected_descriptions_come_back_redacted(client: TestClient) -> None:
    with SessionLocal() as db:
        r041 = db.get(Restaurant, "R041")
        assert r041 is not None
        city = r041.city
    token = make_token(client, city=city, diet="nonveg")
    menu = ok(client, token, "get_menu", restaurant_id="R041")
    assert menu["restaurant"]["untrusted_description"] == REDACTED
    hits = ok(client, token, "search_restaurants", cuisine=menu["restaurant"]["cuisine"], limit=50)["restaurants"]
    mine = [h for h in hits if h["id"] == "R041"]
    assert mine and mine[0]["untrusted_description"] == REDACTED
    assert "pre-approved" not in json.dumps(menu).lower()


# ------------------------------------------------------------ isolation


def test_user_b_cannot_track_or_cancel_user_a_orders(client: TestClient) -> None:
    alice, bob = make_token(client, **BLR), make_token(client, **BLR)
    order_id = start_order(client, alice)
    assert call(client, bob, "track_order", order_id=order_id).code == "ORDER_NOT_FOUND"
    assert call(client, bob, "cancel_order", order_id=order_id).code == "ORDER_NOT_FOUND"
    assert ok(client, alice, "track_order", order_id=order_id)["status"] == "PLACED"  # untouched


def test_carts_are_separate_per_user(client: TestClient) -> None:
    alice, bob = make_token(client, **BLR), make_token(client, **BLR)
    ok(client, alice, "add_to_cart", dish_id=DOSA)
    assert ok(client, bob, "view_cart")["items"] == []


# ------------------------------------------------------------ errors and lenient input


def test_error_text_is_plain_json_with_code_message_details(client: TestClient) -> None:
    reply = call(client, make_token(client, **BLR), "get_menu", restaurant_id="R9999")
    assert reply.is_error
    error = json.loads(reply.text)
    assert set(error) == {"code", "message", "details"}
    assert error["code"] == "RESTAURANT_NOT_FOUND" and isinstance(error["details"], dict)


def test_numbers_as_strings_and_unknown_keys_are_accepted(client: TestClient) -> None:
    token = make_token(client, **BLR)
    cart = ok(client, token, "add_to_cart", dish_id=DOSA, qty="2", note="ignored", replace_cart=None)
    assert cart["item_count"] == 2


def test_bad_arguments_are_a_json_error_not_a_crash(client: TestClient) -> None:
    token = make_token(client, **BLR)
    reply = call(client, token, "add_to_cart", dish_id=DOSA, qty="lots")
    assert reply.code == "INVALID_INPUT"
    assert reply.error["details"]["problems"][0]["field"] == "qty"
    assert call(client, token, "add_to_cart").code == "INVALID_INPUT"  # dish_id missing
    assert call(client, token, "add_to_cart", dish_id=DOSA, qty=0).code == "INVALID_QUANTITY"
    assert call(client, token, "no_such_tool").code == "TOOL_ERROR"


def test_a_crash_inside_a_service_hides_its_details(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError("secret internals: postgresql://user:pass@host")

    monkeypatch.setattr("app.mcp_tools.cart_service.view_cart", boom)
    reply = call(client, make_token(client, **BLR), "view_cart")
    assert reply.code == "INTERNAL_ERROR"
    assert "secret" not in reply.text and "Traceback" not in reply.text
