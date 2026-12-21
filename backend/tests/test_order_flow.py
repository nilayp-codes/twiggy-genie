"""preview_order -> place_order: the confirmation flow (TRD §8) and its guardrails."""

from datetime import timedelta

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

import app.services.orders as orders_module
from app.config import get_settings
from app.errors import DomainError, ErrorCode
from app.models import Confirmation, Dish, Order, Restaurant, User
from app.schemas import PreviewResult
from app.services.cart import add_to_cart, update_cart_item, view_cart
from app.services.confirmation import preview_order
from app.services.orders import place_order
from tests.shop import D1, R1, R2, T0, find_dish, new_user


def code_of(fn: object, *args: object, **kwargs: object) -> ErrorCode:
    assert callable(fn)
    with pytest.raises(DomainError) as exc:
        fn(*args, **kwargs)
    return exc.value.code


def order_count(db: Session, user_id: str) -> int:
    return db.scalar(select(func.count()).select_from(Order).where(Order.user_id == user_id)) or 0


def ready(db: Session, budget: int = 5000) -> tuple[User, PreviewResult]:
    """A user with D1 in the cart and a fresh preview."""
    user = new_user(db, budget=budget)
    add_to_cart(db, user, D1, now=T0)
    return user, preview_order(db, user, now=T0)


# ------------------------------------------------------------ happy path


def test_preview_then_place_creates_an_order_and_empties_the_cart(shop: Session) -> None:
    user = new_user(shop)
    add_to_cart(shop, user, D1, qty=2, now=T0)
    preview = preview_order(shop, user, now=T0)

    assert len(preview.confirmation_id) >= 22
    assert preview.total == 686 and preview.restaurant_id == R1 and preview.restaurant_name == "Chaat Hub 1"
    assert [(i.dish_id, i.qty, i.line_total) for i in preview.items] == [(D1, 2, 686)]
    assert preview.delivery_address == user.address_text  # from the profile only (D-7)
    assert preview.eta_min > 5
    assert preview.expires_at == T0 + timedelta(minutes=10)
    assert preview.needs_high_value_confirmation is False
    assert "place_order" in preview.next_step and "yes" in preview.next_step

    order = place_order(shop, user, preview.confirmation_id, now=T0 + timedelta(minutes=1))
    assert order.status == "PLACED"
    assert order.total == 686 and order.delivery_address == user.address_text
    assert order.eta_min == preview.eta_min
    assert [(i.dish_id, i.qty) for i in order.items] == [(D1, 2)]
    assert order_count(shop, user.id) == 1

    after = view_cart(shop, user)
    assert after.items == [] and after.restaurant_id is None and after.version == 2  # 1 for the add, 1 for the order emptying it
    used = shop.get(Confirmation, preview.confirmation_id)
    assert used is not None and used.used_at is not None


def test_preview_of_an_empty_cart_is_refused(shop: Session) -> None:
    assert code_of(preview_order, shop, new_user(shop), now=T0) == ErrorCode.CART_EMPTY


def test_a_preview_changes_nothing_in_the_cart(shop: Session) -> None:
    user, _ = ready(shop)
    assert view_cart(shop, user).version == 1


def test_each_preview_gets_its_own_unguessable_id(shop: Session) -> None:
    user, first = ready(shop)
    second = preview_order(shop, user, now=T0)
    assert first.confirmation_id != second.confirmation_id


# ------------------------------------------------------------ every failure code


@pytest.mark.parametrize("empty", ["", "   "])
def test_empty_confirmation_id_is_confirmation_required(shop: Session, empty: str) -> None:
    user, _ = ready(shop)
    assert code_of(place_order, shop, user, empty, now=T0) == ErrorCode.CONFIRMATION_REQUIRED


def test_unknown_confirmation_id_is_invalid(shop: Session) -> None:
    user, _ = ready(shop)
    assert code_of(place_order, shop, user, "not-a-real-id", now=T0) == ErrorCode.CONFIRMATION_INVALID


def test_another_users_confirmation_id_is_invalid_and_stays_usable_for_its_owner(shop: Session) -> None:
    alice, preview = ready(shop)
    bob = new_user(shop)
    add_to_cart(shop, bob, D1, now=T0)  # Bob even has the identical cart
    assert code_of(place_order, shop, bob, preview.confirmation_id, now=T0) == ErrorCode.CONFIRMATION_INVALID
    assert order_count(shop, bob.id) == 0
    assert place_order(shop, alice, preview.confirmation_id, now=T0).status == "PLACED"


