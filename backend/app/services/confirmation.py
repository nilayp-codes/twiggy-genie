"""preview_order (TRD §8 step 1): validate the cart and mint a confirmation id.

The id is the only thing place_order accepts. It is tied to the exact cart that
was shown (cart_hash) and the user, expires after CONFIRMATION_TTL, and works once.
"""

import secrets
from datetime import datetime, timedelta

from sqlalchemy import update
from sqlalchemy.orm import Session

from app.clock import utcnow
from app.config import get_settings
from app.errors import DomainError, ErrorCode
from app.models import Confirmation, User
from app.schemas import PreviewResult
from app.services import cart as cart_service

NEXT_STEP = (
    "Show this order to the user and wait for their explicit yes. "
    "Only then call place_order with this confirmation_id."
)
NEXT_STEP_HIGH_VALUE = (
    "This total is above ₹{limit}. Show the order, get the user's explicit yes that mentions the amount, "
    "then call place_order with this confirmation_id and confirm_high_value=true."
)


def preview_order(db: Session, user: User, now: datetime | None = None) -> PreviewResult:
    now = now or utcnow()
    settings = get_settings()
    state = cart_service.load_state(db, user)
    if not state.lines or state.restaurant is None:
        raise DomainError(ErrorCode.CART_EMPTY, "Your cart is empty. Add a dish first.")
    cart_service.ensure_orderable(user, state)  # the profile may have changed since add_to_cart

    items = cart_service.item_views(state)
    total = sum(i.line_total for i in items)
    timing = cart_service.delivery_timing(user, state)
    assert timing is not None  # the cart has lines, so timing exists
    needs_high_value = total > settings.high_value_threshold
    confirmation = Confirmation(
        id=secrets.token_urlsafe(16),  # 22 url-safe characters, unguessable
        user_id=user.id,
        cart_snapshot={"restaurant_id": state.restaurant.id, "items": [i.model_dump() for i in items]},
        cart_hash=cart_service.state_hash(state),
        total=total,
        needs_high_value=needs_high_value,
        expires_at=now + timedelta(minutes=settings.confirmation_ttl_min),
    )
    db.add(confirmation)
    db.commit()
    return PreviewResult(
        confirmation_id=confirmation.id,
        restaurant_id=state.restaurant.id,
        restaurant_name=state.restaurant.name,
        items=items,
        total=total,
        eta_min=timing.eta_min,
        delivery_address=user.address_text,
        warnings=cart_service.budget_warnings(user, total),
        needs_high_value_confirmation=needs_high_value,
        expires_at=confirmation.expires_at,
        allergens=sorted({a for line in state.lines for a in line.dish.allergens}),
        next_step=NEXT_STEP_HIGH_VALUE.format(limit=settings.high_value_threshold) if needs_high_value else NEXT_STEP,
    )


def expire_open(db: Session, user_id: str, now: datetime) -> None:
    """Make every unused confirmation of this user expired (their profile changed). The caller commits."""
    db.execute(
        update(Confirmation)
        .where(Confirmation.user_id == user_id, Confirmation.used_at.is_(None))
        .values(expires_at=now)
        .execution_options(synchronize_session=False)
    )
