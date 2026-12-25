"use client";

import { Reply, type ReplyActions } from "@/components/chat/Reply";
import { Dots } from "@/components/chat/Trace";
import { CheckIcon } from "@/components/icons";
import { confirmState, previewState, type ChatState, type UpdateItem } from "@/lib/chatState";
import { useSlow } from "@/lib/hooks";
import { hasOptions, onScreen } from "@/lib/reply";
import type { Cart } from "@/lib/types";

function OrderUpdate({ item }: { item: UpdateItem }) {
  return (
    <p className={`mx-auto flex w-fit max-w-full items-center gap-2 rounded-full border border-line bg-leaf-soft px-4 py-1 text-sm ${item.fresh ? "rise" : ""}`}>
      <CheckIcon className="size-4 shrink-0 text-leaf" />
      <span className="min-w-0 break-words">
        <strong className="text-leaf-deep">{item.text}</strong>
        <span className="text-muted"> · {item.restaurant}</span>
      </span>
    </p>
  );
}

type Props = ReplyActions & {
  state: ChatState;
  cart: Cart | null;
  editing?: boolean; // a change from the cart's buttons is on its way
};

export function MessageList({ state, cart, editing = false, ...actions }: Props) {
  // "sending" lasts until the server's first answer: that long a wait means it was asleep.
  const waking = useSlow(state.phase === "sending");
  const last = state.items.findLast((item) => item.kind !== "update");
  const update = state.items.findLast((item) => item.kind === "update");
  // Only the newest list of dishes can be tapped: "option 2" means the latest one.
  const newestList = state.items.findLast((item) => item.kind === "assistant" && hasOptions(item.text, item.options))?.key;

  return (
    // the status regions sit outside the spaced list: inside it they pushed space under the last reply
    <>
      <div className="space-y-4">
        {state.items.map((item) =>
          item.kind === "update" ? (
            <OrderUpdate key={item.key} item={item} />
          ) : item.kind === "user" ? (
            <p key={item.key} className={`ml-auto w-fit max-w-5/6 rounded-card rounded-br-sm bg-leaf px-4 py-2 break-words whitespace-pre-wrap text-on-leaf ${item.fresh ? "rise" : ""}`}>
              <span className="sr-only">You: </span>{item.text}
            </p>
          ) : (
            <Reply key={item.key} item={item} waking={waking} preview={previewState(state, item.key, cart, editing)}
              confirm={confirmState(state, item.key, cart, editing)} newest={item === last} idle={state.phase === "idle"}
              pickable={item.key === newestList && state.phase === "idle"} {...actions} />
          ),
        )}
        {state.phase === "recovering" && (
          <p role="status" className="flex items-center gap-2 text-sm text-muted">
            <Dots /> Waiting for your reply. Your message is not being sent again.
          </p>
        )}
      </div>
      {/* Screen readers hear a reply once, when it is complete, not piece by piece. */}
      <p role="status" className="sr-only">
        {state.phase === "idle" && last?.kind === "assistant" ? onScreen(last.text) : ""}
      </p>
      {/* Its own region: an order line is announced once, and does not repeat the last reply. */}
      <p role="status" className="sr-only">
        {update ? `${update.text}. ${update.restaurant}` : ""}
      </p>
    </>
  );
}
