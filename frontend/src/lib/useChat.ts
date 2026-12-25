"use client";

// Connects the pure chat state (chatState.ts) and the turn driver (turn.ts) to the backend.

import { useCallback, useEffect, useReducer, useRef, useState, useSyncExternalStore } from "react";

import { api, send } from "./api";
import { createCartWriter, NO_WRITES, type CartApi } from "./cartWriter";
import { emptyChat, reducer } from "./chatState";
import { takeHandOff } from "./handoff";
import { recover, runTurn, type TurnDeps } from "./turn";
import type { Cart, Conversation, ConversationSummary, Order, Profile, UsualCard } from "./types";

function setAddressBar(conversationId: string | null): void {
  window.history.replaceState(null, "", conversationId ? `/chat?c=${encodeURIComponent(conversationId)}` : "/chat");
}

// A write that hangs would block the ones behind it, and a message waiting for them.
const WRITE_MS = 60_000;
const write = (path: string, method: string, body?: unknown) =>
  api<Cart>(path, { method, body, signal: AbortSignal.timeout(WRITE_MS) });
const item = (dishId: string) => `/api/cart/items/${encodeURIComponent(dishId)}`;
const cartApi: CartApi = {
  set: (dishId, qty) => write(item(dishId), "PATCH", { qty }),
  remove: (dishId) => write(item(dishId), "DELETE"),
  add: (dishId, qty) => write("/api/cart/items", "POST", { dish_id: dishId, qty }),
  read: () => api<Cart>("/api/cart", { signal: AbortSignal.timeout(WRITE_MS) }),
};
export const SAVING_TEXT = "Saving your cart change first…";
export const NOT_SAVED_TEXT = "Your cart change did not go through, so your message was not sent. Check the cart, then send it.";

/** Cart, profile and the conversation list: read on load and again when something may have changed. */
function useAccountData(ready: boolean) {
  const [cart, setCart] = useState<Cart | null>(null);
  const [profile, setProfile] = useState<Profile | null>(null);
  const [conversations, setConversations] = useState<ConversationSummary[] | null>(null); // null: not read yet
  const [usual, setUsual] = useState<UsualCard | null | undefined>(undefined); // undefined: not read yet
  // Only shown while there is nothing to show: after one good read, the last answer stays on screen.
  const [failed, setFailed] = useState({ cart: false, chats: false });

  const [writer] = useState(() => createCartWriter(cartApi, setCart));
  const writes = useSyncExternalStore(writer.subscribe, writer.snapshot, () => NO_WRITES);
  useEffect(() => writer.seen(cart), [writer, cart]);

  // After any change on its way: a read that started before it could put the old cart back.
  const reloadCart = useCallback(() => {
    writer.idle().then(() => api<Cart>("/api/cart")).then(setCart).catch(() => setFailed((f) => ({ ...f, cart: true })));
  }, [writer]);
  const reloadList = useCallback(() => {
    api<ConversationSummary[]>("/api/conversations")
      .then(setConversations)
      .catch(() => setFailed((f) => ({ ...f, chats: true })));
  }, []);

  // Read when an empty chat is shown: an order placed since the last one changes it.
  const reloadUsual = useCallback(() => {
    api<{ card: UsualCard | null }>("/api/orders/usual").then((r) => setUsual(r.card)).catch(() => setUsual(null));
  }, []);

  useEffect(() => {
    if (!ready) return;
    api<Profile>("/api/profile").then(setProfile).catch(() => undefined);
    reloadCart();
    reloadList();
  }, [ready, reloadCart, reloadList]);

  return { cart, setCart, writer, writes, profile, conversations, usual, failed, reloadCart, reloadList, reloadUsual };
}

