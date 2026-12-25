// The shapes the backend sends (backend/app/schemas.py). Only the fields this app reads.

export type Diet = "veg" | "jain" | "eggetarian" | "nonveg";

export type VegType = "veg" | "egg" | "nonveg";

export type CartItem = {
  dish_id: string;
  name: string;
  price: number;
  qty: number;
  line_total: number;
  veg_type?: VegType | null; // missing on previews saved before it existed
};

/** A dish a reply offers; `line` is the line of the reply's text that its row replaces. */
export type OptionData = {
  number: number;
  dish_id: string;
  name: string;
  restaurant: string;
  price: number;
  eta_min: number | null;
  veg_type: VegType | null;
  extra: string;
  line: string;
};

/** A button under the newest reply: tapping it sends `message` as a chat message. */
export type QuickReply = { label: string; message: string };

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
  minutes_left?: number | null; // real minutes until delivery, when the server read it; null once over
  sim_speed?: number; // above 1 the demo's deliveries run faster than real time
};

/** A past order as something to order again: today's prices, and the chat message that orders it. */
export type UsualOrder = {
  restaurant_name: string;
  items: CartItem[];
  total: number;
  message: string;
};

export type UsualCard = { kind: "usual" | "again"; order: UsualOrder };

/** An order in the list of past orders (GET /api/orders). */
export type PastOrder = Order & { placed_at: string; reorder_message: string };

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
  confirm_total?: number | null; // this reply asked for the second "yes" on this amount
  options?: OptionData[];
  quick?: QuickReply[];
};

export type ConversationSummary = {
  id: string;
  title: string;
  updated_at: string;
  busy: boolean;
};

export type Conversation = ConversationSummary & { messages: Message[]; lang?: string; price_limit?: number | null };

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
