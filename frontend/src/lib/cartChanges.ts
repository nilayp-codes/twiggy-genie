// Which cart lines are new or have a new quantity, so only those are highlighted.

import type { Cart } from "./types";

export type CartChanges = {
  lines: Set<string>; // dish ids
  total: boolean;
  version: number; // goes into React keys, so a second change highlights again
};

export const NO_CHANGES: CartChanges = { lines: new Set(), total: false, version: 0 };

/** The same cart read again keeps `previous`, so a highlight that is playing is not cut off. */
export function cartChanges(before: Cart | null, after: Cart | null, previous: CartChanges): CartChanges {
  if (!before || !after) return previous; // the first read is not a change
  const old = new Map(before.items.map((item) => [item.dish_id, item.qty]));
  const lines = new Set(after.items.filter((item) => old.get(item.dish_id) !== item.qty).map((item) => item.dish_id));
  const total = before.subtotal !== after.subtotal;
  return lines.size || total ? { lines, total, version: previous.version + 1 } : previous;
}
