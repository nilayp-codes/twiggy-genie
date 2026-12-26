# Deploying

The live app is at **<https://trytwiggygenie.vercel.app>** (frontend, on Vercel). The API and MCP server are at <https://twiggy-genie-api-bz6h.onrender.com> (on Render).

## Backend

The backend is one Docker web service (FastAPI + the MCP server at `/mcp`) on Render, with a Postgres database on Neon. `render.yaml` at the repo root describes the service.

### Environment variables

| Variable | Required | What it does |
|---|---|---|
| `DATABASE_URL` | yes (deployed) | Postgres URL. `postgres://` and `postgresql://` are rewritten to `postgresql+psycopg://`; `?sslmode=require` is kept. Locally it falls back to SQLite (`sqlite:///./dev.db`). Use Neon's pooled (`-pooler`) host. |
| `JWT_SECRET` | yes (deployed) | Signs login and eval tokens (HS256). With a Postgres database the server will not start if it is missing, the default, or under 32 characters. Generate: `python -c "import secrets; print(secrets.token_urlsafe(48))"` |
| `PUBLIC_BASE_URL` | yes (deployed) | The service's public URL, e.g. `https://twiggy-genie-api.onrender.com`. The MCP server only accepts requests whose `Host` header matches this host (plus localhost), and builds its auth metadata URLs from it. If it is wrong or unset, `/mcp` answers `421` while `/health` still works. |
| `ALLOWED_ORIGINS` | yes (deployed) | Comma-separated browser origins that may call the API (CORS); `*` is ignored. `render.yaml` sets the two Vercel addresses and `http://localhost:3000`. |
| `GEMINI_API_KEY` | yes (deployed) | Google AI Studio key (free tier) used by the agent. |
| `OPENROUTER_API_KEY` | no, never on Render | Local development and evals only. |
| `LLM_PRIMARY`, `LLM_FALLBACK` | set by `render.yaml` | `gemini/gemini-3.5-flash-lite`, then `gemini/gemini-3.1-flash-lite`. |
| `LLM_TIMEOUT_S` | no (default 60) | Seconds one model call may take. `render.yaml` sets 25; a call that times out goes straight to the fallback model. |
| `MALLOC_ARENA_MAX` | set in the Dockerfile | 2, to lower memory use on the 512 MB instance. |
| `SIM_SPEED` | no (default 1) | Order simulator speed-up for the stages after the 3-minute cancel window (D-19). 1 = real time, 10 = ten simulated minutes per real minute (a 35 minute order finishes in about 6). `render.yaml` sets 10. |
| `CONFIRMATION_TTL_MIN` | no (default 10) | Minutes a `preview_order` confirmation id stays valid. |
| `HIGH_VALUE_THRESHOLD` | no (default 2000) | A total above this (₹) needs a second explicit confirmation. |
| `DELIVERY_SPEED_KMPH`, `PICKUP_BUFFER_MIN` | no (18, 5) | ETA = prep + ceil(km / speed * 60) + buffer. |
| `DATA_DIR` | no | Folder with `restaurants.json` and `dishes.json`; empty = the bundled `backend/seed_data`. |
| `MAX_CHAT_TURNS` | no (default 15) | Chat turns running at once; beyond it the user is told Genie is busy. |
| `DB_POOL_SIZE`, `DB_MAX_OVERFLOW` | no (5, 10) | Database connections kept, and extra ones when busy. Requests beyond them wait their turn. |
| `RATE_LIMIT_CHAT_PER_MIN`, `RATE_LIMIT_CHAT_IP_PER_MIN`, `RATE_LIMIT_CHAT_IP_PER_DAY` | no (15, 30, 150) | Chat messages per user, and per visitor address. |
| `RATE_LIMIT_LOGIN_FAIL_PER_MIN` | no (20) | Wrong passwords per email. Right ones are not counted. |
| `RATE_LIMIT_AUTH_PER_MIN`, `RATE_LIMIT_SUMMARY_PER_MIN`, `RATE_LIMIT_EVAL_TOKEN_PER_MIN` | no (20, 120, 600) | Per visitor address. |
| `PORT` | set by Render | Port uvicorn listens on (default 8000 locally). |

Never commit real values. `backend/.env.example` lists every variable.

### Deploy

1. Create a Neon project and copy the pooled connection string.
2. In Render, create a Blueprint from this repo (it reads `render.yaml`) and fill in the secret variables.
3. After the first deploy, set `PUBLIC_BASE_URL` to the service URL and redeploy.
4. Run the smoke test (below) against the URL.

Tables are created on startup (`Base.metadata.create_all`); there are no migrations.

Free Render services sleep after about 15 minutes without traffic, and the first request after that takes up to a minute. `.github/workflows/keepalive.yml` pings `/ping` every 10 minutes using the repo variable `BACKEND_URL`; GitHub's scheduler can lag, so an external pinger (for example cron-job.org on `<URL>/ping`) is a good primary.

