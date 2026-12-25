// Tool calls and results in plain words, for the trace.

import type { Step } from "./chatState";

type Words = { running: string; done: string; failed: string };

const TOOLS: Record<string, Words> = {
  search_restaurants: { running: "Searching restaurants", done: "Searched restaurants", failed: "Search restaurants" },
  find_restaurant: { running: "Looking up a restaurant", done: "Looked up the restaurant", failed: "Look up the restaurant" },
  get_menu: { running: "Reading the menu", done: "Read the menu", failed: "Read the menu" },
  add_to_cart: { running: "Adding to your cart", done: "Added to your cart", failed: "Add to your cart" },
  update_cart_item: { running: "Changing your cart", done: "Changed your cart", failed: "Change your cart" },
  view_cart: { running: "Checking your cart", done: "Checked your cart", failed: "Check your cart" },
  preview_order: { running: "Preparing the order preview", done: "Prepared the preview", failed: "Prepare the preview" },
  place_order: { running: "Placing your order", done: "Placed your order", failed: "Place the order" },
  track_order: { running: "Checking your order", done: "Checked your order", failed: "Check your order" },
  cancel_order: { running: "Cancelling your order", done: "Cancelled your order", failed: "Cancel the order" },
  get_usual_orders: { running: "Looking at your past orders", done: "Looked at your past orders", failed: "Look at past orders" },
};

const REASONS: Record<string, string> = {
  ALLERGEN_CONFLICT: "blocked, it contains one of your allergens",
  DIET_CONFLICT: "blocked, it does not fit your diet",
  RESTAURANT_CLOSED: "the restaurant is closed",
  CART_RESTAURANT_MISMATCH: "your cart has food from another restaurant",
  CART_EMPTY: "the cart is empty",
  DISH_NOT_FOUND: "no such dish",
  RESTAURANT_NOT_FOUND: "no such restaurant",
  ORDER_NOT_FOUND: "no such order",
  CANCEL_NOT_ALLOWED: "it is too late to cancel",
  INVALID_QUANTITY: "that quantity is not possible",
  CONFIRMATION_EXPIRED: "the preview had expired",
  CART_CHANGED: "the cart had changed",
  CONFIRMATION_USED: "it was already placed",
};

/** The model and some server text write "Rs 2310"; on screen it is always "₹2,310". For display only:
    nothing sent or stored changes. */
export function inRupees(text: string): string {
  return text.replace(/(?:\bRs\.?|₹)[ \u00a0]*(\d+(?:,\d+)*)/gi, (_, digits: string) => rupees(Number(digits.replace(/,/g, ""))));
}

/** The cart's warnings, with one budget: a limit stated in the chat replaces the profile's usual one,
    in the same words as the order preview (backend agent/gate.py). */
export function cartWarnings(warnings: string[], subtotal: number, limit: number | null): string[] {
  if (limit === null) return warnings;
  const others = warnings.filter((w) => !w.includes(" is above your budget of "));
  return subtotal > limit ? [`${rupees(subtotal)}, over your ${rupees(limit)} budget`, ...others] : others;
}

/** The server already takes dish and restaurant ids out of replies. This covers chats saved before it
    did; it works on the whole text so far, so an id split across two chunks is caught too. */
export function withoutIds(text: string): string {
  return text
    .replace(/[ \t]*[([]\s*(?:[Dd]\d{4}|[Rr]\d{3})(?:\s*[,/&]\s*(?:[Dd]\d{4}|[Rr]\d{3}))*\s*[)\]]/g, "")
    .replace(/\b(?:D\d{4}|R\d{3})\b:?[ \t]*/g, "");
}

/** "Contains: tree nuts", from the dishes' own tags. Null when there is nothing to say. */
export function allergenLine(allergens: string[] | undefined): string | null {
  if (!allergens?.length) return null;
  return `Contains: ${allergens.map((a) => (a === "tree_nut" ? "tree nuts" : a)).join(", ")}`;
}

const count = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;

/** The server's search result, "2 restaurants, 15 dishes". Null for anything else (a chat saved
    before this has "6 matches"). */
