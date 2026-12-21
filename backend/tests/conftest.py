import os
import tempfile
from collections.abc import Iterator
from pathlib import Path

# Must be set before `app` is imported: the engine is built at import time.
_tmp = tempfile.mkdtemp()
os.environ["DATABASE_URL"] = f"sqlite:///{Path(_tmp, 'test.db').as_posix()}"
os.environ["JWT_SECRET"] = "test-secret"
os.environ["PUBLIC_BASE_URL"] = "http://localhost:8000"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.main import create_app  # noqa: E402


@pytest.fixture
def client() -> Iterator[TestClient]:
    # `with` runs the lifespan (create tables + MCP session manager).
    # base_url host must be on the MCP Host allowlist, "testserver" is not.
    with TestClient(create_app(), base_url="http://localhost") as c:
        yield c


def make_token(client: TestClient, **body: object) -> str:
    payload = {"diet": "veg", "allergens": [], "city": "Pune", **body}
    r = client.post("/api/eval/token", json=payload)
    assert r.status_code == 200, r.text
    token = r.json()["token"]
    assert isinstance(token, str)
    return token
