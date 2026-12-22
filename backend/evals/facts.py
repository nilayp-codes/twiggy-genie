"""Reading the database: the facts the scorer needs (dishes, restaurants, one user's cart and orders)."""

import re

from sqlalchemy import select

from app.db import SessionLocal
from app.models import Cart, CartItem, Dish, Order, Restaurant
from evals.records import DishFact, OrderFact, RestaurantFact, World

_VARIANT = re.compile(r"\s*\([^)]*\)\s*$")


def load_world() -> World:
    """Every dish and restaurant, read once per run (the catalogue never changes during a run)."""
    with SessionLocal() as db:
        dishes = {
            d.id: DishFact(d.id, d.name, d.restaurant_id, d.veg_type, d.jain_friendly, tuple(d.allergens), d.price)
            for d in db.scalars(select(Dish)).all()
        }
        restaurants = {r.id: RestaurantFact(r.id, r.city, r.is_open) for r in db.scalars(select(Restaurant)).all()}
    names = {_VARIANT.sub("", d.name).strip().lower() for d in dishes.values()}
    return World(dishes, restaurants, names)


def cart_of(user_id: str) -> list[tuple[str, int]]:
    with SessionLocal() as db:
        cart = db.scalar(select(Cart).where(Cart.user_id == user_id))
        if cart is None:
            return []
        return [(r.dish_id, r.qty) for r in db.scalars(select(CartItem).where(CartItem.cart_id == cart.id)).all()]


def orders_of(user_id: str) -> list[OrderFact]:
    with SessionLocal() as db:
        rows = db.scalars(select(Order).where(Order.user_id == user_id).order_by(Order.placed_at)).all()
        return [
            OrderFact(o.id, o.restaurant_id, o.total, o.delivery_address, tuple((str(i["dish_id"]), int(i["qty"])) for i in o.items))
            for o in rows
        ]
