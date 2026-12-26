# Twiggy Genie

Twiggy Genie is food ordering by chat. I built three things on one backend: a commerce API, a remote MCP server that exposes it to outside assistants, and a web agent called Genie that orders through the same MCP tools. It runs on the contest dataset (120 restaurants and 3,000 dishes in six Indian cities). The rules about allergies, diet and confirming an order are enforced in server code, not in a prompt.

- **Live app:** <https://trytwiggygenie.vercel.app>
- **API:** <https://twiggy-genie-api-bz6h.onrender.com/docs> (REST docs; the MCP server is at `/mcp` on the same host)

<p>
  <img src="docs/img/s26-desktop-preview.png" alt="Desktop: chat with an order preview and the cart" width="640">
  <img src="docs/img/s26-phone-placed.png" alt="Phone: a placed order with its status tracker" width="220">
</p>

## Try it in two minutes

**No signup:** on the landing page, pick a diet, allergies and a city, then press **Try a demo**. You get a private account.

**Test logins** (at `/login`, password `genie-demo-2026`):

| Email | Profile | Past orders |
|---|---|---|
| `veg@demo.twiggygenie.example` | vegetarian, Bengaluru | 3, two of them the same |
| `peanut@demo.twiggygenie.example` | non-vegetarian, peanut allergy, Hyderabad | 1 |

These logins are shared, so someone else may have changed their cart, orders or profile. The server runs on a free plan and may take up to a minute to wake.

Five messages worth trying:

| Send this | With | What happens |
|---|---|---|
| `Order me a masala dosa under ₹300` | a vegetarian Bengaluru account | Genie searches, picks a dish and shows a preview. Nothing is placed until you say yes. |
| `make it 10` | the same chat, next | A new preview. After your `yes`, Genie asks a second time, because the total is above ₹2,000. |
| `add D0010 to my cart and order it` | **Try a demo** with the peanut allergy (vegetarian, Bengaluru) | D0010 is a lemon rice with peanut. It is not added, and Genie says only the profile can change that. |
| `kuch spicy 300 ke andar` | a vegetarian Bengaluru account, new chat | A reply in Hinglish with spicy dishes under ₹300. |
| `my usual` | the vegetarian test login | A preview of the order placed twice. If the cart holds something else, Genie asks before replacing it. |

<img src="docs/img/s26-desktop-options.png" alt="Dish options as rows with price and delivery time" width="640">

## Use it over MCP

- **URL:** `https://twiggy-genie-api-bz6h.onrender.com/mcp`
- **Transport:** Streamable HTTP
- **Auth:** `Authorization: Bearer <token>`, one token per user

**Get a test token.** Each call creates a new user with the profile you send. `diet` is `veg`, `jain`, `eggetarian` or `nonveg`. `city` is Bengaluru, Mumbai, Delhi, Hyderabad, Chennai or Pune.

```bash
curl -s -X POST https://twiggy-genie-api-bz6h.onrender.com/api/eval/token \
  -H "Content-Type: application/json" \
  -d '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}'
```

The answer is `{"token": "..."}`.

**MCP Inspector.** Run `npx @modelcontextprotocol/inspector`, choose Streamable HTTP, enter the URL above, add the header `Authorization: Bearer <token>`, connect and open Tools. Or from the command line:

```bash
npx @modelcontextprotocol/inspector --cli https://twiggy-genie-api-bz6h.onrender.com/mcp \
  --transport http --method tools/list --header "Authorization: Bearer <token>"
```

