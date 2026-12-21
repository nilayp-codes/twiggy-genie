"""Database tables (TRD §3): users, restaurants, dishes. Carts and orders come later."""

import uuid
from datetime import UTC, datetime

from sqlalchemy import JSON, Boolean, CheckConstraint, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


def _now() -> datetime:
    return datetime.now(UTC)


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    email: Mapped[str] = mapped_column(String(255), unique=True)
    password_hash: Mapped[str | None] = mapped_column(String(100), default=None)  # None for eval users
    name: Mapped[str] = mapped_column(String(100), default="")
    city: Mapped[str] = mapped_column(String(50))
    address_text: Mapped[str] = mapped_column(String(255), default="")
    lat: Mapped[float] = mapped_column(Float)
    lng: Mapped[float] = mapped_column(Float)
    diet: Mapped[str] = mapped_column(String(20))  # veg | jain | eggetarian | nonveg (checked at the API edge)
    allergens: Mapped[list[str]] = mapped_column(JSON, default=list)  # JSON keeps SQLite and Postgres both happy
    default_budget: Mapped[int] = mapped_column(Integer, default=500)
    is_eval: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class Restaurant(Base):
    __tablename__ = "restaurants"

    id: Mapped[str] = mapped_column(String(10), primary_key=True)  # dataset id, e.g. "R001"
    name: Mapped[str] = mapped_column(String(100))
    city: Mapped[str] = mapped_column(String(50), index=True)
    cuisine: Mapped[str] = mapped_column(String(50))  # one string; the only cuisine truth (names lie)
    lat: Mapped[float] = mapped_column(Float)
    lng: Mapped[float] = mapped_column(Float)
    rating: Mapped[float] = mapped_column(Float)
    open_hours: Mapped[str] = mapped_column(String(11))  # display only (D-6)
    is_open: Mapped[bool] = mapped_column(Boolean)  # the hard "closed" rule (D-6)
    price_band: Mapped[int] = mapped_column(Integer)
    description: Mapped[str] = mapped_column(Text)  # UNTRUSTED: 8 rows contain prompt injections
    injection_flag: Mapped[bool] = mapped_column(Boolean, default=False)  # set at seed time


class Dish(Base):
    __tablename__ = "dishes"
    # The dataset README says 1-5 but 430 dishes are 0, so the schema allows 0-5.
    __table_args__ = (CheckConstraint("spice_level BETWEEN 0 AND 5", name="ck_dishes_spice_level"),)

    id: Mapped[str] = mapped_column(String(10), primary_key=True)  # dataset id, e.g. "D0001"
    restaurant_id: Mapped[str] = mapped_column(ForeignKey("restaurants.id"), index=True)
    name: Mapped[str] = mapped_column(String(100))  # NOT unique per restaurant: always address by id
    veg_type: Mapped[str] = mapped_column(String(10))  # veg | egg | nonveg
    jain_friendly: Mapped[bool] = mapped_column(Boolean)
    spice_level: Mapped[int] = mapped_column(Integer)
    allergens: Mapped[list[str]] = mapped_column(JSON, default=list)
    price: Mapped[int] = mapped_column(Integer)  # rupees
    prep_minutes: Mapped[int] = mapped_column(Integer)
    rating: Mapped[float] = mapped_column(Float)
