// @vitest-environment jsdom
// The cart's buttons, quick replies, "See updated order", the veg mark and the folded steps.

import { act, useEffect, useReducer, useState, useSyncExternalStore } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { CartPanel } from "@/components/chat/CartPanel";
import { MessageList } from "@/components/chat/MessageList";
import { createCartWriter, NO_WRITES, type CartApi, type CartWriter } from "@/lib/cartWriter";
import { emptyChat, reducer, type Action, type ChatState } from "@/lib/chatState";
import { cartOf, conversation, DOSA, LASSI, message, PREVIEW } from "@/lib/testData";
import type { Cart, OptionData, QuickReply } from "@/lib/types";

// No server in these tests: a read and a stream both just stay open.
vi.mock("@/lib/api", async (real) => {
  const never = () => new Promise(() => undefined);
  return { ...(await real<typeof import("@/lib/api")>()), api: never, send: never };
});

Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });

let box: HTMLDivElement;
let root: Root;
let dispatch: (action: Action) => void;
let setCart: (cart: Cart) => void;
const picked = vi.fn();
const none = () => undefined;

beforeEach(() => {
  picked.mockClear();
  // Reduced motion: everything is on screen as soon as it arrives.
  window.matchMedia = () => ({ matches: true, addEventListener: none, removeEventListener: none }) as unknown as MediaQueryList;
  box = document.body.appendChild(document.createElement("div"));
  root = createRoot(box);
});

afterEach(() => {
  act(() => root.unmount());
  box.remove();
  vi.restoreAllMocks();
});

function Chat({ start, cart: first, editing }: { start: ChatState; cart: Cart | null; editing: boolean }) {
  const [state, send] = useReducer(reducer, start);
  const [cart, set] = useState(first);
  useEffect(() => {
    dispatch = send;
    setCart = set;
  }, []);
  return (
    <MessageList state={state} cart={cart} editing={editing} onYes={none} onChange={none} onNo={none} onPick={picked} onOrderStatus={none} />
  );
}

const render = (start: ChatState = emptyChat, cart: Cart | null = null, editing = false) =>
  act(() => root.render(<Chat start={start} cart={cart} editing={editing} />));
const run = (...actions: Action[]) => act(() => actions.forEach(dispatch));
const event = (name: string, data: Record<string, unknown> = {}): Action => ({ type: "event", event: name, data });
const send = (text: string): Action => ({ type: "send", text });
const click = (element: Element) => act(() => void element.dispatchEvent(new MouseEvent("click", { bubbles: true, cancelable: true })));
const buttons = () => [...box.querySelectorAll("button")];
const byText = (text: string) => buttons().find((b) => b.textContent?.includes(text));
const byLabel = (label: string) => box.querySelector<HTMLButtonElement>(`button[aria-label="${label}"]`);
const loaded = (...messages: Parameters<typeof conversation>[0]) =>
  reducer(emptyChat, { type: "loaded", conversation: conversation(messages) });

const marks = () => [...box.querySelectorAll("span[title] > span.sr-only")].map((el) => el.textContent);

// ---- the cart's buttons ---------------------------------------------------------------------------

const refused = () => Promise.reject(new Error("no"));

function cartApi(patch: Partial<CartApi> = {}): CartApi {
  const hang = () => new Promise<Cart>(none);
  return { set: hang, remove: hang, add: hang, read: hang, ...patch };
}

let writer: CartWriter;

function Panel({ start, api, busy }: { start: Cart; api: CartApi; busy: boolean }) {
  const [cart, set] = useState(start);
  const [own] = useState(() => createCartWriter(api, set));
  const writes = useSyncExternalStore(own.subscribe, own.snapshot, () => NO_WRITES);
  useEffect(() => {
    writer = own;
    own.seen(cart);
  }, [own, cart]);
  return <CartPanel cart={cart} failed={false} limit={null} writer={own} writes={writes} busy={busy} />;
}

const panel = (start: Cart, api = cartApi(), busy = false) =>
  act(() => root.render(<Panel start={start} api={api} busy={busy} />));
const quantities = () => [...box.querySelectorAll("output")].map((el) => el.textContent);

