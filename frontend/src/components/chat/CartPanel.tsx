"use client";

// The cart as the server last reported it, with buttons on each line. Asking Genie works too.

import { CartLines } from "@/components/chat/CartLines";
import type { CartWriter, CartWrites } from "@/lib/cartWriter";
import { useCartChanges } from "@/lib/hooks";
import type { Cart } from "@/lib/types";
import { cartWarnings, inRupees, rupees } from "@/lib/words";

export type CartPanelProps = {
  cart: Cart | null;
  failed: boolean;
  limit: number | null; // the budget stated in this chat, if there is one
  writer: CartWriter;
  writes: CartWrites;
  busy: boolean; // a chat turn is running, and may change the cart itself
};

export function CartPanel({ cart, failed, limit, writer, writes, busy }: CartPanelProps) {
  const changes = useCartChanges(cart);
  if (!cart) {
    const text = failed ? "Could not load your cart. Reload the page to try again." : "Loading your cart…";
    return <p role="status" className="text-sm text-muted">{text}</p>;
  }
  const empty = cart.items.length === 0;
  const saving = writes.target.size > 0;
  const warnings = cartWarnings(cart.warnings, cart.subtotal, limit);
  // One tree for a full and an emptied cart: the lines must stay mounted, or removing the last dish
  // would take the keyboard's focus off its Undo button.
  return (
    <div>
      {!empty && <p className="mb-2 font-bold break-words">{cart.restaurant_name}</p>}
      <CartLines cart={cart} writer={writer} writes={writes} busy={busy} changes={changes} />
      {empty && <p className="text-sm text-muted">Your cart is empty. Ask Genie for something and it will show up here.</p>}
      {!empty && (
        <>
          <div className="mt-1 flex items-baseline justify-between border-t border-dashed border-line pt-3">
            <span className="text-muted">Subtotal</span>
            <span key={changes.version} className={`text-lg font-bold tabular-nums ${saving ? "text-muted" : ""} ${changes.total ? "flash" : ""}`}>{rupees(cart.subtotal)}</span>
          </div>
          {cart.eta_min !== null && <p className="text-sm text-muted">Delivery in about {cart.eta_min} min</p>}
          {warnings.length > 0 && (
            <ul className="notice mt-3 space-y-1">
              {warnings.map((warning) => <li key={warning}>{inRupees(warning)}</li>)}
            </ul>
          )}
          <p className="mt-3 text-sm text-muted">Or just tell Genie: &ldquo;make it two&rdquo;.</p>
        </>
      )}
    </div>
  );
}

/** The one-line summary on a phone's bottom bar. */
export function cartSummary(cart: Cart | null): string {
  if (!cart) return "Your cart"; // not read yet: "empty" would be a guess
  if (cart.item_count === 0) return "Cart is empty";
  return `${cart.item_count} ${cart.item_count === 1 ? "item" : "items"} · ${rupees(cart.subtotal)}`;
}