Point every automatic check at `/ping`, never `/health`: `/ping` does not touch the database, so the free database can sleep when nobody is using the site. `render.yaml` sets it as the health check path; if the service's settings in the Render dashboard still say `/health`, change them there.

Per-address limits read `CF-Connecting-IP`, which Cloudflare (in front of every public Render web service) sets and will not accept from a caller (D-47). On a host without Cloudflare in front, change `client_ip` in `backend/app/routes/deps.py`.

## Frontend (Vercel)

The Next.js app in `frontend/` is a Vercel project connected to this repo, so a push to `main` deploys it.

| Setting | Value |
|---|---|
| Root directory | `frontend` |
| Framework preset | Next.js (default build and output settings) |
| `NEXT_PUBLIC_API_URL` | `https://twiggy-genie-api-bz6h.onrender.com` |

- Main link: <https://trytwiggygenie.vercel.app>. The same project also answers on <https://twiggy-genie-gamma-five.vercel.app>.
- `NEXT_PUBLIC_API_URL` is baked into the JavaScript at build time: after changing it, redeploy.
- The browser calls the API directly, so every address the frontend is served from must be listed in the backend's `ALLOWED_ORIGINS` (in `render.yaml`). A Vercel preview URL is not listed: the page loads there, but its API calls are refused.

## Smoke test

```bash
cd backend
uv run python scripts/smoke_remote.py https://<your-service>.onrender.com
```

It prints PASS/FAIL per check and exits non-zero on any failure. It checks that a CORS preflight for `POST /api/chat` is accepted from the live frontend and refused from `https://example.com`. It also checks `/health` (and prints how long the first request took), that `/health` reports `seeded: true` with 120 restaurants and 3000 dishes (the app seeds itself on first start; if it shows `seeded: false`, look for `STARTUP SEED FAILED` in the Render logs), the eval-token endpoint (including lenient input such as `"bangalore"`, `"peanuts"`), that `/mcp` returns 401 without a token, that a legacy-style `initialize` works without a session header, and then an MCP walk-through with the SDK client: the 12 tool names, an allergen trap, `place_order` with no and with a wrong confirmation id, a full search → add → preview → place → track → cancel flow, and two parallel `place_order` calls with one confirmation id (exactly one must succeed; this is the real Postgres race check).

Run it locally first: start the server with the live frontend's origin allowed (the CORS check expects it), `ALLOWED_ORIGINS=https://trytwiggygenie.vercel.app uv run uvicorn app.main:app --port 8000`, then `uv run python scripts/smoke_remote.py http://localhost:8000`.

## Connecting an MCP client

URL `https://<your-service>.onrender.com/mcp`, transport Streamable HTTP, header `Authorization: Bearer <token>`. Get a token from `POST /api/eval/token`.

### Claude Desktop (live server, bearer token)

Claude Desktop's config file only starts local (stdio) programs, and its Connectors screen uses OAuth (our server issues no OAuth tokens, D-9). So a small bridge, [`mcp-remote`](https://github.com/geelen/mcp-remote), runs locally and forwards to `/mcp` with the header. Needs Node.

1. Get a token (PowerShell): `(Invoke-RestMethod -Method Post https://<service>.onrender.com/api/eval/token -ContentType application/json -Body '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}').token`
2. Open `%APPDATA%\Claude\claude_desktop_config.json` (Claude Desktop → Settings → Developer → Edit Config) and add:
   ```json
   {
     "mcpServers": {
       "twiggy-genie": {
         "command": "npx",
         "args": ["-y", "mcp-remote@latest", "https://<service>.onrender.com/mcp", "--header", "Authorization:${AUTH_HEADER}"],
         "env": { "AUTH_HEADER": "Bearer <token>" }
       }
     }
   }
   ```
   The header value is kept in `env` because Claude Desktop on Windows mangles spaces inside `args` (a known `mcp-remote` caveat). Note there is no space after `Authorization:`.
3. Quit Claude Desktop fully (tray icon → Quit) and reopen it. The tools show under the connector (hammer/tools icon): 12 tools.
4. Try: "Find a dosa place near me, add one to the cart and preview the order." It should stop at the preview and ask for your yes.

If a tool call says the token is invalid, get a fresh token (an eval token is a new user each time, with its own cart and orders). The token is a secret: keep the config file out of the repo.
Checked on 2026-12-21 against the live URL by running `npx mcp-remote@latest <url>/mcp --header "Authorization:${AUTH_HEADER}"` as a stdio program: it connected, listed the 12 tools and `get_profile` returned the profile. On 2026-12-26 it was used inside Claude Desktop with the config above, against the live server: profile, search, a peanut dish refused with `ALLERGEN_CONFLICT`, a preview, and a full order placed after a yes.
