"""Database tables (TRD §3): users, catalog, carts, confirmations, orders."""

import uuid
from datetime import UTC, datetime

from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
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


def _new_id() -> str:
    return str(uuid.uuid4())


class Cart(Base):
    """One cart per user (unique user_id), holding dishes from one restaurant."""

    __tablename__ = "carts"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_id)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), unique=True)
    restaurant_id: Mapped[str | None] = mapped_column(ForeignKey("restaurants.id"), default=None)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    version: Mapped[int] = mapped_column(Integer, default=0)  # +1 on every change


class CartItem(Base):
    __tablename__ = "cart_items"
    __table_args__ = (
        CheckConstraint("qty BETWEEN 1 AND 50", name="ck_cart_items_qty"),
        UniqueConstraint("cart_id", "dish_id", name="uq_cart_items_cart_dish"),  # one line per dish
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    cart_id: Mapped[str] = mapped_column(ForeignKey("carts.id"), index=True)
    dish_id: Mapped[str] = mapped_column(ForeignKey("dishes.id"))
    qty: Mapped[int] = mapped_column(Integer)


class Confirmation(Base):
    """Created by preview_order, consumed by place_order (TRD §8)."""

    __tablename__ = "confirmations"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)  # secrets.token_urlsafe(16)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    cart_snapshot: Mapped[dict[str, Any]] = mapped_column(JSON)  # what the user was shown (audit)
    cart_hash: Mapped[str] = mapped_column(String(64))
    total: Mapped[int] = mapped_column(Integer)
    needs_high_value: Mapped[bool] = mapped_column(Boolean)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)


class Order(Base):
    __tablename__ = "orders"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_id)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    restaurant_id: Mapped[str] = mapped_column(ForeignKey("restaurants.id"))
    items: Mapped[list[dict[str, Any]]] = mapped_column(JSON)  # snapshot: dish id, name, price, qty
    total: Mapped[int] = mapped_column(Integer)
    eta_min: Mapped[int] = mapped_column(Integer)  # promised: prep + travel + pickup buffer
    prep_min: Mapped[int] = mapped_column(Integer)  # the simulator needs these two separately
    travel_min: Mapped[int] = mapped_column(Integer)
    delivery_address: Mapped[str] = mapped_column(String(255))  # copied from the profile (D-7)
    placed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)
    # UNIQUE: even if two place_order calls race past every check, only one order per confirmation.
    confirmation_id: Mapped[str] = mapped_column(ForeignKey("confirmations.id"), unique=True)


class Conversation(Base):
    """One chat. `state` is the agent's ConversationState as JSON: it holds the open confirmation id, so
    it stays on the server. `busy_at` marks a turn in progress (one message at a time)."""

    __tablename__ = "conversations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_id)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    title: Mapped[str] = mapped_column(String(80), default="")
    state: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    busy_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)
    busy_token: Mapped[str | None] = mapped_column(String(32), default=None)  # who holds the marker


class Message(Base):
    """What a reload shows: the user's words and Genie's reply with its tool trace and preview."""

    __tablename__ = "messages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    conversation_id: Mapped[str] = mapped_column(ForeignKey("conversations.id"), index=True)
    role: Mapped[str] = mapped_column(String(10))  # user | assistant
    text: Mapped[str] = mapped_column(Text)
    tools: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    preview: Mapped[dict[str, Any] | None] = mapped_column(JSON, default=None)  # never holds a confirmation id
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
