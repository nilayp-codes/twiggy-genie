"""With Postgres the server will not start on a weak JWT_SECRET; local SQLite and CI still do."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

from app.config import DEV_JWT_SECRET, Settings, require_real_jwt_secret

BACKEND = Path(__file__).resolve().parents[1]
POSTGRES = "postgresql://user:pw@localhost:1/db"


@pytest.mark.parametrize("secret", [DEV_JWT_SECRET, "", "short", "x" * 31])
def test_postgres_refuses_a_weak_secret(secret: str) -> None:
    with pytest.raises(RuntimeError, match="JWT_SECRET") as refusal:
        require_real_jwt_secret(Settings(database_url=POSTGRES, jwt_secret=secret))
    assert not secret or secret not in str(refusal.value)


def test_postgres_accepts_32_characters() -> None:
    require_real_jwt_secret(Settings(database_url=POSTGRES, jwt_secret="k" * 32))


def test_sqlite_runs_with_any_secret() -> None:
    require_real_jwt_secret(Settings(database_url="sqlite:///./dev.db", jwt_secret=DEV_JWT_SECRET))


@pytest.mark.parametrize("secret", [None, "hunter2-hunter2"])
def test_the_server_does_not_start(tmp_path: Path, secret: str | None) -> None:
    env = {k: v for k, v in os.environ.items() if k != "JWT_SECRET"}
    env |= {"DATABASE_URL": POSTGRES, "PYTHONPATH": str(BACKEND)} | ({"JWT_SECRET": secret} if secret else {})
    # A folder without a .env file, so a developer's own secret cannot slip in.
    run = subprocess.run(
        [sys.executable, "-c", "import app.main"], cwd=tmp_path, env=env, capture_output=True, text=True, timeout=120
    )
    assert run.returncode != 0 and "JWT_SECRET is missing" in run.stderr
    assert not secret or secret not in run.stderr
