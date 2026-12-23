"use client";

import { useEffect, useRef } from "react";

import { OrderCard, PreviewCard } from "@/components/chat/Cards";
import { Prose } from "@/components/chat/Prose";
import { Dots, Trace } from "@/components/chat/Trace";
import { LeafMark } from "@/components/icons";
import { isOpenPreview, type AssistantItem, type ChatState } from "@/lib/chatState";
import { useSlow } from "@/lib/hooks";

type Actions = { onYes: () => void; onChange: () => void };

/** The reply's words, or the order card that says the same thing better. */
function ReplyBody({ item }: { item: AssistantItem }) {
  const text = item.text ? <Prose text={item.text} /> : null;
  const live = new Map(item.orders.map((o) => [o.order_id, o]));
  const ids = [...new Set([...live.keys(), ...item.orderIds])];
  if (ids.length === 0) return text;
  return ids.map((id) => <OrderCard key={id} id={id} initial={live.get(id)} fallback={text} />);
}

type ReplyProps = Actions & { item: AssistantItem; open: boolean; waking: boolean };

function Reply({ item, open, waking, onYes, onChange }: ReplyProps) {
  return (
    <article aria-label="Genie" className="rise flex gap-2">
      <LeafMark className="mt-1 size-7 shrink-0 max-sm:hidden" />
      <div className="min-w-0 flex-1 space-y-2">
        <Trace steps={item.steps} live={item.live} />
        <ReplyBody item={item} />
        {item.live && !item.text && (
          <p role="status" className="flex items-center gap-2 text-sm text-muted">
            <Dots /> {waking ? "Waking up the kitchen…" : "Genie is thinking…"}
          </p>
        )}
        {item.preview && <PreviewCard data={item.preview} open={open} onYes={onYes} onChange={onChange} />}
        {item.problem && <p className="notice" role="alert">{item.problem}</p>}
      </div>
    </article>
  );
}

export function MessageList({ state, onYes, onChange }: Actions & { state: ChatState }) {
  const end = useRef<HTMLDivElement>(null);
  // "sending" lasts until the server's first answer: that long a wait means it was asleep.
  const waking = useSlow(state.phase === "sending");
  const last = state.items.at(-1);

  useEffect(() => {
    end.current?.scrollIntoView({ block: "end" });
  }, [state.items]);

  return (
    <div className="space-y-4">
      {state.items.map((item) =>
        item.kind === "user" ? (
          <p key={item.key} className="rise ml-auto w-fit max-w-5/6 rounded-card rounded-br-sm bg-leaf px-4 py-2 break-words whitespace-pre-wrap text-on-leaf">
            <span className="sr-only">You: </span>{item.text}
          </p>
        ) : (
          <Reply key={item.key} item={item} waking={waking} open={isOpenPreview(state, item.key)} onYes={onYes} onChange={onChange} />
        ),
      )}
      {state.phase === "recovering" && (
        <p role="status" className="flex items-center gap-2 text-sm text-muted">
          <Dots /> Waiting for your reply. Your message is not being sent again.
        </p>
      )}
      {/* Screen readers hear a reply once, when it is complete, not piece by piece. */}
      <p role="status" className="sr-only">
        {state.phase === "idle" && last?.kind === "assistant" ? last.text : ""}
      </p>
      <div ref={end} />
    </div>
  );
}