describe("the cart panel", () => {
  it("has minus, quantity, plus and remove on every line, and the veg mark", () => {
    panel(cartOf(DOSA, { ...LASSI, qty: 2, veg_type: "egg" }));
    for (const name of [DOSA.name, LASSI.name]) {
      for (const label of [`One less ${name}`, `One more ${name}`, `Remove ${name}`]) expect(byLabel(label)).not.toBeNull();
    }
    expect(quantities()).toEqual(["1", "2"]);
    expect(marks()).toEqual(["Veg: ", "Contains egg: "]);
    expect(byLabel(`One less ${DOSA.name}`)!.getAttribute("aria-disabled")).toBe("true"); // Remove does that
    expect(byLabel(`One more ${DOSA.name}`)!.className).toContain("size-11"); // 44 px
  });

  it("shows the tapped number at once, and the line as saving", () => {
    panel(cartOf(DOSA));
    click(byLabel(`One more ${DOSA.name}`)!);
    click(byLabel(`One more ${DOSA.name}`)!);
    expect(quantities()).toEqual(["3"]);
    expect(box.querySelector("li")!.getAttribute("aria-busy")).toBe("true");
    expect(box.textContent).toContain("Saving");
  });

  it("counts every tap, even two that land before the panel is redrawn", () => {
    panel(cartOf(DOSA));
    const more = byLabel(`One more ${DOSA.name}`)!;
    act(() => {
      more.click();
      more.click();
    });
    expect(quantities()).toEqual(["3"]);
  });

  it("stops at 50", () => {
    panel(cartOf({ ...DOSA, qty: 50 }));
    click(byLabel(`One more ${DOSA.name}`)!);
    expect(quantities()).toEqual(["50"]);
    expect(box.textContent).toContain("Most: 50");
    expect(writer.busy()).toBe(false);
  });

  it("offers Undo where the removed line was, with the focus on it", () => {
    panel(cartOf(DOSA, LASSI));
    click(byLabel(`Remove ${DOSA.name}`)!);
    expect(box.querySelector("li")!.textContent).toContain(`Removed ${DOSA.name}`);
    expect(document.activeElement).toBe(byLabel(`Undo removing ${DOSA.name}`));
    click(byLabel(`Undo removing ${DOSA.name}`)!);
    expect(quantities()).toEqual(["1", "1"]);
    expect(document.activeElement).toBe(byLabel(`One more ${DOSA.name}`));
  });

  it("keeps the focus on Undo when the server says the cart is now empty", async () => {
    panel(cartOf(DOSA), cartApi({ remove: () => Promise.resolve(cartOf()) }));
    await act(async () => void byLabel(`Remove ${DOSA.name}`)!.click());
    expect(box.textContent).toContain("Your cart is empty.");
    expect(document.activeElement).toBe(byLabel(`Undo removing ${DOSA.name}`));
  });

  it("puts the server's error on the line", async () => {
    panel(cartOf(DOSA), cartApi({ set: refused, read: () => Promise.resolve(cartOf(DOSA)) }));
    await act(async () => void byLabel(`One more ${DOSA.name}`)!.click());
    expect(box.querySelector("li [role=alert]")!.textContent).toBe("Something went wrong. Please try again.");
    expect(quantities()).toEqual(["1"]);
  });

  it("changes nothing while a turn runs", () => {
    panel(cartOf(DOSA), cartApi(), true);
    click(byLabel(`One more ${DOSA.name}`)!);
    click(byLabel(`Remove ${DOSA.name}`)!);
    expect(quantities()).toEqual(["1"]);
    expect(writer.busy()).toBe(false);
  });
});

// ---- a cart change closes the preview --------------------------------------------------------------

const WORDS = "Ready to order?";
const QUICK: QuickReply[] = [
  { label: "Make it 2", message: "Make it 2" },
  { label: "Something else", message: "Show me something else" },
];
const previewTurn = (): Action[] => [
  send("a dosa"),
  event("preview", PREVIEW),
  event("quick", { quick: QUICK }),
  event("token", { text: WORDS }),
  event("done"),
];
const same = cartOf(DOSA);
const two = cartOf({ ...DOSA, qty: 2 });

