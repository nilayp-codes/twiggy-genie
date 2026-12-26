"""Settings read from environment variables (see .env.example)."""

from functools import lru_cache

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


DEV_JWT_SECRET = "dev-only-secret-change-me"  # for local runs and tests on SQLite
MIN_JWT_SECRET_CHARS = 32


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
    # Dev-only default so tests and local runs work; with Postgres the server refuses it (below).
    jwt_secret: str = DEV_JWT_SECRET
    jwt_expire_days: int = 7
    public_base_url: str = "http://localhost:8000"
    # Connections this process keeps to the database: `size`, plus up to `overflow` more when busy.
    db_pool_size: int = Field(default=5, ge=1)
    db_max_overflow: int = Field(default=10, ge=0)
    allowed_origins: str = "http://localhost:3000"  # CORS: comma separated; "*" is ignored

    # In-memory rate limits, per minute (D-28). They reset when the server restarts.
    rate_limit_auth_per_min: int = 20  # signup + login, per IP
    rate_limit_login_fail_per_min: int = 20  # wrong passwords, per email, from anywhere
    rate_limit_chat_per_min: int = 15  # chat messages, per user
    rate_limit_chat_ip_per_min: int = 30  # and per visitor address, so more accounts buy no more (D-48)
    rate_limit_chat_ip_per_day: int = 150
    max_chat_turns: int = 15  # turns running at once on this server; more are told Genie is busy
    rate_limit_summary_per_min: int = 120  # per IP; the signup steps ask on every change
    rate_limit_eval_token_per_min: int = 600  # per IP; generous: the hidden tests create many users

    # Delivery ETA (TRD §5): prep + ceil(distance / speed) + pickup buffer.
    delivery_speed_kmph: float = 18.0
    pickup_buffer_min: int = 5

    # Ordering rules (TRD §7-8).
    confirmation_ttl_min: int = 10  # how long a preview's confirmation id stays valid
    high_value_threshold: int = 2000  # a total above this (rupees) needs a second explicit yes

    # Order simulator speed-up (TRD §6). 1 = real time. 10 = ten simulated minutes pass per real
    # minute, so a 20 min prep + 15 min ride (35 sim minutes) is over in 3.5 real minutes.
    sim_speed: float = Field(default=1.0, gt=0)

    # LLM layer (app/agent/llm.py). Keys are SecretStr so a repr or log never shows them.
    gemini_api_key: SecretStr = SecretStr("")
    openrouter_api_key: SecretStr = SecretStr("")
    llm_primary: str = "openrouter/google/gemini-3.5-flash-lite"
    llm_fallback: str = "openrouter/anthropic/claude-haiku-5.5"
    llm_fallback_enabled: bool = True  # evals switch it off so a fallback cannot hide a primary failure
    llm_reasoning_effort: str = "minimal"  # "none" is refused by Flash-Lite; minimal gave 0 reasoning tokens
    llm_timeout_s: float = 60.0
    gemini_requests_per_min: int = 12  # per model; the free tier allows 15, keep 3 spare
    llm_daily_quota_cooldown_s: float = 1800.0  # after "daily quota used up", leave that model alone this long
    llm_budget_stop_usd: float = 1.80  # OpenRouter project budget is $2; stop before it
    llm_ledger_path: str = ".llm_ledger.jsonl"  # gitignored; one JSON line per LLM call

    # The agent calls our own /mcp as a client (D-3). Empty = this same process, on its own port.
    agent_mcp_url: str = ""
    port: int = 8000  # Render sets PORT
    agent_max_rounds: int = 8  # tool rounds the model gets per user message

    # Where seed.py reads restaurants.json / dishes.json. Empty = backend/seed_data (D-14).
    data_dir: str = ""

    @property
    def cors_origins(self) -> list[str]:
        """The browser origins allowed to call the API. A wildcard is never accepted."""
        origins = (o.strip().rstrip("/") for o in self.allowed_origins.split(","))
        return [o for o in origins if o and o != "*"]

    @field_validator("database_url")
    @classmethod
    def _fix_db_url(cls, v: str) -> str:
        return normalise_database_url(v)


def require_real_jwt_secret(settings: Settings) -> None:
    """On a real database, refuse to start with a secret someone could guess: anyone who knows it can
    sign a token for any user. The message names the variable and never its value."""
    if not settings.database_url.startswith("postgresql"):
        return
    secret = settings.jwt_secret
    if secret == DEV_JWT_SECRET or len(secret) < MIN_JWT_SECRET_CHARS:
        raise RuntimeError(
            f"JWT_SECRET is missing, the default, or under {MIN_JWT_SECRET_CHARS} characters. "
            "Set a long random value before starting with a Postgres database."
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()
