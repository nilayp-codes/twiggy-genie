"""Cart service (TRD §3). One cart per user, one restaurant per cart.

Every public function is one transaction: all checks run first, then the writes,
then a single commit. Every change bumps `cart.version`. The guardrails are the
ones from guardrails.py; nothing is re-implemented here.
"""

import hashlib
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.clock import utcnow
from app.errors import DomainError, ErrorCode
from app.money import indian
from app.models import Cart, CartItem, Dish, Restaurant, User
from app.schemas import CartItemView, CartView
from app.services.eta import eta_min, haversine_km, travel_min
from app.services.guardrails import dish_allowed, restaurant_orderable

MIN_QTY, MAX_QTY = 1, 50


@dataclass(frozen=True)
class CartLine:
    item: CartItem
    dish: Dish


@dataclass(frozen=True)
class CartState:
    cart: Cart | None  # None until the user first adds something
    restaurant: Restaurant | None
    lines: list[CartLine]


@dataclass(frozen=True)
class Timing:
    prep_min: int  # the slowest dish decides
    travel_min: int
    eta_min: int  # prep + travel + pickup buffer


# ------------------------------------------------------------ reading


def load_state(db: Session, user: User) -> CartState:
    """The user's own cart only: looked up by user id, never by an id from outside."""
    cart = db.scalar(select(Cart).where(Cart.user_id == user.id))
    if cart is None:
        return CartState(None, None, [])
    items = list(db.scalars(select(CartItem).where(CartItem.cart_id == cart.id).order_by(CartItem.id)))
    dishes = {d.id: d for d in db.scalars(select(Dish).where(Dish.id.in_([i.dish_id for i in items])))}
    restaurant = db.get(Restaurant, cart.restaurant_id) if cart.restaurant_id else None
    return CartState(cart, restaurant, [CartLine(i, dishes[i.dish_id]) for i in items])


def compute_cart_hash(restaurant_id: str | None, pairs: list[tuple[str, int]]) -> str:
    """sha256 of the restaurant and the sorted (dish_id, qty) pairs (TRD §3)."""
    text = f"{restaurant_id}|" + ",".join(f"{dish_id}:{qty}" for dish_id, qty in sorted(pairs))
    return hashlib.sha256(text.encode()).hexdigest()


def state_hash(state: CartState) -> str:
    rid = state.restaurant.id if state.restaurant else None
    return compute_cart_hash(rid, [(line.dish.id, line.item.qty) for line in state.lines])


def item_views(state: CartState) -> list[CartItemView]:
    return [
        CartItemView(
            dish_id=line.dish.id,
            name=line.dish.name,
            price=line.dish.price,
            qty=line.item.qty,
            line_total=line.dish.price * line.item.qty,
            veg_type=line.dish.veg_type,
        )
        for line in state.lines
    ]


def delivery_timing(user: User, state: CartState) -> Timing | None:
    if not state.lines or state.restaurant is None:
        return None
    r = state.restaurant
    km = haversine_km(user.lat, user.lng, r.lat, r.lng)
    prep = max(line.dish.prep_minutes for line in state.lines)
    return Timing(prep_min=prep, travel_min=travel_min(km), eta_min=eta_min(prep, km))


OVER_BUDGET = " is above your budget of "  # the agent drops this warning when the user states a limit


def budget_warnings(user: User, total: int) -> list[str]:
    if total > user.default_budget:
        return [f"Total ₹{indian(total)}{OVER_BUDGET}₹{indian(user.default_budget)}."]
    return []


def build_view(user: User, state: CartState) -> CartView:
    items = item_views(state)
    subtotal = sum(i.line_total for i in items)
    timing = delivery_timing(user, state)
    return CartView(
        restaurant_id=state.restaurant.id if state.restaurant else None,
        restaurant_name=state.restaurant.name if state.restaurant else None,
        items=items,
        item_count=sum(i.qty for i in items),
        subtotal=subtotal,
        eta_min=timing.eta_min if timing else None,
        warnings=budget_warnings(user, subtotal),
        version=state.cart.version if state.cart else 0,
    )


def view_cart(db: Session, user: User) -> CartView:
    return build_view(user, load_state(db, user))


def ensure_orderable(user: User, state: CartState) -> None:
    """Run the guardrails over a whole cart. Used again at preview and place time (TRD §7)."""
    if state.restaurant is None or state.restaurant.city != user.city:
        raise DomainError(ErrorCode.RESTAURANT_NOT_FOUND, "The cart's restaurant is not in your city.")
    restaurant_orderable(state.restaurant).raise_if_blocked()
    for line in state.lines:
        dish_allowed(user, line.dish).raise_if_blocked()


# ------------------------------------------------------------ writing