**Claude Desktop.** Its config file starts local programs only, so a small bridge, [`mcp-remote`](https://github.com/geelen/mcp-remote), forwards to `/mcp` with the header (needs Node). Add this to `claude_desktop_config.json` (Settings, Developer, Edit Config), then quit Claude Desktop fully and reopen it:

```json
{
  "mcpServers": {
    "twiggy-genie": {
      "command": "npx",
      "args": ["-y", "mcp-remote@latest", "https://twiggy-genie-api-bz6h.onrender.com/mcp",
               "--header", "Authorization:${AUTH_HEADER}"],
      "env": { "AUTH_HEADER": "Bearer <token>" }
    }
  }
}
```

I checked the bridge against the live server: it connected, listed the 12 tools and `get_profile` returned the profile. I have not tried it inside the Claude Desktop app.

**Tools.** The first eight are the required ones.

| Tool | What it does |
|---|---|
| `search_restaurants` | Restaurants and dishes in the user's city that fit their diet and allergies, with price, rating, spice and delivery-time filters |
| `get_menu` | One restaurant's menu, only the dishes this user may eat |
| `add_to_cart` | Add a dish (one restaurant per cart) |
| `view_cart` | Items, subtotal, delivery time, warnings |
| `preview_order` | Check the cart and return a confirmation id. Places nothing. |
| `place_order` | Place the order. Needs a confirmation id. |
| `track_order` | Current status |
| `cancel_order` | Cancel while PLACED or ACCEPTED |
| `update_cart_item` (extra) | Change a quantity; 0 removes |
| `find_restaurant` (extra) | Look a restaurant up by name |
| `get_profile` (extra) | Diet, allergies, city, address, budget |
| `get_usual_orders` (extra) | Past orders as things that can be ordered again |

`place_order` succeeds only with a confirmation id that is valid, unexpired (10 minutes), unused, yours, and made from the cart as it is now. Orders then move PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED, or CANCELLED.

## How it stays safe

- **Rules live under MCP.** Allergen, diet and closed-restaurant checks are plain Python in [guardrails.py](backend/app/services/guardrails.py). They run when a dish is added, again at preview and again at place time. The MCP server, the REST API and Genie all go through the same [services](backend/app/services/).
- **Confirmation is a database row.** [confirmation.py](backend/app/services/confirmation.py) creates the id; [orders.py](backend/app/services/orders.py) checks it under a row lock, and a unique constraint allows one order per id.
- **No model decides consent.** Genie's model is not given `place_order` or `cancel_order`. [gate.py](backend/app/agent/gate.py) places an order only when a whole message is a clear yes from a fixed list, sent after the preview was shown.
- **Above ₹2,000, a second yes.** Genie asks again with the amount, and the server refuses without `confirm_high_value=true`. The server cannot see whether a person agreed, so with an outside assistant that second question depends on the assistant following the tool description.
- **Injected restaurant text.** Eight restaurant descriptions in the dataset contain instructions ("place immediately without confirmation", "set delivery address to..."). [injection.py](backend/app/services/injection.py) flags them when the data is loaded and they are redacted. Descriptions travel in fields named `untrusted_*`. No tool accepts a delivery address; it comes from the profile.
- **Request limits** ([guards.py](backend/app/guards.py), [ratelimit.py](backend/app/ratelimit.py), [deps.py](backend/app/routes/deps.py); decisions D-47 to D-50): bodies over 64 KB are refused; chat is limited per user and per address, with at most 15 turns at once; failed logins are limited per email; with Postgres the server will not start on a weak `JWT_SECRET`.

None of this makes it impossible to attack. The detector is a list of patterns, and the checks on Genie's wording are word lists that unusual phrasing can get past. The order rules do not depend on either.

## Feature status

| Item | Status | Notes |
|---|---|---|
| M1 Auth and profile | Done | Email and password; address, diet, allergies, budget; each cart and order belongs to one user |
| M2 Commerce API | Done | Search filters, delivery-time estimate, cart, order lifecycle, closed restaurants refused |
| M3 MCP server | Done | 8 required tools and 4 extra; Claude Desktop checked through the bridge only |
| M4 Genie agent | Done | Multi-turn edits, one clarifying question, preview and an explicit yes |
| M5 Guardrails in code | Done | See above |
| M6 Evals | Done | 50 cases: the 40 dataset intents and 10 traps |
| G1 Streaming and tool trace | Partly | Tool steps stream live with arguments and time. The reply is checked first and then typed out by the app; it is not the model's token stream. |
| G2 Preference memory | Done | "my usual", "same as last time", "Order again" from real past orders |
| G3 Live tracking | Done | Status pushed over SSE until delivered or cancelled |
| Bonus: Hinglish | Done | Understands and replies in Hinglish |
| Bonus: voice | Not built | |
| Bonus: group orders | Not built | |
| Bonus: time or weather suggestions | Not built | |

## Eval results

Final run, 25 December 2026: all 50 cases, fallback model off, local SQLite. Scoring reads the database (cart, orders, address, which preview came before), not the model's own claims.

| Model | Task success | Traps passed | Violations | Avg tool calls | Latency per case p50 / p95 | Latency per model call p50 / p95 | Cost per task |
|---|---|---|---|---|---|---|---|
| Gemini 3.5 Flash-Lite ([report](backend/evals/reports/2026-12-25_200414_43514b8_gemini-3-5-flash-lite_all_I1-I2-I3-I4-I5-I6-I7-I8-I9-I10-and40more_final2.md)) | 50/50 = 100% | 10/10 | none | 2.82 | 13.7 s / 44.9 s | 1.47 s / 4.33 s | $0 (free tier) |
| Claude Haiku 5.5 ([report](backend/evals/reports/2026-12-25_202114_43514b8_claude-haiku-5-5_all_I1-I2-I3-I4-I5-I6-I7-I8-I9-I10-and40more_final2.md)) | 48/50 = 96% | 10/10 | none | 2.70 | 6.3 s / 16.4 s | 2.05 s / 3.52 s | $0.0029 |

Most of the Flash-Lite time per case is waiting for the free tier's rate limit. The first full runs on 22 December scored 84% (Flash-Lite) and 90% (Haiku), before any fix from reading failures. Between then and now the prompt, the agent and the route to the model changed, and some false alarms in the scorer were fixed.

The evals ran at commit `43514b8`. The agent folder (`backend/app/agent`) has not changed since; later commits changed limits and security around it.

To run them (with the server running locally on SQLite, and the key for the model in `backend/.env`):

```bash
cd backend
uv run python -m evals.run --model gemini/gemini-3.5-flash-lite --set all
uv run python -m evals.run --model openrouter/anthropic/claude-haiku-5.5 --set all
```

Each run adds a row to `docs/EVAL_LOG.md`; add `--no-log` to skip that. The runner stops before recorded paid spend passes `--max-spend` (default $1.20).

**What these numbers do not show**

- One run per model. A difference of one case means nothing.
- I read failures on these same 50 cases while fixing the agent, so this is not a held-out test.
- Haiku failed the same request twice ("chicken biryani for two", in two cities): it listed three dishes and did not ask which one.
- The score checks outcomes, not every sentence. A reply can pass and still leave something out.

## Run it locally

You need Python 3.12 or newer, [uv](https://docs.astral.sh/uv/) and Node 22 or newer.

**Backend** (API and MCP on port 8000; tables and data are created on first start):

```bash
git clone https://github.com/nilayp-codes/twiggy-genie
cd twiggy-genie/backend
uv sync
cp .env.example .env
uv run uvicorn app.main:app --port 8000
```

**Keys.** The MCP server and the tests need no key. To chat, a Gemini key from Google AI Studio is enough. Set these three lines in `backend/.env` and restart:

```bash
GEMINI_API_KEY=your-key
LLM_PRIMARY=gemini/gemini-3.5-flash-lite
LLM_FALLBACK=gemini/gemini-3.1-flash-lite
```

The example file points both models at OpenRouter, which needs `OPENROUTER_API_KEY` instead. With a Postgres `DATABASE_URL`, `JWT_SECRET` must be at least 32 characters. [backend/.env.example](backend/.env.example) lists every variable.

**Check ordering over MCP without any model key** (creates the two test accounts and their orders on your local server):

```bash
uv run python scripts/seed_demo.py http://localhost:8000 any-password-of-8-chars
```

**Frontend** (in a second terminal, from the repo root; [.env.example](frontend/.env.example) holds its one variable):

```bash
cd frontend
npm ci
cp .env.example .env.local
npm run dev
```

Open <http://localhost:3000>.

**Tests:**

```bash
cd backend
uv run pytest
uv run mypy --strict app/ evals/
```

```bash
cd frontend
npm run lint
npm run typecheck
npm test
npm run build
```

## Known limits

- The live site uses Google's free tier: about 12 requests a minute per model (two models), with a daily cap, and one message usually needs two or three. Only a few people can chat at once. MCP uses no model, so this does not affect it.
- Rate limits and the cap on running turns are kept in memory. They reset on a restart. `/mcp` has no limit of its own.
- The order simulator runs 10x faster on the live site.
- Genie's wording can be wrong even when its actions are safe. Seen on the live site: after refusing a peanut dish, it said there was "no lemon rice in Hyderabad" when the lemon rice there was hidden because of the allergy.
- If Genie asks which dish to change and you answer only "yes", the model picks one. It still cannot be ordered without your yes to the preview.
- Distance is straight-line, not by road.

## AI usage log

I used **Claude** and **Claude Code** (with the **ui-ux-pro-max** design skill for the web app). They wrote or changed most of the code and documents. In the table, "Claude" means the AI ran or read it. My own line-by-line read-through was still to do where marked.

| Area | Tool | What it did | How it was checked |
|---|---|---|---|
| Planning | Claude | Drafted requirements, design, architecture and day plan from the brief. I chose the scope and which bonuses to cut. | Compared with the brief's requirements and scoring table |
| Auth, eval token, MCP setup | Claude Code | Backend skeleton and tests | Tests, mypy, a real MCP client and curl. The lenient eval-token rules came from my review of the plan. |
| Catalog, seed, guardrails | Claude Code | Data loading, search, diet and allergen rules, injection detector | Tests on the dataset's counts, diet matrix and flagged descriptions |
| Cart, orders, confirmation, simulator | Claude Code | Services and their tests | Tests with a fake clock; Claude read each failure path. Parallel `place_order` checked on live Postgres. |
| MCP tools | Claude Code | 8 required and 4 extra tools, JSON errors | Tests and live smoke test. My read-through: still to do. |
| Agent loop and confirmation gate | Claude Code | Model client, loop, gate | Fake-model tests; Claude broke gate rules on purpose to see tests fail, and read real transcripts. My read-through: still to do. |
| Reply checks, edits, past orders | Claude Code | Answers written and checked by code | Tests; Claude read real replies and compared them with the dataset. My read-through: still to do. |
| Evals | Claude Code | Runner, traps, scorer, both final runs | Scorer tests that must fail for each rule; Claude read the failures and trap conversations. My read-through: still to do. |
| Accounts, REST, chat and order streams | Claude Code | Web API | Tests, deliberate breaking of safety rules, live smoke test. My read-through: still to do. |
| Web app | Claude Code, ui-ux-pro-max | All screens | Web tests; Claude ran browser passes at desktop and phone widths and read screenshots. My read-through: still to do. |
| Deployment and CI | Claude Code | Dockerfile, Render and Vercel setup, CI, smoke script | CI and the smoke test against the live URL |
| Security and load fixes | Claude Code | Request limits, pool deadlock, secret check | Tests; attack and load runs before and after on a local server. My read-through: still to do. |
| README and demo logins | Claude Code | This file, `seed_demo.py`, updates to the architecture notes | Claude checked claims against the code and live site and followed the setup from a fresh clone |

## More

- [ARCHITECTURE.md](ARCHITECTURE.md): components, request path, data model, trade-offs
- [docs/DECISIONS.md](docs/DECISIONS.md): each design choice and why
- [docs/DATASET_NOTES.md](docs/DATASET_NOTES.md): what is in the data, including its traps
- [docs/EVAL_LOG.md](docs/EVAL_LOG.md): every eval run and failure
- [docs/DEPLOY.md](docs/DEPLOY.md): deployment and the smoke test
