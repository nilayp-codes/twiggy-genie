"""Startup seeding: skip when seeded, never crash the app, report state on /health."""

import logging
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker

import app.db
import app.seed
from app.main import create_app
from app.models import Dish, Restaurant
from app.routes.health import memory_mb
from app.seed import seed, seed_if_empty


@pytest.fixture
def empty_app_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> sessionmaker[Session]:
    """Point the app's SessionLocal at a fresh empty database for one test."""
    from app.db import Base

    engine = create_engine(f"sqlite:///{(tmp_path / 'startup.db').as_posix()}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(app.db, "SessionLocal", factory)
    return factory


def _health(client: TestClient) -> dict[str, object]:
    r = client.get("/health")
    assert r.status_code == 200
    body: dict[str, object] = r.json()
    # Memory differs by machine (None on Windows), so only the other fields are compared.
    assert body.pop("database") == "sqlite" and {"memory_mb", "peak_memory_mb"} <= set(body)
    del body["memory_mb"], body["peak_memory_mb"]
    return body


def test_empty_database_is_seeded_at_startup_and_timed(
    empty_app_db: sessionmaker[Session], caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO, logger="app.seed"):
        with TestClient(create_app(), base_url="http://localhost") as client:
            assert _health(client) == {"ok": True, "seeded": True, "restaurants": 120, "dishes": 3000}
    assert any("seeded on startup in" in m and "120 restaurants, 3000 dishes" in m for m in caplog.messages)


def test_seed_is_skipped_when_tables_already_have_rows(
    empty_app_db: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    with empty_app_db() as db:
        seed(db)

    def must_not_run(*_: object, **__: object) -> None:
        raise AssertionError("seed ran although the tables have rows")

    monkeypatch.setattr(app.seed, "seed", must_not_run)
    with caplog.at_level(logging.INFO, logger="app.seed"):
        seed_if_empty()
    assert any("seed skipped" in m for m in caplog.messages)


def test_a_failing_seed_is_logged_loudly_but_the_app_still_starts(
    empty_app_db: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def boom(*_: object, **__: object) -> None:
        raise RuntimeError("dataset exploded")

    monkeypatch.setattr(app.seed, "seed", boom)
    with caplog.at_level(logging.ERROR, logger="app.seed"):
        with TestClient(create_app(), base_url="http://localhost") as client:
            assert _health(client) == {"ok": True, "seeded": False, "restaurants": 0, "dishes": 0}
            # auth is still up
            r = client.post("/api/eval/token", json={"diet": "veg", "allergens": [], "city": "Pune"})
            assert r.status_code == 200
    assert any("STARTUP SEED FAILED" in m for m in caplog.messages)


def test_missing_dataset_files_do_not_stop_the_app(
    empty_app_db: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("DATA_DIR", str(tmp_path))  # an empty folder
    from app.config import get_settings

    get_settings.cache_clear()
    try:
        with TestClient(create_app(), base_url="http://localhost") as client:
            assert _health(client)["seeded"] is False
    finally:
        monkeypatch.delenv("DATA_DIR")
        get_settings.cache_clear()


def test_memory_is_read_from_proc_status_in_mb(tmp_path: Path) -> None:
    status = tmp_path / "status"
    status.write_text("Name:\tpython\nVmHWM:\t  307200 kB\nVmRSS:\t  204800 kB\n")
    assert memory_mb("VmHWM", status) == 300 and memory_mb("VmRSS", status) == 200
    assert memory_mb("VmSwap", status) is None and memory_mb("VmRSS", tmp_path / "missing") is None


def test_health_stays_200_when_the_database_cannot_be_read(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from sqlalchemy.exc import OperationalError

    import app.routes.health as health_route

    def broken(_: Session) -> tuple[int, int]:
        raise OperationalError("select", {}, Exception("db down"))

    monkeypatch.setattr(health_route, "table_counts", broken)
    assert _health(client) == {"ok": True, "seeded": False, "restaurants": None, "dishes": None}


def test_a_failure_halfway_through_leaves_no_rows_behind(empty_db: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    """One transaction: restaurants are inserted first, so make the dish insert fail."""
    real_upsert = app.seed._upsert

    def fail_on_dishes(db: Session, model: type[object], rows: list[dict[str, object]]) -> tuple[int, int]:
        if model is Dish:
            raise RuntimeError("dish insert failed")
        return real_upsert(db, model, rows)

    monkeypatch.setattr(app.seed, "_upsert", fail_on_dishes)
    with pytest.raises(RuntimeError, match="dish insert failed"):
        seed(empty_db)
    assert empty_db.scalar(select(func.count()).select_from(Restaurant)) == 0
    assert empty_db.scalar(select(func.count()).select_from(Dish)) == 0
