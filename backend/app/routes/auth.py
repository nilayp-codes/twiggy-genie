"""POST /api/auth/signup and /login. Both return the same kind of token as /api/eval/token."""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.auth import create_token
from app.db import get_db
from app.routes.deps import limit_auth
from app.schemas import LoginRequest, SignupRequest, TokenResponse
from app.services import accounts

router = APIRouter(prefix="/api/auth", dependencies=[Depends(limit_auth)])


@router.post("/signup", status_code=201)
def signup(body: SignupRequest, db: Session = Depends(get_db)) -> TokenResponse:
    return TokenResponse(token=create_token(accounts.signup(db, body).id))


@router.post("/login")
def login(body: LoginRequest, db: Session = Depends(get_db)) -> TokenResponse:
    return TokenResponse(token=create_token(accounts.authenticate(db, body.email, body.password).id))
