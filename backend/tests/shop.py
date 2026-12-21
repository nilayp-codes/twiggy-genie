"""Helpers for cart / order tests."""

import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.cities import CITY_CENTRES
from app.models import Dish, Restaurant, User

T0 = datetime(2026, 12, 21, 12, 0, 0, tzinfo=UTC)  # the fake "now" for every test

R1 = "R001"  # Chaat Hub 1, Bengaluru, open: 22 veg + 3 nonveg dishes, 4 carry peanut
R2 = "R019"  # another open Bengaluru restaurant (Chinese)
D1 = "D0001"  # Mysore Masala Dosa at R001, veg, no allergens, Rs 343


def new_user(
    db: Session,
    city: str = "Bengaluru",
    diet: str = "nonveg",
    allergens: list[str] | None = None,
    budget: int = 5000,
) -> User:
    lat, lng = CITY_CENTRES[city]
    uid = str(uuid.uuid4())
    user = User(
        id=uid,
        email=f"{uid}@test.invalid",
        city=city,
        address_text=f"12 Test Street, {city}",
        lat=lat,
        lng=lng,
        diet=diet,
        allergens=allergens or [],
        default_budget=budget,
    )
    db.add(user)
    db.commit()
    return user


def find_dish(
    db: Session,
    restaurant_id: str,
    *,
    veg_type: str | None = None,
    allergen: str | None = None,
    no_allergens: bool = False,
    min_price: int = 0,
    max_price: int = 10_000,
) -> Dish:
    for dish in db.scalars(select(Dish).where(Dish.restaurant_id == restaurant_id).order_by(Dish.id)):
        if veg_type and dish.veg_type != veg_type:
            continue
        if allergen and allergen not in dish.allergens:
            continue
        if no_allergens and dish.allergens:
            continue
        if min_price <= dish.price <= max_price:
            return dish
    raise LookupError(f"no matching dish at {restaurant_id}")


def closed_restaurant(db: Session) -> Restaurant:
    r = db.scalars(select(Restaurant).where(Restaurant.is_open.is_(False)).order_by(Restaurant.id)).first()
    assert r is not None and r.id == "R013"
    return r
