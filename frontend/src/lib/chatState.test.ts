import { describe, expect, it } from "vitest";

import { emptyChat, isOpenPreview, NO_REPLY_TEXT, reducer, toAction, type Action, type AssistantItem, type ChatState } from "./chatState";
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
    expect(isOpenPreview(previewed, "a1", null)).toBe(true);
    expect(isOpenPreview(run(streaming, event("preview", PREVIEW)), "a1", null)).toBe(false);
    const next = run(previewed, { type: "send", text: "yes but two" }, event("done"));
    expect(isOpenPreview(next, "a1", null)).toBe(false);
  });

  it("an older preview stays closed when a newer one is shown", () => {
    const two = run(previewed, { type: "send", text: "make it two" }, event("preview", PREVIEW), event("done"));
    expect([isOpenPreview(two, "a1", null), isOpenPreview(two, "a2", null)]).toEqual([false, true]);
  });

  it("closes when the cart no longer holds what it lists", () => {
    const cart = (items: CartItem[]) => ({
      restaurant_id: "R001", restaurant_name: "Dosa Corner", items, item_count: items.length,
      subtotal: 0, eta_min: null, warnings: [],
    });
    const [dosa] = PREVIEW.preview.items;
    expect(isOpenPreview(previewed, "a1", cart([dosa!]))).toBe(true);
    expect(isOpenPreview(previewed, "a1", cart([]))).toBe(false); // a new allergy emptied it
    expect(isOpenPreview(previewed, "a1", cart([{ ...dosa!, qty: 2 }]))).toBe(false); // changed elsewhere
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
