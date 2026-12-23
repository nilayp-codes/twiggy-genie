// Everything the chat screen shows about one conversation, as a pure reducer (no React, no fetch),
// so it can be unit tested.

import type { SseEvent } from "./sse";
import type { Cart, CartItem, Conversation, Message, Order, PreviewCardData } from "./types";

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
  orders: Order[]; // sent live by the server
  orderIds: string[]; // from a saved trace: the card is fetched
  live: boolean; // the reply is still being written
  fresh: boolean;
  problem: string | null;
};

export type Item = UserItem | AssistantItem;

export type Phase = "idle" | "sending" | "streaming" | "recovering";

export type ChatState = {
  conversationId: string | null;
  items: Item[];
  phase: Phase;
  notice: string | null;
  turns: number; // messages sent from this page, used to make unique keys
};

export const emptyChat: ChatState = { conversationId: null, items: [], phase: "idle", notice: null, turns: 0 };

export type Action =
  | { type: "reset" }
  | { type: "loaded"; conversation: Conversation }
  | { type: "send"; text: string }
  | { type: "rejected"; notice: string } // the server never took the message
  | { type: "event"; event: string; data: Record<string, unknown> }
  | { type: "recovering" }
  | { type: "gaveUp"; notice: string }
  | { type: "notice"; notice: string | null };

const ORDER_TOOLS = new Set(["place_order", "cancel_order"]);
export const NO_REPLY_TEXT =
  "That message got no reply. Check your cart and orders before sending it again.";

function assistant(key: string, patch: Partial<AssistantItem> = {}): AssistantItem {
  return { kind: "assistant", key, text: "", steps: [], preview: null, orders: [], orderIds: [], live: false, fresh: false, problem: null, ...patch };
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
  return assistant(key, { text: message.text, steps, preview: message.preview, orderIds });
}

/** Changes the reply that is being written (always the last item). */
function editReply(state: ChatState, change: (reply: AssistantItem) => Partial<AssistantItem>): ChatState {
  const last = state.items.at(-1);
  if (!last || last.kind !== "assistant" || !last.live) return state;
  return { ...state, items: [...state.items.slice(0, -1), { ...last, ...change(last) }] };
}

function finishStep(steps: Step[], data: Record<string, unknown>): Step[] {
  const at = steps.findLastIndex((s) => s.name === data.name && s.status === "running");
  if (at === -1) return steps;
  return steps.map((step, i) =>
    i === at ? { ...step, status: data.ok ? "ok" : "failed", summary: String(data.summary), ms: Number(data.ms) } : step,
  );
}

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
    case "order":
      return editReply(state, (r) => ({ orders: [...r.orders, data.order as Order] }));
    case "preview":
      return editReply(state, () => ({ preview: data as unknown as PreviewCardData }));
    case "token":
      return editReply(state, (r) => ({ text: r.text + String(data.text) }));
    case "done":
      return { ...editReply(state, () => ({ live: false })), phase: "idle" };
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
  return { ...state, items: state.items.slice(0, -2), phase: "idle", notice };
}

export function reducer(state: ChatState, action: Action): ChatState {
  switch (action.type) {
    case "reset":
      return { ...emptyChat, turns: state.turns };
    case "loaded": {
      const items = action.conversation.messages.map(fromMessage);
      const unanswered = !action.conversation.busy && items.at(-1)?.kind === "user";
      return {
        ...state, items, conversationId: action.conversation.id,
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

/**
 * Only the newest preview can be answered: it must be the last message, no turn may be running, and the
 * cart must still hold what it lists. A profile change can empty the cart behind a saved preview.
 */
export function isOpenPreview(state: ChatState, key: string, cart: Cart | null): boolean {
  const last = state.items.at(-1);
  if (state.phase !== "idle" || last?.kind !== "assistant" || last.key !== key || !last.preview) return false;
  return cart === null || lines(cart.items) === lines(last.preview.preview.items);
}

export function cartFromEvent(action: { event: string; data: Record<string, unknown> }): Cart | null {
  return action.event === "cart" ? (action.data.cart as Cart) : null;
}
