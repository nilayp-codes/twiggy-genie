// Keeps a placed order's status fresh while its card is on screen. The server works the status out from
// timestamps when it is read, so reading it is enough. Live push comes later.

import { ApiError } from "./api";
import type { Order } from "./types";

export const ORDER_POLL_MS = 10_000;
const FINAL = new Set(["DELIVERED", "CANCELLED"]); // an order never leaves these

export type FollowDeps = {
  read: () => Promise<Order>;
  show: (order: Order) => void;
  page: Pick<Document, "visibilityState" | "addEventListener" | "removeEventListener">;
};

/** `known` is the order the card already has, if any. Returns the function that stops following. */
export function followOrder(known: Order | undefined, { read, show, page }: FollowDeps): () => void {
  let timer: ReturnType<typeof setTimeout> | undefined;
  let status = known?.status;
  let reading = false;
  let stopped = false;

  /** The one place a read is planned: none while the tab is hidden, or once nothing can change. */
  function plan(delay: number): void {
    clearTimeout(timer);
    if (stopped || (status && FINAL.has(status)) || page.visibilityState === "hidden") return;
    timer = setTimeout(refresh, delay);
  }

  async function refresh(): Promise<void> {
    if (reading) return; // the read that is running plans the next one
    reading = true;
    try {
      const order = await read();
      status = order.status;
      if (!stopped) show(order);
    } catch (error) {
      if (error instanceof ApiError && error.status === 404) stopped = true; // otherwise try again later
    }
    reading = false;
    plan(ORDER_POLL_MS);
  }

  const onVisibility = () => plan(0); // back on the tab: read at once
  page.addEventListener("visibilitychange", onVisibility);
  plan(known ? ORDER_POLL_MS : 0);
  return () => {
    stopped = true;
    clearTimeout(timer);
    page.removeEventListener("visibilitychange", onVisibility);
  };
}
