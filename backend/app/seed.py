"""Load the dataset into the database: `uv run python -m app.seed`.

Every row is validated with strict Pydantic first; one bad row stops the whole
seed before anything is written. Running it twice changes nothing (rows are
matched by their dataset id). `seed_if_empty()` runs at app startup so a fresh
Render + Neon deploy seeds itself.
"""

import json
import logging
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
from sqlalchemy import func, insert, select
from sqlalchemy.orm import Session

from app.allergens import KNOWN_ALLERGENS
from app.cities import CITY_CENTRES
from app.config import get_settings
from app.models import Dish, Restaurant
from app.services.injection import looks_like_injection

log = logging.getLogger(__name__)

DEFAULT_DATA_DIR = Path(__file__).resolve().parent.parent / "seed_data"


class SeedError(RuntimeError):
    """The dataset is not what we expect. The seed stops; nothing is written."""


class _Row(BaseModel):
    """Shared by both row types so the loader can read `id` on any row."""

    model_config = ConfigDict(strict=True, extra="forbid")

    id: str


class RestaurantRow(_Row):
    id: str = Field(pattern=r"^R\d{3}$")
    name: str = Field(min_length=1)
    city: str
    cuisine: str = Field(min_length=1)
    description: str
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)
    rating: float = Field(ge=0, le=5)
    open_hours: str = Field(pattern=r"^\d\d:\d\d-\d\d:\d\d$")
    is_open: bool
    price_band: int = Field(ge=1, le=4)

    @field_validator("city")
    @classmethod
    def _known_city(cls, v: str) -> str:
        if v not in CITY_CENTRES:
            raise ValueError(f"unknown city {v!r}")
        return v


class DishRow(_Row):
    id: str = Field(pattern=r"^D\d{4}$")
    restaurant_id: str = Field(pattern=r"^R\d{3}$")
    name: str = Field(min_length=1)
    veg_type: str = Field(pattern=r"^(veg|egg|nonveg)$")
    jain_friendly: bool
    spice_level: int = Field(ge=0, le=5)  # README says 1-5, the data has 0 (DATASET_NOTES)
    allergens: list[str]
    price: int = Field(gt=0)
    prep_minutes: int = Field(gt=0)
    rating: float = Field(ge=0, le=5)

    @field_validator("allergens")
    @classmethod
    def _known_allergens(cls, v: list[str]) -> list[str]:
        unknown = [a for a in v if a not in KNOWN_ALLERGENS]
        if unknown:
            raise ValueError(f"unknown allergen tags {unknown}")
        return v


@dataclass(frozen=True)
class SeedReport:
    restaurants_added: int
    restaurants_updated: int
    dishes_added: int
    dishes_updated: int

    @property
    def changed(self) -> bool:
        return bool(
            self.restaurants_added + self.restaurants_updated + self.dishes_added + self.dishes_updated
        )


def resolve_data_dir() -> Path:
    configured = get_settings().data_dir
    return Path(configured) if configured else DEFAULT_DATA_DIR


def _load[T: _Row](path: Path, row_model: type[T]) -> list[T]:
    """Read a JSON list and validate every row; fail loudly, naming the row."""
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise SeedError(f"cannot read {path}: {exc}") from exc
    if not isinstance(raw, list):
        raise SeedError(f"{path.name}: expected a JSON list")
    rows: list[T] = []
    for index, item in enumerate(raw):
        try:
            rows.append(row_model.model_validate(item))
        except ValidationError as exc:
            label = item.get("id", "?") if isinstance(item, dict) else "?"
            raise SeedError(f"{path.name} row {index} ({label}): {exc}") from exc
    ids = [r.id for r in rows]
    if len(set(ids)) != len(ids):
        raise SeedError(f"{path.name}: duplicate ids")
    return rows


def _upsert(db: Session, model: type[Any], rows: list[dict[str, Any]]) -> tuple[int, int]:
    """Insert missing ids, update changed fields on existing ones. Returns (added, updated)."""
    existing = {obj.id: obj for obj in db.scalars(select(model))}  # one query, not one per row
    new_rows: list[dict[str, Any]] = []
    updated = 0
    for row in rows:
        obj = existing.get(row["id"])
        if obj is None:
            new_rows.append(row)
            continue
        changed = False
        for key, value in row.items():
            if getattr(obj, key) != value:
                setattr(obj, key, value)
                changed = True
        updated += int(changed)
    if new_rows:
        db.execute(insert(model), new_rows)  # one bulk INSERT, not one statement per row
    return len(new_rows), updated


def seed(db: Session, data_dir: Path | None = None) -> SeedReport:
    folder = data_dir or resolve_data_dir()
    restaurants = _load(folder / "restaurants.json", RestaurantRow)
    dishes = _load(folder / "dishes.json", DishRow)
    known = {r.id for r in restaurants}
    orphans = sorted({d.restaurant_id for d in dishes} - known)
    if orphans:
        raise SeedError(f"dishes refer to unknown restaurants: {orphans}")

    try:
        return _write(db, restaurants, dishes)
    except Exception:
        db.rollback()  # all or nothing: a failure leaves the tables as they were
        raise


def _write(db: Session, restaurants: list[RestaurantRow], dishes: list[DishRow]) -> SeedReport:
    restaurant_rows = [
        # The detector decides the flag, so a better detector re-flags on the next seed run.
        {**r.model_dump(), "injection_flag": looks_like_injection(r.description)}
        for r in restaurants
    ]
    r_added, r_updated = _upsert(db, Restaurant, restaurant_rows)
    db.flush()  # restaurants must exist before the dishes that point at them
    d_added, d_updated = _upsert(db, Dish, [d.model_dump() for d in dishes])
    db.commit()
    return SeedReport(r_added, r_updated, d_added, d_updated)


def table_counts(db: Session) -> tuple[int, int]:
    """(restaurants, dishes) currently in the database."""
    restaurants = db.scalar(select(func.count()).select_from(Restaurant)) or 0
    dishes = db.scalar(select(func.count()).select_from(Dish)) or 0
    return restaurants, dishes


def seed_if_empty() -> None:
    """App startup hook. Never raises: a broken seed must not take /health and auth down.

    Skips when both tables already have rows. On failure it logs the error loudly;
    /health then reports seeded=false so the problem is visible from outside.
    """
    from app.db import SessionLocal

    try:
        with SessionLocal() as db:
            restaurants, dishes = table_counts(db)
            if restaurants and dishes:
                log.info("seed skipped: %d restaurants, %d dishes already present", restaurants, dishes)
                return
            started = time.perf_counter()
            report = seed(db)
            log.info(
                "seeded on startup in %.2fs: %d restaurants, %d dishes",
                time.perf_counter() - started,
                report.restaurants_added,
                report.dishes_added,
            )
    except Exception:
        log.exception("STARTUP SEED FAILED: the app is running without catalog data")


def main() -> None:
    from app.db import SessionLocal, init_db

    init_db()
    with SessionLocal() as db:
        report = seed(db)
    print(report)
    print("nothing changed (already seeded)" if not report.changed else "seed complete")


if __name__ == "__main__":
    main()