def test_expired_confirmation(shop: Session) -> None:
    user, preview = ready(shop)
    just_before = T0 + timedelta(minutes=10) - timedelta(seconds=1)
    just_at = T0 + timedelta(minutes=10)
    assert code_of(place_order, shop, user, preview.confirmation_id, now=just_at) == ErrorCode.CONFIRMATION_EXPIRED
    assert order_count(shop, user.id) == 0
    # a new preview works, and the last second before expiry is still fine
    again = preview_order(shop, user, now=T0)
    assert place_order(shop, user, again.confirmation_id, now=just_before).status == "PLACED"


def test_reusing_a_used_confirmation(shop: Session) -> None:
    user, preview = ready(shop)
    place_order(shop, user, preview.confirmation_id, now=T0)
    assert code_of(place_order, shop, user, preview.confirmation_id, now=T0) == ErrorCode.CONFIRMATION_USED
    # even after it would have expired, and even with the same items back in the cart
    add_to_cart(shop, user, D1, now=T0)
    later = T0 + timedelta(minutes=30)
    assert code_of(place_order, shop, user, preview.confirmation_id, now=later) == ErrorCode.CONFIRMATION_USED
    assert order_count(shop, user.id) == 1


@pytest.mark.parametrize("change", ["add_other_dish", "more_qty", "remove_item", "replace_restaurant"])
def test_cart_changed_after_preview(shop: Session, change: str) -> None:
    user = new_user(shop)
    other_in_r1 = next(d for d in shop.scalars(select(Dish).where(Dish.restaurant_id == R1)) if d.id != D1)
    add_to_cart(shop, user, D1, qty=2, now=T0)
    preview = preview_order(shop, user, now=T0)
    if change == "add_other_dish":
        add_to_cart(shop, user, other_in_r1.id, now=T0)
    elif change == "more_qty":
        update_cart_item(shop, user, D1, 3, now=T0)
    elif change == "remove_item":
        update_cart_item(shop, user, D1, 0, now=T0)
    else:
        add_to_cart(shop, user, find_dish(shop, R2).id, replace_cart=True, now=T0)
    assert code_of(place_order, shop, user, preview.confirmation_id, now=T0) == ErrorCode.CART_CHANGED
    assert order_count(shop, user.id) == 0


def test_restoring_the_cart_makes_the_old_preview_valid_again(shop: Session) -> None:
    user, preview = ready(shop)
    update_cart_item(shop, user, D1, 2, now=T0)
    update_cart_item(shop, user, D1, 1, now=T0)
    assert place_order(shop, user, preview.confirmation_id, now=T0).status == "PLACED"


def test_a_failed_place_order_does_not_use_up_the_confirmation(shop: Session) -> None:
    user, preview = ready(shop)
    update_cart_item(shop, user, D1, 4, now=T0)
    assert code_of(place_order, shop, user, preview.confirmation_id, now=T0) == ErrorCode.CART_CHANGED
    row = shop.get(Confirmation, preview.confirmation_id)
    assert row is not None and row.used_at is None


# ------------------------------------------------------------ guardrails run again


def test_profile_change_between_add_and_preview_is_caught(shop: Session) -> None:
    user = new_user(shop)
    dish = find_dish(shop, R1, allergen="peanut")
    add_to_cart(shop, user, dish.id, now=T0)
    user.allergens = ["peanut"]  # the profile changed after the item was added
    assert code_of(preview_order, shop, user, now=T0) == ErrorCode.ALLERGEN_CONFLICT


def test_profile_change_between_preview_and_place_is_caught(shop: Session) -> None:
    user, preview = ready(shop)
    user.diet = "jain"  # D1 is not jain_friendly
    assert code_of(place_order, shop, user, preview.confirmation_id, now=T0) == ErrorCode.DIET_CONFLICT
    user.diet = "nonveg"
    user.allergens = []
    assert order_count(shop, user.id) == 0


def test_restaurant_closing_between_preview_and_place(shop: Session) -> None:
    user = new_user(shop)
    dish = find_dish(shop, "R037")  # Bengaluru, Street Food
    add_to_cart(shop, user, dish.id, now=T0)
    preview = preview_order(shop, user, now=T0)
    restaurant = shop.get(Restaurant, "R037")
    assert restaurant is not None
    restaurant.is_open = False
    shop.commit()
    try:
        assert code_of(preview_order, shop, user, now=T0) == ErrorCode.RESTAURANT_CLOSED
        assert code_of(place_order, shop, user, preview.confirmation_id, now=T0) == ErrorCode.RESTAURANT_CLOSED
        assert order_count(shop, user.id) == 0
    finally:
        restaurant.is_open = True  # the seeded database is shared: put it back
        shop.commit()


# ------------------------------------------------------------ high value and budget


