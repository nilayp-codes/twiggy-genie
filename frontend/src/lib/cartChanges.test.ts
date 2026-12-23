import { describe, expect, it } from "vitest";

import { cartChanges, NO_CHANGES } from "./cartChanges";
import type { Cart } from "./types";

const cart = (qty: number, subtotal = qty * 90): Cart => ({
  restaurant_id: "R001", restaurant_name: "Dosa Corner", item_count: qty, subtotal, eta_min: null, warnings: [],
  items: [{ dish_id: "D0001", name: "Idli", price: 90, qty, line_total: subtotal }],
});

describe("cart highlights", () => {
  it("the first read is not a change", () => {
    expect(cartChanges(null, cart(1), NO_CHANGES)).toBe(NO_CHANGES);
  });

  it("marks a new quantity, and the same cart read again keeps the mark", () => {
    const changed = cartChanges(cart(1), cart(2), NO_CHANGES);
    expect(changed).toMatchObject({ total: true, version: 1 });
    expect([...changed.lines]).toEqual(["D0001"]);
    expect(cartChanges(cart(2), cart(2), changed)).toBe(changed);
  });
});
