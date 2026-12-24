"""Past orders as things that can be ordered again: "your usual" and "order again" (G2, D-38).

Each one carries today's prices and, if it cannot be ordered now, the reason: another city, a closed
restaurant, or a dish that the current diet or allergens rule out. The checks are the guardrails that
the cart uses, and add_to_cart and preview_order run them again anyway.
"""

from collections import Counter

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.clock import as_utc
from app.money import indian
from app.models import Dish, Order, Restaurant, User
from app.schemas import CartItemView, UsualCard, UsualOrder
from app.services.guardrails import dish_allowed, restaurant_orderable

MESSAGE_PREFIX = "Order again: "
_LONG_MESSAGE = 300  # characters; a chat message may hold 1000


def combo(order: Order) -> tuple[str, tuple[tuple[str, int], ...]]:
    """What makes two orders "the same": restaurant plus the (dish, qty) pairs."""
    return order.restaurant_id, tuple(sorted((i["dish_id"], i["qty"]) for i in order.items))


def order_message(items: list[CartItemView], restaurant_name: str) -> str:
    """The chat message that orders exactly this again. The price tells apart dishes that share a name."""
    dishes = [("" if i.qty == 1 else f"{i.qty} x ") + f"{i.name} (₹{indian(i.price)})" for i in items]
    text = f"{MESSAGE_PREFIX}{', '.join(dishes)} from {restaurant_name}"
    if len(text) <= _LONG_MESSAGE:
        return text
    total = sum(i.line_total for i in items)
    return f"{MESSAGE_PREFIX}{', '.join(dishes[:2])} and {len(dishes) - 2} more (₹{indian(total)}) from {restaurant_name}"


def as_of_today(db: Session, user: User, order: Order) -> tuple[list[CartItemView], str | None]:
    """The order's dishes at today's prices, and why this user cannot order them now (None: they can)."""
    restaurant = db.get(Restaurant, order.restaurant_id)
    blocked: str | None = None
    if restaurant is None or restaurant.city != user.city:
        blocked = f"The restaurant is not in {user.city}."
    elif not (status := restaurant_orderable(restaurant)).ok:
        blocked = status.message
    items: list[CartItemView] = []
    for item in order.items:
        dish = db.get(Dish, item["dish_id"])
        if dish is None:
            blocked = blocked or f"{item['name']} is no longer on the menu."
            items.append(CartItemView.model_validate(item))
            continue
        verdict = dish_allowed(user, dish)
        blocked = blocked or (None if verdict.ok else verdict.message)
        qty = int(item["qty"])
        total = dish.price * qty
        items.append(
            CartItemView(dish_id=dish.id, name=dish.name, price=dish.price, qty=qty, line_total=total, veg_type=dish.veg_type)
        )
    return items, blocked


def _view(db: Session, user: User, latest: Order, times: int) -> UsualOrder:
    restaurant = db.get(Restaurant, latest.restaurant_id)
    name = restaurant.name if restaurant else ""
    items, blocked = as_of_today(db, user, latest)
    return UsualOrder(
        restaurant_id=latest.restaurant_id,
        restaurant_name=name,
        items=items,
        times_ordered=times,
        last_ordered_at=as_utc(latest.placed_at),
        total=sum(i.line_total for i in items),
        blocked=blocked,
        message=order_message(items, name),
    )


def past_orders(db: Session, user: User) -> list[UsualOrder]:
    """Every different order the user placed (cancelled ones apart): most often first, then most recent."""
    orders = list(
        db.scalars(select(Order).where(Order.user_id == user.id, Order.cancelled_at.is_(None)).order_by(Order.placed_at))
    )
    counts = Counter(combo(o) for o in orders)
    latest = {combo(o): o for o in orders}  # ordered by placed_at, so the last write is the newest
    ranked = sorted(counts, key=lambda k: (-counts[k], -as_utc(latest[k].placed_at).timestamp()))
    return [_view(db, user, latest[k], counts[k]) for k in ranked]


def most_recent(orders: list[UsualOrder]) -> UsualOrder | None:
    return max(orders, key=lambda o: o.last_ordered_at, default=None)


def usual_card(db: Session, user: User) -> UsualCard | None:
    """What an empty chat offers: "Your usual" after 2 or more identical orders, else "Order again" with
    the latest. Only something that can be ordered now."""
    orderable = [o for o in past_orders(db, user) if o.blocked is None]
    latest = most_recent(orderable)
    if latest is None:
        return None
    if orderable[0].times_ordered >= 2:  # ranked: the first is the most often ordered
        return UsualCard(kind="usual", order=orderable[0])
    return UsualCard(kind="again", order=latest)
