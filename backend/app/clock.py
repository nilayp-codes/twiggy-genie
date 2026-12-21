"""Time helpers. Services take an optional `now`; only here is the real clock read."""

from datetime import UTC, datetime


def utcnow() -> datetime:
    return datetime.now(UTC)


def as_utc(value: datetime) -> datetime:
    """SQLite hands back naive datetimes; Postgres hands back aware ones. Make both aware."""
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)
