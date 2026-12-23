"use client";

// The order preview (with its two buttons) and the card for a placed or cancelled order.

import { useEffect, useRef, useState } from "react";

import { api } from "@/lib/api";
import { followOrder } from "@/lib/followOrder";
import type { CartItem, Order, PreviewCardData } from "@/lib/types";
import { allergenLine, inRupees, rupees } from "@/lib/words";

export function ItemList({ items }: { items: CartItem[] }) {
  return (
    <ul className="space-y-1">
      {items.map((item) => (
        <li key={item.dish_id} className="flex items-baseline gap-2">
          <span className="shrink-0 font-bold">{item.qty} ×</span>
          <span className="min-w-0 flex-1 break-words">{item.name}</span>
          <span className="shrink-0 tabular-nums">{rupees(item.line_total)}</span>
        </li>
      ))}
    </ul>
  );
}

/** `eta` is left out once there is nothing to wait for. */
function Totals({ total, eta, address }: { total: number; eta?: number; address: string }) {
  return (
    <dl className="mt-3 grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 border-t border-dashed border-line pt-3">
      <dt className="text-muted">Total</dt>
      <dd className="text-right text-lg font-bold tabular-nums">{rupees(total)}</dd>
      {eta !== undefined && (
        <>
          <dt className="text-muted">Arrives in</dt>
          <dd className="text-right">about {eta} min</dd>
        </>
      )}
      <dt className="text-muted">Deliver to</dt>
      <dd className="min-w-0 text-right break-words">{address}</dd>
    </dl>
  );
}

type PreviewProps = { data: PreviewCardData; open: boolean; onYes: () => void; onChange: () => void };

export function PreviewCard({ data, open, onYes, onChange }: PreviewProps) {
  const { preview, notes } = data;
  const warnings = [...notes, ...preview.warnings];
  const contains = allergenLine(preview.allergens);
  const card = useRef<HTMLDivElement>(null);
  // The buttons go away once pressed: focus stays on the card instead of falling back to the page.
  const yes = () => {
    card.current?.focus();
    onYes();
  };
  return (
    <div ref={card} tabIndex={-1} role="group" aria-label="Order preview" className={`card rise overflow-hidden ${open ? "border-leaf shadow-raised" : ""}`}>
      <header className="border-b border-line bg-leaf-soft px-4 py-2">
        <p className="text-xs font-bold tracking-wide text-leaf-deep uppercase">Order preview · not placed yet</p>
        <h2 className="text-lg font-bold break-words">{preview.restaurant_name}</h2>
      </header>
      <div className="px-4 py-3">
        <ItemList items={preview.items} />
        {contains && <p className="mt-2 text-sm text-muted">{contains}</p>}
        <Totals total={preview.total} eta={preview.eta_min} address={preview.delivery_address} />
        {warnings.length > 0 && (
          <ul className="notice mt-3 space-y-1">
            {warnings.map((warning) => <li key={warning}><strong>Heads up:</strong> {inRupees(warning)}</li>)}
          </ul>
        )}
        {preview.needs_high_value_confirmation && (
          <p className="notice mt-3">Above ₹2,000: Genie will ask once more before placing it.</p>
        )}
        {open ? (
          <div className="mt-4 grid gap-2 sm:grid-cols-2">
            <button type="button" className="btn-primary" onClick={yes}>Yes, place order</button>
            <button type="button" className="btn-secondary" onClick={onChange}>Change something</button>
          </div>
        ) : (
          <p className="mt-3 text-sm text-muted">This preview is closed.</p>
        )}
      </div>
    </div>
  );
}

const TITLES: Record<string, string> = { DELIVERED: "Order delivered", CANCELLED: "Order cancelled" };

/** `initial` comes with a live reply; after a reload the order is read by its id. Either way the status
    is read again while it can still change. */
export function OrderCard({ id, initial, fallback }: { id: string; initial?: Order; fallback: React.ReactNode }) {
  const [read, setRead] = useState<Order | null>(null);
  const order = read ?? initial;

  useEffect(
    () => followOrder(initial, { read: () => api<Order>(`/api/orders/${id}`), show: setRead, page: document }),
    [id, initial],
  );

  if (!order) return fallback;
  const cancelled = order.status === "CANCELLED";
  const over = cancelled || order.status === "DELIVERED";
  const title = TITLES[order.status] ?? "Order placed";
  return (
    <div role="group" aria-label={cancelled ? "Cancelled order" : "Placed order"} className="card rise overflow-hidden">
      <header className={`px-4 py-3 ${cancelled ? "bg-chili-soft" : "bg-leaf text-on-leaf"}`}>
        <h2 className="text-xl font-bold">{title}</h2>
        {/* role=status: a screen reader hears the order move on */}
        <p role="status" className="text-sm break-words">
          {order.restaurant_name} · {order.status.replace(/_/g, " ").toLowerCase()}
        </p>
      </header>
      <div className="px-4 py-3">
        <ItemList items={order.items} />
        <Totals total={order.total} eta={over ? undefined : order.eta_min} address={order.delivery_address} />
        <p className="mt-2 text-xs break-all text-muted">Order id {order.order_id}</p>
      </div>
    </div>
  );
}
