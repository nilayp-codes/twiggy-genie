"""place_order, track_order, cancel_order and order history (TRD §6, §8).

place_order is the one door to creating an order. It needs a valid confirmation id
from preview_order, and runs in a single transaction.
"""

import math
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.clock import as_utc, utcnow
from app.config import get_settings
from app.errors import DomainError, ErrorCode
from app.models import Confirmation, Dish, Order, Restaurant, User
from app.schemas import CartItemView, OrderHistoryItem, OrderView
from app.services import cart as cart_service
from app.services import reorder
from app.services.simulator import CANCELLABLE, OrderStatus, SimResult, compute_status, delivers_at


def _fail(code: ErrorCode, message: str, **details: Any) -> DomainError:
    return DomainError(code, message, details)


def _lock_confirmation(db: Session, user: User, confirmation_id: str) -> Confirmation:
    # FOR UPDATE makes a second concurrent place_order wait here until the first commits, and
    # then see used_at. SQLite ignores it. The UNIQUE on orders.confirmation_id is the backstop.
    confirmation = db.scalar(
        select(Confirmation)
        .where(Confirmation.id == confirmation_id, Confirmation.user_id == user.id)  # ownership
        .with_for_update()
    )
    if confirmation is None:  # unknown, or somebody else's: the same answer
        raise _fail(ErrorCode.CONFIRMATION_INVALID, "Unknown confirmation id. Call preview_order first.")
    return confirmation


def _check_usable(confirmation: Confirmation, now: datetime) -> None:
    # USED before EXPIRED: an id that already placed an order should say so even after 10 minutes.
    if confirmation.used_at is not None:
        raise _fail(ErrorCode.CONFIRMATION_USED, "This confirmation was already used to place an order.")
    if as_utc(confirmation.expires_at) <= now:
        raise _fail(ErrorCode.CONFIRMATION_EXPIRED, "This confirmation expired. Call preview_order again.")


def _validate(
    user: User, confirmation: Confirmation, state: cart_service.CartState, confirm_high_value: bool
) -> None:
    if cart_service.state_hash(state) != confirmation.cart_hash:
        raise _fail(ErrorCode.CART_CHANGED, "The cart changed after the preview. Call preview_order again.")
    cart_service.ensure_orderable(user, state)  # allergen, diet, closed: again, at the last moment
    if confirmation.needs_high_value and confirm_high_value is not True:
        raise _fail(
            ErrorCode.HIGH_VALUE_NOT_CONFIRMED,
            f"This order is ₹{confirmation.total}. Ask the user to confirm the amount, "
            "then call place_order again with confirm_high_value=true.",
            total=confirmation.total,
        )


def _create_order(
    db: Session, user: User, confirmation: Confirmation, state: cart_service.CartState, now: datetime
) -> Order:
    assert state.restaurant is not None and state.cart is not None  # _validate made sure of it
    timing = cart_service.delivery_timing(user, state)
    assert timing is not None
    items = cart_service.item_views(state)
    order = Order(
        user_id=user.id,
        restaurant_id=state.restaurant.id,
        items=[i.model_dump() for i in items],
        total=sum(i.line_total for i in items),
        eta_min=timing.eta_min,
        prep_min=timing.prep_min,
        travel_min=timing.travel_min,
        delivery_address=user.address_text,  # only ever from the profile (D-7)
        placed_at=now,
        confirmation_id=confirmation.id,
    )
    confirmation.used_at = now
    cart_service.empty_cart(db, state.cart, now)
    db.add(order)
    return order


def place_order(
    db: Session, user: User, confirmation_id: str, confirm_high_value: bool = False, now: datetime | None = None
) -> OrderView:
    now = now or utcnow()
    if not confirmation_id or not confirmation_id.strip():
        raise _fail(ErrorCode.CONFIRMATION_REQUIRED, "place_order needs the confirmation_id from preview_order.")
    try:
        confirmation = _lock_confirmation(db, user, confirmation_id.strip())
        _check_usable(confirmation, now)
        state = cart_service.load_state(db, user)
        _validate(user, confirmation, state, confirm_high_value)
        order = _create_order(db, user, confirmation, state, now)
        db.commit()
    except DomainError:
        db.rollback()  # also releases the row lock
        raise
    except IntegrityError:
        # Two calls raced past every check: the UNIQUE constraint let only one order through.
        db.rollback()
        raise _fail(ErrorCode.CONFIRMATION_USED, "This confirmation was already used to place an order.") from None
    return _order_view(db, order, now)


