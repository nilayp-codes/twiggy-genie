import os
import tempfile
from collections.abc import Iterator
from pathlib import Path

# Must be set before `app` is imported: the engine is built at import time.
_tmp = tempfile.mkdtemp()
os.environ["DATABASE_URL"] = f"sqlite:///{Path(_tmp, 'test.db').as_posix()}"
os.environ["JWT_SECRET"] = "test-secret"
os.environ["PUBLIC_BASE_URL"] = "http://localhost:8000"
os.environ["LITELLM_LOCAL_MODEL_COST_MAP"] = "True"  # LiteLLM downloads a price table at import otherwise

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


@pytest.fixture(scope="session")
def _shop_session(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Session]:
    from app.seed import seed

    with _fresh_session(str(tmp_path_factory.mktemp("shop")), "shop.db") as db:
        seed(db)
        yield db


@pytest.fixture
def shop(_shop_session: Session) -> Iterator[Session]:
    """Seeded and writable. One database for the whole run, so every test makes its own users."""
    yield _shop_session
    _shop_session.rollback()


@pytest.fixture(autouse=True)
def _real_time_simulator(monkeypatch: pytest.MonkeyPatch) -> None:
    """A developer's .env may set SIM_SPEED; tests assume real time unless they change it."""
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "sim_speed", 1.0)


@pytest.fixture
def anyio_backend() -> str:
    """Run async tests on asyncio only (trio is not installed)."""
    return "asyncio"
