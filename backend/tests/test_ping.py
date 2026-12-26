"""/ping answers without the database, and the pingers that run all day use it."""

import re
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import event

from app.db import engine

ROOT = Path(__file__).resolve().parents[2]


def checkouts(client: TestClient, path: str) -> tuple[int, Any]:
    """How many database connections one request takes."""
    taken: list[int] = []

    def count(*_: Any) -> None:
        taken.append(1)

    event.listen(engine, "checkout", count)
    try:
        response = client.get(path)
    finally:
        event.remove(engine, "checkout", count)
    return len(taken), response


def test_ping_never_touches_the_database(client: TestClient) -> None:
    taken, r = checkouts(client, "/ping")
    assert (taken, r.status_code, r.json()) == (0, 200, {"ok": True})


def test_health_still_reads_the_database(client: TestClient) -> None:
    taken, r = checkouts(client, "/health")
    assert taken >= 1  # which also shows that the counter above can count
    assert set(r.json()) == {"ok", "seeded", "restaurants", "dishes", "database", "memory_mb", "peak_memory_mb"}


def test_render_and_the_keepalive_call_ping() -> None:
    assert re.search(r"healthCheckPath: /ping\b", (ROOT / "render.yaml").read_text(encoding="utf-8"))
    keepalive = (ROOT / ".github" / "workflows" / "keepalive.yml").read_text(encoding="utf-8")
    assert '"${BACKEND_URL%/}/ping"' in keepalive and "/health" not in keepalive
