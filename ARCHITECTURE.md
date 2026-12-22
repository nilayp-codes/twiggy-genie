# Architecture: Twiggy Genie

How Twiggy Genie is put together: components, request path, data model and trade-offs. Design decisions are logged in `docs/DECISIONS.md`; dataset facts in `docs/DATASET_NOTES.md`.

## Diagram
```
 ┌─────────────────────────┐        ┌──────────────────────────────┐
 │ Claude Desktop / Cursor │        │  Genie web app (Next.js)     │
 │ / MCP Inspector         │        │  chat · tool trace · cart    │
 └───────────┬─────────────┘        └──────────────┬───────────────┘
             │ MCP Streamable HTTP                  │ REST + SSE (JWT)
             │ Bearer <user token>                  │
 ┌───────────▼──────────────────────────────────────▼───────────────┐
 │                    FastAPI backend (one service)                 │
 │                                                                  │
 │  /mcp  MCP server ◄───── MCP client ◄── Genie agent loop         │
 │   8 tools (thin)          (user token)   LiteLLM → Gemini /      │
 │        │                                 fallback model          │
 │        ▼                                                          │
 │  Service layer: catalog · ETA · cart · confirmation · orders     │
 │                 guardrails (allergen, diet, budget, closed,       │
 │                 ownership)   simulator = f(timestamps, now)       │
 │                                                                  │
 │  /api/auth  /api/eval/token  /api/chat (SSE)  /api/orders/:id/stream (SSE)
 └───────────────────────────────┬──────────────────────────────────┘
                                 ▼
                     Postgres (Neon): users, restaurants, dishes,
                     carts, cart_items, confirmations, orders, messages
```

## Request path: "order something spicy under ₹300, veg, no peanuts"
1. Browser → `POST /api/chat` (SSE).
2. Agent loop → LLM picks `search_restaurants(spice_min=3, max_price=300, max_eta_min=30)`.
3. Agent → MCP client → `/mcp` with the user's token → tool → service layer. Diet and allergen filters apply **in code**.
4. User picks a dish → `add_to_cart` (guardrails again) → `preview_order` → confirmation id saved in the DB.
5. User says "yes" → the agent's confirm gate checks the previous turn showed that preview → `place_order(id)` → server checks id, expiry, cart hash, guardrails → order.
6. Chat subscribes to `/api/orders/:id/stream` → status events until DELIVERED.

## Genie agent and the confirmation gate
Genie is a hand-written loop (`backend/app/agent/`). One user message is one call: `run_turn(state, text)`. The whole conversation lives in one JSON-serialisable state object (history, the user's profile, the limits they stated, the open preview, an open cancel question), so any server instance can continue it.

- **Tools.** The agent is an MCP client of our own `/mcp`, signed in as the user. The model sees the tools exactly as `tools/list` describes them, except `place_order` and `cancel_order`, plus a local `request_cancel`. It can add to the cart and ask for a preview, but it cannot place or cancel anything.
- **Confirmation flow.** `preview_order` makes a one-use id (10 minutes, tied to the cart contents). Code stores it, writes the preview itself from the server's fields and asks. Placing needs the stored id **and** a user message that is, as a whole, a clear yes (a fixed list such as "yes", "confirm", "haan", "kar do"), sent in a later turn than the preview. "yes but make it two", "yes?" and a bare "ok" are not a yes and get asked again. No model decides consent. A cart change voids the preview; an expired one is replaced by a fresh preview and a new question. Above Rs 2,000 a second yes is needed, after code states the amount. The server checks all of this again: `place_order` refuses a missing, wrong, used, expired or stale id.
- **Limits.** If the user says "under 300" or "within 30 minutes", the search arguments carry it and code remembers it. At preview, a total or delivery time over the limit is flagged in plain words ("44 min, over your 35 min limit"); the user may still say yes.
- **Ask or act.** Enough to search on (a dish, cuisine, taste, price or time): act. Otherwise exactly one question, no tool calls. "Order ..." with a specific enough request: pick the best match, add it, preview. Something that does not exist (no biryani in Pune, no "Spice House 7"): say so and offer real options; never infer cuisine from a restaurant's name; never choose a "similar" name for the user.
- **Untrusted text.** Restaurant descriptions arrive in `untrusted_*` fields and are data. The server already redacts the known injections, and nothing the model reads can place an order, change the address (no tool accepts one) or skip the preview.
- **Limits of one turn.** At most 8 tool rounds per message, then a fixed message. An LLM outage, a spent budget or a failed tool ends the turn with a clear message, never a crash.
- **Models.** LiteLLM: Gemini 3.5 Flash-Lite first (OpenRouter locally, Google's free tier on Render, throttled to 12 requests a minute), Claude Haiku 5.5 on OpenRouter as the fallback after retries (2, 4, 8 s) or when the daily free quota is gone. Evals turn the fallback off.

## Data model
Key points: one cart per user, one restaurant per cart; confirmations are DB rows tied to a cart hash; every table with user data is filtered by `user_id` taken from the token.

## Trade-offs
| Decision | Chosen | Gave up | Why |
|---|---|---|---|
| Where guardrails live | Service layer, under MCP | Prompt-only rules | Must hold for outside assistants and against injected text |
| Agent → tools | Agent calls our own `/mcp` as a client | Calling services directly in-process | "Same MCP tools" for real; evals cover the MCP path too. Costs a few ms per call. |
| Simulator | Status computed from timestamps | Background worker | Survives restarts and sleep on free hosting; same result for the same timestamps; testable |
| Push channel | SSE | WebSockets | One-way is enough; simpler; works through proxies with headers |
| Agent framework | Hand-written loop | LangGraph / Agents SDK | Every step is visible and testable; fewer moving parts and dependencies |
| Hosting | One Render service + Neon + Vercel | Several services / serverless | One free-hours budget; long-lived SSE and MCP connections |
| Migrations | `create_all` + seed | Alembic | Schema fixed early; less setup |

## Known limits
Fill this in honestly before submitting (e.g. distance is straight-line, not road; the ₹2,000 threshold is fixed; tested LLMs listed).
