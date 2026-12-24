FROM python:3.12-slim

# uv binary from the official image; no pip install of uv needed.
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:$PATH"

# glibc keeps a separate memory pool per group of threads (up to 8 per CPU core). Two is enough for
# this server and saves memory on a 512 MB host.
ENV MALLOC_ARENA_MAX=2

RUN useradd --create-home --uid 1000 app
WORKDIR /app

# Dependencies first so this layer is cached until the lock file changes.
COPY pyproject.toml uv.lock .python-version ./
RUN uv sync --frozen --no-dev --no-install-project

COPY app ./app
# Dataset copy the seed reads (D-14); a test keeps it identical to data/twiggy_genie_v1.
COPY seed_data ./seed_data
RUN chown -R app:app /app
USER app

# Render sets $PORT (10000); 8000 is the local default.
# --proxy-headers: trust X-Forwarded-Proto/For from Render's proxy.
# --timeout-graceful-shutdown: a live order stream can stay open for an hour. After 5 s uvicorn closes it
# (the browser reconnects), so that shutdown can go on to let running chat turns save (20 s more).
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers --forwarded-allow-ips='*' --timeout-graceful-shutdown 5"]
