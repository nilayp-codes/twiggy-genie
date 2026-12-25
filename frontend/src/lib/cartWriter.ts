// The cart's buttons. One request at a time over all lines, because every answer is the whole cart and
// two in flight could arrive out of order. A line keeps only the latest number tapped, so fast taps end
// on the right quantity. Pure (no React): the requests are passed in.

import { ApiError } from "./api";
import type { Cart, CartItem } from "./types";

export const MAX_QTY = 50; // the server's limit (services/cart.py)

export type CartApi = {
  set: (dishId: string, qty: number) => Promise<Cart>; // PATCH: the quantity, not an amount to add
  remove: (dishId: string) => Promise<Cart>;
  add: (dishId: string, qty: number) => Promise<Cart>; // to undo a removal
  read: () => Promise<Cart>;
};

/** A line taken out here, kept to offer Undo where it was. */
export type Removed = { item: CartItem; at: number };

export type CartWrites = {
  target: ReadonlyMap<string, number>; // dish id -> the quantity on its way to the server (0: remove)
  errors: ReadonlyMap<string, string>; // dish id -> why its last change did not go through
  removed: readonly Removed[];
};

export const NO_WRITES: CartWrites = { target: new Map(), errors: new Map(), removed: [] };

export type CartWriter = ReturnType<typeof createCartWriter>;

const problem = (error: unknown) =>
  error instanceof ApiError ? error.message : "Something went wrong. Please try again.";

export function createCartWriter(api: CartApi, onCart: (cart: Cart) => void) {
  const target = new Map<string, number>();
  const errors = new Map<string, string>();
  let removed: Removed[] = [];
  let cart: Cart | null = null;
  let running = false;
  let failures = 0;
  const waiting: (() => void)[] = [];
  let snapshot: CartWrites = NO_WRITES;
  const listeners = new Set<() => void>();

  const has = (dishId: string) => cart?.items.some((i) => i.dish_id === dishId) ?? false;

  function emit(): void {
    snapshot = { target: new Map(target), errors: new Map(errors), removed: [...removed] };
    listeners.forEach((listener) => listener());
  }

  /** The cart as last read: an Undo row goes once its dish is back in it. */
  function seen(next: Cart | null): void {
    cart = next;
    const kept = removed.filter((r) => !has(r.item.dish_id) || target.has(r.item.dish_id));
    if (kept.length === removed.length) return;
    removed = kept;
    emit();
  }

  function take(next: Cart): void {
    seen(next);
    onCart(next);
  }

  async function write(dishId: string, qty: number): Promise<void> {
    try {
      if (has(dishId)) take(await (qty === 0 ? api.remove(dishId) : api.set(dishId, qty)));
      else if (qty > 0) take(await api.add(dishId, qty));
      if (target.get(dishId) === qty) target.delete(dishId); // else it was tapped again: send that
    } catch (error) {
      failures += 1;
      target.delete(dishId);
      errors.set(dishId, problem(error));
      // The request may or may not have arrived, so look before the next one is sent.
      await api.read().then(take, () => undefined);
    }
  }

  async function run(): Promise<void> {
    running = true;
    while (target.size) {
      const [dishId, qty] = target.entries().next().value!;
      await write(dishId, qty);
      seen(cart);
      emit();
    }
    running = false;
    waiting.splice(0).forEach((done) => done());
  }

  return {
    seen,
    subscribe(listener: () => void): () => void {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
    snapshot: () => snapshot,
    busy: () => target.size > 0,

    /** `item` as it is on screen; `at` is its place in the list. */
    change(item: CartItem, at: number, qty: number): void {
      errors.delete(item.dish_id);
      target.set(item.dish_id, Math.min(MAX_QTY, qty));
      if (qty === 0) removed = [...removed.filter((r) => r.item.dish_id !== item.dish_id), { item, at }];
      emit();
      if (!running) void run();
    },

    /** Resolves once nothing is on its way; false if any change failed while waiting. */
    async idle(): Promise<boolean> {
      const before = failures;
      if (running) await new Promise<void>((resolve) => waiting.push(resolve));
      return failures === before;
    },

    /** A chat turn may change the cart, which makes Undo rows and line errors out of date. */
    forget(): void {
      if (!removed.length && !errors.size) return;
      removed = [];
      errors.clear();
      emit();
    },
  };
}

export type Line = {
  item: CartItem;
  at: number;
  qty: number; // on screen: what was tapped, before the server has answered
  saving: boolean;
  removed: boolean;
  error: string | null;
};

/** The cart's lines as they are on screen, with removed ones still in their place. */
export function cartLines(cart: Cart, writes: CartWrites): Line[] {
  const line = (item: CartItem, at: number): Line => {
    const qty = writes.target.get(item.dish_id) ?? item.qty;
    const gone = qty === 0 || !cart.items.some((i) => i.dish_id === item.dish_id) && !writes.target.has(item.dish_id);
    return {
      item, at, qty: gone ? item.qty : qty, removed: gone,
      saving: writes.target.has(item.dish_id), error: writes.errors.get(item.dish_id) ?? null,
    };
  };
  const out = cart.items.map(line);
  const inCart = new Set(cart.items.map((i) => i.dish_id));
  for (const { item, at } of [...writes.removed].sort((a, b) => a.at - b.at)) {
    if (!inCart.has(item.dish_id)) out.splice(Math.min(at, out.length), 0, line(item, at));
  }
  return out;
}
