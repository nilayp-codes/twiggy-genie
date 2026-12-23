"""Sign up, log in and edit the profile.

bcrypt is slow on purpose. The routes that call this are plain `def` functions, so FastAPI runs them
on a worker thread and the event loop (chat streams, /mcp) keeps running.
"""

from datetime import datetime
from functools import lru_cache

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth import hash_password, verify_password
from app.cities import CITY_CENTRES
from app.clock import utcnow
from app.errors import DomainError, ErrorCode
from app.models import User
from app.schemas import MAX_PASSWORD_BYTES, AccountProfile, ProfileUpdate, ProfileUpdateResult, SignupRequest
from app.services import cart as cart_service
from app.services import confirmation


def _default_address(city: str) -> str:
    return f"{city} (city centre)"  # honest: distances are measured from the city centre anyway


def signup(db: Session, data: SignupRequest) -> User:
    taken = DomainError(ErrorCode.EMAIL_TAKEN, "An account with this email already exists.")
    if db.scalar(select(User.id).where(User.email == data.email)) is not None:
        raise taken
    lat, lng = CITY_CENTRES[data.city]
    user = User(
        email=data.email, password_hash=hash_password(data.password), name=data.name, city=data.city,
        address_text=data.address.strip() or _default_address(data.city), lat=lat, lng=lng,
        diet=data.diet, allergens=data.allergens, default_budget=data.budget,
    )  # fmt: skip
    db.add(user)
    try:
        db.commit()
    except IntegrityError:  # two signups raced past the check: the UNIQUE email let one through
        db.rollback()
        raise taken from None
    return user


@lru_cache(maxsize=1)
def _dummy_hash() -> str:
    return hash_password("no-account-has-this-password")


def authenticate(db: Session, email: str, password: str) -> User:
    """The same error, after the same bcrypt work, for an unknown email, an eval user (no password)
    and a wrong password: a caller cannot find out which emails have accounts."""
    user = db.scalar(select(User).where(User.email == email.strip().lower()))
    stored = user.password_hash if user is not None else None
    fits = len(password.encode()) <= MAX_PASSWORD_BYTES
    matches = verify_password(password if fits else "", stored or _dummy_hash())
    if user is None or stored is None or not fits or not matches:
        raise DomainError(ErrorCode.INVALID_CREDENTIALS, "Wrong email or password.")
    return user


def profile_of(user: User) -> AccountProfile:
    return AccountProfile(
        email=user.email, name=user.name, city=user.city, address=user.address_text,
        diet=user.diet, allergens=list(user.allergens), budget=user.default_budget,
    )  # fmt: skip


def _apply(user: User, data: ProfileUpdate) -> None:
    if data.name is not None:
        user.name = data.name
    if data.budget is not None:
        user.default_budget = data.budget
    if data.diet is not None:
        user.diet = data.diet
    if data.allergens is not None:
        user.allergens = data.allergens
    if data.city is not None and data.city != user.city:
        user.city = data.city
        user.lat, user.lng = CITY_CENTRES[data.city]
        user.address_text = _default_address(data.city)  # the old address is in the old city
    if data.address is not None:
        user.address_text = data.address.strip() or _default_address(user.city)


def update_profile(db: Session, user: User, data: ProfileUpdate, now: datetime | None = None) -> ProfileUpdateResult:
    now = now or utcnow()
    before = (user.city, user.address_text, user.diet, sorted(user.allergens))
    _apply(user, data)
    removed: list[str] = []
    if before != (user.city, user.address_text, user.diet, sorted(user.allergens)):
        # A new city takes everything out of the cart; a new diet or allergy takes out what breaks it.
        removed = cart_service.drop_unorderable(db, user, now, everything=user.city != before[0])
        # A preview shown before this change must not be confirmable afterwards.
        confirmation.expire_open(db, user.id, now)
    db.commit()
    return ProfileUpdateResult(**profile_of(user).model_dump(), removed_from_cart=removed)
