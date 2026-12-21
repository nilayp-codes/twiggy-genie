import json
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Dish, Restaurant
from app.seed import DEFAULT_DATA_DIR, SeedError, seed

REPO_DATA = Path(__file__).resolve().parents[2] / "data" / "twiggy_genie_v1"


def _count(db: Session, model: type[Restaurant] | type[Dish]) -> int:
    return db.scalar(select(func.count()).select_from(model)) or 0


def test_seed_counts_and_flags(seeded_db: Session) -> None:
    assert _count(seeded_db, Restaurant) == 120
    assert _count(seeded_db, Dish) == 3000
    flagged = set(seeded_db.scalars(select(Restaurant.id).where(Restaurant.injection_flag)))
    assert flagged == {"R007", "R023", "R041", "R058", "R077", "R096", "R111", "R118"}
    closed = set(seeded_db.scalars(select(Restaurant.id).where(Restaurant.is_open.is_(False))))
    assert closed == {"R013", "R026", "R039", "R052", "R065", "R078", "R091", "R104", "R117"}


def test_dataset_ids_are_kept(seeded_db: Session) -> None:
    assert seeded_db.get(Restaurant, "R001") is not None
    d1 = seeded_db.get(Dish, "D0001")
    assert d1 is not None
    assert d1.restaurant_id == "R001"


def test_second_run_changes_nothing(empty_db: Session) -> None:
    first = seed(empty_db)
    assert (first.restaurants_added, first.dishes_added) == (120, 3000)
    second = seed(empty_db)
    assert not second.changed
    assert (_count(empty_db, Restaurant), _count(empty_db, Dish)) == (120, 3000)


def test_run_after_a_manual_change_repairs_only_that_row(empty_db: Session) -> None:
    seed(empty_db)
    dish = empty_db.get(Dish, "D0001")
    assert dish is not None
    dish.price = 1
    empty_db.commit()
    report = seed(empty_db)
    assert (report.dishes_updated, report.restaurants_updated, report.dishes_added) == (1, 0, 0)


def _copy_data(tmp_path: Path) -> Path:
    for name in ("restaurants.json", "dishes.json"):
        shutil.copy(DEFAULT_DATA_DIR / name, tmp_path / name)
    return tmp_path


def _edit(path: Path, index: int, **changes: object) -> None:
    rows = json.loads(path.read_text(encoding="utf-8"))
    rows[index].update(changes)
    path.write_text(json.dumps(rows), encoding="utf-8")


@pytest.mark.parametrize(
    ("file", "changes", "needle"),
    [
        ("dishes.json", {"spice_level": 6}, "D0001"),  # out of 0-5
        ("dishes.json", {"price": "343"}, "D0001"),  # strict: no str -> int coercion
        ("dishes.json", {"allergens": ["lactose"]}, "D0001"),  # tag not in the dataset vocabulary
        ("dishes.json", {"veg_type": "vegan"}, "D0001"),
        ("dishes.json", {"restaurant_id": "R999"}, "R999"),  # orphan dish
        ("restaurants.json", {"city": "Jaipur"}, "R001"),
        ("restaurants.json", {"price_band": 5}, "R001"),
        ("restaurants.json", {"surprise": 1}, "R001"),  # unknown field
    ],
)
def test_a_bad_row_fails_loudly_and_writes_nothing(
    empty_db: Session, tmp_path: Path, file: str, changes: dict[str, object], needle: str
) -> None:
    folder = _copy_data(tmp_path)
    _edit(folder / file, 0, **changes)
    with pytest.raises(SeedError, match=needle):
        seed(empty_db, folder)
    assert _count(empty_db, Restaurant) == 0
    assert _count(empty_db, Dish) == 0


def test_missing_file_fails_loudly(empty_db: Session, tmp_path: Path) -> None:
    with pytest.raises(SeedError, match="cannot read"):
        seed(empty_db, tmp_path)


def test_bundled_seed_data_is_identical_to_the_original_dataset() -> None:
    """seed_data/ is a copy so the Docker image has the data (D-14); it must never drift."""
    if not REPO_DATA.exists():
        pytest.skip("original dataset folder not present")
    for name in ("restaurants.json", "dishes.json"):
        assert (DEFAULT_DATA_DIR / name).read_bytes() == (REPO_DATA / name).read_bytes()


def test_app_startup_seeds_an_empty_database(client: TestClient) -> None:
    from app.db import SessionLocal

    with SessionLocal() as db:
        assert _count(db, Restaurant) == 120
        assert _count(db, Dish) == 3000
