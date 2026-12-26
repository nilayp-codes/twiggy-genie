"""Shared route dependencies: who is calling, and how often."""

import ipaddress
import math

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.auth import decode_token
from app.db import SessionLocal, get_db
from app.errors import DomainError, ErrorCode
from app.models import User
from app.ratelimit import RateLimiter

bearer = HTTPBearer(auto_error=False)  # auto_error off: we answer 401 in our own error shape


def _user_of(db: Session, credentials: HTTPAuthorizationCredentials | None) -> User:
    user_id = decode_token(credentials.credentials) if credentials else None
    user = db.get(User, user_id) if user_id else None
    db.commit()  # end the read: a long (streaming) request must not hold a pool connection
    if user is None:
        raise DomainError(ErrorCode.UNAUTHENTICATED, "Missing or invalid token.")
    return user


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer), db: Session = Depends(get_db)
) -> User:
    return _user_of(db, credentials)


def get_streaming_user(credentials: HTTPAuthorizationCredentials | None = Depends(bearer)) -> User:
    """For replies that stay open for minutes: the session is closed before the route runs, because
    get_db would keep its place until the stream ends."""
    with SessionLocal() as db:
        return _user_of(db, credentials)


def _in_words(seconds: int) -> str:
    if seconds < 120:
        return f"{seconds} s"
    return f"{math.ceil(seconds / 60)} min" if seconds < 7200 else f"about {math.ceil(seconds / 3600)} hours"


def enforce(limiter: RateLimiter, key: str, refusal: str = "Too many requests.", **details: str) -> None:
    wait = limiter.hit(key)
    if wait is not None:
        raise DomainError(
            ErrorCode.RATE_LIMITED, f"{refusal} Try again in {_in_words(wait)}.", {"retry_after_s": wait, **details}
        )


def client_ip(request: Request) -> str:
    """The visitor's address, for the per-IP limits.

    Public traffic on Render passes through Cloudflare, which sets CF-Connecting-IP to the address that
    connected to it and refuses a request that brings its own (403, error 1000), so a visitor cannot
    choose it (D-47). X-Forwarded-For can be chosen: Cloudflare only appends to it, and uvicorn reads
    the first entry. Without the header (local runs) we keep that reading, never the proxy's address:
    that would put every visitor under one limit.
    """
    try:
        ip = ipaddress.ip_address(request.headers.get("cf-connecting-ip", "").strip())
    except ValueError:
        return request.client.host if request.client else "unknown"
    if ip.version == 6:  # one home or phone is given a whole /64, so count that as one visitor
        return str(ipaddress.ip_network(f"{ip}/64", strict=False).network_address)
    return str(ip)


def limit_chat(request: Request, user_id: str) -> None:
    """Per user, then per address: a minute's worth and a day's worth."""
    state, ip = request.app.state, client_ip(request)
    enforce(state.chat_limiter, user_id)
    enforce(state.chat_ip_limiter, ip)
    enforce(state.chat_day_limiter, ip, "You have reached today's chat limit.", window="day")


def limit_auth(request: Request) -> None:
    enforce(request.app.state.auth_limiter, client_ip(request))


def limit_summary(request: Request) -> None:
    enforce(request.app.state.summary_limiter, client_ip(request))


def limit_eval_token(request: Request) -> None:
    enforce(request.app.state.eval_limiter, client_ip(request))