def test_high_value_needs_the_second_confirmation(shop: Session) -> None:
    user = new_user(shop)
    dish = find_dish(shop, R1, min_price=200, max_price=300, no_allergens=True)
    add_to_cart(shop, user, dish.id, qty=10, now=T0)
    preview = preview_order(shop, user, now=T0)
    assert preview.total == dish.price * 10 > 2000
    assert preview.needs_high_value_confirmation is True
    assert "confirm_high_value=true" in preview.next_step

    err = code_of(place_order, shop, user, preview.confirmation_id, confirm_high_value=False, now=T0)
    assert err == ErrorCode.HIGH_VALUE_NOT_CONFIRMED
    assert code_of(place_order, shop, user, preview.confirmation_id, now=T0) == ErrorCode.HIGH_VALUE_NOT_CONFIRMED
    assert order_count(shop, user.id) == 0
    order = place_order(shop, user, preview.confirmation_id, confirm_high_value=True, now=T0)
    assert order.status == "PLACED" and order.total == preview.total  # same id still worked: it was not burned


def test_high_value_flag_must_be_exactly_true(shop: Session) -> None:
    user = new_user(shop)
    dish = find_dish(shop, R1, min_price=200, max_price=300, no_allergens=True)
    add_to_cart(shop, user, dish.id, qty=10, now=T0)
    preview = preview_order(shop, user, now=T0)
    for truthy in ("true", 1, "yes"):
        err = code_of(place_order, shop, user, preview.confirmation_id, confirm_high_value=truthy, now=T0)
        assert err == ErrorCode.HIGH_VALUE_NOT_CONFIRMED


def test_threshold_is_total_above_2000_not_at_2000(shop: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    user, _ = ready(shop)  # total 343
    monkeypatch.setattr(get_settings(), "high_value_threshold", 343)
    assert preview_order(shop, user, now=T0).needs_high_value_confirmation is False
    monkeypatch.setattr(get_settings(), "high_value_threshold", 342)
    assert preview_order(shop, user, now=T0).needs_high_value_confirmation is True


def test_normal_orders_ignore_confirm_high_value(shop: Session) -> None:
    user, preview = ready(shop)
    assert place_order(shop, user, preview.confirmation_id, confirm_high_value=True, now=T0).status == "PLACED"


def test_over_budget_is_a_warning_in_the_preview_and_does_not_block(shop: Session) -> None:
    user, preview = ready(shop, budget=100)
    assert preview.warnings and "343" in preview.warnings[0]
    assert place_order(shop, user, preview.confirmation_id, now=T0).status == "PLACED"
    within = ready(shop, budget=5000)[1]
    assert within.warnings == []


# ------------------------------------------------------------ concurrency


def test_two_place_orders_with_the_same_id_make_exactly_one_order(shop: Session) -> None:
    """Sequential here. On Postgres the same guarantee also holds for truly parallel calls:
    SELECT ... FOR UPDATE (in _lock_confirmation) makes the second call wait for the first to
    commit and then see used_at. SQLite ignores FOR UPDATE, so the tests below cover the rest."""
    user, preview = ready(shop)
    place_order(shop, user, preview.confirmation_id, now=T0)
    assert code_of(place_order, shop, user, preview.confirmation_id, now=T0) == ErrorCode.CONFIRMATION_USED
    assert order_count(shop, user.id) == 1


def test_the_unique_constraint_alone_refuses_a_second_order_for_one_confirmation(shop: Session) -> None:
    user, preview = ready(shop)
    first = place_order(shop, user, preview.confirmation_id, now=T0)
    original = shop.get(Order, first.order_id)
    assert original is not None
    shop.add(
        Order(
            user_id=original.user_id,
            restaurant_id=original.restaurant_id,
            items=original.items,
            total=original.total,
            eta_min=original.eta_min,
            prep_min=original.prep_min,
            travel_min=original.travel_min,
            delivery_address=original.delivery_address,
            placed_at=T0,
            confirmation_id=preview.confirmation_id,  # same confirmation again
        )
    )
    with pytest.raises(IntegrityError):
        shop.commit()
    shop.rollback()


def test_a_race_that_slips_past_every_check_is_stopped_by_the_constraint(
    shop: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Simulate two calls that both read 'unused': switch the used-check off and put the same
    cart back, so the second call reaches the INSERT. The UNIQUE constraint must stop it, and
    the caller must see CONFIRMATION_USED, not a crash."""
    user, preview = ready(shop)
    place_order(shop, user, preview.confirmation_id, now=T0)
    add_to_cart(shop, user, D1, now=T0)  # identical cart: the hash matches again
    monkeypatch.setattr(orders_module, "_check_usable", lambda *_: None)
    assert code_of(place_order, shop, user, preview.confirmation_id, now=T0) == ErrorCode.CONFIRMATION_USED
    assert order_count(shop, user.id) == 1
