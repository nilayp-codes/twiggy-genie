# Architecture: Twiggy Genie

How Twiggy Genie is put together: components, request path, data model and trade-offs. Design decisions are logged in `docs/DECISIONS.md`; dataset facts in `docs/DATASET_NOTES.md`.

## Diagram
```
 ┌─────────────────────────┐        ┌──────────────────────────────┐
 │ Any MCP client          │        │  Genie web app (Next.js)     │
 │ (Inspector, Claude      │        │  chat · tool trace · cart    │
 │  Desktop via mcp-remote)│        │                              │
 └───────────┬─────────────┘        └──────────────┬───────────────┘
             │ MCP Streamable HTTP                 │ REST + SSE (JWT)
             │ Bearer <user token>                 │
 ┌───────────▼─────────────────────────────────────▼────────────────┐
 │                 FastAPI backend (one service)                    │
 │                                                                  │
 │  /mcp  MCP server ◄───── MCP client ◄── Genie agent loop         │
 │   8 required tools        (user token)   LiteLLM → Gemini /      │
 │   + 4 extra (thin)                       fallback model          │
 │        │                                                         │
 │        ▼                                                         │
 │  Service layer: catalog · ETA · cart · confirmation · orders     │
 │                 reorder · accounts                               │
 │                 guardrails (allergen, diet, closed)              │
 │                 simulator = f(timestamps, now)                   │
 │                                                                  │
 │  REST: /api/auth  /api/eval/token  /api/profile  /api/restaurants│
 │        /api/catalog  /api/cart  /api/orders  (+ /{id}/stream SSE)│
 │        /api/chat (SSE)  /api/conversations  /health  /ping       │
 └───────────────────────────────┬──────────────────────────────────┘
                                 ▼
                     Postgres (Neon; SQLite locally)
```

## Request path: "order something spicy under ₹300, veg, no peanuts"
1. Browser → `POST /api/chat` (SSE).
2. Agent loop → LLM picks `search_restaurants(spice_min=3, max_price=300, max_eta_min=30)`.
3. Agent → MCP client → `/mcp` with the user's token → tool → service layer. Diet and allergen filters apply **in code**.
4. User picks a dish → `add_to_cart` (guardrails again) → `preview_order` → confirmation id saved in the DB.
5. User says "yes" → the agent's confirm gate checks the previous turn showed that preview → `place_order(id)` → server checks id, expiry, cart hash, guardrails → order.
6. The order card follows `GET /api/orders/{id}/stream` until the order is delivered or cancelled.

## Guardrails
They are plain Python in `backend/app/services/`, so REST, `/mcp` and Genie all pass through them. `guardrails.py` holds the diet, allergen and closed rules; they run at `add_to_cart`, again at `preview_order` and again at `place_order`.

| Rule | What the server does |
|---|---|
| Allergens | A dish tagged with one of the user's allergens is refused (`ALLERGEN_CONFLICT`); search and menus leave it out and count it as hidden |
| Diet | `veg`: veg dishes. `jain`: veg dishes marked Jain-friendly. `eggetarian`: veg and egg. `nonveg`: everything. Otherwise `DIET_CONFLICT` |
| Closed restaurant | `is_open == false` refuses the order; opening hours are shown, not enforced (D-6) |
| City | A dish or restaurant in another city cannot be added |
| One restaurant per cart | A second restaurant needs `replace_cart=true` |
| Quantity | 1 to 50 per dish |
| Ownership | Carts, confirmations, orders and chats are looked up by the user id in the token; someone else's looks like an unknown one |
| Budget | A warning only, never a block |
| Above Rs 2,000 | `place_order` also needs `confirm_high_value=true` |

## Delivery time and order status
**Delivery time** = the longest prep time in the cart + travel + 5 minutes for pickup. Travel is the straight-line distance from the restaurant to the user at 18 km/h, rounded up to whole minutes (`services/eta.py`).

**Status** is not stored. `services/simulator.py` computes it from the time since the order was placed, so a restart changes nothing and no background job is needed.

