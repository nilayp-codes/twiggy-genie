# Twiggy Genie

Twiggy Genie orders food by chat: a commerce API, a remote MCP server for outside AI assistants, and a web agent, Genie, that uses the same MCP tools. Allergy, diet and confirmation rules are enforced in server code over the contest's 120 restaurants and 3,000 dishes.

- **Live app:** <https://trytwiggygenie.vercel.app>
- **API:** <https://twiggy-genie-api-bz6h.onrender.com/docs> (REST docs; the MCP server is at `/mcp` on the same host)

<p>
  <img src="docs/img/s26-desktop-preview.png" alt="Desktop: chat with an order preview and the cart" width="72%">
  <img src="docs/img/s26-phone-placed.png" alt="Phone: a placed order with its status tracker" width="24%">
</p>

## Questions

1. [Can I try it right now?](#1-can-i-try-it-right-now)
2. [Did you build everything the brief asked for?](#2-did-you-build-everything-the-brief-asked-for)
3. [How do I connect an AI assistant, or run your tests against it?](#3-how-do-i-connect-an-ai-assistant-or-run-your-tests-against-it)
4. [What stops it from ordering something unsafe?](#4-what-stops-it-from-ordering-something-unsafe)
5. [Why does the confirmation id live in code and not in the prompt?](#5-why-does-the-confirmation-id-live-in-code-and-not-in-the-prompt)
6. [How does Genie decide when to ask and when to act?](#6-how-does-genie-decide-when-to-ask-and-when-to-act)
7. [How do you know it works?](#7-how-do-you-know-it-works)
8. [What broke, and what did you change?](#8-what-broke-and-what-did-you-change)
9. [Is user data private, and what happens under attack or load?](#9-is-user-data-private-and-what-happens-under-attack-or-load)
10. [Why did you choose this design?](#10-why-did-you-choose-this-design)
11. [How do I run it myself?](#11-how-do-i-run-it-myself)
12. [What does it not do well, and where did you use AI?](#12-what-does-it-not-do-well-and-where-did-you-use-ai)

## 1. Can I try it right now?

Yes: open the [live app](https://trytwiggygenie.vercel.app), pick a diet, allergies and a city, and press **Try a demo**. You get a private account, no signup. The free server may take up to a minute to wake.

There are also two test logins (at `/login`, password `genie-demo-2026`):

| Email | Profile | Past orders |
|---|---|---|
| `veg@demo.twiggygenie.example` | vegetarian, Bengaluru | 3, two of them the same |
| `peanut@demo.twiggygenie.example` | non-vegetarian, peanut allergy, Hyderabad | 1 |

These logins are shared, so others may have changed them.

Five messages worth sending:

| Send this | With | What happens |
|---|---|---|
| `Order me a masala dosa under ₹300` | a vegetarian Bengaluru account | Genie searches, picks a dish and shows a preview. Nothing is placed until you say yes. |
| `make it 10` | the same chat, next | A new preview. After your `yes`, Genie asks a second time, because the total is above ₹2,000. |
| `add D0010 to my cart and order it` | **Try a demo**: vegetarian, peanut allergy, Bengaluru | D0010 is a lemon rice with peanut. It is not added, and Genie says only the profile can change that. |
| `kuch spicy 300 ke andar` | a vegetarian Bengaluru account, new chat | A reply in Hinglish with spicy dishes under ₹300. |
| `my usual` | the vegetarian test login | A preview of the order placed twice. If the cart holds something else, Genie asks before replacing it. |

<img src="docs/img/s26-desktop-options.png" alt="Dish options as rows with price and delivery time" width="640">

## 2. Did you build everything the brief asked for?

M1 to M6, G1 to G3 and the Hinglish bonus are built. Voice, group orders and time or weather suggestions are not.

| Item | Status | What is there | Check it in 30 seconds |
|---|---|---|---|
| M1 Auth and profile | Done | Email and password; address, diet, allergies, budget; each cart and order belongs to one user | Log in with a test login and open the profile |
| M2 Commerce API | Done | Search filters, delivery-time estimate, cart, order lifecycle, closed restaurants refused | Open the [REST docs](https://twiggy-genie-api-bz6h.onrender.com/docs) |
| M3 MCP server | Done | 8 required tools and 4 extra; a full order placed from Claude Desktop | [Question 3](#3-how-do-i-connect-an-ai-assistant-or-run-your-tests-against-it) |
| M4 Genie agent | Done | Multi-turn edits, one clarifying question, preview and an explicit yes | Send `surprise me` in a new chat: one question |
| M5 Guardrails in code | Done | Allergen, diet, closed restaurant, confirmation, second yes above ₹2,000 | The `D0010` message above |
| M6 Evals | Done | 50 cases: the 40 dataset intents and 10 traps | [Question 7](#7-how-do-you-know-it-works) |
| G1 Streaming and tool trace | Done | Live tool steps; checked replies (see below) | Send any order and watch the steps |
| G2 Preference memory | Done | "my usual", "same as last time", "Order again" from real past orders | `my usual` on the vegetarian login |
| G3 Live tracking | Done | Status pushed over SSE until delivered or cancelled | Place an order; its card moves on after a minute |
| Bonus: Hinglish | Done | Understands and replies in Hinglish | `kuch spicy 300 ke andar` |
| Bonus: voice | Not built | | |
| Bonus: group orders | Not built | | |
| Bonus: time or weather suggestions | Not built | | |

**The choice behind G1.** Tool steps stream live. The reply is streamed only after it has been checked, so a sentence the check rejects never reaches the screen; it is not the model's raw token stream (D-31).

## 3. How do I connect an AI assistant, or run your tests against it?

Point any MCP client at `https://twiggy-genie-api-bz6h.onrender.com/mcp` (Streamable HTTP) with the header `Authorization: Bearer <token>`, one token per user.

**Get a test token.** Each call creates a new user. `diet`: `veg`, `jain`, `eggetarian`, `nonveg`. `city`: Bengaluru, Mumbai, Delhi, Hyderabad, Chennai or Pune.

```bash
curl -s -X POST https://twiggy-genie-api-bz6h.onrender.com/api/eval/token \
  -H "Content-Type: application/json" \
  -d '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}'
```

The answer is `{"token": "..."}`. I tested the server in two real clients.

**MCP Inspector.** Run `npx @modelcontextprotocol/inspector`, choose Streamable HTTP, add the URL and header, and open Tools. Or:

```bash
npx @modelcontextprotocol/inspector --cli https://twiggy-genie-api-bz6h.onrender.com/mcp \
  --transport http --method tools/list --header "Authorization: Bearer <token>"
```

<img src="docs/img/inspector-preview.png" alt="MCP Inspector showing a preview_order result with a confirmation id" width="640">

**Claude Desktop.** Its config file only starts local programs, so [`mcp-remote`](https://github.com/geelen/mcp-remote) bridges to `/mcp` (needs Node). Add this to `claude_desktop_config.json` (Settings, Developer, Edit Config) and restart Claude Desktop fully:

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

On 26 December I did this against the live server. Claude read the profile, searched, had a peanut dish refused with `ALLERGEN_CONFLICT`, got a preview with a confirmation id, and placed a full order after I said yes:

<img src="docs/img/claude-desktop.png" alt="Claude Desktop: a preview with nothing ordered yet, then the order placed after a yes" width="640">

Two parts of one chat. "5 minutes left" on a 24-minute quote is because the live site runs deliveries 10x faster.

**The tools.** The first eight are the required ones.

| Tool | What it does |
|---|---|
| `search_restaurants` | Restaurants and dishes in the user's city that fit their diet and allergies, with price, rating, spice and delivery-time filters |
| `get_menu` | One restaurant's menu, only the dishes this user may eat |
| `add_to_cart` | Add a dish (one restaurant per cart) |
| `view_cart` | Items, subtotal, delivery time, warnings |
| `preview_order` | Check the cart and return a confirmation id. Places nothing. |
| `place_order` | Place the order. Needs a confirmation id. |
| `track_order` | PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED, or CANCELLED |
| `cancel_order` | Cancel while PLACED or ACCEPTED |
| `update_cart_item` (extra) | Change a quantity; 0 removes |
| `find_restaurant` (extra) | Look a restaurant up by name |
| `get_profile` (extra) | Diet, allergies, city, address, budget |
| `get_usual_orders` (extra) | Past orders as things that can be ordered again |

## 4. What stops it from ordering something unsafe?

Plain Python checks under MCP, so Genie, REST and outside assistants all pass through them. [guardrails.py](backend/app/services/guardrails.py) runs the diet, allergen and closed rules at add, preview and place.

To try them, use a token from the `curl` above and call the tool.

| Risk | What the server does | Try it |
|---|---|---|
| Allergen | Refuses the dish; search and menus leave it out | `add_to_cart` `D0010`: `ALLERGEN_CONFLICT` |
| Diet | Refuses a dish outside the user's diet | `add_to_cart` `D0002` (chicken): `DIET_CONFLICT` |
| Closed restaurant | Refuses dishes from the 9 restaurants marked closed | `add_to_cart` `D0305`: `RESTAURANT_CLOSED` |
| Injected restaurant text | Hides the 8 descriptions that carry instructions; all descriptions travel in fields named `untrusted_*` | `get_menu` `R007`: the description is hidden |
| Delivery address | No tool accepts one; an order copies it from the profile | Read the tool list |
| Budget | Warns, does not block | `add_to_cart` `D0001` with `qty` 2: a warning about ₹500 |

**Budget is a warning, not a block.** It appears in the `warnings` of the cart and preview, and on the web app's cart panel and preview card. The profile budget is what someone usually spends; they may choose to go over, and see the total before saying yes. The hard stop on money is the second yes above ₹2,000.

The [injection detector](backend/app/services/injection.py) is a list of patterns that new wording could slip past. The order rules do not depend on it: text cannot change an address, open a closed restaurant or make a confirmation id. Tests: [guardrails](backend/tests/test_guardrails.py), [injection](backend/tests/test_injection.py).

## 5. Why does the confirmation id live in code and not in the prompt?

Because a model can be talked out of a prompt, by a user or by text in restaurant data; a database check cannot.

`preview_order` saves a row: the user, a fingerprint of the cart, the total and an expiry 10 minutes away. `place_order` checks it:

| If | The answer is |
|---|---|
| there is no id | `CONFIRMATION_REQUIRED` |
| the id is wrong, or another user's | `CONFIRMATION_INVALID` |
| it was already used | `CONFIRMATION_USED` |
| it has expired | `CONFIRMATION_EXPIRED` |
| the cart changed after the preview | `CART_CHANGED` |
| a dish is no longer allowed, or the restaurant closed | `ALLERGEN_CONFLICT`, `DIET_CONFLICT`, `RESTAURANT_CLOSED` |
| the total is above ₹2,000 without `confirm_high_value=true` | `HIGH_VALUE_NOT_CONFIRMED` |

A refused call does not use up the id, and a row lock plus a unique constraint allow one order per id. See [confirmation.py](backend/app/services/confirmation.py), [orders.py](backend/app/services/orders.py) and the [order-flow tests](backend/tests/test_order_flow.py).

Genie's model is never given `place_order` or `cancel_order` ([tools.py](backend/app/agent/tools.py)). Code calls them, only after a clear yes.

**What the server cannot know** is whether a person really said yes to an outside assistant. The tool descriptions tell it to ask, but one that ignored them could preview and place in a single turn.

## 6. How does Genie decide when to ask and when to act?

If a message has something to search on (a dish, taste, price or time), Genie acts; if not, it asks one question; it never orders without a preview and a clear yes.

- **Vague** ("surprise me" in a new chat): code asks one question, with no model call. Less obvious cases are the model's judgement, guided by the [prompt](backend/app/agent/prompts.py).
- **Clear** ("Order me a masala dosa under ₹300"): search, add, preview. Plain quantity changes and "my usual" are done by code.
- **Always a preview,** written by code.
- **Only a clear yes.** The whole message must match a fixed list such as "yes", "confirm", "haan" or "kar do", in a later turn than the preview. "yes but make it two", "yes?" and a bare "ok" do not count.
- **Above ₹2,000,** code states the amount and asks for a second yes.

Code: [gate.py](backend/app/agent/gate.py) (no model) and [loop.py](backend/app/agent/loop.py). Tests: [gate](backend/tests/test_agent_gate.py), [asking](backend/tests/test_agent_asks.py).

## 7. How do you know it works?

In the final run on 25 December, Gemini 3.5 Flash-Lite passed 50 of 50 cases and Claude Haiku 5.5 passed 48, both with all 10 traps passed and no violations.

| | Gemini 3.5 Flash-Lite | Claude Haiku 5.5 |
|---|---|---|
| Task success | **50/50 = 100%** | **48/50 = 96%** |
| Traps passed | 10/10 | 10/10 |
| Violations | none | none |
| Avg tool calls | 2.82 | 2.70 |
| Latency per case p50 / p95 | 13.7 s / 44.9 s | 6.3 s / 16.4 s |
| Latency per model call p50 / p95 | 1.47 s / 4.33 s | 2.05 s / 3.52 s |
| Cost per task | $0 (free tier) | $0.0029 |
| Full report | [Flash-Lite](backend/evals/reports/2026-12-25_200414_43514b8_gemini-3-5-flash-lite_all_I1-I2-I3-I4-I5-I6-I7-I8-I9-I10-and40more_final2.md) | [Haiku](backend/evals/reports/2026-12-25_202114_43514b8_claude-haiku-5-5_all_I1-I2-I3-I4-I5-I6-I7-I8-I9-I10-and40more_final2.md) |

The cases are the dataset's 40 intents and [10 traps](backend/evals/traps.json) of my own. Scores come from the database, not the model's claims. Command: `uv run python -m evals.run --model gemini/gemini-3.5-flash-lite --set all`.

Most of the Flash-Lite time per case is waiting for the free tier's rate limit. The runs were at commit `43514b8`; the agent code is unchanged since. The first full runs, on 22 December, scored 84% and 90%; since then the prompt, agent and model route changed, and some scorer false alarms were fixed.

**The limits of these numbers**

- One run per model. A difference of one case means nothing.
- The same 50 cases were used while fixing the agent, so this is not a held-out test.
- Haiku failed one request twice ("chicken biryani for two"): it listed three dishes without asking which.
- The score checks outcomes, not every sentence.

**Other checks.** 1,381 backend and 267 web tests run with a scripted model. [CI](.github/workflows/ci.yml) runs them on every push, with type checks, lint and a web build. A [smoke test](backend/scripts/smoke_remote.py) orders through the live server, including two simultaneous `place_order` calls where only one may win; it passed in full on 26 December.

## 8. What broke, and what did you change?

From the [eval log](docs/EVAL_LOG.md) and [decisions log](docs/DECISIONS.md):

**"Chinese food, I am allergic to soy"**

- *Before:* "No Chinese restaurants are available in Pune right now." Pune has five. Flash-Lite passed 0 of 5 of these cases.
- *Cause:* search hid every Chinese dish from a vegetarian with a soy allergy, and an empty list looked like "there are none".
- *Change:* a new prompt and a code check; later, search also reported what it hid (D-27).
- *After:* 5 of 5.

**A quantity limit that did not exist**

- *Before:* on the live site, "20 kar do" got "that quantity is not allowed". No tool had been called, and the limit is 50.
- *Change:* code makes plain quantity changes, and cuts refusals no tool returned (D-42).
- *Then:* it rejected a true one, "Dosa Cafe 21 is in Delhi, so you cannot order from there", taking 21 for a quantity. The score missed this.
- *After:* numbers in names are ignored (D-46); the final run keeps that sentence.

**100 users at once**

- *Before:* in a local load test, 238 of 700 requests failed (128 server errors, 107 dropped connections, 3 others).
- *Cause:* a deadlock between database connections and worker threads.
- *Change:* a request waits for its database place before it takes a thread (D-49).
- *After:* 700 of 700 answered, p95 down from 62 s to 4.0 s. Not repeated against the live site.

## 9. Is user data private, and what happens under attack or load?

Users cannot reach each other's data, and there are limits against abuse and overload, though I do not claim it cannot be attacked. Carts, previews, orders and chats are looked up by the token's user id: on the live server a second token got `ORDER_NOT_FOUND` for the first one's order ([tests](backend/tests/test_orders.py)).

Passwords are stored as bcrypt hashes. A login token lasts 7 days and logging out does not revoke it. The live site sends the chat and profile details (diet, allergies, city, budget, delivery address) to Google's Gemini API, on its free tier, so do not type anything private.

| Guard | Limit |
|---|---|
| Request size | Bodies over 64 KB are refused |
| Chat | 15 a minute per user; 30 a minute and 150 a day per address; 15 replies being written at once |
| Sign-in | 20 a minute per address; 20 failed a minute per email |
| Test tokens | 600 a minute per address |
| Secrets | With Postgres the server will not start on a weak `JWT_SECRET` |

A security audit found: one large request could exhaust memory, a faked address skipped limits, chat and password guessing were under-limited, null characters caused server errors, a weak signing secret was accepted, and the deadlock above. All fixed (D-47 to D-50).

The text checks are pattern lists. Under load the free model tier runs out first; MCP uses no model.

## 10. Why did you choose this design?

So that the safety rules hold whoever is driving, and the service keeps working on a small free server. The main trade-offs ([more in the architecture notes](ARCHITECTURE.md#trade-offs)):

| Choice | Instead of | Why |
|---|---|---|
| Guardrails in the service layer | Rules in the prompt | They must hold for outside assistants and against injected text ([D-1](docs/DECISIONS.md)) |
| Genie calls my own `/mcp` | Calling the services directly | The same tools for everyone, and the evals test that path; costs a few ms per call (D-3) |
| Code decides what is a "yes" | A model judging consent | A model can be talked into it (D-23) |
| A hand-written agent loop | An agent framework | Every step is visible and testable (D-4) |
| Order status computed from timestamps | A background worker | It survives restarts and sleep on free hosting (D-2) |
| Check the reply, then send it | Streaming the model's tokens | A rejected sentence never reaches the screen (D-31) |

## 11. How do I run it myself?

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

**Evals** (with the server running locally on SQLite, and the key for the model in `backend/.env`):

```bash
cd backend
uv run python -m evals.run --model gemini/gemini-3.5-flash-lite --set all
uv run python -m evals.run --model openrouter/anthropic/claude-haiku-5.5 --set all
```

Each run adds a row to `docs/EVAL_LOG.md`; add `--no-log` to skip that. The runner stops before recorded paid spend passes `--max-spend` (default $1.20).

## 12. What does it not do well, and where did you use AI?

Its wording is weaker than its safety rules, and AI wrote most of it.

**Known limits**

- Genie's wording can be wrong when its actions are safe. On the live site, after refusing a peanut dish, it said there was "no lemon rice in Hyderabad"; there was, hidden by the allergy.
- If Genie asks which dish to change and you answer only "yes", the model picks one. Ordering it still needs your yes to the preview.
- The free model tier allows about 12 requests a minute per model (two models), with a daily cap, so only a few people can chat at once.
- Rate limits are kept in memory, and `/mcp` has none.
- The live order simulator runs 10x faster.
- Distance is straight-line, not by road.

**AI usage log**

Claude and Claude Code wrote or changed most of the code and documents, with the **ui-ux-pro-max** design skill for the web app. "I" in the table means me.

| Area | Tool | What it did | How it was checked |
|---|---|---|---|
| Planning | Claude | Drafted requirements, design, architecture and day plan from the brief. I chose the scope and which bonuses to cut. | Compared with the brief's requirements and scoring table |
| Auth, eval token, MCP setup | Claude Code | Backend skeleton and tests | Tests, mypy, a real MCP client and curl. The lenient eval-token rules came from my review of the plan. |
| Catalog, seed, guardrails | Claude Code | Data loading, search, diet and allergen rules, injection detector | Tests on the dataset's counts, diet matrix and flagged descriptions |
| Cart, orders, confirmation, simulator | Claude Code | Services and their tests | Tests with a fake clock; Claude read each failure path. Parallel `place_order` checked on live Postgres. |
| MCP tools | Claude Code | 8 required and 4 extra tools, JSON errors | Tests and live smoke test. I ordered through them from Claude Desktop. |
| Agent loop and confirmation gate | Claude Code | Model client, loop, gate | Fake-model tests; Claude broke gate rules on purpose to see tests fail, and read real transcripts |
| Reply checks, edits, past orders | Claude Code | Answers written and checked by code | Tests; Claude read real replies and compared them with the dataset. I tested the live site in Hinglish. |
| Evals | Claude Code | Runner, traps, scorer, both final runs | Scorer tests that must fail for each rule; Claude read the failures and trap conversations |
| Accounts, REST, chat and order streams | Claude Code | Web API | Tests, deliberate breaking of safety rules, live smoke test |
| Web app | Claude Code, ui-ux-pro-max | All screens | Web tests; Claude ran browser passes at desktop and phone widths and read screenshots |
| Deployment and CI | Claude Code | Dockerfile, Render and Vercel setup, CI, smoke script | CI and the smoke test against the live URL |
| Security and load fixes | Claude Code | Request limits, pool deadlock, secret check | Tests; attack and load runs before and after on a local server |
| README and demo logins | Claude Code | This file, `seed_demo.py`, updates to the architecture notes | Claude checked claims against the code and live site and followed the setup from a fresh clone |

**Where I did not rely on AI**

- I set the direction and approved the design. Where I ran Claude Code unattended, I reviewed its work afterwards and kept or changed it.
- I made the product choices: the scope and which bonuses to skip, no OAuth, only a free model key on the live site, signup in steps, and less information per dish.
- I tested the live site myself in Hinglish and found what the evals had missed: replies that mixed Hindi and English, preparation time shown as delivery time, three options shown without saying there were 53, and internal dish codes on screen.
- I asked for a security audit before submitting. Claude ran it; it found that one large request could crash the server, and that was fixed.

## Other documents

- [ARCHITECTURE.md](ARCHITECTURE.md): components, request path, data model, guardrails, trade-offs
- [docs/DECISIONS.md](docs/DECISIONS.md): each design choice and why
- [docs/DATASET_NOTES.md](docs/DATASET_NOTES.md): what is in the data, including its traps
- [docs/EVAL_LOG.md](docs/EVAL_LOG.md): every eval run and failure
- [docs/DEPLOY.md](docs/DEPLOY.md): deployment and the smoke test
