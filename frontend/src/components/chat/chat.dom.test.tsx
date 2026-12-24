// @vitest-environment jsdom
// The chat as it appears on screen, driven through the same reducer the app uses.

import { act, useEffect, useReducer } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { emptyChat, reducer, type Action, type ChatState } from "@/lib/chatState";
import { conversation, message, PREVIEW } from "@/lib/testData";

import { MessageList } from "./MessageList";

// No server in these tests: a read and a stream both just stay open.
vi.mock("@/lib/api", async (real) => {
  const never = () => new Promise(() => undefined);
  return { ...(await real<typeof import("@/lib/api")>()), api: never, send: never };
});

Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });

let reduced = false;
let box: HTMLDivElement;
let root: Root;
let dispatch: (action: Action) => void;
const picked = vi.fn();
const yes = vi.fn();
const no = vi.fn();

function Harness({ start }: { start: ChatState }) {
  const [state, send] = useReducer(reducer, start);
  useEffect(() => {
    dispatch = send;
  }, [send]);
  return (
    <MessageList state={state} cart={null} onYes={yes} onChange={() => undefined} onNo={no} onPick={picked}
      onOrderStatus={() => undefined} />
  );
}

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout", "requestAnimationFrame", "cancelAnimationFrame", "performance"] });
  reduced = false;
  picked.mockClear();
  yes.mockClear();
  no.mockClear();
  window.matchMedia = () => ({ matches: reduced, addEventListener: () => undefined, removeEventListener: () => undefined }) as unknown as MediaQueryList;
  box = document.body.appendChild(document.createElement("div"));
  root = createRoot(box);
});

afterEach(() => {
  act(() => root.unmount());
  box.remove();
  vi.useRealTimers();
});

const render = (start: ChatState = emptyChat) => act(() => root.render(<Harness start={start} />));
const run = (...actions: Action[]) => act(() => actions.forEach(dispatch));
const wait = (ms: number) => act(() => vi.advanceTimersByTime(ms));
const event = (name: string, data: Record<string, unknown> = {}): Action => ({ type: "event", event: name, data });
const send = (text: string): Action => ({ type: "send", text });
const click = (element: Element) => act(() => void element.dispatchEvent(new MouseEvent("click", { bubbles: true })));
const button = (name: string) => [...box.querySelectorAll("button")].find((b) => b.textContent?.includes(name));
const screen = () => box.querySelector("article:last-of-type")!.textContent ?? "";

const WORDS = "I picked the masala dosa because it is quick and well inside your budget. ".repeat(3).trim();
const previewTurn = (): Action[] => [
  send("a dosa"),
  event("tool_start", { name: "preview_order", args: {} }),
  event("tool_end", { name: "preview_order", ok: true, summary: "total Rs 343, 31 min", ms: 4 }),
  event("preview", PREVIEW),
  event("token", { text: WORDS }),
  event("done"),
];

