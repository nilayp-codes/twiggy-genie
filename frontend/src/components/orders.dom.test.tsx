// @vitest-environment jsdom
// "Your usual" on an empty chat, the orders page, and how "Order again" reaches the chat.

import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { handOff, takeHandOff } from "@/lib/handoff";
import { signOut } from "@/lib/session";
import type { PastOrder, Profile, UsualCard } from "@/lib/types";
import { mentionsOrders } from "@/lib/words";

import { EmptyChat } from "./chat/EmptyChat";
import { OrderRow } from "./OrdersScreen";

// No server in these tests: a read and a stream both just stay open.
vi.mock("@/lib/api", async (real) => {
  const never = () => new Promise(() => undefined);
  return { ...(await real<typeof import("@/lib/api")>()), api: never, send: never };
});

Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });

let box: HTMLDivElement;
let root: Root;

beforeEach(() => {
  box = document.body.appendChild(document.createElement("div"));
  root = createRoot(box);
  window.sessionStorage.clear();
});

afterEach(() => {
  act(() => root.unmount());
  box.remove();
});

const render = (node: React.ReactNode) => act(() => root.render(node));
const button = (name: string) => [...box.querySelectorAll("button")].find((b) => b.textContent?.includes(name))!;
const press = (name: string) => act(() => button(name).click());

const PROFILE = { city: "Bengaluru", diet: "veg" } as Profile;
const ITEM = { dish_id: "D0001", name: "Mysore Masala Dosa", price: 343, qty: 2, line_total: 686 };
const MESSAGE = "Order again: 2 x Mysore Masala Dosa (₹343) from Chaat Hub 1";
const card = (kind: UsualCard["kind"]): UsualCard => ({
  kind,
  order: { restaurant_name: "Chaat Hub 1", items: [ITEM], total: 686, message: MESSAGE },
});

describe("the past order on an empty chat", () => {
  it.each([["usual", "Your usual"], ["again", "Order again"]] as const)("comes first and is called by its kind (%s)", (kind, title) => {
    render(<EmptyChat profile={PROFILE} usual={card(kind)} onPick={() => undefined} />);
    const first = box.querySelector("button")!.textContent;
    expect(first).toContain(title);
    expect(first).toContain("2 × Mysore Masala Dosa");
    expect(first).toContain("Chaat Hub 1");
    expect(first).toContain("₹686");
  });

  it("sends an ordinary chat message when tapped", () => {
    const pick = vi.fn();
    render(<EmptyChat profile={PROFILE} usual={card("usual")} onPick={pick} />);
    press("Your usual");
    expect(pick).toHaveBeenCalledWith(MESSAGE);
  });

  it("is absent for a new user, and the suggestions wait until that is known", () => {
    render(<EmptyChat profile={PROFILE} usual={undefined} onPick={() => undefined} />);
    expect(box.querySelectorAll("button")).toHaveLength(0);
    render(<EmptyChat profile={PROFILE} usual={null} onPick={() => undefined} />);
    expect(box.querySelectorAll("button")).toHaveLength(4);
    expect(box.textContent).not.toContain("Your usual");
  });
});

const past = (status: string): PastOrder => ({
  order_id: "0f3c9a2e-1111-2222-3333-444455556666", status, restaurant_name: "Chaat Hub 1", items: [ITEM], total: 686,
  eta_min: 31, delivery_address: "12 Test Street", placed_at: "2026-12-24T14:12:00Z", reorder_message: MESSAGE,
});

describe("an order in the list", () => {
  it("shows a finished order without a tracker or a wait, and orders it again", () => {
    const again = vi.fn();
    render(<OrderRow order={past("DELIVERED")} onAgain={again} />);
    expect(box.textContent).toContain("Delivered");
    expect(box.textContent).not.toContain("Arrives in");
    expect(box.querySelector('[aria-label="Order progress"]')).toBeNull();
    press("Order again");
    expect(again).toHaveBeenCalledWith(MESSAGE);
  });

  it("marks each dish veg, egg or non-veg, in words for a screen reader", () => {
    const item = { ...ITEM, veg_type: "nonveg" as const };
    render(<OrderRow order={{ ...past("DELIVERED"), items: [item] }} onAgain={() => undefined} />);
    expect(box.querySelector("li span[title='Non-veg'] .sr-only")!.textContent).toBe("Non-veg: ");
    render(<EmptyChat profile={PROFILE} usual={{ kind: "usual", order: { restaurant_name: "Chaat Hub 1", items: [item], total: 686, message: MESSAGE } }} onPick={() => undefined} />);
    expect(box.querySelector("span[title='Non-veg']")).not.toBeNull();
  });

  it("shows the progress and the wait of one still on its way", () => {
    render(<OrderRow order={past("PREPARING")} onAgain={() => undefined} />);
    expect(box.querySelector('[aria-label="Order progress"]')).not.toBeNull();
    expect(box.textContent).toContain("about 31 min");
    expect(box.querySelector('[role="status"]')!.textContent).toBe(""); // nothing to announce on opening
  });
});

describe("handing a message to the chat", () => {
  it("is read once", () => {
    handOff(MESSAGE);
    expect(takeHandOff()).toBe(MESSAGE);
    expect(takeHandOff()).toBeNull();
  });

  it("does not outlive the login that chose it", () => {
    vi.stubGlobal("location", { assign: () => undefined });
    handOff(MESSAGE);
    signOut();
    expect(takeHandOff()).toBeNull();
    vi.unstubAllGlobals();
  });
});

it("links messages that send the reader to their orders", () => {
  expect(mentionsOrders("That order was already placed. You will find it in your orders.")).toBe(true);
  expect(mentionsOrders("Check your cart and orders before trying again.")).toBe(true);
  expect(mentionsOrders("Your order is on the way")).toBe(false);
});

describe("time left on an active order", () => {
  const order = (patch: Partial<PastOrder>): PastOrder => ({
    order_id: "0a1b2c3d-0000-0000-0000-000000000000", status: "PREPARING", restaurant_name: "Chaat Hub 1",
    items: [ITEM], total: 2310, eta_min: 40, delivery_address: "Eval address, Bengaluru",
    placed_at: "2026-12-24T10:00:00+00:00", reorder_message: MESSAGE, minutes_left: 7, sim_speed: 10, ...patch,
  });

  it("shows the server's minutes and speed, and counts down", () => {
    vi.useFakeTimers({ toFake: ["setInterval", "clearInterval", "Date"] });
    render(<OrderRow order={order({})} onAgain={() => undefined} />);
    expect(box.textContent).toContain("about 7 min");
    expect(box.textContent).toContain("Demo: deliveries run 10x faster");
    expect(box.textContent).toContain("₹2,310");
    expect(box.textContent).not.toContain("40 min");
    act(() => void vi.advanceTimersByTime(125_000));
    expect(box.textContent).toContain("about 5 min");
    vi.useRealTimers();
  });

  it("is gone once the order is over", () => {
    render(<OrderRow order={order({ status: "DELIVERED", minutes_left: null })} onAgain={() => undefined} />);
    expect(box.textContent).not.toContain("Time left");
    expect(box.textContent).not.toContain("faster");
  });

  it("has no note when deliveries run in real time", () => {
    render(<OrderRow order={order({ sim_speed: 1 })} onAgain={() => undefined} />);
    expect(box.textContent).toContain("Time left");
    expect(box.textContent).not.toContain("faster");
  });
});
