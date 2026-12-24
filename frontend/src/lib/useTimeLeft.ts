"use client";

// The minutes until delivery, counting down between the server's updates: the server says how many were
// left when it read the order, and an order can stay in one status for a long while.

import { useEffect, useState } from "react";

import type { Order } from "./types";

const TICK_MS = 5_000;

/** Never below 1: only the server says an order has arrived. */
export function minutesAfter(left: number, elapsedMs: number): number {
  return Math.max(1, Math.ceil(left - elapsedMs / 60_000));
}

/** Undefined once the order is over, or when the server did not say. */
export function useTimeLeft(order: Order): number | undefined {
  const left = order.minutes_left ?? undefined;
  const [elapsed, setElapsed] = useState({ order, ms: 0 });

  useEffect(() => {
    if (left === undefined) return;
    const readAt = Date.now();
    const timer = setInterval(() => setElapsed({ order, ms: Date.now() - readAt }), TICK_MS);
    return () => clearInterval(timer);
  }, [order, left]);

  // A newer reading of the order starts from its own number.
  return left === undefined ? undefined : minutesAfter(left, elapsed.order === order ? elapsed.ms : 0);
}
