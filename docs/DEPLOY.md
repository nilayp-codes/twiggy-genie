# Deploying the backend

The backend is one Docker web service (FastAPI + the MCP server at `/mcp`) on Render, with a Postgres database on Neon. `render.yaml` at the repo root describes the service.

## Environment variables

| Variable | Required | What it does |
|---|---|---|
| `DATABASE_URL` | yes (deployed) | Postgres URL. `postgres://` and `postgresql://` are rewritten to `postgresql+psycopg://`; `?sslmode=require` is kept. Locally it falls back to SQLite (`sqlite:///./dev.db`). Use Neon's pooled (`-pooler`) host. |
| `JWT_SECRET` | yes (deployed) | Signs login and eval tokens (HS256). Generate: `python -c "import secrets; print(secrets.token_urlsafe(48))"` |
| `PUBLIC_BASE_URL` | yes (deployed) | The service's public URL, e.g. `https://twiggy-genie-api.onrender.com`. The MCP server only accepts requests whose `Host` header matches this host (plus localhost), and builds its auth metadata URLs from it. If it is wrong or unset, `/mcp` answers `421` while `/health` still works. |
| `ALLOWED_ORIGINS` | no | Comma-separated browser origins for CORS (the frontend URL). |
| `GEMINI_API_KEY`, `OPENROUTER_API_KEY` | later | LLM keys, used by the agent (not by the current endpoints). |
| `LLM_PRIMARY`, `LLM_FALLBACK` | later | LiteLLM model names for the agent. |
| `SIM_SPEED` | no (default 1) | Order simulator speed-up for the stages after the 3-minute cancel window (D-19). 1 = real time, 10 = ten simulated minutes per real minute (a 35 minute order finishes in about 6). `render.yaml` sets 10. |
| `CONFIRMATION_TTL_MIN` | no (default 10) | Minutes a `preview_order` confirmation id stays valid. |
| `HIGH_VALUE_THRESHOLD` | no (default 2000) | A total above this (₹) needs a second explicit confirmation. |
| `DELIVERY_SPEED_KMPH`, `PICKUP_BUFFER_MIN` | no (18, 5) | ETA = prep + ceil(km / speed * 60) + buffer. |
| `DATA_DIR` | no | Folder with `restaurants.json` and `dishes.json`; empty = the bundled `backend/seed_data`. |
| `PORT` | set by Render | Port uvicorn listens on (default 8000 locally). |

Never commit real values. `backend/.env.example` lists every variable.

## Deploy

1. Create a Neon project and copy the pooled connection string.
2. In Render, create a Blueprint from this repo (it reads `render.yaml`) and fill in the secret variables.
3. After the first deploy, set `PUBLIC_BASE_URL` to the service URL and redeploy.
4. Run the smoke test (below) against the URL.

Tables are created on startup (`Base.metadata.create_all`); there are no migrations.

Free Render services sleep after about 15 minutes without traffic, and the first request after that takes up to a minute. `.github/workflows/keepalive.yml` pings `/health` every 10 minutes using the repo variable `BACKEND_URL`; GitHub's scheduler can lag, so an external pinger (for example cron-job.org on `<URL>/health`) is a good primary.

## Smoke test

```bash
cd backend
uv run python scripts/smoke_remote.py https://<your-service>.onrender.com
```

It prints PASS/FAIL per check and exits non-zero on any failure. It checks `/health` (and prints how long the first request took), that `/health` reports `seeded: true` with 120 restaurants and 3000 dishes (the app seeds itself on first start; if it shows `seeded: false`, look for `STARTUP SEED FAILED` in the Render logs), the eval-token endpoint (including lenient input such as `"bangalore"`, `"peanuts"`), that `/mcp` returns 401 without a token, that a legacy-style `initialize` works without a session header, and then an MCP walk-through with the SDK client: the 12 tool names, an allergen trap, `place_order` with no and with a wrong confirmation id, a full search → add → preview → place → track → cancel flow, and two parallel `place_order` calls with one confirmation id (exactly one must succeed; this is the real Postgres race check).

Run it locally first: start the server with `uv run uvicorn app.main:app --port 8000`, then `uv run python scripts/smoke_remote.py http://localhost:8000`.

## Connecting an MCP client

URL `https://<your-service>.onrender.com/mcp`, transport Streamable HTTP, header `Authorization: Bearer <token>`. Get a token from `POST /api/eval/token`.
