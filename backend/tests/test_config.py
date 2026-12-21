import pytest

from app.config import normalise_database_url


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("postgres://u:p@host/db?sslmode=require", "postgresql+psycopg://u:p@host/db?sslmode=require"),
        ("postgresql://u:p@host/db?sslmode=require", "postgresql+psycopg://u:p@host/db?sslmode=require"),
        ("postgresql+psycopg://u:p@host/db", "postgresql+psycopg://u:p@host/db"),
        ("sqlite:///./dev.db", "sqlite:///./dev.db"),
    ],
)
def test_normalise_database_url(raw: str, expected: str) -> None:
    assert normalise_database_url(raw) == expected


def test_mcp_allowed_hosts_come_from_public_base_url(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.config import get_settings
    from app.mcp_server import _allowed_hosts

    monkeypatch.setenv("PUBLIC_BASE_URL", "https://twiggy-genie-api.onrender.com")
    get_settings.cache_clear()
    try:
        hosts = _allowed_hosts()
    finally:
        monkeypatch.undo()
        get_settings.cache_clear()
    assert "twiggy-genie-api.onrender.com" in hosts
    assert "localhost:*" in hosts
    assert "evil.example.com" not in hosts