describe("a cart change", () => {
  it("leaves one button, which asks for the updated order", () => {
    render(emptyChat, same);
    run(...previewTurn());
    expect(byText("Yes, place order")).toBeDefined();
    act(() => setCart(two));
    expect(byText("Yes, place order")).toBeUndefined();
    expect(byText("Change something")).toBeUndefined();
    expect(byText("Make it 2")).toBeUndefined(); // it would act on an order that has moved on
    expect(box.querySelectorAll("[aria-label='Order preview'] button")).toHaveLength(1);
    click(byText("See updated order")!);
    expect(picked).toHaveBeenCalledWith("See updated order");
  });

  it("closes it already while the change is on its way", () => {
    render(reducer(reducer(emptyChat, send("x")), event("preview", PREVIEW)), same, true);
    run(event("done"));
    expect(byText("Yes, place order")).toBeUndefined();
    expect(byText("See updated order")).toBeDefined();
  });

  it("offers nothing once the cart is empty", () => {
    render(emptyChat, same);
    run(...previewTurn());
    act(() => setCart(cartOf()));
    expect(byText("See updated order")).toBeUndefined();
    expect(box.textContent).toContain("This preview is closed.");
  });

  it("does the same for the two buttons above ₹2,000", () => {
    render(loaded(message(1, "user", "yes"), message(2, "assistant", "Reply yes again.", { confirm_total: 2310 })), same);
    expect(byText("Yes, place ₹2,310 order")).toBeUndefined();
    click(byText("See updated order")!);
    expect(picked).toHaveBeenCalledWith("See updated order");
  });

  it("is noticed in a reloaded chat too", () => {
    render(loaded(message(1, "user", "a dosa"), message(2, "assistant", WORDS, { preview: PREVIEW })), two);
    expect(byText("See updated order")).toBeDefined();
  });
});

describe("the short question", () => {
  it("is above the preview and its buttons", () => {
    render(emptyChat, same);
    run(...previewTurn());
    const text = box.querySelector("article")!.textContent!;
    expect(text.indexOf(WORDS)).toBeGreaterThan(-1);
    expect(text.indexOf(WORDS)).toBeLessThan(text.indexOf("Order preview"));
    expect(text.indexOf("Order preview")).toBeLessThan(text.indexOf("Yes, place order"));
  });
});

// ---- quick replies ---------------------------------------------------------------------------------

const optionsTurn = (quick: QuickReply[]): Action[] => [
  send("lunch"), event("quick", { quick }), event("token", { text: "Here you go." }), event("done"),
];
const replies = () => [...box.querySelectorAll("[aria-label='Quick replies'] button")] as HTMLButtonElement[];

describe("quick replies", () => {
  it("take the place kept for \"Show all\", so no gap is left above them", () => {
    window.matchMedia = () => ({ matches: false, addEventListener: none, removeEventListener: none }) as unknown as MediaQueryList;
    vi.useFakeTimers();
    render();
    run(...optionsTurn([{ label: "L1", message: "m" }]));
    expect(byText("Show all")).toBeDefined(); // still typing
    act(() => void vi.advanceTimersByTime(10_000));
    expect(replies()).toHaveLength(1);
    expect(byText("Show all")).toBeUndefined();
    vi.useRealTimers();
  });

  const six = [1, 2, 3, 4, 5, 6].map((n) => ({ label: `L${n}`, message: `message ${n}` }));

  it("are at most 4, and a tap sends the message, not the label", () => {
    render();
    run(...optionsTurn(six));
    expect(replies().map((b) => b.textContent)).toEqual(["L1", "L2", "L3", "L4"]);
    click(replies()[1]!);
    expect(picked).toHaveBeenCalledWith("message 2");
  });

  it("are under the newest reply only", () => {
    render();
    run(...optionsTurn(QUICK));
    run(send("Make it 2"));
    expect(replies()).toHaveLength(0);
    run(event("quick", { quick: [six[0]!] }), event("done"));
    expect(replies().map((b) => b.textContent)).toEqual(["L1"]);
  });

  it("cannot be tapped while a turn is being waited for", () => {
    render();
    run(...optionsTurn(QUICK), { type: "recovering" });
    expect(replies().every((b) => b.disabled)).toBe(true);
  });

  it("show the choices of 'Which dish?' as buttons", () => {
    const which = [{ label: "Pav Bhaji", message: "Pav Bhaji" }, { label: "Sweet Lassi", message: "Sweet Lassi" }];
    render(loaded(message(1, "user", "make it 3"), message(2, "assistant", "Which dish should I make 3?\n1. Pav Bhaji, Rs 138\n2. Sweet Lassi, Rs 60", { quick: which })));
    expect(replies().map((b) => b.textContent)).toEqual(["Pav Bhaji", "Sweet Lassi"]);
    click(replies()[1]!);
    expect(picked).toHaveBeenCalledWith("Sweet Lassi");
  });
});

// ---- the veg mark, from the server's options --------------------------------------------------------

const option = (number: number, name: string, veg_type: OptionData["veg_type"], price: number): OptionData => ({
  number, dish_id: `D000${number}`, name, restaurant: "Place 2", price, eta_min: 40, veg_type, extra: "crisp and rich",
  line: `${number}. ${name}, Place 2 · Rs ${price.toLocaleString("en-IN")} · 40 min - crisp and rich`,
});
const OPTIONS = [option(1, "Ghee Dosa", "veg", 1240), option(2, "Egg Biryani", "egg", 260), option(3, "Fish Fry", "nonveg", 300)];
const LIST = `Three to choose from:\n${OPTIONS.map((o) => o.line).join("\n")}\nTop 3 of 40 matching dishes.`;

