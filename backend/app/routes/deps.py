"""Shared route dependencies: who is calling, and how often."""

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.auth import decode_token
from app.db import get_db
from app.errors import DomainError, ErrorCode
from app.models import User
from app.ratelimit import RateLimiter

bearer = HTTPBearer(auto_error=False)  # auto_error off: we answer 401 in our own error shape


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer), db: Session = Depends(get_db)
) -> User:
    user_id = decode_token(credentials.credentials) if credentials else None
    user = db.get(User, user_id) if user_id else None
    db.commit()  # end the read: a long (streaming) request must not hold a pool connection
    if user is None:
        raise DomainError(ErrorCode.UNAUTHENTICATED, "Missing or invalid token.")
    return user


def enforce(limiter: RateLimiter, key: str) -> None:
    wait = limiter.hit(key)
    if wait is not None:
        raise DomainError(
            ErrorCode.RATE_LIMITED, f"Too many requests. Try again in {wait} s.", {"retry_after_s": wait}
        )


def _client_ip(request: Request) -> str:
    # Behind Render's proxy uvicorn takes this from X-Forwarded-For, which a client can spoof:
    # the per-IP limits slow down careless abuse, they are not a security boundary.
    return request.client.host if request.client else "unknown"


def limit_auth(request: Request) -> None:
    enforce(request.app.state.auth_limiter, _client_ip(request))


def limit_summary(request: Request) -> None:
    enforce(request.app.state.summary_limiter, _client_ip(request))


def limit_eval_token(request: Request) -> None:
    enforce(request.app.state.eval_limiter, _client_ip(request))
