"use client";

// The cart as the server last reported it. Changes are made by asking Genie.

import { ItemList } from "@/components/chat/Cards";
import { useCartChanges } from "@/lib/hooks";
import type { Cart } from "@/lib/types";
import { inRupees, rupees } from "@/lib/words";

export function CartPanel({ cart, failed }: { cart: Cart | null; failed: boolean }) {
  const changes = useCartChanges(cart);
  if (!cart) {
    const text = failed ? "Could not load your cart. Reload the page to try again." : "Loading your cart…";
    return <p role="status" className="text-sm text-muted">{text}</p>;
  }
  if (cart.items.length === 0) {
    return <p className="text-sm text-muted">Your cart is empty. Ask Genie for something and it will show up here.</p>;
  }
  return (
    <div>
      <p className="mb-2 font-bold break-words">{cart.restaurant_name}</p>
      <ItemList items={cart.items} changes={changes} />
      <div className="mt-3 flex items-baseline justify-between border-t border-dashed border-line pt-3">
        <span className="text-muted">Subtotal</span>
        <span key={changes.version} className={`text-lg font-bold tabular-nums ${changes.total ? "flash" : ""}`}>{rupees(cart.subtotal)}</span>
      </div>
      {cart.eta_min !== null && <p className="text-sm text-muted">Delivery in about {cart.eta_min} min</p>}
      {cart.warnings.length > 0 && (
        <ul className="notice mt-3 space-y-1">
          {cart.warnings.map((warning) => <li key={warning}>{inRupees(warning)}</li>)}
        </ul>
      )}
      <p className="mt-3 text-sm text-muted">To change it, just tell Genie: &ldquo;make it two&rdquo;.</p>
    </div>
  );
}

/** The one-line summary on a phone's bottom bar. */
export function cartSummary(cart: Cart | null): string {
  if (!cart) return "Your cart"; // not read yet: "empty" would be a guess
  if (cart.item_count === 0) return "Cart is empty";
  return `${cart.item_count} ${cart.item_count === 1 ? "item" : "items"} · ${rupees(cart.subtotal)}`;
}
