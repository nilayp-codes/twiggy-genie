"use client";

// The main screen: chats | conversation | cart. On a phone the chats are a drawer and the cart is a
// bar at the bottom that opens into a sheet.

import { useRef, useState } from "react";

import { AppHeader } from "@/components/AppHeader";
import { CartPanel, cartSummary, type CartPanelProps } from "@/components/chat/CartPanel";
import { Composer } from "@/components/chat/Composer";
import { ConversationList } from "@/components/chat/ConversationList";
import { EmptyChat } from "@/components/chat/EmptyChat";
import { MessageList } from "@/components/chat/MessageList";
import { OrdersLink } from "@/components/chat/OrdersLink";
import { BagIcon, ChatsIcon, CrossIcon } from "@/components/icons";
import { Modal } from "@/components/Modal";
import { useCartChanges, useSignedIn, useSlow, useStickToBottom } from "@/lib/hooks";
import { useChat } from "@/lib/useChat";
import { onScreen } from "@/lib/reply";

function CartOnPhone(panel: CartPanelProps) {
  const { cart } = panel;
  const [open, setOpen] = useState(false);
  const changes = useCartChanges(cart);
  return (
    <div className="md:hidden">
      <button type="button" onClick={() => setOpen(true)} aria-haspopup="dialog"
        className="flex min-h-12 w-full items-center gap-2 border-t border-line bg-leaf-soft px-4 font-bold text-leaf-deep">
        <BagIcon /> <span key={changes.version} className={changes.total ? "flash" : ""}>{cartSummary(cart)}</span>
        <span className="ml-auto text-sm underline">View cart</span>
      </button>
      <Modal open={open} onClose={() => setOpen(false)} label="Your cart" className="sheet">
        <div className="p-4">
          <div className="mb-3 flex items-center justify-between">
            <h2 className="text-xl font-bold">Your cart</h2>
            <button type="button" className="btn-secondary px-3" aria-label="Close cart" onClick={() => setOpen(false)}>
              <CrossIcon />
            </button>
          </div>
          <CartPanel {...panel} />
        </div>
      </Modal>
    </div>
  );
}

/** What both copies of the cart panel are given. */
const panelProps = (chat: ReturnType<typeof useChat>): CartPanelProps => ({
  cart: chat.cart, failed: chat.failed.cart, limit: chat.state.priceLimit, writer: chat.writer, writes: chat.writes,
  busy: chat.state.phase !== "idle",
});

function ChatColumn({ chat }: { chat: ReturnType<typeof useChat> }) {
  const input = useRef<HTMLTextAreaElement>(null);
  const { state, opening } = chat;
  const openingSlow = useSlow(opening);
  const busy = state.phase !== "idle" || opening;
  const { box, pin } = useStickToBottom(state.items.length > 0);
  const submit = (text: string) => {
    pin();
    void chat.submit(text);
  };
  // "No" really says no, so nothing stays waiting for a yes; then the box is ready for the change.
  const no = () => {
    submit("no");
    input.current?.focus();
  };
  return (
    <main id="main" className="flex min-w-0 flex-1 flex-col">
      <h1 className="sr-only">Chat with Genie</h1>
      {/* tabIndex -1: a place for focus to land, not a control, so no ring around the whole chat.
          relative: the screen-reader-only labels are positioned, and without it they make the PAGE scroll. */}
      <div ref={box} tabIndex={-1} className="relative min-h-0 flex-1 overflow-y-auto px-3 py-4 [scrollbar-gutter:stable] focus-visible:shadow-none focus-visible:outline-none sm:px-6">
        <div className="mx-auto max-w-2xl">
          {opening && <p role="status" className="text-muted">{openingSlow ? "Waking up the kitchen…" : "Opening the chat…"}</p>}
          {!opening && state.items.length === 0 && (
            <EmptyChat profile={chat.profile} usual={chat.usual} onPick={(text) => { box.current?.focus(); submit(text); }} />
          )}
          <MessageList state={state} cart={chat.cart} editing={chat.writes.target.size > 0} onYes={() => submit("yes")}
            onPick={submit} onChange={() => input.current?.focus()} onNo={no} onOrderStatus={chat.noteOrder} />
        </div>
      </div>
      {/* reserves the same gutter as the messages; py-2 keeps the focus ring from being clipped */}
      <div className="overflow-hidden px-3 py-2 [scrollbar-gutter:stable] sm:px-6">
        <div className="mx-auto max-w-2xl">
          {state.notice && (
            <div className="notice mb-2">
              <p role="alert">{onScreen(state.notice)}</p>
              <OrdersLink text={state.notice} />
            </div>
          )}
          <Composer value={chat.draft} onChange={chat.setDraft} onSend={() => submit(chat.draft)}
            busy={busy} profile={chat.profile} inputRef={input} />
        </div>
      </div>
      <CartOnPhone {...panelProps(chat)} />
    </main>
  );
}

export function ChatScreen() {
  const ready = useSignedIn();
  const chat = useChat(ready);
  const [drawer, setDrawer] = useState(false);
  if (!ready) return <p role="status" className="p-4 text-muted">Loading…</p>;

  const list = (
    <ConversationList conversations={chat.conversations} failed={chat.failed.chats} current={chat.state.conversationId}
      onOpen={(id) => { setDrawer(false); void chat.open(id); }} />
  );
  const openDrawer = (
    <button type="button" className="btn-secondary px-3 lg:hidden" aria-label="Your chats"
      aria-haspopup="dialog" onClick={() => setDrawer(true)}>
      <ChatsIcon />
    </button>
  );
  return (
    <div className="flex h-dvh flex-col">
      <AppHeader start={openDrawer} />
      <div className="flex min-h-0 flex-1">
        <aside className="flex w-60 shrink-0 flex-col border-r border-line p-3 max-lg:hidden">{list}</aside>
        <ChatColumn chat={chat} />
        {/* tabIndex 0: a long cart scrolls, and a keyboard must be able to reach it to scroll */}
        <aside aria-labelledby="cart-title" tabIndex={0} className="w-72 shrink-0 overflow-y-auto border-l border-line bg-card p-4 max-md:hidden">
          <h2 id="cart-title" className="mb-3 text-xl font-bold">Your cart</h2>
          <CartPanel {...panelProps(chat)} />
        </aside>
      </div>
      <Modal open={drawer} onClose={() => setDrawer(false)} label="Your chats" className="drawer">
        <div className="flex h-full flex-col p-3">{list}</div>
      </Modal>
    </div>
  );
}
