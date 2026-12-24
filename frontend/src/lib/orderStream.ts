// One connection to GET /api/orders/{id}/stream. It gives up on a connection that has gone quiet, so a
// dead network or a proxy that holds the stream back ends in an error instead of waiting for ever.

import { send } from "./api";
import { readSse } from "./sse";
import type { Order } from "./types";

export const FIRST_BYTES_MS = 10_000; // the server sends the status at once
export const SILENCE_MS = 35_000; // and a heartbeat every 15 s after that

export async function streamOrder(id: string, onOrder: (order: Order) => void, signal: AbortSignal): Promise<void> {
  if (signal.aborted) return;
  const connection = new AbortController();
  const close = () => connection.abort();
  signal.addEventListener("abort", close);
  let watchdog = setTimeout(close, FIRST_BYTES_MS);
  const alive = () => {
    clearTimeout(watchdog);
    watchdog = setTimeout(close, SILENCE_MS);
  };
  try {
    const response = await send(`/api/orders/${encodeURIComponent(id)}/stream`, { signal: connection.signal });
    await readSse(
      response.body!,
      (event) => {
        if (event.event === "status") onOrder((JSON.parse(event.data) as { order: Order }).order);
      },
      alive,
    );
  } finally {
    clearTimeout(watchdog);
    signal.removeEventListener("abort", close);
  }
}