describe("a reply as it arrives", () => {
  it("shows the message and dots at once, then each step running before its result", () => {
    render();
    run(send("a dosa"));
    expect(box.textContent).toContain("a dosa");
    expect(screen()).toContain("Reading your request…");
    run(event("tool_start", { name: "search_restaurants", args: {} }), event("tool_end", { name: "search_restaurants", ok: true, summary: "2 restaurants, 15 dishes", ms: 3 }));
    wait(20);
    expect(screen()).toContain("Searching restaurants…");
    wait(250);
    expect(screen()).toContain("Searched 2 restaurants: 15 dishes");
    expect(screen()).toContain("Choosing from 15 dishes…");
  });

  it("says the server is slow after 8 seconds, and not before", () => {
    render();
    run(send("a dosa"), event("conversation", { conversation_id: "c1" }));
    wait(7900);
    expect(screen()).not.toContain("still working");
    wait(200);
    expect(screen()).toContain("Reading your request…");
    expect(screen()).toContain("Free servers can be slow, still working.");
  });

  it("types the words, then brings in the preview card with its Yes button", () => {
    render();
    run(...previewTurn());
    wait(800);
    expect(screen()).toContain("I picked the");
    expect(screen()).not.toContain(WORDS);
    expect(button("Yes, place order")).toBeUndefined(); // held, although the server sent it first
    wait(3000);
    expect(screen()).toContain(WORDS);
    expect(screen().indexOf(WORDS)).toBeLessThan(screen().indexOf("Order preview"));
    expect(button("Yes, place order")).toBeDefined();
    expect(box.querySelector("[aria-label='Order preview']")!.className).toContain("slide-up");
    expect(screen()).toContain("Demo address, Bengaluru");
  });

  it.each(["the reply", "Show all"])("a click on %s finishes it at once, card and all", (target) => {
    render();
    run(...previewTurn());
    wait(300);
    click(target === "Show all" ? button("Show all")! : box.querySelector("article")!);
    expect(screen()).toContain(WORDS);
    expect(button("Yes, place order")).toBeDefined();
  });

  it("a new message completes the reply before it", () => {
    render();
    run(send("first"), event("token", { text: WORDS }), event("done"));
    wait(100);
    run(send("second"));
    expect(box.querySelector("article")!.textContent).toContain(WORDS);
    expect(box.querySelector("article")!.className).not.toContain("rise");
  });

  it("a screen reader gets the whole reply once, and not the typing", () => {
    render();
    run(send("hello"), event("token", { text: WORDS }), event("done"));
    wait(500);
    const announced = box.querySelector("p.sr-only[role=status]")!;
    expect(announced.textContent).toBe(WORDS);
    expect(box.querySelector("article [aria-hidden=true] p")).not.toBeNull(); // the half-typed copy
    wait(3000);
    expect(box.querySelector("article [aria-hidden=true] p")).toBeNull();
    expect(announced.textContent).toBe(WORDS);
  });

  it("reduced motion shows everything as soon as it arrives", () => {
    reduced = true;
    render();
    run(...previewTurn());
    expect(screen()).toContain(WORDS);
    expect(screen()).toContain("Prepared the preview");
    expect(button("Yes, place order")).toBeDefined();
    expect(button("Show all")).toBeUndefined();
  });

  it("shows the order card once the turn is over, without typing the same words first", () => {
    const order = { order_id: "fd42d91a-1111-2222-3333-444455556666", status: "PLACED", restaurant_name: "Dosa Corner", items: PREVIEW.preview.items, total: 343, eta_min: 31, delivery_address: "Eval address, Pune" };
    render();
    run(send("yes"), event("order", { order }), event("token", { text: "Order placed. Order id: x" }));
    expect(box.querySelector("h2")).toBeNull();
    run(event("done"));
    expect(box.querySelector("h2")!.textContent).toBe("Order placed");
    expect(screen()).toContain("#FD42D91A");
    expect(screen()).not.toContain(order.order_id);
    expect(box.querySelector("[aria-current=step]")!.textContent).toBe("Placed");
    expect(box.querySelector("svg.draw")).not.toBeNull();
  });
});

describe("a reloaded chat", () => {
  const saved = reducer(emptyChat, {
    type: "loaded",
    conversation: conversation([
      message(1, "user", "a dosa"),
      message(2, "assistant", WORDS, { preview: PREVIEW, tools: [{ name: "preview_order", args: {}, ok: true, ms: 4, summary: "ok" }] }),
    ]),
  });

  it("is complete and still: no typing, no entrance, steps folded", () => {
    render(saved);
    expect(screen()).toContain(WORDS);
    expect(button("Yes, place order")).toBeDefined();
    expect(button("Show all")).toBeUndefined();
    expect(box.innerHTML).not.toMatch(/\b(rise|slide-up|pop|draw|caret|flash)\b/);
    expect(box.querySelector("details")!.open).toBe(false);
  });
});

