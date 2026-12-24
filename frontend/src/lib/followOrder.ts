// Keeps a placed order's status fresh while its card is on screen. The server pushes changes over a
// stream. If the stream breaks it is opened again; if it cannot be used at all, the order is read every
// 10 s as before. Nothing runs in a hidden tab, and coming back reads the status at once.

import { ApiError } from "./api";
import type { Order } from "./types";

export const ORDER_POLL_MS = 10_000;
export const RECONNECT_MS = 1_000;
const STEADY_MS = 30_000; // a stream that lasted this long was working: open the next one quickly
const FINAL = new Set(["DELIVERED", "CANCELLED"]); // an order never leaves these

export const isFinal = (status: string) => FINAL.has(status);

export type FollowDeps = {
  read: () => Promise<Order>;
  /** Resolves when the server ends the stream; rejects when it cannot be opened or breaks. */
  stream: (onOrder: (order: Order) => void, signal: AbortSignal) => Promise<void>;
  show: (order: Order) => void;
  page: Pick<Document, "visibilityState" | "addEventListener" | "removeEventListener">;
};

const isGone = (error: unknown) => error instanceof ApiError && error.status === 404;

/** `known` is the order the card already has, if any. Returns the function that stops following. */
export function followOrder(known: Order | undefined, { read, stream, show, page }: FollowDeps): () => void {
  let status = known?.status;
  let stopped = false;
  let timer: ReturnType<typeof setTimeout> | undefined;
  let current: AbortController | null = null; // the attempt that is running, if one is
  let brokeEarly = 0; // streams in a row that did not last

  const over = () => stopped || (status !== undefined && isFinal(status));
  const accept = (order: Order) => {
    if (stopped) return;
    status = order.status;
    show(order);
  };

  async function readOnce(signal: AbortSignal): Promise<void> {
    try {
      const order = await read();
      if (!signal.aborted) accept(order);
    } catch (error) {
      if (isGone(error)) stopped = true; // otherwise try again later
    }
  }

  /** A stream until it ends; a plain read if it never said anything. Returns how long to wait. */
  async function attempt(signal: AbortSignal): Promise<number> {
    const started = Date.now();
    let heard = false;
    try {
      await stream((order) => {
        if (signal.aborted) return;
        heard = true;
        accept(order);
      }, signal);
    } catch (error) {
      if (isGone(error)) stopped = true;
    }
    if (signal.aborted || over()) return 0;
    if (!heard) {
      await readOnce(signal);
      return ORDER_POLL_MS;
    }
    brokeEarly = Date.now() - started >= STEADY_MS ? 0 : brokeEarly + 1;
    return Math.min(ORDER_POLL_MS, RECONNECT_MS * 2 ** Math.max(0, brokeEarly - 1));
  }

  async function run(): Promise<void> {
    if (current || over() || page.visibilityState === "hidden") return;
    const mine = (current = new AbortController());
    // A card restored from a saved chat has no order yet, and most such orders are long over.
    if (status === undefined) await readOnce(mine.signal);
    const wait = over() || mine.signal.aborted ? 0 : await attempt(mine.signal);
    if (current !== mine) return; // paused or stopped meanwhile
    current = null;
    if (!over()) timer = setTimeout(run, wait);
  }

  function pause(): void {
    clearTimeout(timer);
    current?.abort();
    current = null;
  }
  const onVisibility = () => {
    if (page.visibilityState === "hidden") return pause();
    clearTimeout(timer); // back on the tab: do not wait out a planned delay
    void run();
  };

  page.addEventListener("visibilitychange", onVisibility);
  void run();
  return () => {
    stopped = true;
    pause();
    page.removeEventListener("visibilitychange", onVisibility);
  };
}