def _check_qty(qty: int, *, allow_zero: bool = False) -> None:
    low = 0 if allow_zero else MIN_QTY
    if isinstance(qty, bool) or not isinstance(qty, int) or not low <= qty <= MAX_QTY:
        raise DomainError(
            ErrorCode.INVALID_QUANTITY,
            f"Quantity must be a whole number from {low} to {MAX_QTY}.",
            {"qty": qty, "min": low, "max": MAX_QTY},
        )


def _find_dish(db: Session, user: User, dish_id: str) -> tuple[Dish, Restaurant]:
    dish = db.get(Dish, dish_id)
    restaurant = db.get(Restaurant, dish.restaurant_id) if dish else None
    if dish is None or restaurant is None or restaurant.city != user.city:
        # One answer for "no such dish" and "dish in another city".
        raise DomainError(ErrorCode.DISH_NOT_FOUND, f"No dish {dish_id} in {user.city}.", {"dish_id": dish_id})
    return dish, restaurant


def _get_or_create_cart(db: Session, user: User) -> Cart:
    cart = db.scalar(select(Cart).where(Cart.user_id == user.id))
    if cart is None:
        cart = Cart(user_id=user.id)
        db.add(cart)
        db.flush()
    return cart


def _touch(cart: Cart, now: datetime) -> None:
    cart.version += 1
    cart.updated_at = now


def add_to_cart(
    db: Session,
    user: User,
    dish_id: str,
    qty: int = 1,
    replace_cart: bool = False,
    now: datetime | None = None,
) -> CartView:
    dish, restaurant = _find_dish(db, user, dish_id)
    restaurant_orderable(restaurant).raise_if_blocked()
    dish_allowed(user, dish).raise_if_blocked()
    state = load_state(db, user)
    other = state.restaurant if state.lines and state.restaurant and state.restaurant.id != restaurant.id else None
    if other is not None and not replace_cart:
        raise DomainError(
            ErrorCode.CART_RESTAURANT_MISMATCH,
            f"Your cart has items from {other.name}. Pass replace_cart=true to start a new cart.",
            {"current_restaurant": other.name, "new_restaurant": restaurant.name},
        )
    _check_qty(qty)

    cart = _get_or_create_cart(db, user)
    if other is not None:  # replace_cart: start over with this dish
        db.execute(delete(CartItem).where(CartItem.cart_id == cart.id))
        state = CartState(cart, None, [])
    line = next((ln for ln in state.lines if ln.dish.id == dish.id), None)
    if line is None:
        db.add(CartItem(cart_id=cart.id, dish_id=dish.id, qty=qty))
    else:
        _check_qty(line.item.qty + qty)  # same dish again: quantity goes up, still capped at 50
        line.item.qty += qty
    cart.restaurant_id = restaurant.id
    _touch(cart, now or utcnow())
    db.commit()
    return view_cart(db, user)


def update_cart_item(db: Session, user: User, dish_id: str, qty: int, now: datetime | None = None) -> CartView:
    """Set a line's quantity. 0 removes it."""
    _check_qty(qty, allow_zero=True)
    state = load_state(db, user)
    line = next((ln for ln in state.lines if ln.dish.id == dish_id), None)
    if state.cart is None or line is None:
        raise DomainError(ErrorCode.ITEM_NOT_IN_CART, f"{dish_id} is not in your cart.", {"dish_id": dish_id})
    if qty == 0:
        db.delete(line.item)
        if len(state.lines) == 1:  # last item gone: the cart may start at any restaurant again
            state.cart.restaurant_id = None
    else:
        line.item.qty = qty
    _touch(state.cart, now or utcnow())
    db.commit()
    return view_cart(db, user)


def clear_cart(db: Session, user: User, now: datetime | None = None) -> CartView:
    state = load_state(db, user)
    if state.cart is not None:
        empty_cart(db, state.cart, now or utcnow())
        db.commit()
    return view_cart(db, user)


def empty_cart(db: Session, cart: Cart, now: datetime) -> None:
    """Remove every item and bump the version. The caller commits."""
    db.execute(delete(CartItem).where(CartItem.cart_id == cart.id))
    cart.restaurant_id = None
    _touch(cart, now)


def drop_unorderable(db: Session, user: User, now: datetime, *, everything: bool = False) -> list[str]:
    """After a profile change: remove the dishes the user may no longer order (or all of them, for a new
    city). Returns their names. The caller commits. preview and place check again anyway."""
    state = load_state(db, user)
    gone = [ln for ln in state.lines if everything or not dish_allowed(user, ln.dish).ok]
    if state.cart is None or not gone:
        return []
    for line in gone:
        db.delete(line.item)
    if len(gone) == len(state.lines):
        state.cart.restaurant_id = None
    _touch(state.cart, now)
    return [ln.dish.name for ln in gone]