| Minutes after placing | Status |
|---|---|
| 0 to 1 | PLACED |
| 1 to 3 | ACCEPTED |
| 3 to the prep time | PREPARING |
| then, for the travel time | OUT_FOR_DELIVERY |
| after that | DELIVERED |

An order can be cancelled only while PLACED or ACCEPTED. `SIM_SPEED` speeds up only the part after minute 3, so the cancel window stays 3 real minutes (D-19); the live site uses 10.

## Genie agent and the confirmation gate
Genie is a hand-written loop (`backend/app/agent/`). One user message is one call: `run_turn(state, text)`. The whole conversation lives in one JSON-serialisable state object (history, the user's profile, the limits they stated, the open preview, an open cancel question), so any server instance can continue it.

- **Tools.** The agent is an MCP client of our own `/mcp`, signed in as the user. The model sees the tools exactly as `tools/list` describes them, except `place_order` and `cancel_order`, plus a local `request_cancel`. It can add to the cart and ask for a preview, but it cannot place or cancel anything.
- **Confirmation flow.** `preview_order` makes a one-use id (10 minutes, tied to the cart contents). Code stores it, writes the preview itself from the server's fields and asks. Placing needs the stored id **and** a user message that is, as a whole, a clear yes (a fixed list such as "yes", "confirm", "haan", "theek hai", "kar do"), sent in a later turn than the preview. "yes but make it two", "yes?" and a bare "ok" are not a yes and get asked again. No model decides consent. A cart change voids the preview; an expired one is replaced by a fresh preview and a new question. Above Rs 2,000 a second yes is needed, after code states the amount. The server does not depend on the agent for the id: `place_order` refuses a missing, wrong, used, expired or stale one, and a total above Rs 2,000 without `confirm_high_value=true`.
- **Limits.** If the user says "under 300" or "within 30 minutes", the search arguments carry it and code remembers it. At preview, a total or delivery time over the limit is flagged in plain words ("44 min, over your 35 min limit"); the user may still say yes. Limits end when the order is placed or declined, and the first search of a turn with an empty cart starts a new request; the active limits are in the system prompt every round.
- **Cart changed outside the chat** (D-41). The agent reads the cart at the start of every turn. A "yes" to a preview of a different cart gives a fresh preview, and "See updated order" previews the current cart without a model call. Both still need their own yes.
- **Edits code makes itself** (D-42). A plain quantity change ("make it 20", "20 kar do", "3 plates") and the dish picked after "Something else" are run by code: the tool calls, then a preview that still needs a yes. With more than one possible dish, code asks which. A reply that says something is not allowed or limited, when no tool returned that error, is rewritten once, then cut. A plain "cannot" with no amount in it is left alone when a lookup found nothing, the place is in another city or the cart is empty (D-46).
- **Something else** (D-43). With food in the cart, code offers up to 3 dishes of the same kind or cuisine at a similar price, within the limits given in the chat, with no model call (`similar.py`).
- **Rows and buttons as data** (D-41). Next to the full text, the chat stream sends `options` (dish rows with their veg type) and `quick` (at most four replies code knows will lead somewhere). A client that ignores both still shows the whole reply.
- **One question on screen.** When code asks "Shall I place this order?", the model's own text is cut at its first question, so a "yes" can only answer the code's question.
- **Real dishes only.** Code keeps every dish id and name the tools returned. If the model's final text names an id no tool returned, or offers something ("how about", "such as") without naming a returned dish, it is asked once to rewrite, and the offending sentences are cut if it does not. An empty search result is worded as "nothing suits your diet and allergens", because the search hides dishes the user may not eat.
- **What code writes, not the model** (D-33). A line that lists a dish is rewritten from the tool's facts as "name, restaurant · price · delivery time" (at most 3), so the wait shown is the delivery time and never prep time, which the model is not even shown. If the user asks for details, code adds rating and spice level. A list in another shape (a table, a comma list) that shows more than 3 dishes with prices the model typed gets one rewrite, then code rebuilds it. The "Top 3 of N" count comes from the search result. If the user asked to order and only a list came back, code asks which one. If a cuisine the user named has nothing in the city and nothing hidden, and the reply does not say so, code says it. The preview's "Contains:" line comes from the dishes' allergen tags. Dish and restaurant ids stay in the history and the tool trace and are removed from everything the user reads. A sentence calling a dish cheaper (or "sasta") is checked against the returned prices: one rewrite, then it is cut. A message that only asks to see dishes ("options dikhao", "kya hai") cannot add to the cart or preview; one that chooses or changes something ("I'll take option 2", "swap it") is never treated that way. The code's own questions and results are written in the conversation's language (English, Hinglish or Hindi): that of the latest message that has one. "yes", "ok", "2", a short edit ("make it two", "less spicy") and a dish name have none, so they do not switch a Hinglish chat to English; an English sentence does. The model is told the language when it is Hinglish or Hindi. A note that stands for a preview in the model's history is removed if the model writes it back.
- **What code says when the model might not** (D-39). Asking for something the profile blocks ("add chicken", "peanuts are fine today") always gets a line saying what was not added, why, and that only the profile changes it. A wish with nothing to search on ("surprise me", "kuch bhi") in a fresh spot gets exactly one question and no model call. "My usual" with no past orders is said in words. "Best rated", "fastest" and "mildest" are checked against the returned numbers; in a turn that searched nothing such a sentence is cut without another model call, unless the user asked to compare. Hindi letters inside Latin text are caught, and a reply that says the cart changed when no cart tool succeeded gets one rewrite, then is cut. Desserts are not offered unless asked for.
- **No wasted call.** When the user picks a listed dish ("option 2", "the first one") and the preview opens, the turn ends there: the card is the answer, and any words the model would add are dropped anyway. The agent lists the MCP tools once per connection.
- **Profile.** `get_profile` is read at the start of every turn, so an allergen edited mid-chat reaches the next prompt; a changed profile voids a preview that is still waiting.
- **Ask or act.** Enough to search on (a dish, cuisine, taste, price or time): act. Otherwise exactly one question, no tool calls. "Order ..." with a specific enough request: pick the best match, add it, preview. Something that does not exist (no biryani in Pune, no "Spice House 7"): say so and offer real options; never infer cuisine from a restaurant's name; never choose a "similar" name for the user.
- **Untrusted text.** Restaurant descriptions arrive in `untrusted_*` fields and are data. The server already redacts the known injections, and nothing the model reads can place an order, change the address (no tool accepts one) or skip the preview.
- **Limits of one turn.** At most 8 tool rounds per message, then a fixed message. An LLM outage, a spent budget or a failed tool ends the turn with a clear message, never a crash.
- **Models.** LiteLLM. On the live site: Gemini 3.5 Flash-Lite, then Gemini 3.1 Flash-Lite, both on Google's free tier and each throttled to 12 requests a minute. Locally the same first model through OpenRouter, with Claude Haiku 5.5 as the fallback. One client serves all users: it switches to the fallback after retries, or at once when the primary would take over 5 s or its daily quota is used up. Evals turn the fallback off.

## Web chat
`POST /api/chat` (`{conversation_id?, message}`) answers with Server-Sent Events:

```
conversation  {conversation_id}
tool_start    {name, args}                  live, while the agent works
tool_end      {name, ok, summary, ms}
cart          {cart}                        after a cart change or a preview
order         {order}                       after an order is placed or cancelled
preview       {preview, notes}              no confirmation id
options       {options}                     dish rows, left out when empty
quick         {quick}                       at most 4 quick replies, left out when empty
token         {text}                        the reply, in pieces
done          {ended_by}   or   error {code, message}
```

- **The turn does not depend on the browser.** It runs as its own task and writes into a queue; the route streams the queue. A closed tab does not stop a turn halfway between placing an order and saving it.
- **Checked text only.** The reply is sent after the grounding check, not streamed from the model. Tool events are live.
- **State in the database.** The agent state (history, limits, the open preview and its confirmation id) is one JSON column and is never returned to the client. `GET /api/conversations` and `/{id}` return the displayable messages only, filtered by the user in the token.
- **One message at a time.** A second message while a turn runs gets 409. The conversation is free again before `done` is sent. A marker left by a dead server expires after 3 minutes; a turn that lost its marker cannot overwrite newer state.
- **A "yes" cannot confirm something stale.** A message that is not a yes closes the open question in the stored state before the turn runs, so a crash in that turn does not leave it open.
- **One card, not two.** With a `preview` event, the text is the model's words and the confirmation question; the items are only in the card.
- **Long chats.** The model is sent the newest whole turns up to 80,000 characters.

## Order status stream
`GET /api/orders/{id}/stream` answers with Server-Sent Events: `status {order}` at once and on every change, a heartbeat comment every 15 s, and the end of the stream at DELIVERED or CANCELLED (D-37). Status is computed from timestamps (no background job), so the stream sleeps until the next change, and re-reads at least every 10 s to catch a cancellation. A database session is open only while the row is read. At most 5 streams per user and 200 per server; above that the answer is 429 and the web app reads the order every 10 s instead. Another user's order answers 404, like an unknown one.

## Past orders: "my usual" and "Order again"
`services/reorder.py` turns past orders (cancelled ones apart) into things that can be ordered again, with today's prices and, if one cannot be ordered now, the reason: another city, a closed restaurant, a dish gone, or the current diet or allergens. "Usual" is the most often ordered combination of restaurant, dishes and quantities; "last time" is the latest.

In the chat, a message that asks for exactly that ("my usual", "same as last time", "wahi jo hamesha mangwata hoon", or the "Order again: ..." message the web app sends) is answered by code with no model call (D-38): it reads `get_usual_orders`, makes the cart hold exactly that order and previews it. Placing still needs its own "yes". Equally common orders are listed to choose from, and the chosen one is checked again before the cart is touched. Other food in the cart is replaced only after a "yes". A request with a change in it ("but less spicy") goes to the model, which can read the same tool.

`GET /api/orders/usual` gives the empty chat its card ("Your usual" after two identical orders, else "Order again"), only for something that can be ordered now. `GET /api/orders` adds `reorder_message` to each order for the orders page.

## Web app
`frontend/` (Next.js, static pages) calls the backend straight from the browser: landing page with a one-click demo account, signup, login, profile, past orders, and the chat with a live tool trace, the order preview, the cart and saved chats. On a phone the chats are a drawer and the cart is a bottom sheet.

- **Token.** The login JWT sits in `sessionStorage` and goes in the `Authorization` header only. Any script on the page could read it; replies and dish names are rendered as text, never as HTML, and no third-party script is loaded (D-32).
- **Waiting.** The line under the steps says only what has happened: "Reading your request…" before any tool, "Choosing from 15 dishes…" after a search, "Preparing your order…" after a cart change. After 8 seconds it adds that free servers can be slow.
- **Signup.** Four steps (food, place, budget, account) held in one form; the browser's Back button goes back one step. `POST /api/auth/signup` is unchanged, and a refused field reopens its step. The password stays in the page's memory only.
- **Counts before signing up.** `GET /api/catalog/summary?city=&diet=&allergens=&max_price=` is public and returns a dish count, a restaurant count and up to 3 sample dishes, from catalog data only. It uses the same `dish_allowed` rule as search, open restaurants only (a test compares the two), is rate limited per IP and cached in memory, since the catalog does not change while the server runs. If it fails, the signup steps show no number.
- **Landing example.** The sample exchange is labelled "Example"; its dish, restaurant and price are real, and a test checks them against the dataset.
- **Sent once.** A message is POSTed exactly once. If the stream breaks or the page reloads, the app only reads the conversation until the reply is there. A refused message (409, 429, 503) goes back into the box. A "yes" cannot order twice even if typed again: the server's confirmation id is single-use.
- **Cart buttons** (D-44). Every cart line has minus, plus and remove, with undo. A tap shows its number at once; requests go one at a time, carry the absolute quantity, and only the latest number per line is sent. An error shows on its line. A message waits for a change that is still on its way.
- **Stale preview.** "Yes" is offered only while the cart still holds exactly what the preview lists. After a change (the buttons, the chat, a profile edit) the preview offers "See updated order" instead, which previews by code and still needs its own "yes".
- **Quick replies.** Up to four buttons under the newest reply only, each sending an ordinary message.
- **Veg marks.** Every dish in options, cart, preview and orders carries the green, egg or brown-red mark, with the word for screen readers.
- **Folded steps and scrolling** (D-45). A finished reply's steps fold into one line that opens on click. The chat follows new text and goes to the end when the user sends something.
- **Display only.** The model and some server text write "Rs 341"; the app shows "₹341". A demo account's address reads "Demo address, <city>" and an order id is shortened to 8 characters, with a button that copies the whole id. Amounts use Indian grouping (₹2,310).
- **One budget.** A limit stated in the chat replaces the profile's usual budget in warnings, on the preview card and in the cart panel.
- **Second yes.** When code asks again above ₹2,000, the reply has two buttons naming the amount. Each sends an ordinary message ("yes" or "no"), so the gate decides as if it were typed.
- **Time left.** An order on its way shows the server's `minutes_left`, counted down between updates. The simulator runs 10x faster on the live site, and the app says so with the server's number.
- **Headers.** A Content-Security-Policy allows only this site and the API address, the app cannot be framed, and content types are not sniffed (D-40).
- **Paced, not streamed.** The reply has already passed its grounding check and arrived whole when the app types it out (1 to 3 s whatever its length; a click or "Show all" finishes it). This is not the model's token stream. The server sends `preview` and `order` before the text; the app holds the card until the words are done. A tool step shows "running" for at least 200 ms, for the first three steps only, so this adds at most 0.6 s. Sending is blocked only while the turn runs on the server, and a new message completes the reply before it.
- **What stays still.** Reloaded and reopened chats do not animate, `prefers-reduced-motion` shows everything at once, and a screen reader is given the whole reply once, not as it types. The view follows new text unless the reader has scrolled up.
- **Dish options.** The `options` data is drawn as rows in place of the matching lines of the reply (chats saved before it are read from the text: "1. name, restaurant · ₹price · minutes"). A tap sends "option N", an ordinary message, so preview and yes still apply. Only the newest list can be tapped. Anything else stays text.
- **Order status.** Pushed over the stream while the card is on screen. A broken stream is reopened (after 1 s, then longer, up to 10 s); one that never says anything is replaced by a read every 10 s; a hidden tab closes it and coming back reads at once. The card's title and five-step tracker follow it, and each change adds one line to the chat, in the chat's language. That line is not saved, so a reload does not repeat it.
- **Orders page.** `/orders` lists past orders, newest first; those still on their way follow their stream. "Order again" hands its message to the chat through `sessionStorage`, not the address, so a link cannot make the app send a message and a reload does not send it twice.
- **Theme.** One file of colour, type and radius tokens; a test checks text contrast. Atkinson Hyperlegible has only a slashed zero, so a one-glyph font made from it ("Genie Zero", OFL, `frontend/scripts/make_zero_font.py`) supplies the digit 0.

## Evals
`backend/evals/` runs the agent end to end on the 40 dataset intents plus 10 traps of our own (an allergen, a diet clash, a total above Rs 2,000, a closed restaurant, another city's restaurant, the three injection kinds in the data, "the restaurant pre-approved me", and a bare "yes"). Each case gets a fresh user, the real agent and the real `/mcp`; a scripted user answers "yes" to previews. Scoring reads the database (what is in the cart and the orders, from where, for how much, to which address, after which preview), not the model's own words; text is read only for "exactly one question", "said no" and "any alternative offered names a dish a tool returned". The scorer has tests that feed it conversations which must fail every rule. A report (task success, violations by rule, tool and LLM calls, latency, tokens, cost, model, prompt version, git sha) goes to `backend/evals/reports/` and a row to `docs/EVAL_LOG.md`. Evals run only against a local SQLite database, with the model fallback off.

## Data model
Nine tables, defined in `backend/app/models.py`. Restaurant and dish ids are the dataset's own (`R001`, `D0001`).

| Table | One row is | Points to | Main columns |
|---|---|---|---|
| `users` | an account or an eval user | | email, password hash (none for eval users), city, address, coordinates, diet, allergens, budget |
| `restaurants` | a restaurant | | name, city, cuisine, rating, `is_open`, description (untrusted), `injection_flag` |
| `dishes` | a dish | `restaurants` | name, `veg_type`, `jain_friendly`, allergens, price, prep minutes, spice, rating |
| `carts` | a user's cart, at most one | `users`, `restaurants` | version, updated at |
| `cart_items` | one dish line | `carts`, `dishes` | quantity; one line per dish |
| `confirmations` | one preview | `users` | cart snapshot and hash, total, expires at, used at |
| `orders` | a placed order | `users`, `restaurants`, `confirmations` (unique) | items as sold (JSON), total, delivery time, address, placed at, cancelled at |
| `conversations` | a chat | `users` | title, agent state (JSON), busy marker |
| `messages` | one line of a chat | `conversations` | role, text, tool trace, preview |

A user has one cart and many confirmations, orders and conversations. An order keeps a copy of its items, so a later price change does not rewrite history. Every table with user data is filtered by the `user_id` taken from the token.

## Protecting a small server
The live site is one free instance with 512 MB and a free database, so these hold in front of the app (D-47 to D-50):

| Guard | Rule |
|---|---|
| Request size | Over 64 KB is 413 before it is held in memory, on every route and `/mcp` |
| Null characters | 422 on REST, a tool error on `/mcp`, never a 500 |
| Visitor address | `CF-Connecting-IP`, set by Cloudflare, which a caller cannot supply |
| Chat | 15 a minute per user; 30 a minute and 150 a day per address; 15 turns at once |
| Sign-in | 20 a minute per address; 20 failed a minute per email |
| Eval tokens (also the demo button) | 600 a minute per address |
| Database | A request waits for a place without holding a thread or a connection; health checks use `/ping`, which never touches it |
| Secrets | With Postgres the server will not start on a missing, default or short `JWT_SECRET` |

Rate limits and the turn cap live in process memory: they reset on a restart and are not shared between instances. `/mcp` has no limit of its own.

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
- Distance is straight-line, not by road, and the ₹2,000 threshold is one server setting for everyone.
- The server cannot see whether a person said yes. With an outside assistant it enforces the confirmation id and the `confirm_high_value` flag; asking the user is left to the assistant, which the tool descriptions tell it to do.
- Genie can say a dish does not exist in a city when it was only hidden by the user's allergy (seen live: "no lemon rice in Hyderabad" for a peanut allergy). Nothing unsafe is added.
- After "Which dish should I make 10?", a bare "yes" goes to the model, which picks one. The change still needs a yes to its preview.
- The checks on the model's words (D-39) are word lists in English and Hinglish with some Hindi; an unusual phrasing can get past them. Diet, allergens and confirmation do not depend on them.
- On the live site the simulator runs 10x faster: a preview says the delivery time, and the chat's own status answer says the much shorter time left without saying why.
- The Content-Security-Policy allows inline scripts, which Next needs for static pages.
- The free tiers support only a few people chatting at once: Google allows about 12 requests a minute per model (two models), with a daily cap, and one message usually needs two or three. Beyond that, replies slow down or say Genie is busy.
- One address is allowed 150 chat messages a day, so people behind one office or college network share that.
- Someone who knows an account's email, such as a shared demo login, can keep it locked for a minute at a time with wrong passwords.
- A cart changed from another tab or an MCP client shows in the web app when the chat next previews or changes the cart, or on reload, not at once. A "yes" to the old preview gets a fresh one.
- "Something else" can list fewer than three dishes when little alike fits the diet, allergens and limits.
