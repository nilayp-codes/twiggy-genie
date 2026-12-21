import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.errors import DomainError, ErrorCode
from app.models import Cart, CartItem, Dish, Restaurant
from app.services.cart import (
    add_to_cart,
    clear_cart,
    compute_cart_hash,
    load_state,
    state_hash,
    update_cart_item,
    view_cart,
)
from tests.shop import D1, R1, R2, T0, closed_restaurant, find_dish, new_user


def refused(code: ErrorCode, fn: object, *args: object, **kwargs: object) -> DomainError:
    assert callable(fn)
    with pytest.raises(DomainError) as exc:
        fn(*args, **kwargs)
    assert exc.value.code == code
    return exc.value


def test_a_new_cart_is_empty(shop: Session) -> None:
    view = view_cart(shop, new_user(shop))
    assert view.items == [] and view.subtotal == 0 and view.eta_min is None and view.version == 0
    assert view.restaurant_id is None


def test_add_to_cart_shows_name_price_qty_line_total_subtotal_and_eta(shop: Session) -> None:
    user = new_user(shop)
    view = add_to_cart(shop, user, D1, qty=2, now=T0)
    item = view.items[0]
    assert (item.dish_id, item.name, item.price, item.qty, item.line_total) == (D1, "Mysore Masala Dosa", 343, 2, 686)
    assert view.subtotal == 686 and view.item_count == 2
    assert (view.restaurant_id, view.restaurant_name) == (R1, "Chaat Hub 1")
    dish = shop.get(Dish, D1)
    assert dish is not None and view.eta_min is not None and view.eta_min >= dish.prep_minutes + 5
    assert view.version == 1


def test_adding_the_same_dish_again_increases_qty_and_bumps_version(shop: Session) -> None:
    user = new_user(shop)
    add_to_cart(shop, user, D1, qty=1, now=T0)
    view = add_to_cart(shop, user, D1, qty=2, now=T0)
    assert [(i.dish_id, i.qty) for i in view.items] == [(D1, 3)]
    assert view.version == 2


@pytest.mark.parametrize("qty", [0, -1, 51, 100])
def test_quantity_outside_1_to_50_is_refused_and_changes_nothing(shop: Session, qty: int) -> None:
    user = new_user(shop)
    err = refused(ErrorCode.INVALID_QUANTITY, add_to_cart, shop, user, D1, qty=qty, now=T0)
    assert err.details["min"] == 1 and err.details["max"] == 50
    assert view_cart(shop, user).items == []


def test_the_cap_of_50_applies_to_the_running_quantity(shop: Session) -> None:
    user = new_user(shop)
    add_to_cart(shop, user, D1, qty=50, now=T0)
    refused(ErrorCode.INVALID_QUANTITY, add_to_cart, shop, user, D1, qty=1, now=T0)
    assert view_cart(shop, user).items[0].qty == 50


def test_one_restaurant_per_cart_then_replace_cart(shop: Session) -> None:
    user = new_user(shop)
    other = find_dish(shop, R2)
    add_to_cart(shop, user, D1, now=T0)
    err = refused(ErrorCode.CART_RESTAURANT_MISMATCH, add_to_cart, shop, user, other.id, now=T0)
    assert err.details["current_restaurant"] == "Chaat Hub 1"
    unchanged = view_cart(shop, user)
    assert [i.dish_id for i in unchanged.items] == [D1] and unchanged.version == 1

    replaced = add_to_cart(shop, user, other.id, replace_cart=True, now=T0)
    assert [i.dish_id for i in replaced.items] == [other.id]
    assert replaced.restaurant_id == R2 and replaced.version == 2


def test_replace_cart_does_not_wipe_a_cart_from_the_same_restaurant(shop: Session) -> None:
    user = new_user(shop)
    other_dish = next(d for d in shop.scalars(select(Dish).where(Dish.restaurant_id == R1)) if d.id != D1)
    add_to_cart(shop, user, D1, now=T0)
    view = add_to_cart(shop, user, other_dish.id, replace_cart=True, now=T0)
    assert {i.dish_id for i in view.items} == {D1, other_dish.id}


def test_update_cart_item_sets_qty_and_zero_removes(shop: Session) -> None:
    user = new_user(shop)
    other_dish = next(d for d in shop.scalars(select(Dish).where(Dish.restaurant_id == R1)) if d.id != D1)
    add_to_cart(shop, user, D1, now=T0)
    add_to_cart(shop, user, other_dish.id, now=T0)
    assert [i.qty for i in update_cart_item(shop, user, D1, 5, now=T0).items][0] == 5
    removed = update_cart_item(shop, user, D1, 0, now=T0)
    assert [i.dish_id for i in removed.items] == [other_dish.id]
    assert removed.version == 4


def test_removing_the_last_item_frees_the_cart_for_any_restaurant(shop: Session) -> None:
    user = new_user(shop)
    other = find_dish(shop, R2)
    add_to_cart(shop, user, D1, now=T0)
    emptied = update_cart_item(shop, user, D1, 0, now=T0)
    assert emptied.items == [] and emptied.restaurant_id is None
    assert add_to_cart(shop, user, other.id, now=T0).restaurant_id == R2  # no replace_cart needed


def test_update_cart_item_errors(shop: Session) -> None:
    user = new_user(shop)
    refused(ErrorCode.ITEM_NOT_IN_CART, update_cart_item, shop, user, D1, 2, now=T0)
    add_to_cart(shop, user, D1, now=T0)
    refused(ErrorCode.INVALID_QUANTITY, update_cart_item, shop, user, D1, 51, now=T0)
    refused(ErrorCode.INVALID_QUANTITY, update_cart_item, shop, user, D1, -1, now=T0)
    refused(ErrorCode.ITEM_NOT_IN_CART, update_cart_item, shop, user, "D0002", 1, now=T0)


