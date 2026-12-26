"""20 wrong passwords a minute for one email, wherever they come from. Right ones are not counted."""

from concurrent.futures import ThreadPoolExecutor
from itertools import count

from fastapi.testclient import TestClient

from app.ratelimit import RateLimiter

_emails = count()
_ips = count(1)
PASSWORD = "password123"


def account(client: TestClient) -> str:
    email = f"guess{next(_emails)}@example.com"
    body = {"email": email, "password": PASSWORD, "diet": "veg", "city": "Pune"}
    assert client.post("/api/auth/signup", json=body, headers=visitor()).status_code == 201
    return email


def visitor() -> dict[str, str]:
    """A new address every time, so only the per-email limit is in play."""
    n = next(_ips)
    return {"CF-Connecting-IP": f"198.51.{n // 250}.{n % 250 + 1}"}


def login(client: TestClient, email: str, password: str = PASSWORD) -> int:
    return client.post("/api/auth/login", json={"email": email, "password": password}, headers=visitor()).status_code


def test_the_21st_wrong_password_is_refused_from_any_address(client: TestClient) -> None:
    email = account(client)
    assert [login(client, email, "wrong-pass") for _ in range(20)] == [401] * 20
    r = client.post("/api/auth/login", json={"email": email.upper(), "password": "wrong-pass"}, headers=visitor())
    assert r.status_code == 429 and r.headers["retry-after"]
    assert r.json()["message"].startswith("Too many failed sign-ins for this email. Try again in ")
    assert login(client, email) == 429  # else a guesser would still learn which password works
    assert login(client, account(client)) == 200  # other accounts are not touched


def test_right_passwords_are_not_counted(client: TestClient) -> None:
    email = account(client)
    assert [login(client, email) for _ in range(30)] == [200] * 30  # a shared demo login
    assert [login(client, email, "wrong-pass") for _ in range(20)] == [401] * 20


def test_the_count_clears_after_a_minute(client: TestClient) -> None:
    now = [1000.0]
    client.app.state.login_limiter = RateLimiter(20, clock=lambda: now[0])  # type: ignore[attr-defined]
    email = account(client)
    for _ in range(20):
        login(client, email, "wrong-pass")
    assert login(client, email) == 429
    now[0] += 61
    assert login(client, email) == 200


def test_guesses_sent_together_cannot_all_get_through(client: TestClient) -> None:
    email = account(client)
    with ThreadPoolExecutor(max_workers=10) as pool:
        codes = list(pool.map(lambda _: login(client, email, "wrong-pass"), range(30)))
    assert sorted(codes) == [401] * 20 + [429] * 10


def test_an_unknown_email_is_counted_the_same_way(client: TestClient) -> None:
    codes = [login(client, "nobody-here@example.com", "wrong-pass") for _ in range(21)]
    assert codes == [401] * 20 + [429]
