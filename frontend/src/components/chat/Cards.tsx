"use client";

// The order preview (with its two buttons), and the parts it shares with the order card and the cart.

import { useRef } from "react";

import { VegMark } from "@/components/VegMark";
import type { Answer } from "@/lib/chatState";
import { onScreen } from "@/lib/reply";
import type { CartItem, PreviewCardData } from "@/lib/types";
import { allergenLine, rupees } from "@/lib/words";

export function ItemList({ items }: { items: CartItem[] }) {
  return (
    <ul className="space-y-1">
      {items.map((item) => (
        <li key={item.dish_id} className="flex items-baseline gap-2">
          <span className="shrink-0 font-bold">{item.qty} ×</span>
          <span className="min-w-0 flex-1 break-words">
            <VegMark type={item.veg_type} />
            {item.name}
          </span>
          <span className="shrink-0 tabular-nums">{rupees(item.line_total)}</span>
        </li>
      ))}
    </ul>
  );
}

type TotalsProps = { total: number; eta?: number; left?: number; address: string };

/** `eta` (a preview) or `left` (a placed order); both are left out once there is nothing to wait for. */
export function Totals({ total, eta, left, address }: TotalsProps) {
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
      {left !== undefined && (
        <>
          <dt className="text-muted">Time left</dt>
          <dd className="text-right">about {left} min</dd>
        </>
      )}
      <dt className="text-muted">Deliver to</dt>
      <dd className="min-w-0 text-right break-words">{onScreen(address)}</dd>
    </dl>
  );
}

/** The one thing to offer when the cart is no longer what was shown. The message is previewed by code. */
export const UPDATED_ORDER = "See updated order";

type PreviewProps = {
  data: PreviewCardData;
  answer: Answer;
  fresh: boolean;
  onYes: () => void;
  onChange: () => void;
  onRefresh: () => void;
};

export function PreviewCard({ data, answer, fresh, onYes, onChange, onRefresh }: PreviewProps) {
  const { preview, notes } = data;
  const warnings = [...notes, ...preview.warnings];
  const contains = allergenLine(preview.allergens);
  const open = answer === "open";
  const card = useRef<HTMLDivElement>(null);
  // The buttons go away once pressed: focus stays on the card instead of falling back to the page.
  const press = (send: () => void) => () => {
    card.current?.focus();
    send();
  };
  return (
    <div ref={card} tabIndex={-1} role="group" aria-label="Order preview" className={`card overflow-hidden ${fresh ? "slide-up" : ""} ${open ? "border-leaf shadow-raised" : ""}`}>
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
            {warnings.map((warning) => <li key={warning}><strong>Heads up:</strong> {onScreen(warning)}</li>)}
          </ul>
        )}
        {preview.needs_high_value_confirmation && (
          <p className="notice mt-3">Above ₹2,000: Genie will ask once more before placing it.</p>
        )}
        {open && (
          <div className="mt-4 grid gap-2 sm:grid-cols-2">
            <button type="button" className="btn-primary" onClick={press(onYes)}>Yes, place order</button>
            <button type="button" className="btn-secondary" onClick={onChange}>Change something</button>
          </div>
        )}
        {answer === "changed" && (
          <div className="mt-4">
            <p role="status" className="mb-2 text-sm text-muted">Your cart changed, so this preview is closed.</p>
            <button type="button" className="btn-primary w-full" onClick={press(onRefresh)}>{UPDATED_ORDER}</button>
          </div>
        )}
        {answer === "closed" && <p className="mt-3 text-sm text-muted">This preview is closed.</p>}
      </div>
    </div>
  );
}

type ConfirmProps = { total: number; fresh: boolean; onYes: () => void; onNo: () => void };

/** The second question above ₹2,000, answered with a tap. Each button sends an ordinary chat message. */
export function ConfirmButtons({ total, fresh, onYes, onNo }: ConfirmProps) {
  return (
    <div role="group" aria-label="Confirm the amount" className={`grid gap-2 sm:grid-cols-2 ${fresh ? "rise" : ""}`}>
      <button type="button" className="btn-primary" onClick={onYes}>Yes, place {rupees(total)} order</button>
      <button type="button" className="btn-secondary" onClick={onNo}>No, change it</button>
    </div>
  );
}