def test_clear_cart_empties_it_and_bumps_the_version(shop: Session) -> None:
    user = new_user(shop)
    add_to_cart(shop, user, D1, now=T0)
    view = clear_cart(shop, user, now=T0)
    assert view.items == [] and view.restaurant_id is None and view.version == 2
    assert clear_cart(shop, new_user(shop)).items == []  # clearing a cart that never existed is fine


# ------------------------------------------------------------ guardrail refusals


def test_allergen_refusal(shop: Session) -> None:
    user = new_user(shop, allergens=["peanut"])
    peanut_dish = find_dish(shop, R1, allergen="peanut")
    err = refused(ErrorCode.ALLERGEN_CONFLICT, add_to_cart, shop, user, peanut_dish.id, now=T0)
    assert err.details["allergens"] == ["peanut"]
    assert view_cart(shop, user).items == []


def test_diet_refusal(shop: Session) -> None:
    user = new_user(shop, diet="veg")
    nonveg = find_dish(shop, R1, veg_type="nonveg")
    err = refused(ErrorCode.DIET_CONFLICT, add_to_cart, shop, user, nonveg.id, now=T0)
    assert err.details["diet"] == "veg"


def test_closed_restaurant_refusal(shop: Session) -> None:
    closed = closed_restaurant(shop)  # R013
    user = new_user(shop, city=closed.city)
    dish = find_dish(shop, closed.id)
    refused(ErrorCode.RESTAURANT_CLOSED, add_to_cart, shop, user, dish.id, now=T0)
    assert view_cart(shop, user).items == []


def test_closed_is_reported_before_allergen(shop: Session) -> None:
    closed = closed_restaurant(shop)
    dish = find_dish(shop, closed.id, allergen="dairy")
    user = new_user(shop, city=closed.city, allergens=["dairy"])
    refused(ErrorCode.RESTAURANT_CLOSED, add_to_cart, shop, user, dish.id, now=T0)


def test_dish_from_another_city_or_unknown_is_dish_not_found(shop: Session) -> None:
    pune_restaurant = shop.scalars(select(Restaurant).where(Restaurant.city == "Pune", Restaurant.is_open)).first()
    assert pune_restaurant is not None
    pune_dish = find_dish(shop, pune_restaurant.id)
    user = new_user(shop, city="Bengaluru")
    refused(ErrorCode.DISH_NOT_FOUND, add_to_cart, shop, user, pune_dish.id, now=T0)
    refused(ErrorCode.DISH_NOT_FOUND, add_to_cart, shop, user, "D9999", now=T0)
    assert shop.scalar(select(func.count()).select_from(Cart).where(Cart.user_id == user.id)) == 0


def test_a_refused_add_does_not_touch_the_cart(shop: Session) -> None:
    user = new_user(shop, diet="veg")
    add_to_cart(shop, user, D1, now=T0)
    nonveg = find_dish(shop, R1, veg_type="nonveg")
    refused(ErrorCode.DIET_CONFLICT, add_to_cart, shop, user, nonveg.id, now=T0)
    assert view_cart(shop, user).version == 1


def test_over_budget_is_a_warning_not_a_block(shop: Session) -> None:
    user = new_user(shop, budget=100)
    view = add_to_cart(shop, user, D1, now=T0)
    assert view.warnings and "343" in view.warnings[0] and "100" in view.warnings[0]
    assert view_cart(shop, user).items  # the dish is in the cart despite the warning


# ------------------------------------------------------------ cart hash


def test_cart_hash_ignores_order_but_not_content() -> None:
    a = compute_cart_hash("R001", [("D0001", 1), ("D0002", 2)])
    assert a == compute_cart_hash("R001", [("D0002", 2), ("D0001", 1)])
    assert a != compute_cart_hash("R001", [("D0001", 1), ("D0002", 3)])
    assert a != compute_cart_hash("R002", [("D0001", 1), ("D0002", 2)])
    assert len(a) == 64


def test_state_hash_follows_the_real_cart(shop: Session) -> None:
    user = new_user(shop)
    add_to_cart(shop, user, D1, now=T0)
    h1 = state_hash(load_state(shop, user))
    add_to_cart(shop, user, D1, now=T0)
    assert state_hash(load_state(shop, user)) != h1
    update_cart_item(shop, user, D1, 1, now=T0)
    assert state_hash(load_state(shop, user)) == h1


# ------------------------------------------------------------ ownership


def test_users_cannot_see_or_touch_each_others_carts(shop: Session) -> None:
    alice, bob = new_user(shop), new_user(shop)
    add_to_cart(shop, alice, D1, qty=3, now=T0)
    assert view_cart(shop, bob).items == []
    refused(ErrorCode.ITEM_NOT_IN_CART, update_cart_item, shop, bob, D1, 1, now=T0)
    clear_cart(shop, bob, now=T0)
    assert view_cart(shop, alice).items[0].qty == 3
    add_to_cart(shop, bob, D1, now=T0)
    assert view_cart(shop, alice).items[0].qty == 3  # Bob's add did not land in Alice's cart
    carts = shop.scalars(select(Cart).where(Cart.user_id.in_([alice.id, bob.id]))).all()
    assert len(carts) == 2
    assert shop.scalar(select(func.count()).select_from(CartItem).where(CartItem.cart_id == carts[0].id)) == 1
