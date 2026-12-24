import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "./api";
import { followOrder, ORDER_POLL_MS, RECONNECT_MS, type FollowDeps } from "./followOrder";
import type { Order } from "./types";

const order = (status: string): Order => ({
  order_id: "o1", status, restaurant_name: "Dosa Corner", items: [], total: 343, eta_min: 31, delivery_address: "Home",
});

type Connection = {
  push: (status: string) => void;
  end: () => void; // the server closes it
  drop: (error?: Error) => void; // it breaks, or could not be opened
  signal: AbortSignal;
};

/** A tab that can be hidden, a plain read, and streams the test drives by hand. */
function harness(...reads: (string | Error)[]) {
  const tab = new EventTarget() as EventTarget & { visibilityState: DocumentVisibilityState };
  tab.visibilityState = "visible";
  const streams: Connection[] = [];
  const seen = { reads: 0, shown: [] as string[] };
  const deps: FollowDeps = {
    read: async () => {
      const next = reads[Math.min(seen.reads++, reads.length - 1)] ?? "PREPARING";
      if (next instanceof Error) throw next;
      return order(next);
    },
    stream: (onOrder, signal) =>
      new Promise((resolve, reject) => {
        signal.addEventListener("abort", () => reject(new Error("aborted")));
        streams.push({ push: (s) => onOrder(order(s)), end: resolve, drop: (e) => reject(e ?? new Error("broken")), signal });
      }),
    show: (o) => seen.shown.push(o.status),
    page: tab as unknown as FollowDeps["page"],
  };
  const turn = (state: DocumentVisibilityState) => {
    tab.visibilityState = state;
    tab.dispatchEvent(new Event("visibilitychange"));
  };
  const latest = () => streams.at(-1)!;
  return { seen, deps, turn, streams, latest };
}

const wait = (ms: number) => vi.advanceTimersByTimeAsync(ms);

beforeEach(() => vi.useFakeTimers());
afterEach(() => vi.useRealTimers());

describe("followOrder", () => {
  it.each(["DELIVERED", "CANCELLED"])("shows what the stream sends until %s, then does nothing more", async (last) => {
    const { seen, deps, streams, latest } = harness();
    followOrder(order("PLACED"), deps);
    await wait(0);
    latest().push("PREPARING");
    latest().push(last);
    latest().end();
    await wait(10 * ORDER_POLL_MS);
    expect(seen.shown).toEqual(["PREPARING", last]);
    expect([streams.length, seen.reads]).toEqual([1, 0]); // no polling while the stream works
  });

  it("reconnects by itself when the stream breaks, more slowly if it keeps breaking", async () => {
    const { deps, streams, latest } = harness();
    followOrder(order("PLACED"), deps);
    await wait(0);
    for (const delay of [RECONNECT_MS, 2 * RECONNECT_MS, 4 * RECONNECT_MS, 8 * RECONNECT_MS, ORDER_POLL_MS]) {
      const open = streams.length;
      latest().push("PREPARING");
      latest().drop();
      await wait(delay - 1);
      expect(streams.length).toBe(open);
      await wait(1);
      expect(streams.length).toBe(open + 1);
    }
    await wait(60_000);
    latest().push("PREPARING"); // this one lasted: the next is quick again
    latest().end();
    const open = streams.length;
    await wait(RECONNECT_MS);
    expect(streams.length).toBe(open + 1);
  });

  it("reads every 10 s while streaming fails, and goes back to the stream when it works", async () => {
    const { seen, deps, streams, latest } = harness("PREPARING", "OUT_FOR_DELIVERY");
    followOrder(order("PLACED"), deps);
    await wait(0);
    latest().drop(new ApiError("RATE_LIMITED", "too many", 429)); // refused before anything arrived
    await wait(0);
    expect(seen.shown).toEqual(["PREPARING"]);
    await wait(ORDER_POLL_MS);
    expect(streams.length).toBe(2);
    latest().drop();
    await wait(0);
    expect(seen.shown).toEqual(["PREPARING", "OUT_FOR_DELIVERY"]);
    await wait(ORDER_POLL_MS);
    latest().push("DELIVERED");
    latest().end();
    await wait(10 * ORDER_POLL_MS);
    expect([seen.shown.at(-1), seen.reads, streams.length]).toEqual(["DELIVERED", 2, 3]);
  });

  it("closes the stream in a hidden tab and opens a new one at once on return", async () => {
    const { seen, deps, turn, streams, latest } = harness();
    followOrder(order("PLACED"), deps);
    await wait(0);
    latest().push("ACCEPTED");
    turn("hidden");
    expect(streams[0]!.signal.aborted).toBe(true);
    await wait(10 * ORDER_POLL_MS);
    expect([streams.length, seen.reads]).toEqual([1, 0]);
    turn("visible");
    await wait(0);
    expect(streams.length).toBe(2);
    latest().push("OUT_FOR_DELIVERY");
    expect(seen.shown).toEqual(["ACCEPTED", "OUT_FOR_DELIVERY"]);
  });

  it("stops for an order that does not exist", async () => {
    const { seen, deps, streams, latest } = harness();
    followOrder(order("PLACED"), deps);
    await wait(0);
    latest().drop(new ApiError("ORDER_NOT_FOUND", "no such order", 404));
    await wait(10 * ORDER_POLL_MS);
    expect([streams.length, seen.reads]).toEqual([1, 0]);
  });

  it("reads a restored card once, and streams only if the order can still change", async () => {
    const old = harness("DELIVERED");
    followOrder(undefined, old.deps);
    await wait(10 * ORDER_POLL_MS);
    expect([old.seen.reads, old.streams.length, old.seen.shown]).toEqual([1, 0, ["DELIVERED"]]);
    const live = harness("PREPARING");
    followOrder(undefined, live.deps);
    await wait(0);
    expect([live.seen.reads, live.streams.length]).toEqual([1, 1]);
  });

  it("closes the stream when the card goes away", async () => {
    const { seen, deps, streams, latest } = harness();
    const stop = followOrder(order("PLACED"), deps);
    await wait(0);
    stop();
    expect(latest().signal.aborted).toBe(true);
    latest().push("ACCEPTED");
    await wait(10 * ORDER_POLL_MS);
    expect([seen.shown, streams.length]).toEqual([[], 1]);
  });
});