# ------------------------------------------------------------ tracking


def _sim(order: Order, now: datetime) -> SimResult:
    return compute_status(
        as_utc(order.placed_at),
        as_utc(order.cancelled_at) if order.cancelled_at else None,
        order.prep_min,
        order.travel_min,
        now,
        get_settings().sim_speed,
    )


def _item_view(db: Session, item: dict[str, Any]) -> CartItemView:
    """An order keeps the items as they were sold. Orders from before veg_type was stored look it up."""
    view = CartItemView.model_validate(item)
    if view.veg_type is None and (dish := db.get(Dish, view.dish_id)) is not None:
        view.veg_type = dish.veg_type
    return view


def _order_view(db: Session, order: Order, now: datetime) -> OrderView:
    restaurant = db.get(Restaurant, order.restaurant_id)
    sim = _sim(order, now)
    return OrderView(
        order_id=order.id,
        status=sim.status.value,
        restaurant_id=order.restaurant_id,
        restaurant_name=restaurant.name if restaurant else "",
        items=[_item_view(db, i) for i in order.items],
        total=order.total,
        eta_min=order.eta_min,
        delivery_address=order.delivery_address,
        placed_at=as_utc(order.placed_at),
        cancelled_at=as_utc(order.cancelled_at) if order.cancelled_at else None,
        next_status_at=sim.next_change_at,
        minutes_left=_minutes_left(order, sim, now),
        sim_speed=get_settings().sim_speed,
    )


def _minutes_left(order: Order, sim: SimResult, now: datetime) -> int | None:
    """Whole minutes until delivery, rounded up, at the speed the simulator really runs."""
    if sim.status in (OrderStatus.DELIVERED, OrderStatus.CANCELLED):
        return None
    due = delivers_at(as_utc(order.placed_at), order.prep_min, order.travel_min, get_settings().sim_speed)
    return max(1, math.ceil((due - now).total_seconds() / 60))


def _owned_order(db: Session, user: User, order_id: str) -> Order:
    order = db.scalar(select(Order).where(Order.id == order_id, Order.user_id == user.id))
    if order is None:  # unknown id and someone else's order look exactly the same
        raise _fail(ErrorCode.ORDER_NOT_FOUND, f"No order {order_id} found.", order_id=order_id)
    return order


def track_order(db: Session, user: User, order_id: str, now: datetime | None = None) -> OrderView:
    return _order_view(db, _owned_order(db, user, order_id), now or utcnow())


def cancel_order(db: Session, user: User, order_id: str, now: datetime | None = None) -> OrderView:
    now = now or utcnow()
    order = _owned_order(db, user, order_id)
    status = _sim(order, now).status
    if status not in CANCELLABLE:
        raise _fail(
            ErrorCode.CANCEL_NOT_ALLOWED,
            f"Order {order_id} is {status.value} and can no longer be cancelled.",
            order_id=order_id,
            status=status.value,
        )
    order.cancelled_at = now
    db.commit()
    return _order_view(db, order, now)


# ------------------------------------------------------------ history


def list_orders(db: Session, user: User, now: datetime | None = None) -> list[OrderHistoryItem]:
    """The user's own orders, newest first."""
    now = now or utcnow()
    orders = db.scalars(select(Order).where(Order.user_id == user.id).order_by(Order.placed_at.desc()))
    result: list[OrderHistoryItem] = []
    for order in orders:
        view = _order_view(db, order, now)
        items, _ = reorder.as_of_today(db, user, order)
        message = reorder.order_message(items, view.restaurant_name)
        result.append(OrderHistoryItem(**view.model_dump(), reorder_message=message))
    return result
