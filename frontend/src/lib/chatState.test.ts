import { describe, expect, it } from "vitest";

import { emptyChat, previewState, NO_REPLY_TEXT, reducer, toAction, type Action, type AssistantItem, type ChatState } from "./chatState";
import { conversation, message, PREVIEW } from "./testData";
import type { CartItem } from "./types";

function run(state: ChatState, ...actions: Action[]): ChatState {
  return actions.reduce(reducer, state);
}

function event(name: string, data: Record<string, unknown> = {}): Action {
  return { type: "event", event: name, data };
}

const reply = (state: ChatState) => state.items.at(-1) as AssistantItem;
const sent = run(emptyChat, { type: "send", text: "a dosa" });
const streaming = run(sent, event("conversation", { conversation_id: "c1" }));

describe("a turn", () => {
  it("shows the message and an empty reply at once, and blocks sending", () => {
    expect(sent.items.map((i) => i.kind)).toEqual(["user", "assistant"]);
    expect(sent.phase).toBe("sending");
    expect(streaming).toMatchObject({ conversationId: "c1", phase: "streaming" });
  });

  it("builds the trace, the preview and the text from events", () => {
    const state = run(
      streaming,
      event("tool_start", { name: "search_restaurants", args: { query: "dosa" } }),
      event("tool_end", { name: "search_restaurants", ok: true, summary: "6 matches", ms: 40 }),
      event("tool_start", { name: "add_to_cart", args: {} }),
      event("tool_end", { name: "add_to_cart", ok: false, summary: "error ALLERGEN_CONFLICT", ms: 12 }),
      event("preview", PREVIEW),
      event("token", { text: "I picked " }),
      event("token", { text: "the dosa." }),
      event("done", { ended_by: "answer" }),
    );
    expect(reply(state).steps.map((s) => [s.name, s.status, s.ms])).toEqual([
      ["search_restaurants", "ok", 40],
      ["add_to_cart", "failed", 12],
    ]);
    expect(reply(state)).toMatchObject({ text: "I picked the dosa.", live: false, preview: PREVIEW });
    expect(state.phase).toBe("idle");
  });

  it("GENIE_BUSY with no reply shows the server's sentence as the reply", () => {
    const state = run(streaming, event("error", { code: "GENIE_BUSY", message: "Genie is busy." }));
    expect(reply(state)).toMatchObject({ text: "Genie is busy.", problem: null, live: false });
    expect(state.phase).toBe("idle");
  });

  it("NOT_SAVED keeps the reply and adds a warning under it", () => {
    const state = run(streaming, event("token", { text: "Order placed." }), event("error", { code: "NOT_SAVED", message: "Not saved." }));
    expect(reply(state)).toMatchObject({ text: "Order placed.", problem: "Not saved." });
  });

  it("a refused message is taken off the screen", () => {
    const state = run(sent, { type: "rejected", notice: "Too fast." });
    expect(state).toMatchObject({ items: [], phase: "idle", notice: "Too fast." });
  });

  it("drops events it cannot read", () => {
    expect(toAction({ event: "token", data: "{not json" })).toBeNull();
    expect(toAction({ event: "token", data: "3" })).toBeNull();
  });
});

describe("a saved conversation", () => {
  const trace = (name: string, args: Record<string, unknown>, ok = true) => ({ name, args, ok, ms: 5, summary: "ok" });

  it("restores traces, preview cards and order ids", () => {
    const state = run(emptyChat, {
      type: "loaded",
      conversation: conversation([
        message(1, "user", "a dosa"),
        message(2, "assistant", "Shall I?", { preview: PREVIEW, tools: [trace("preview_order", {})] }),
        message(3, "user", "yes"),
        message(4, "assistant", "Order placed.", { tools: [trace("place_order", { order_id: "ORD-1" })] }),
      ]),
    });
    expect(state.items.map((i) => i.key)).toEqual(["m1", "m2", "m3", "m4"]);
    expect((state.items[1] as AssistantItem).preview).toEqual(PREVIEW);
    expect((state.items[1] as AssistantItem).steps[0]).toMatchObject({ name: "preview_order", status: "ok" });
    expect(reply(state).orderIds).toEqual(["ORD-1"]);
  });

  it("says so when the last message never got a reply", () => {
    const state = run(emptyChat, { type: "loaded", conversation: conversation([message(1, "user", "a dosa")]) });
    expect(state).toMatchObject({ phase: "idle", notice: NO_REPLY_TEXT });
  });

  it("waits when a reply is still being written", () => {
    const state = run(emptyChat, { type: "loaded", conversation: conversation([message(1, "user", "a dosa")], true) });
    expect(state).toMatchObject({ phase: "recovering", notice: null });
  });
});

