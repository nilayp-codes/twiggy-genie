"""GET and PUT /api/profile."""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import User
from app.routes.deps import get_current_user
from app.schemas import AccountProfile, ProfileUpdate, ProfileUpdateResult
from app.services import accounts

router = APIRouter(prefix="/api/profile")


@router.get("")
def read_profile(user: User = Depends(get_current_user)) -> AccountProfile:
    return accounts.profile_of(user)


@router.put("")
def write_profile(
    body: ProfileUpdate, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> ProfileUpdateResult:
    return accounts.update_profile(db, user, body)
