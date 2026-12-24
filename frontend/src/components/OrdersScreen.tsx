"use client";

// Past orders, newest first. An order still on its way follows its live status; any of them can be
// ordered again, which opens the chat with the message that does it.

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";

import { AppHeader } from "@/components/AppHeader";
import { ItemList, Totals } from "@/components/chat/Cards";
import { TITLES, Tracker, useLiveOrder } from "@/components/chat/OrderCard";
import { api } from "@/lib/api";
import { isFinal } from "@/lib/followOrder";
import { handOff } from "@/lib/handoff";
import { useSignedIn, useSlow } from "@/lib/hooks";
import { orderLine } from "@/lib/orderLines";
import { shortOrderId } from "@/lib/reply";
import type { PastOrder } from "@/lib/types";
import { orderDate } from "@/lib/words";

const BADGE: Record<string, string> = {
  DELIVERED: "border-line bg-card text-muted",
  CANCELLED: "border-chili bg-chili-soft text-chili",
};
const ON_ITS_WAY = "border-leaf bg-leaf-soft text-leaf-deep";
const nothing = () => undefined; // the row redraws itself; nobody else needs to hear

export function OrderRow({ order: first, onAgain }: { order: PastOrder; onAgain: (message: string) => void }) {
  const order = useLiveOrder(first.order_id, first, nothing) ?? first;
  const over = isFinal(order.status);
  const title = order.status === "PLACED" ? "Placed" : (TITLES[order.status] ?? order.status);
  return (
    <article aria-labelledby={`order-${first.order_id}`} className="card p-4">
      <div className="flex flex-wrap items-start justify-between gap-x-3 gap-y-1">
        <div className="min-w-0">
          <h2 id={`order-${first.order_id}`} className="text-lg font-bold break-words">{order.restaurant_name}</h2>
          <p className="text-sm text-muted">
            <time dateTime={first.placed_at}>{orderDate(first.placed_at)}</time> · Order {shortOrderId(order.order_id)}
          </p>
        </div>
        <span className={`rounded-full border px-3 py-1 text-sm font-bold ${BADGE[order.status] ?? ON_ITS_WAY}`}>{title}</span>
      </div>
      <div className="mt-3">
        {!over && <Tracker status={order.status} />}
        <ItemList items={order.items} />
        <Totals total={order.total} eta={over ? undefined : order.eta_min} address={order.delivery_address} />
      </div>
      <button type="button" className="btn-secondary mt-3 w-full sm:w-auto" onClick={() => onAgain(first.reorder_message)}
        aria-label={`Order again from ${order.restaurant_name}, ${orderDate(first.placed_at)}`}>
        Order again
      </button>
      {/* says each change once; silent when the page opens */}
      <p role="status" className="sr-only">
        {order.status === first.status ? "" : `${orderLine(order.status, "en") ?? title}. ${order.restaurant_name}`}
      </p>
    </article>
  );
}

function useOrders(ready: boolean) {
  const [orders, setOrders] = useState<PastOrder[] | null>(null);
  const [failed, setFailed] = useState(false);
  const load = useCallback(() => {
    api<PastOrder[]>("/api/orders")
      .then((list) => {
        setFailed(false);
        setOrders(list);
      })
      .catch(() => setFailed(true));
  }, []);
  useEffect(() => {
    if (ready) load();
  }, [ready, load]);
  const retry = () => {
    setFailed(false);
    load();
  };
  return { orders, failed, retry };
}

export function OrdersScreen() {
  const ready = useSignedIn();
  const router = useRouter();
  const { orders, failed, retry } = useOrders(ready);
  const slow = useSlow(ready && !orders && !failed);
  const again = (message: string) => {
    handOff(message);
    router.push("/chat");
  };
  return (
    <div className="min-h-dvh">
      <AppHeader />
      <main id="main" className="mx-auto max-w-2xl px-3 py-6 sm:px-6">
        <h1 className="text-2xl font-bold text-leaf-deep">Your orders</h1>
        {failed && (
          <div className="notice mt-4" role="alert">
            <p>Could not load your orders.</p>
            <button type="button" className="btn-secondary mt-2" onClick={retry}>Try again</button>
          </div>
        )}
        {!orders && !failed && (
          <p role="status" className="mt-4 text-muted">{slow ? "Waking up the kitchen…" : "Loading your orders…"}</p>
        )}
        {orders?.length === 0 && (
          <div className="card mt-4 p-6 text-center">
            <p className="text-lg font-bold">No orders yet</p>
            <p className="mt-1 text-muted">Tell Genie what you feel like eating.</p>
            <Link href="/chat" className="btn-primary mt-4">Start a chat</Link>
          </div>
        )}
        {orders && orders.length > 0 && (
          <ul className="mt-4 space-y-4">
            {orders.map((order) => <li key={order.order_id}><OrderRow order={order} onAgain={again} /></li>)}
          </ul>
        )}
      </main>
    </div>
  );
}
