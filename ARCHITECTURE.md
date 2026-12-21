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
