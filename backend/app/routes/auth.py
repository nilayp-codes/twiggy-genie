"""POST /api/auth/signup and /login. Both return the same kind of token as /api/eval/token."""

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.auth import create_token
from app.db import get_db
from app.routes.deps import enforce, limit_auth
from app.schemas import LoginRequest, SignupRequest, TokenResponse
from app.services import accounts

router = APIRouter(prefix="/api/auth", dependencies=[Depends(limit_auth)])


@router.post("/signup", status_code=201)
def signup(body: SignupRequest, db: Session = Depends(get_db)) -> TokenResponse:
    return TokenResponse(token=create_token(accounts.signup(db, body).id))


@router.post("/login")
def login(body: LoginRequest, request: Request, db: Session = Depends(get_db)) -> TokenResponse:
    # Counted before the password is checked and taken back if it was right. Counting afterwards
    # would let any number of guesses sent at the same moment all get through.
    failures, email = request.app.state.login_limiter, body.email.strip().lower()
    enforce(failures, email, "Too many failed sign-ins for this email.")
    user = accounts.authenticate(db, email, body.password)
    failures.undo(email)
    return TokenResponse(token=create_token(user.id))
