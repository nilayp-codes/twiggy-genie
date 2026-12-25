"use client";

// One reply from Genie, in the order it happens on screen: the tool steps, then the words typed out,
// then the preview or order card. The server sends the card first; it is held here until the words end.

import { useLayoutEffect, useRef } from "react";

import { ConfirmButtons, PreviewCard, UPDATED_ORDER } from "@/components/chat/Cards";
import { OrderCard } from "@/components/chat/OrderCard";
import { OrdersLink } from "@/components/chat/OrdersLink";
import { QuickReplies } from "@/components/chat/QuickReplies";
import { Prose } from "@/components/chat/Prose";
import { Dots, Trace } from "@/components/chat/Trace";
import { LeafMark } from "@/components/icons";
import type { Answer, AssistantItem, Step } from "@/lib/chatState";
import { useReducedMotion, useSlow } from "@/lib/hooks";
import { onScreen, parseReply, replyLength, reveal } from "@/lib/reply";
import type { Order } from "@/lib/types";
import { usePacedReply } from "@/lib/usePacedReply";
import { statusLine } from "@/lib/words";

export type ReplyActions = {
  onYes: () => void;
  onChange: () => void;
  onNo: () => void; // "No, change it" on the second question
  onPick: (text: string) => void;
  onOrderStatus: (order: Order) => void;
};

type Props = ReplyActions & {
  item: AssistantItem;
  preview: Answer; // what its preview's buttons can do
  confirm: Answer; // the same for its second question
  newest: boolean; // no reply after it: it may carry quick replies
  idle: boolean; // no turn is running
  pickable: boolean; // its options can be tapped
  waking: boolean;
};

const STILL_WORKING_MS = 8000;

/** The box stays while the reply is pending, so a screen reader hears each change of its words. */
function Waiting({ steps, waking }: { steps: Step[]; waking: boolean }) {
  const slow = useSlow(true, STILL_WORKING_MS);
  const line = waking ? "Waking up the kitchen…" : statusLine(steps);
  return (
    <div role="status" className="text-sm text-muted">
      {line && <p className="flex items-center gap-2"><Dots /> {line}</p>}
      {slow && <p>Free servers can be slow, still working.</p>}
    </div>
  );
}

/** A watched reply keeps the height it had while its steps were open, so folding them moves nothing. */
function useHeldHeight(boxRef: React.RefObject<HTMLElement | null>, folded: boolean, watched: boolean) {
  const tallest = useRef(0);
  useLayoutEffect(() => {
    const el = boxRef.current;
    if (!el) return;
    if (!watched) el.style.minHeight = "";
    else if (!folded) tallest.current = el.offsetHeight;
    else if (tallest.current) el.style.minHeight = `${tallest.current}px`;
  });
}

export function Reply({ item, preview, confirm, newest, idle, pickable, waking, onYes, onChange, onNo, onPick, onOrderStatus }: Props) {
  const reduced = useReducedMotion();
  const live = new Map(item.orders.map((o) => [o.order_id, o]));
  const orderIds = [...new Set([...live.keys(), ...item.orderIds])];
  const hasOrder = orderIds.length > 0; // the order card says what the words say, so they are not typed
  const blocks = parseReply(onScreen(item.text), item.options);
  const { steps, chars, done, skip } = usePacedReply(item, hasOrder ? 0 : replyLength(blocks), reduced);
  const shown = done ? blocks : reveal(blocks, chars);
  const typing = !done && shown.length > 0;
  const folded = done || (!hasOrder && shown.length > 0); // the words are starting: the steps are over
  const articleRef = useRef<HTMLElement>(null);
  useHeldHeight(articleRef, folded, item.fresh);

  // The buttons go away once pressed: focus stays on the reply instead of falling back to the page.
  const answer = (send: () => void) => () => {
    articleRef.current?.focus();
    send();
  };

  // A button that would act on a cart that has moved on is not offered.
  const stale = (item.preview && preview !== "open") || (item.confirmTotal !== null && confirm !== "open");
  const quick = newest && done && !stale ? item.quick : [];

  const showAll = () => {
    articleRef.current?.focus(); // the button is about to go: keep the keyboard's place
    skip();
  };

  return (
    <article ref={articleRef} tabIndex={-1} aria-label="Genie" onClick={done ? undefined : skip}
      className={`flex gap-2 rounded-field ${item.fresh ? "rise" : ""}`}>
      <LeafMark className="mt-1 size-7 shrink-0 max-sm:hidden" />
      <div className="min-w-0 flex-1 space-y-2">
        <Trace steps={steps} folded={folded} born={item.fresh} />
        {hasOrder && done && orderIds.map((id) => (
          <OrderCard key={id} id={id} initial={live.get(id)} fresh={item.fresh} onStatus={onOrderStatus}
            fallback={<Prose blocks={blocks} />} />
        ))}
        {!hasOrder && item.text && shown.length > 0 && (
          // hidden from screen readers while it types: they get the whole reply once (MessageList)
          <div aria-hidden={typing || undefined}>
            <Prose blocks={shown} caret={typing} active={pickable && done} onPick={onPick} />
          </div>
        )}
        {/* Its space stays when the typing ends, so nothing below moves; a card or the quick replies
            take its place. */}
        {item.fresh && !reduced && !hasOrder && item.text && !(done && (item.preview || quick.length > 0)) && (
          <button type="button" onClick={showAll}
            className={`text-link relative block text-xs text-link after:absolute after:-inset-3.5 ${typing ? "" : "invisible"}`}>
            Show all
          </button>
        )}
        {!done && (hasOrder || shown.length === 0) && <Waiting steps={steps} waking={waking} />}
        {item.preview && done && (
          <PreviewCard data={item.preview} answer={preview} fresh={item.fresh} onYes={onYes} onChange={onChange}
            onRefresh={() => onPick(UPDATED_ORDER)} />
        )}
        {confirm === "open" && done && item.confirmTotal !== null && (
          <ConfirmButtons total={item.confirmTotal} fresh={item.fresh} onYes={answer(onYes)} onNo={answer(onNo)} />
        )}
        {confirm === "changed" && done && (
          <button type="button" className="btn-primary" onClick={answer(() => onPick(UPDATED_ORDER))}>{UPDATED_ORDER}</button>
        )}
        {quick.length > 0 && <QuickReplies replies={quick} fresh={item.fresh} disabled={!idle} onPick={(text) => answer(() => onPick(text))()} />}
        {item.problem && <p className="notice" role="alert">{onScreen(item.problem)}</p>}
        {done && <OrdersLink text={`${item.text}\n${item.problem ?? ""}`} />}
      </div>
    </article>
  );
}
