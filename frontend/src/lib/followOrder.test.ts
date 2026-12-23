import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "./api";
import { followOrder, ORDER_POLL_MS, type FollowDeps } from "./followOrder";
import type { Order } from "./types";

const order = (status: string): Order => ({
  order_id: "o1", status, restaurant_name: "Dosa Corner", items: [], total: 343, eta_min: 31, delivery_address: "Home",
});

/** A tab that can be hidden, and a server that answers with the next status each time. */
function harness(...answers: (string | Error)[]) {
  const tab = new EventTarget() as EventTarget & { visibilityState: DocumentVisibilityState };
  tab.visibilityState = "visible";
  const seen = { reads: 0, shown: [] as string[] };
  const deps: FollowDeps = {
    read: async () => {
      const next = answers[Math.min(seen.reads++, answers.length - 1)]!;
      if (next instanceof Error) throw next;
      return order(next);
    },
    show: (o) => seen.shown.push(o.status),
    page: tab as unknown as FollowDeps["page"],
  };
  const turn = (state: DocumentVisibilityState) => {
    tab.visibilityState = state;
    tab.dispatchEvent(new Event("visibilitychange"));
  };
  return { seen, deps, turn };
}

const wait = (polls: number) => vi.advanceTimersByTimeAsync(polls * ORDER_POLL_MS);

beforeEach(() => vi.useFakeTimers());
afterEach(() => vi.useRealTimers());

describe("followOrder", () => {
  it.each(["DELIVERED", "CANCELLED"])("reads every 10 s until %s, then stops", async (last) => {
    const { seen, deps } = harness("PREPARING", last);
    followOrder(order("PLACED"), deps);
    expect(seen.reads).toBe(0); // the card already has this status
    await wait(10);
    expect(seen.shown).toEqual(["PREPARING", last]);
  });

  it("reads at once when the card has no order yet, and never polls a finished one", async () => {
    const { seen, deps } = harness("DELIVERED");
    followOrder(undefined, deps);
    await wait(10);
    expect(seen.reads).toBe(1);
  });

  it("pauses while the tab is hidden and reads as soon as it is back", async () => {
    const { seen, deps, turn } = harness("PREPARING");
    followOrder(order("PLACED"), deps);
    turn("hidden");
    await wait(10);
    expect(seen.reads).toBe(0);
    turn("visible");
    await vi.advanceTimersByTimeAsync(0);
    expect(seen.reads).toBe(1);
  });

  it("keeps trying after a failed read, but not for an order that does not exist", async () => {
    const offline = harness(new ApiError("NETWORK", "off", 0), "PREPARING");
    followOrder(order("PLACED"), offline.deps);
    await wait(2);
    expect(offline.seen.shown).toEqual(["PREPARING"]);
    const gone = harness(new ApiError("ORDER_NOT_FOUND", "no such order", 404));
    followOrder(order("PLACED"), gone.deps);
    await wait(5);
    expect(gone.seen.reads).toBe(1);
  });

  it("stops when the card goes away", async () => {
    const { seen, deps } = harness("PREPARING");
    const stop = followOrder(order("PLACED"), deps);
    stop();
    await wait(5);
    expect(seen.reads).toBe(0);
  });
});
