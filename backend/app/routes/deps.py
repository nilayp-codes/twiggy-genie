"""Shared route dependencies: who is calling, and how often."""

import ipaddress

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


def limit_auth(request: Request) -> None:
    enforce(request.app.state.auth_limiter, client_ip(request))


def limit_summary(request: Request) -> None:
    enforce(request.app.state.summary_limiter, client_ip(request))


def limit_eval_token(request: Request) -> None:
    enforce(request.app.state.eval_limiter, client_ip(request))
