"use client";

// A placed or cancelled order: its title and tracker follow the status, which the server pushes while
// it can still change.

import { useEffect, useState } from "react";

import { ItemList, Totals } from "@/components/chat/Cards";
import { CheckIcon, PlacedTick } from "@/components/icons";
import { api } from "@/lib/api";
import { followOrder } from "@/lib/followOrder";
import { useTimeLeft } from "@/lib/useTimeLeft";
import { streamOrder } from "@/lib/orderStream";
import { shortOrderId } from "@/lib/reply";
import type { Order } from "@/lib/types";
import { speedNote } from "@/lib/words";

// The order lifecycle (the last two are its ends): status -> what the card is called.
const STEPS: [string, string][] = [
  ["PLACED", "Order placed"], ["ACCEPTED", "Accepted"], ["PREPARING", "Preparing"],
  ["OUT_FOR_DELIVERY", "On the way"], ["DELIVERED", "Delivered"],
];
export const TITLES: Record<string, string> = { ...Object.fromEntries(STEPS), CANCELLED: "Cancelled" };

export function Tracker({ status }: { status: string }) {
  const at = STEPS.findIndex(([name]) => name === status);
  if (at < 0) return null;
  return (
    <ol aria-label="Order progress" className="mb-3 grid grid-cols-5 text-center text-xs max-sm:-mx-3">
      {STEPS.map(([name, label], i) => (
        <li key={name} aria-current={i === at ? "step" : undefined} className="relative flex min-w-0 flex-col items-center gap-1">
          {i > 0 && (
            <span aria-hidden="true" className="absolute top-2.5 right-1/2 h-0.5 w-full bg-line">
              {/* transitions, not keyframes: they play when the status moves, never when the card appears */}
              <span className={`block h-full origin-left bg-leaf transition-transform duration-500 ${i <= at ? "scale-x-100" : "scale-x-0"}`} />
            </span>
          )}
          {/* z-10: the next step's connector starts at this circle's centre and must pass under it */}
          <span aria-hidden="true" className={`relative z-10 grid size-5 place-items-center rounded-full border-2 text-on-leaf transition-colors duration-500 ${i <= at ? "border-leaf bg-leaf" : "border-edge bg-card"}`}>
            {i <= at && <CheckIcon className="size-3" />}
          </span>
          <span className={i === at ? "font-bold text-leaf-deep" : "text-muted"}>{i === 0 ? "Placed" : label}</span>
        </li>
      ))}
    </ol>
  );
}

function OrderId({ id }: { id: string }) {
  const [state, setState] = useState<"" | "copied" | "failed">("");
  const copy = () => {
    const done = navigator.clipboard?.writeText(id) ?? Promise.reject(new Error("no clipboard"));
    done.then(() => setState("copied"), () => setState("failed"));
  };
  return (
    <div className="mt-2 flex flex-wrap items-center gap-x-3 text-sm text-muted">
      <span>Order <strong className="font-mono text-ink">{shortOrderId(id)}</strong></span>
      <button type="button" onClick={copy} className="text-link inline-flex min-h-11 items-center text-leaf-deep">
        {state === "copied" ? "Copied" : "Copy full id"}
      </button>
      <span role="status" className="sr-only">{state === "copied" ? "Order id copied" : ""}</span>
      {state === "failed" && <span className="w-full break-all">Copy it from here: {id}</span>}
    </div>
  );
}

type Props = {
  id: string;
  initial?: Order;
  fresh: boolean;
  fallback: React.ReactNode;
  onStatus: (order: Order) => void; // must not change between renders: it is part of the following
};

/** The order as the server last told it, following its status while it can still change. `initial`
    and `onStatus` must not change between renders: they are part of the following. */
export function useLiveOrder(id: string, initial: Order | undefined, onStatus: (order: Order) => void): Order | undefined {
  const [read, setRead] = useState<Order | null>(null);

  useEffect(
    () =>
      followOrder(initial, {
        read: () => api<Order>(`/api/orders/${id}`),
        stream: (onOrder, signal) => streamOrder(id, onOrder, signal),
        show: (next) => {
          setRead(next);
          onStatus(next);
        },
        page: document,
      }),
    [id, initial, onStatus],
  );
  return read ?? initial;
}

/** The delivery time of an order on its way: what is left of it, and why the demo is quick. */
export function OrderTotals({ order }: { order: Order }) {
  const over = order.status === "CANCELLED" || order.status === "DELIVERED";
  const left = useTimeLeft(order);
  const note = over ? null : speedNote(order.sim_speed);
  return (
    <>
      <Totals total={order.total} address={order.delivery_address}
        left={over ? undefined : left} eta={over || left !== undefined ? undefined : order.eta_min} />
      {note && <p className="mt-2 text-xs text-muted">{note}</p>}
    </>
  );
}

/** `initial` comes with a live reply; after a reload the order is read by its id. */
export function OrderCard({ id, initial, fresh, fallback, onStatus }: Props) {
  const order = useLiveOrder(id, initial, onStatus);
  if (!order) return fallback;
  const cancelled = order.status === "CANCELLED";
  return (
    <div role="group" aria-label={cancelled ? "Cancelled order" : "Placed order"} className={`card overflow-hidden ${fresh ? "slide-up" : ""}`}>
      <header className={`flex items-center gap-3 px-4 py-3 ${cancelled ? "bg-chili-soft" : "bg-leaf text-on-leaf"}`}>
        {!cancelled && (
          <span className="grid size-9 shrink-0 place-items-center rounded-full bg-card text-leaf">
            <PlacedTick className={`size-6 ${fresh ? "draw" : ""}`} />
          </span>
        )}
        <div className="min-w-0">
          <h2 className="text-xl font-bold">{TITLES[order.status] ?? "Order"}</h2>
          {/* not a live region: the chat's order line announces the change, once */}
          <p className="text-sm break-words">
            {order.restaurant_name} · {order.status.replace(/_/g, " ").toLowerCase()}
          </p>
        </div>
      </header>
      <div className="px-4 py-3">
        <Tracker status={order.status} />
        <ItemList items={order.items} />
        <OrderTotals order={order} />
        <OrderId id={order.order_id} />
      </div>
    </div>
  );
}
