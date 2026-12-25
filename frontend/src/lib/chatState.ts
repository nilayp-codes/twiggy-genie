// Everything the chat screen shows about one conversation, as a pure reducer (no React, no fetch),
// so it can be unit tested.

import { orderLine, toLang, type Lang } from "./orderLines";
import type { SseEvent } from "./sse";
import type { Cart, CartItem, Conversation, Message, OptionData, Order, PreviewCardData, QuickReply } from "./types";

export type Step = {
  name: string;
  args: Record<string, unknown>;
  status: "running" | "ok" | "failed";
  summary?: string;
  ms?: number;
};

// `fresh`: it happened on this screen, after the last message sent. Only fresh items animate, so a
// reloaded or reopened chat never replays, and a new message completes the reply before it at once.
export type UserItem = { kind: "user"; key: string; text: string; fresh: boolean };

export type AssistantItem = {
  kind: "assistant";
  key: string;
  text: string;
  steps: Step[];
  preview: PreviewCardData | null;
  confirmTotal: number | null; // asked for the second "yes" on this amount (above ₹2,000)
  options: OptionData[]; // the dishes offered, for the rows; none in older saved chats
  quick: QuickReply[];
  orders: Order[]; // sent live by the server
  orderIds: string[]; // from a saved trace: the card is fetched
  live: boolean; // the reply is still being written
  fresh: boolean;
  problem: string | null;
};

/** An order moved on while the chat was open: one line, written by code (orderLines.ts). */
export type UpdateItem = { kind: "update"; key: string; text: string; restaurant: string; fresh: boolean };

export type Item = UserItem | AssistantItem | UpdateItem;

export type Phase = "idle" | "sending" | "streaming" | "recovering";

export type ChatState = {
  conversationId: string | null;
  items: Item[];
  phase: Phase;
  notice: string | null;
  turns: number; // messages sent from this page, used to make unique keys
  lang: Lang; // of the chat's latest message, as the server read it
  priceLimit: number | null; // stated in this chat: the cart warns about it, as the preview does
  seen: Record<string, string>; // order id -> the status the chat has shown, so each change is said once
};

export const emptyChat: ChatState = {
  conversationId: null, items: [], phase: "idle", notice: null, turns: 0, lang: "en", priceLimit: null, seen: {},
};

export type Action =
  | { type: "reset" }
  | { type: "loaded"; conversation: Conversation }
  | { type: "send"; text: string }
  | { type: "rejected"; notice: string } // the server never took the message
  | { type: "event"; event: string; data: Record<string, unknown> }
  | { type: "recovering" }
  | { type: "gaveUp"; notice: string }
  | { type: "orderStatus"; order: Order } // a card read this from the server
  | { type: "notice"; notice: string | null };

const ORDER_TOOLS = new Set(["place_order", "cancel_order"]);
export const NO_REPLY_TEXT =
  "That message got no reply. Check your cart and orders before sending it again.";

function assistant(key: string, patch: Partial<AssistantItem> = {}): AssistantItem {
  return {
    kind: "assistant", key, text: "", steps: [], preview: null, confirmTotal: null, options: [], quick: [], orders: [],
    orderIds: [], live: false, fresh: false, problem: null, ...patch,
  };
}

export function fromMessage(message: Message): Item {
  const key = `m${message.id}`;
  if (message.role === "user") return { kind: "user", key, text: message.text, fresh: false };
  const orderIds = message.tools
    .filter((t) => t.ok && ORDER_TOOLS.has(t.name) && typeof t.args.order_id === "string")
    .map((t) => t.args.order_id as string);
  const steps = message.tools.map((t): Step => ({
    name: t.name, args: t.args, status: t.ok ? "ok" : "failed", summary: t.summary, ms: t.ms,
  }));
  return assistant(key, {
    text: message.text, steps, preview: message.preview, confirmTotal: message.confirm_total ?? null, orderIds,
    options: message.options ?? [], quick: message.quick ?? [],
  });
}

/** The reply that is being written. An order line may have been added after it. */
const liveReply = (items: Item[]) => items.findLastIndex((i) => i.kind === "assistant" && i.live);

function editReply(state: ChatState, change: (reply: AssistantItem) => Partial<AssistantItem>): ChatState {
  const at = liveReply(state.items);
  const reply = state.items[at];
  if (reply?.kind !== "assistant") return state;
  return { ...state, items: state.items.map((item, i) => (i === at ? { ...reply, ...change(reply) } : item)) };
}

/** The first time an order is seen there is nothing to report: only a change from what was shown. */
function onOrderStatus(state: ChatState, order: Order): ChatState {
  const before = state.seen[order.order_id];
  if (before === order.status) return state;
  const seen = { ...state.seen, [order.order_id]: order.status };
  const text = before === undefined ? null : orderLine(order.status, state.lang);
  if (!text) return { ...state, seen };
  const line: UpdateItem = {
    kind: "update", key: `o${order.order_id}-${order.status}`, text, restaurant: order.restaurant_name, fresh: true,
  };
  return { ...state, seen, items: [...state.items, line] };
}

function finishStep(steps: Step[], data: Record<string, unknown>): Step[] {
  const at = steps.findLastIndex((s) => s.name === data.name && s.status === "running");
  if (at === -1) return steps;
  return steps.map((step, i) =>
    i === at ? { ...step, status: data.ok ? "ok" : "failed", summary: String(data.summary), ms: Number(data.ms) } : step,
  );
}

const toLimit = (value: unknown) => (typeof value === "number" ? value : null);

