// The shapes the backend sends (backend/app/schemas.py). Only the fields this app reads.

export type Diet = "veg" | "jain" | "eggetarian" | "nonveg";

export type CartItem = {
  dish_id: string;
  name: string;
  price: number;
  qty: number;
  line_total: number;
};

export type Cart = {
  restaurant_id: string | null;
  restaurant_name: string | null;
  items: CartItem[];
  item_count: number;
  subtotal: number;
  eta_min: number | null;
  warnings: string[];
};

export type Preview = {
  restaurant_name: string;
  items: CartItem[];
  total: number;
  eta_min: number;
  delivery_address: string;
  warnings: string[];
  needs_high_value_confirmation: boolean;
  expires_at: string;
  allergens?: string[]; // missing on previews saved before it existed
};

/** `notes` are the limit warnings the agent added ("over your 35 min limit"). */
export type PreviewCardData = { preview: Preview; notes: string[] };

export type Order = {
  order_id: string;
  status: string;
  restaurant_name: string;
  items: CartItem[];
  total: number;
  eta_min: number;
  delivery_address: string;
};

export type ToolTrace = {
  name: string;
  args: Record<string, unknown>;
  ok: boolean;
  ms: number;
  summary: string;
};

export type Message = {
  id: number;
  role: string;
  text: string;
  tools: ToolTrace[];
  preview: PreviewCardData | null;
};

export type ConversationSummary = {
  id: string;
  title: string;
  updated_at: string;
  busy: boolean;
};

export type Conversation = ConversationSummary & { messages: Message[]; lang?: string };

export type Profile = {
  email: string;
  name: string;
  city: string;
  address: string;
  diet: Diet;
  allergens: string[];
  budget: number;
};

export type CatalogSummary = {
  dish_count: number;
  restaurant_count: number;
  samples: { name: string; price: number; restaurant: string; city: string }[];
};

export type ProfileUpdateResult = Profile & { removed_from_cart: string[] };