describe("dish options", () => {
  it("are drawn from the server's data, each with its mark", () => {
    render();
    run(send("lunch"), event("options", { options: OPTIONS }), event("token", { text: LIST }), event("done"));
    expect(box.querySelectorAll("[aria-label='Dishes to choose from'] button")).toHaveLength(3);
    expect(marks()).toEqual(["Veg: ", "Contains egg: ", "Non-veg: "]);
    expect(byText("Ghee Dosa")!.textContent).toContain("Place 2 · crisp and rich");
    expect(byText("Ghee Dosa")!.textContent).toContain("₹1,240");
    expect(box.textContent).toContain("Top 3 of 40");
    click(byText("Fish Fry")!);
    expect(picked).toHaveBeenCalledWith("option 3");
  });

  it("include a single one, which has no number in its line", () => {
    const only = { ...OPTIONS[0]!, line: OPTIONS[0]!.line.replace("1. ", "") };
    render(loaded(message(1, "user", "a dosa"), message(2, "assistant", `One fits:\n${only.line}`, { options: [only] })));
    expect(box.querySelectorAll("[aria-label='Dishes to choose from'] button")).toHaveLength(1);
  });

  it("are still rows in a chat saved before, without marks", () => {
    render(loaded(message(1, "user", "lunch"), message(2, "assistant", LIST)));
    expect(box.querySelectorAll("[aria-label='Dishes to choose from'] button")).toHaveLength(3);
    expect(marks()).toEqual([]);
    expect(replies()).toHaveLength(0);
  });

  it("draw three different shapes, so colour is never the only sign", () => {
    render();
    run(send("lunch"), event("options", { options: OPTIONS }), event("token", { text: LIST }), event("done"));
    const shapes = [...box.querySelectorAll("span[title] svg")].map((svg) => svg.lastElementChild!.tagName);
    expect(shapes).toHaveLength(3);
    expect(new Set(shapes).size).toBe(3);
  });

  it.each([["veg" as const, ["Veg: "]], [undefined, []]])("marks a preview's dishes (type %s)", (veg_type, expected) => {
    const data = { ...PREVIEW, preview: { ...PREVIEW.preview, items: [{ ...DOSA, veg_type }] } };
    render(loaded(message(1, "user", "a"), message(2, "assistant", WORDS, { preview: data })));
    expect(marks()).toEqual(expected);
  });
});

// ---- the steps ---------------------------------------------------------------------------------------

const search = [
  event("tool_start", { name: "search_restaurants", args: { query: "dosa" } }),
  event("tool_end", { name: "search_restaurants", ok: true, summary: "13 restaurants, 183 dishes", ms: 12 }),
];
const summary = () => box.querySelector("summary")!.textContent;
const details = () => box.querySelector("details")!;

describe("the steps", () => {
  it("are open while Genie works, then one line without times", () => {
    render();
    run(send("a dosa"), ...search);
    expect(details().open).toBe(true);
    expect(summary()).toBe("Working…");
    run(event("token", { text: "Here." }), event("done"));
    expect(details().open).toBe(false);
    expect(summary()).toBe("Searched 13 restaurants, 183 dishes");
    click(box.querySelector("summary")!);
    expect(details().open).toBe(true);
    expect(details().textContent).toContain("12 ms");
    expect(details().textContent).toContain('search_restaurants({"query":"dosa"})');
  });

  it("keep the reply as tall as it was, until the next message", () => {
    vi.spyOn(HTMLElement.prototype, "offsetHeight", "get").mockReturnValue(180);
    render();
    run(send("a dosa"), ...search);
    const reply = box.querySelector("article")!;
    expect(reply.style.minHeight).toBe("");
    run(event("token", { text: "Here." }), event("done"));
    expect(reply.style.minHeight).toBe("180px");
    run(send("another"));
    expect(reply.style.minHeight).toBe("");
  });

  it("are the same one line in a reloaded chat", () => {
    render(loaded(message(1, "user", "a"), message(2, "assistant", "Here.", {
      tools: [{ name: "search_restaurants", args: {}, ok: true, ms: 12, summary: "13 restaurants, 183 dishes" }],
    })));
    expect(details().open).toBe(false);
    expect(summary()).toBe("Searched 13 restaurants, 183 dishes");
    expect(box.querySelector("article")!.style.minHeight).toBe("");
  });
});
