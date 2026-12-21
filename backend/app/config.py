"""Settings read from environment variables (see .env.example)."""

from functools import lru_cache

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


def normalise_database_url(url: str) -> str:
    """Make a Neon/Render style URL work with SQLAlchemy + psycopg 3.

    Providers hand out `postgres://` or `postgresql://`; SQLAlchemy would pick the
    old psycopg2 driver for those. Everything after the scheme (including
    `?sslmode=require`) is kept untouched.
    """
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix) :]
    return url


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", env_ignore_empty=True)

    # SQLite is a local-dev fallback only; deployed environments use Postgres.
    database_url: str = "sqlite:///./dev.db"
    # Dev-only default so tests and local runs work; deployments must set it.
    jwt_secret: str = "dev-only-secret-change-me"
    jwt_expire_days: int = 7
    public_base_url: str = "http://localhost:8000"
    allowed_origins: str = "http://localhost:3000"

    # Delivery ETA (TRD §5): prep + ceil(distance / speed) + pickup buffer.
    delivery_speed_kmph: float = 18.0
    pickup_buffer_min: int = 5

    # Ordering rules (TRD §7-8).
    confirmation_ttl_min: int = 10  # how long a preview's confirmation id stays valid
    high_value_threshold: int = 2000  # a total above this (rupees) needs a second explicit yes

    # Order simulator speed-up (TRD §6). 1 = real time. 10 = ten simulated minutes pass per real
    # minute, so a 20 min prep + 15 min ride (35 sim minutes) is over in 3.5 real minutes.
    sim_speed: float = Field(default=1.0, gt=0)

    # Where seed.py reads restaurants.json / dishes.json. Empty = backend/seed_data (D-14).
    data_dir: str = ""

    @field_validator("database_url")
    @classmethod
    def _fix_db_url(cls, v: str) -> str:
        return normalise_database_url(v)


@lru_cache
def get_settings() -> Settings:
    return Settings()