describe("which preview can be answered", () => {
  const previewed = run(streaming, event("preview", PREVIEW), event("done"));

  it("only the last message, and only when no turn is running", () => {
    expect(previewState(previewed, "a1", null)).toBe("open");
    expect(previewState(run(streaming, event("preview", PREVIEW)), "a1", null)).toBe("closed");
    const next = run(previewed, { type: "send", text: "yes but two" }, event("done"));
    expect(previewState(next, "a1", null)).toBe("closed");
  });

  it("an older preview stays closed when a newer one is shown", () => {
    const two = run(previewed, { type: "send", text: "make it two" }, event("preview", PREVIEW), event("done"));
    expect([previewState(two, "a1", null), previewState(two, "a2", null)]).toEqual(["closed", "open"]);
  });

  it("closes when the cart no longer holds what it lists", () => {
    const cart = (items: CartItem[]) => ({
      restaurant_id: "R001", restaurant_name: "Dosa Corner", items, item_count: items.length,
      subtotal: 0, eta_min: null, warnings: [],
    });
    const [dosa] = PREVIEW.preview.items;
    expect(previewState(previewed, "a1", cart([dosa!]))).toBe("open");
    expect(previewState(previewed, "a1", cart([]))).toBe("closed"); // a new allergy emptied it
    expect(previewState(previewed, "a1", cart([{ ...dosa!, qty: 2 }]))).toBe("changed"); // changed elsewhere
  });

  it("is not open while a change to the cart is on its way", () => {
    const same = { restaurant_id: "R001", restaurant_name: "Dosa Corner", items: PREVIEW.preview.items, item_count: 1, subtotal: 343, eta_min: 31, warnings: [] };
    expect(previewState(previewed, "a1", same, true)).toBe("changed");
    expect(previewState(previewed, "a1", { ...same, items: [], item_count: 0 }, true)).toBe("changed");
  });
});

describe("what may animate", () => {
  const fresh = (state: ChatState) => state.items.map((i) => i.fresh);

  it("only the message just sent and its reply", () => {
    const first = run(streaming, event("done"));
    expect(fresh(first)).toEqual([true, true]);
    expect(fresh(run(first, { type: "send", text: "again" }))).toEqual([false, false, true, true]);
  });

  it("nothing in a loaded conversation", () => {
    const state = run(streaming, { type: "loaded", conversation: conversation([message(1, "user", "a"), message(2, "assistant", "b")]) });
    expect(fresh(state)).toEqual([false, false]);
  });
});

describe("order lines", () => {
  const order = (status: string, id = "o1") => ({
    order_id: id, status, restaurant_name: "Dosa Corner", items: [], total: 343, eta_min: 31, delivery_address: "Home",
  });
  const status = (value: string, id?: string): Action => ({ type: "orderStatus", order: order(value, id) });
  const lines = (state: ChatState) => state.items.flatMap((i) => (i.kind === "update" ? [i.text] : []));
  const placed = run(streaming, event("order", { order: order("PLACED") }), event("done", { lang: "en" }));

  it("says each change once, in the language of the chat", () => {
    const state = run(placed, status("PLACED"), status("ACCEPTED"), status("ACCEPTED"), status("PREPARING"));
    expect(lines(state)).toEqual(["Your order was accepted", "Your food is being prepared"]);
    const hinglish = run(streaming, event("order", { order: order("PLACED") }), event("done", { lang: "hinglish" }), status("OUT_FOR_DELIVERY"));
    expect(lines(hinglish)).toEqual(["Aapka order raaste mein hai"]);
  });

  it("says nothing for the status an order already had when the chat was opened", () => {
    const loaded = run(emptyChat, { type: "loaded", conversation: { ...conversation([message(1, "user", "a dosa")]), lang: "hi" } });
    const state = run(loaded, status("PREPARING"));
    expect(lines(state)).toEqual([]);
    expect(lines(run(state, status("DELIVERED")))).toEqual(["आपका ऑर्डर पहुँच गया"]);
  });

  it("says nothing more about a cancellation the reply already reported", () => {
    const state = run(placed, { type: "send", text: "yes" }, event("order", { order: order("CANCELLED") }), event("done"), status("CANCELLED"));
    expect(lines(state)).toEqual([]);
  });

  it("does not disturb the reply being written, an open preview, or a refused message", () => {
    const writing = run(placed, { type: "send", text: "more" }, status("ACCEPTED"), event("token", { text: "Sure." }), event("preview", PREVIEW), event("done"));
    const answer = writing.items.findLast((i) => i.kind === "assistant") as AssistantItem;
    expect(answer).toMatchObject({ text: "Sure.", live: false });
    const later = run(writing, status("PREPARING"));
    expect(later.items.at(-1)!.kind).toBe("update");
    expect(previewState(later, answer.key, null)).toBe("open");
    const refused = run(placed, { type: "send", text: "more" }, status("ACCEPTED"), { type: "rejected", notice: "Too fast." });
    expect(refused.items.map((i) => i.kind)).toEqual(["user", "assistant", "update"]);
  });
});
