// Saved chats, newest first.

import { Dots } from "@/components/chat/Trace";
import { PlusIcon } from "@/components/icons";
import type { ConversationSummary } from "@/lib/types";

function when(iso: string): string {
  const date = new Date(iso);
  const today = date.toDateString() === new Date().toDateString();
  return today
    ? date.toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit" })
    : date.toLocaleDateString("en-IN", { day: "numeric", month: "short" });
}

type Props = {
  conversations: ConversationSummary[] | null;
  failed: boolean;
  current: string | null;
  onOpen: (id: string | null) => void;
};

export function ConversationList({ conversations, failed, current, onOpen }: Props) {
  const none = failed ? "Could not load your chats." : "Loading your chats…";
  return (
    <nav aria-label="Your chats" className="flex min-h-0 flex-col gap-2">
      <button type="button" className="btn-secondary w-full" onClick={() => onOpen(null)}>
        <PlusIcon /> New chat
      </button>
      {!conversations && <p role="status" className="px-2 text-sm text-muted">{none}</p>}
      {conversations?.length === 0 && <p className="px-2 text-sm text-muted">No chats yet.</p>}
      <ul className="relative min-h-0 space-y-1 overflow-y-auto p-1">
        {conversations?.map((conversation) => (
          <li key={conversation.id}>
            <button type="button" onClick={() => onOpen(conversation.id)} title={conversation.title}
              aria-current={conversation.id === current ? "page" : undefined}
              className="min-h-11 w-full rounded-field px-3 py-2 text-left hover:bg-leaf-soft aria-[current=page]:bg-leaf-soft aria-[current=page]:font-bold">
              <span className="block truncate text-sm">{conversation.title}</span>
              <span className="flex items-center gap-2 text-xs text-muted">
                {when(conversation.updated_at)}
                {conversation.busy && <><Dots /><span className="sr-only">reply in progress</span></>}
              </span>
            </button>
          </li>
        ))}
      </ul>
    </nav>
  );
}
