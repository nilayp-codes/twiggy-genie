import { describe, expect, it } from "vitest";

import { ApiError } from "./api";
import { cartLines, createCartWriter, type CartApi } from "./cartWriter";
import { cartOf, DOSA, LASSI } from "./testData";
import type { Cart, CartItem } from "./types";

/** A server that answers when told to, so a test can tap while a request is in flight. */
function server(start: Cart) {
  let cart = start;
  const sent: string[] = [];
  const open: ((error?: ApiError) => void)[] = [];
  const request = (name: string, change: () => Cart) => {
    sent.push(name);
    return new Promise<Cart>((resolve, reject) => {
      open.push((error) => (error ? reject(error) : resolve((cart = change()))));
    });
  };
  const items = () => cart.items;
  const api: CartApi = {
    set: (id, qty) => request(`PATCH ${id} ${qty}`, () => cartOf(...items().map((i) => (i.dish_id === id ? { ...i, qty } : i)))),
    remove: (id) => request(`DELETE ${id}`, () => cartOf(...items().filter((i) => i.dish_id !== id))),
    add: (id, qty) => request(`POST ${id} ${qty}`, () => cartOf(...items(), { ...(id === DOSA.dish_id ? DOSA : LASSI), qty })),
    read: () => Promise.resolve(cart),
  };
  const answer = async (error?: ApiError) => {
    open.shift()!(error);
    for (let i = 0; i < 5; i++) await Promise.resolve();
  };
  return { api, sent, answer, now: () => cart };
}

function start(...given: CartItem[]) {
  const items = given.length ? given : [DOSA];
  const shop = server(cartOf(...items));
  let cart = shop.now();
  const writer = createCartWriter(shop.api, (next) => (cart = next));
  writer.seen(cart);
  const lines = () => cartLines(cart, writer.snapshot());
  return { shop, writer, lines, cart: () => cart };
}

describe("fast taps", () => {
  it("sends one request at a time, then only the latest number", async () => {
    const { shop, writer, lines } = start();
    for (const qty of [2, 3, 4, 5]) writer.change(DOSA, 0, qty);
    expect(shop.sent).toEqual(["PATCH D0001 2"]);
    expect(lines()[0]).toMatchObject({ qty: 5, saving: true });
    await shop.answer();
    expect(shop.sent).toEqual(["PATCH D0001 2", "PATCH D0001 5"]);
    expect(lines()[0]).toMatchObject({ qty: 5, saving: true }); // never shows the 2 again
    await shop.answer();
    expect(lines()[0]).toMatchObject({ qty: 5, saving: false });
    expect(shop.now().items[0]!.qty).toBe(5);
  });

  it("lands on the right number when they return to what is being sent", async () => {
    const { shop, writer } = start();
    writer.change(DOSA, 0, 2);
    writer.change(DOSA, 0, 3);
    writer.change(DOSA, 0, 2);
    await shop.answer();
    expect(shop.sent).toEqual(["PATCH D0001 2"]);
    expect(writer.busy()).toBe(false);
  });

  it("keeps the other lines waiting their turn, so an older answer cannot win", async () => {
    const { shop, writer, cart } = start(DOSA, LASSI);
    writer.change(DOSA, 0, 2);
    writer.change(LASSI, 1, 3);
    expect(shop.sent).toEqual(["PATCH D0001 2"]);
    await shop.answer();
    await shop.answer();
    expect(cart().items.map((i) => i.qty)).toEqual([2, 3]);
  });

  it("stops at 50", async () => {
    const { shop, writer } = start();
    writer.change(DOSA, 0, 60);
    expect(shop.sent).toEqual(["PATCH D0001 50"]);
  });
});

describe("remove and undo", () => {
  it("keeps the removed line in its place with Undo, which adds it again", async () => {
    const { shop, writer, lines } = start({ ...DOSA, qty: 2 }, LASSI);
    writer.change({ ...DOSA, qty: 2 }, 0, 0);
    expect(lines().map((l) => [l.item.name, l.removed])).toEqual([[DOSA.name, true], [LASSI.name, false]]);
    await shop.answer();
    expect(lines().map((l) => l.removed)).toEqual([true, false]);
    writer.change({ ...DOSA, qty: 2 }, 0, 2);
    expect(shop.sent).toEqual(["DELETE D0001", "POST D0001 2"]);
    expect(lines()[0]).toMatchObject({ removed: false, qty: 2, saving: true });
    await shop.answer();
    expect(lines()).toHaveLength(2);
    expect(writer.snapshot().removed).toEqual([]);
  });

  it("an Undo before the removal is answered waits for it, then adds", async () => {
    const { shop, writer } = start();
    writer.change(DOSA, 0, 0);
    writer.change(DOSA, 0, 1);
    await shop.answer();
    expect(shop.sent).toEqual(["DELETE D0001", "POST D0001 1"]);
  });

  it("forgets Undo once the chat takes over", async () => {
    const { shop, writer, lines } = start();
    writer.change(DOSA, 0, 0);
    await shop.answer();
    writer.forget();
    expect(lines()).toEqual([]);
  });
});

describe("a change the server refuses", () => {
  const refused = new ApiError("CART_RESTAURANT_MISMATCH", "Your cart has food from another restaurant.", 409);

  it("puts the server's words on the line, shows its quantity, and says the wait failed", async () => {
    const { shop, writer, lines } = start();
    writer.change(DOSA, 0, 4);
    const saved = writer.idle();
    await shop.answer(refused);
    expect(await saved).toBe(false);
    expect(lines()[0]).toMatchObject({ qty: 1, saving: false, error: refused.message });
  });

  it("clears the error at the next tap", async () => {
    const { shop, writer, lines } = start();
    writer.change(DOSA, 0, 4);
    await shop.answer(refused);
    writer.change(DOSA, 0, 2);
    expect(lines()[0]!.error).toBeNull();
    const saved = writer.idle();
    await shop.answer();
    expect(await saved).toBe(true);
  });

  it("keeps the removed line when a removal does not go through", async () => {
    const { shop, writer, lines } = start();
    writer.change(DOSA, 0, 0);
    await shop.answer(refused);
    expect(lines()).toMatchObject([{ removed: false, qty: 1, error: refused.message }]);
  });
});
