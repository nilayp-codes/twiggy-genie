"use client";

import { Reply, type ReplyActions } from "@/components/chat/Reply";
import { Dots } from "@/components/chat/Trace";
import { isOpenPreview, type ChatState } from "@/lib/chatState";
import { useSlow } from "@/lib/hooks";
import { hasOptions, onScreen } from "@/lib/reply";
import type { Cart } from "@/lib/types";

export function MessageList({ state, cart, ...actions }: ReplyActions & { state: ChatState; cart: Cart | null }) {
  // "sending" lasts until the server's first answer: that long a wait means it was asleep.
  const waking = useSlow(state.phase === "sending");
  const last = state.items.at(-1);
  // Only the newest list of dishes can be tapped: "option 2" means the latest one.
  const newestList = state.items.findLast((item) => item.kind === "assistant" && hasOptions(item.text))?.key;

  return (
    <div className="space-y-4">
      {state.items.map((item) =>
        item.kind === "user" ? (
          <p key={item.key} className={`ml-auto w-fit max-w-5/6 rounded-card rounded-br-sm bg-leaf px-4 py-2 break-words whitespace-pre-wrap text-on-leaf ${item.fresh ? "rise" : ""}`}>
            <span className="sr-only">You: </span>{item.text}
          </p>
        ) : (
          <Reply key={item.key} item={item} waking={waking} open={isOpenPreview(state, item.key, cart)}
            pickable={item.key === newestList && state.phase === "idle"} {...actions} />
        ),
      )}
      {state.phase === "recovering" && (
        <p role="status" className="flex items-center gap-2 text-sm text-muted">
          <Dots /> Waiting for your reply. Your message is not being sent again.
        </p>
      )}
      {/* Screen readers hear a reply once, when it is complete, not piece by piece. */}
      <p role="status" className="sr-only">
        {state.phase === "idle" && last?.kind === "assistant" ? onScreen(last.text) : ""}
      </p>
    </div>
  );
}