function searched(summary: string): string | null {
  const found = /^(\d+) restaurants, (\d+) dishes$/.exec(summary);
  if (!found) return null;
  const [restaurants, dishes] = [Number(found[1]), Number(found[2])];
  if (dishes === 0) return "Searched restaurants: no matches";
  return `Searched ${count(restaurants, "restaurant", "restaurants")}: ${count(dishes, "dish", "dishes")}`;
}

/** What is true right now, for the line under the steps while the reply is not there yet. Null while
    a step is running: the step's own line says it. */
export function statusLine(steps: Step[]): string | null {
  const last = steps.at(-1);
  if (!last) return "Reading your request…";
  if (last.status === "running") return null;
  if (last.status === "ok") {
    const dishes = Number(/(\d+) dish/.exec(last.summary ?? "")?.[1] ?? 0);
    if (["search_restaurants", "get_menu"].includes(last.name) && dishes > 0) {
      return dishes === 1 ? "Looking at the one dish found…" : `Choosing from ${dishes} dishes…`;
    }
    if (["add_to_cart", "update_cart_item", "preview_order"].includes(last.name)) return "Preparing your order…";
  }
  return "Writing your reply…";
}

/** The server's short result ("6 matches", "Rs 343, 1 items") made readable. */
function result(summary: string): string {
  return inRupees(summary)
    .replace(/^0 matches$/, "no matches")
    .replace(/^1 matches$/, "1 match")
    .replace(/\b1 items$/, "1 item")
    .replace(/^1 dishes$/, "1 dish");
}

export function describeStep(step: Step): string {
  const words = TOOLS[step.name] ?? { running: step.name, done: step.name, failed: step.name };
  if (step.status === "running") return `${words.running}…`;
  const summary = step.summary ?? "";
  if (step.status === "failed") {
    const code = summary.replace(/^error\s*/, "");
    return `${words.failed}: ${REASONS[code] ?? "did not work"}`;
  }
  const search = step.name === "search_restaurants" ? searched(summary) : null;
  if (search) return search;
  // "ok" and order statuses add nothing to "Placed your order".
  const adds = summary && summary !== "ok" && !["place_order", "cancel_order"].includes(step.name);
  return adds ? `${words.done}: ${result(summary)}` : words.done;
}

export function duration(ms: number): string {
  return ms < 950 ? `${Math.max(ms, 1)} ms` : `${(ms / 1000).toFixed(1)} s`;
}

/** A finished reply's steps in one line: what the search looked through, else what was done last. No
    times here: they are in the opened view. */
export function foldedLine(steps: Step[]): string {
  const search = steps.findLast((s) => s.name === "search_restaurants" && s.status === "ok");
  const counts = /^(\d+) restaurants, (\d+) dishes$/.exec(search?.summary ?? "");
  if (counts && counts[2] !== "0") {
    const [restaurants, dishes] = [Number(counts[1]), Number(counts[2])];
    return `Searched ${count(restaurants, "restaurant", "restaurants")}, ${count(dishes, "dish", "dishes")}`;
  }
  const last = steps.at(-1);
  if (!last) return "";
  const more = steps.length - 1;
  return more ? `${describeStep(last)} · ${count(more, "more step", "more steps")}` : describeStep(last);
}

/** "24 Dec, 7:42 pm", in the reader's own time zone. */
export function orderDate(iso: string): string {
  return new Date(iso).toLocaleString("en-IN", { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" });
}

/** A message that sends the reader to their orders ("Check your cart and orders before ..."). */
export function mentionsOrders(text: string): boolean {
  return /\b(your orders|cart and orders)\b/i.test(text);
}

export function rupees(amount: number): string {
  return `₹${amount.toLocaleString("en-IN")}`;
}

/** "Demo: deliveries run 10x faster", with the server's number. Null when they run in real time. */
export function speedNote(speed: number | undefined): string | null {
  return speed !== undefined && speed > 1 ? `Demo: deliveries run ${speed}x faster` : null;
}