function onEvent(state: ChatState, event: string, data: Record<string, unknown>): ChatState {
  switch (event) {
    case "conversation":
      return { ...state, conversationId: String(data.conversation_id), phase: "streaming" };
    case "tool_start":
      return editReply(state, (r) => ({
        steps: [...r.steps, { name: String(data.name), args: data.args as Record<string, unknown>, status: "running" }],
      }));
    case "tool_end":
      return editReply(state, (r) => ({ steps: finishStep(r.steps, data) }));
    case "order": {
      const order = data.order as Order;
      // The reply itself says what happened, so this status gets no line of its own.
      const seen = { ...state.seen, [order.order_id]: order.status };
      return { ...editReply(state, (r) => ({ orders: [...r.orders, order] })), seen };
    }
    case "preview":
      return editReply(state, () => ({ preview: data as unknown as PreviewCardData }));
    case "confirm":
      return editReply(state, () => ({ confirmTotal: Number(data.total) }));
    case "options":
      return editReply(state, () => ({ options: data.options as OptionData[] }));
    case "quick":
      return editReply(state, () => ({ quick: data.quick as QuickReply[] }));
    case "token":
      return editReply(state, (r) => ({ text: r.text + String(data.text) }));
    case "done":
      return {
        ...editReply(state, () => ({ live: false })), phase: "idle", lang: toLang(data.lang), priceLimit: toLimit(data.price_limit),
      };
    case "error": {
      // NOT_SAVED: the reply is on screen but not stored. GENIE_BUSY: there may be no reply at all.
      const message = String(data.message);
      const change = editReply(state, (r) =>
        data.code === "NOT_SAVED" ? { live: false, problem: message } : { live: false, text: r.text || message },
      );
      return { ...change, phase: "idle" };
    }
    default: // "cart" is handled by the cart panel
      return state;
  }
}

/** The server never took the message: take both bubbles back off the screen. */
function reject(state: ChatState, notice: string): ChatState {
  const reply = liveReply(state.items);
  const sent = state.items.findLastIndex((item, i) => i < reply && item.kind === "user");
  return { ...state, items: state.items.filter((_, i) => i !== reply && i !== sent), phase: "idle", notice };
}

export function reducer(state: ChatState, action: Action): ChatState {
  switch (action.type) {
    case "reset":
      return { ...emptyChat, turns: state.turns };
    case "loaded": {
      const items = action.conversation.messages.map(fromMessage);
      const unanswered = !action.conversation.busy && items.at(-1)?.kind === "user";
      return {
        ...state, items, conversationId: action.conversation.id, lang: toLang(action.conversation.lang), seen: {},
        priceLimit: toLimit(action.conversation.price_limit),
        phase: action.conversation.busy ? "recovering" : "idle", notice: unanswered ? NO_REPLY_TEXT : null,
      };
    }
    case "send": {
      const turns = state.turns + 1;
      const items: Item[] = [
        ...state.items.map((item) => ({ ...item, fresh: false })),
        { kind: "user", key: `u${turns}`, text: action.text, fresh: true },
        assistant(`a${turns}`, { live: true, fresh: true }),
      ];
      return { ...state, items, turns, phase: "sending", notice: null };
    }
    case "rejected":
      return reject(state, action.notice);
    case "event":
      return onEvent(state, action.event, action.data);
    case "recovering":
      return { ...state, phase: "recovering" };
    case "gaveUp":
      return { ...editReply(state, () => ({ live: false })), phase: "idle", notice: action.notice };
    case "orderStatus":
      return onOrderStatus(state, action.order);
    case "notice":
      return { ...state, notice: action.notice };
  }
}

/** Parses one stream event into an action. Unreadable data is dropped rather than breaking the chat. */
export function toAction(sse: SseEvent): Extract<Action, { type: "event" }> | null {
  try {
    const data: unknown = JSON.parse(sse.data);
    if (typeof data !== "object" || data === null) return null;
    return { type: "event", event: sse.event, data: data as Record<string, unknown> };
  } catch {
    return null;
  }
}

const lines = (items: CartItem[]) => items.map((i) => `${i.dish_id}:${i.qty}`).sort().join(",");

/** The reply that can be answered with a button: the last message, with no turn running. */
export function answerable(state: ChatState, key: string): AssistantItem | null {
  const last = state.items.findLast((item) => item.kind !== "update"); // an order line closes nothing
  return state.phase === "idle" && last?.kind === "assistant" && last.key === key ? last : null;
}

/**
 * What a reply's buttons can still do. "changed": the cart is no longer what was shown (its buttons, or a
 * profile change), so the only thing to offer is a fresh preview. "closed": nothing, or no buttons.
 */
export type Answer = "open" | "changed" | "closed";

/** `editing`: a change to the cart is on its way to the server, so the cart shown is not final. */
function answer(cart: Cart | null, editing: boolean, stillShown: (cart: Cart) => boolean): Answer {
  if (cart === null) return "open";
  if (!editing && stillShown(cart)) return "open";
  return cart.items.length === 0 && !editing ? "closed" : "changed";
}

/** Only the newest preview can be answered, and only while the cart still holds what it lists. */
export function previewState(state: ChatState, key: string, cart: Cart | null, editing = false): Answer {
  const preview = answerable(state, key)?.preview;
  if (!preview) return "closed";
  return answer(cart, editing, (c) => lines(c.items) === lines(preview.preview.items));
}

/** The same for the second question above ₹2,000: the cart must still come to the amount it names. */
export function confirmState(state: ChatState, key: string, cart: Cart | null, editing = false): Answer {
  const total = answerable(state, key)?.confirmTotal;
  if (total === null || total === undefined) return "closed";
  return answer(cart, editing, (c) => c.subtotal === total);
}

export function cartFromEvent(action: { event: string; data: Record<string, unknown> }): Cart | null {
  return action.event === "cart" ? (action.data.cart as Cart) : null;
}