describe("dish options", () => {
  const list = (first: string) => `1. ${first}, Sweet Kitchen · Rs 286 · 66 min\n2. Veg Biryani, Spice Route · Rs 240 · 40 min`;
  const row = (name: string) => button(name)!;

  it("tapping a row sends its number", () => {
    render();
    run(send("biryani"), event("token", { text: list("Paneer Biryani") }), event("done"));
    wait(3000);
    click(row("Veg Biryani"));
    expect(picked).toHaveBeenCalledWith("option 2");
  });

  it("cannot be tapped while it is typing or while a turn runs", () => {
    render();
    run(send("biryani"), event("token", { text: list("Paneer Biryani") }), event("done"));
    wait(3000);
    run(send("something else"));
    expect(row("Veg Biryani").getAttribute("aria-disabled")).toBe("true");
    expect(row("Veg Biryani").tabIndex).toBe(-1);
    click(row("Veg Biryani"));
    expect(picked).not.toHaveBeenCalled();
  });

  it("only the newest list is active", () => {
    render();
    run(send("a"), event("token", { text: list("Old Biryani") }), event("done"));
    run(send("b"), event("token", { text: list("New Biryani") }), event("done"));
    wait(3000);
    expect(row("Old Biryani").getAttribute("aria-disabled")).toBe("true");
    expect(row("New Biryani").getAttribute("aria-disabled")).toBe("false");
    run(send("c"), event("token", { text: "It takes 40 min." }), event("done"));
    wait(3000);
    expect(row("New Biryani").getAttribute("aria-disabled")).toBe("false");
  });
});

describe("order lines", () => {
  const order = (status: string) => ({
    order_id: "o1", status, restaurant_name: "Dosa Corner", items: [], total: 343, eta_min: 31, delivery_address: "Home",
  });
  const announced = () => [...box.querySelectorAll('[role="status"].sr-only')].map((el) => el.textContent);

  it("adds one visible line per change and puts it in its own live region", () => {
    render();
    run({ type: "orderStatus", order: order("PREPARING") }); // first sight: nothing to report
    expect(box.textContent).not.toContain("being prepared");
    run({ type: "orderStatus", order: order("OUT_FOR_DELIVERY") }, { type: "orderStatus", order: order("OUT_FOR_DELIVERY") });
    expect(box.textContent!.match(/Your order is on the way · Dosa Corner/g)).toHaveLength(1);
    expect(announced()).toContain("Your order is on the way. Dosa Corner");
    run({ type: "orderStatus", order: order("DELIVERED") });
    expect(announced()).toContain("Your order has arrived. Dosa Corner");
  });
});

describe("the second question above ₹2,000", () => {
  const ask = (): Action[] => [
    send("yes"),
    event("confirm", { total: 2310 }),
    event("token", { text: "This order comes to Rs 2310. Reply yes again to confirm." }),
    event("done", { lang: "en", price_limit: null }),
  ];

  it("gets two buttons naming the amount, once the words are there", () => {
    render();
    run(...ask());
    expect(button("Yes, place ₹2,310 order")).toBeUndefined(); // still typing
    wait(3000);
    expect(screen()).toContain("₹2,310");
    click(button("Yes, place ₹2,310 order")!);
    click(button("No, change it")!);
    expect([yes.mock.calls.length, no.mock.calls.length]).toEqual([1, 1]);
  });

  it("closes once another message is sent", () => {
    render();
    run(...ask());
    wait(3000);
    run(send("no"));
    expect(button("Yes, place")).toBeUndefined();
  });

  it("comes back after a reload, and only on the last reply", () => {
    const asked = message(2, "assistant", "Reply yes again.", { confirm_total: 2310 });
    render(reducer(emptyChat, { type: "loaded", conversation: conversation([message(1, "user", "yes"), asked]) }));
    expect(button("Yes, place ₹2,310 order")).toBeDefined();
  });
});

describe("a budget stated in the chat", () => {
  it("is kept for the cart from the turn's end and from a reload", () => {
    const after = (data: Record<string, unknown>) => reducer(reducer(emptyChat, send("x")), { type: "event", event: "done", data });
    expect(after({ lang: "en", price_limit: 900 }).priceLimit).toBe(900);
    expect(after({ lang: "en", price_limit: null }).priceLimit).toBeNull();
    const loaded = reducer(emptyChat, { type: "loaded", conversation: { ...conversation([]), price_limit: 900 } });
    expect(loaded.priceLimit).toBe(900);
  });
});
