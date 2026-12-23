// Shared by the tests only.

import type { Conversation, Message, PreviewCardData } from "./types";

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
