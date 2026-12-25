// Shared by the tests only.

import type { Cart, CartItem, Conversation, Message, PreviewCardData } from "./types";

export const PREVIEW: PreviewCardData = {
  notes: [],
  preview: {
    restaurant_name: "Dosa Corner", total: 343, eta_min: 31, delivery_address: "Eval address, Bengaluru",
    items: [{ dish_id: "D0001", name: "Masala Dosa", price: 343, qty: 1, line_total: 343 }],
    warnings: [], needs_high_value_confirmation: false, expires_at: "2026-12-23T12:10:00+00:00",
  },
};

export function message(id: number, role: "user" | "assistant", text: string, patch: Partial<Message> = {}): Message {
  return { id, role, text, tools: [], preview: null, ...patch };
}

export function conversation(messages: Message[], busy = false): Conversation {
  return { id: "c1", title: "dosa", updated_at: "2026-12-23T12:00:00+00:00", busy, messages };
}

export const DOSA: CartItem = { dish_id: "D0001", name: "Masala Dosa", price: 343, qty: 1, line_total: 343, veg_type: "veg" };
export const LASSI: CartItem = { dish_id: "D0002", name: "Sweet Lassi", price: 60, qty: 1, line_total: 60, veg_type: "veg" };

export function cartOf(...items: CartItem[]): Cart {
  const lines = items.map((i) => ({ ...i, line_total: i.price * i.qty }));
  return {
    restaurant_id: lines.length ? "R001" : null, restaurant_name: lines.length ? "Dosa Corner" : null, items: lines,
    item_count: lines.reduce((n, i) => n + i.qty, 0), subtotal: lines.reduce((n, i) => n + i.line_total, 0),
    eta_min: lines.length ? 31 : null, warnings: [],
  };
}
