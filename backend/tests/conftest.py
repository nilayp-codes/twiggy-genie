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
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import Session, sessionmaker  # noqa: E402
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


def _fresh_session(tmp_dir: str, name: str) -> Session:
    """A session on its own empty SQLite file, separate from the app's engine."""
    from app import models  # noqa: F401  (registers tables on Base)
    from app.db import Base

    engine = create_engine(f"sqlite:///{Path(tmp_dir, name).as_posix()}")
    Base.metadata.create_all(engine)
    return sessionmaker(engine, expire_on_commit=False)()


@pytest.fixture
def empty_db(tmp_path: Path) -> Iterator[Session]:
    with _fresh_session(str(tmp_path), "empty.db") as db:
        yield db


@pytest.fixture(scope="session")
def seeded_db(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Session]:
    """The real dataset, seeded once. Read-only: tests must not modify it."""
    from app.seed import seed

    with _fresh_session(str(tmp_path_factory.mktemp("seeded")), "seeded.db") as db:
        seed(db)
        yield db