export function useChat(ready: boolean) {
  const [state, dispatch] = useReducer(reducer, emptyChat);
  const [draft, setDraft] = useState("");
  const [opening, setOpening] = useState(false);
  const data = useAccountData(ready);
  const { cart, setCart, writer, writes, profile, conversations, usual, failed, reloadCart, reloadList, reloadUsual } = data;
  // Each conversation shown gets a number. Anything still arriving for an older one is ignored.
  const view = useRef({ id: 0, abort: new AbortController() });
  const sending = useRef(-1); // the view a message is being sent from: a double Enter sends once

  const deps = useCallback((): TurnDeps => {
    const { id, abort } = view.current;
    return {
      post: (body, signal) => send("/api/chat", { method: "POST", body, signal }),
      load: (conversationId) => api<Conversation>(`/api/conversations/${conversationId}`, { signal: abort.signal }),
      dispatch: (action) => view.current.id === id && dispatch(action),
      onConversation: (conversationId) => {
        setAddressBar(conversationId);
        reloadList();
      },
      onCart: setCart,
      reloadCart,
      restoreDraft: (text) => setDraft((current) => current || text),
      sleep: (ms) => new Promise((resolve) => setTimeout(resolve, ms)),
      alive: () => view.current.id === id,
      signal: abort.signal,
    };
  }, [setCart, reloadCart, reloadList]);

  /** Shows a saved conversation, or an empty one. A turn left running keeps going on the server. */
  const open = useCallback(async (conversationId: string | null) => {
    view.current.abort.abort();
    view.current = { id: view.current.id + 1, abort: new AbortController() };
    const turn = deps();
    dispatch({ type: "reset" });
    setDraft("");
    setAddressBar(conversationId);
    reloadCart();
    if (!conversationId) {
      reloadUsual();
      return setOpening(false);
    }
    setOpening(true);
    try {
      const conversation = await turn.load(conversationId);
      turn.dispatch({ type: "loaded", conversation });
      if (conversation.busy) await recover(conversationId, null, turn).then(reloadList);
    } catch {
      if (turn.alive()) turn.dispatch({ type: "notice", notice: "Could not open that chat." });
    } finally {
      if (turn.alive()) setOpening(false);
    }
  }, [deps, reloadCart, reloadList, reloadUsual]);

  /** Runs one turn. The caller has checked that the chat is free. */
  const post = useCallback(async (message: string, userMessagesBefore: number, conversationId: string | null) => {
    const current = view.current.id;
    sending.current = current;
    writer.forget(); // the turn may change the cart
    setDraft("");
    await runTurn({ message, userMessagesBefore }, conversationId, deps()).finally(() => (sending.current = -1));
    reloadList();
  }, [deps, reloadList, writer]);

  // On load, restore the chat named in the address bar, or send a message handed over by another page
  // in a new chat. Deferred by a tick: opening sets state, and a cancelled effect (React's development
  // double run) must not open it twice.
  useEffect(() => {
    if (!ready) return;
    const timer = setTimeout(() => {
      const handed = takeHandOff();
      void open(handed ? null : new URLSearchParams(window.location.search).get("c"));
      if (handed) void post(handed, 0, null);
    }, 0);
    return () => clearTimeout(timer);
  }, [ready, open, post]);

  /** A change from the cart's buttons reaches the server first: a "yes" must not place the older cart. */
  const cartSaved = useCallback(async (): Promise<boolean> => {
    if (!writer.busy()) return true;
    const current = view.current.id;
    sending.current = current; // a second tap while waiting sends nothing
    dispatch({ type: "notice", notice: SAVING_TEXT });
    const saved = await writer.idle();
    if (view.current.id !== current) return false;
    sending.current = -1;
    dispatch({ type: "notice", notice: saved ? null : NOT_SAVED_TEXT });
    return saved;
  }, [writer]);

  const submit = useCallback(async (text: string) => {
    const message = text.trim();
    if (!message || state.phase !== "idle" || opening || sending.current === view.current.id) return;
    if (!(await cartSaved())) return; // what was typed stays in the box
    await post(message, state.items.filter((i) => i.kind === "user").length, state.conversationId);
  }, [state, opening, post, cartSaved]);

  /** An order card read a status from the server: the reducer adds a line if it changed. */
  const noteOrder = useCallback((order: Order) => dispatch({ type: "orderStatus", order }), []);

  return { state, cart, writer, writes, profile, conversations, usual, failed, draft, setDraft, opening, open, submit, noteOrder };
}
