// Buttons under the newest reply, chosen by the server from what its tools returned. A tap sends an
// ordinary chat message.

import type { QuickReply } from "@/lib/types";

const MOST = 4;

type Props = { replies: QuickReply[]; fresh: boolean; disabled: boolean; onPick: (message: string) => void };

export function QuickReplies({ replies, fresh, disabled, onPick }: Props) {
  return (
    <ul aria-label="Quick replies" className={`flex flex-wrap gap-2 ${fresh ? "rise" : ""}`}>
      {replies.slice(0, MOST).map((reply) => (
        <li key={reply.message} className="max-w-full">
          <button type="button" disabled={disabled} onClick={() => onPick(reply.message)}
            className="chip min-w-11 justify-center text-left font-bold break-words text-leaf-deep disabled:opacity-50">
            {reply.label}
          </button>
        </li>
      ))}
    </ul>
  );
}
