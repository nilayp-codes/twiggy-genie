"""Per-IP limits count the address Cloudflare reports, which a visitor cannot choose."""

import pytest
from fastapi import Request
from fastapi.testclient import TestClient

from app.ratelimit import RateLimiter
from app.routes.deps import client_ip


def request(headers: dict[str, str], peer: str | None = "10.0.0.7") -> Request:
    raw = [(k.lower().encode(), v.encode()) for k, v in headers.items()]
    return Request({"type": "http", "headers": raw, "client": (peer, 1) if peer else None})


@pytest.mark.parametrize(
    ("headers", "expected"),
    [
        ({"CF-Connecting-IP": "203.0.113.7", "X-Forwarded-For": "1.2.3.4"}, "203.0.113.7"),
        ({"CF-Connecting-IP": "2001:db8:aa:bb:1111:2222:3333:4444"}, "2001:db8:aa:bb::"),
        ({"CF-Connecting-IP": "2001:db8:aa:bb:ffff::1"}, "2001:db8:aa:bb::"),  # same home, same limit
        ({}, "10.0.0.7"),  # no Cloudflare (local run): as before
        ({"CF-Connecting-IP": "not-an-address"}, "10.0.0.7"),
        ({"True-Client-IP": "1.2.3.4"}, "10.0.0.7"),
    ],
)
def test_client_ip(headers: dict[str, str], expected: str) -> None:
    assert client_ip(request(headers)) == expected


def test_client_ip_without_a_connection() -> None:
    assert client_ip(request({}, peer=None)) == "unknown"


@pytest.mark.parametrize(
    ("limiter", "method", "path"),
    [
        ("eval_limiter", "POST", "/api/eval/token"),
        ("auth_limiter", "POST", "/api/auth/login"),
        ("summary_limiter", "GET", "/api/catalog/summary"),
    ],
)
def test_every_per_ip_limit_ignores_a_forged_forwarded_for(
    client: TestClient, limiter: str, method: str, path: str
) -> None:
    setattr(client.app.state, limiter, RateLimiter(2))  # type: ignore[attr-defined]

    def status(forged: str, real: str) -> int:
        headers = {"CF-Connecting-IP": real, "X-Forwarded-For": f"{forged}, {real}"}
        return client.request(method, path, json={} if method == "POST" else None, headers=headers).status_code

    first = [status(f"9.9.9.{i}", "203.0.113.7") for i in range(3)]
    assert first[2] == 429 and 429 not in first[:2]
    assert status("9.9.9.9", "203.0.113.8") != 429  # another visitor has their own count
