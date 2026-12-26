// Sends one chat message and follows its reply. The rule that matters: a message is POSTed exactly
// once. If anything breaks afterwards, we only READ the conversation until the reply is there, because
// the server may well have acted on the message (it keeps working when the browser goes away).

import { ApiError } from "./api";
import { toAction, type Action } from "./chatState";
import { readSse } from "./sse";
import type { Cart, Conversation } from "./types";

export const POLL_MS = 2000;
export const MAX_POLLS = 100; // about 3 minutes: the server gives up on a turn before that

export const LOST_TEXT = "Your message did not reach Genie. Send it again when you are ready.";
export const GAVE_UP_TEXT = "Still no answer. Reload the page to check again before sending anything.";

export type TurnDeps = {
  post: (body: { message: string; conversation_id?: string }, signal?: AbortSignal) => Promise<Response>;
  load: (conversationId: string) => Promise<Conversation>;
  dispatch: (action: Action) => void;
  onConversation: (conversationId: string) => void;
  onCart: (cart: Cart) => void;
  reloadCart: () => void;
  restoreDraft: (text: string) => void;
  sleep: (ms: number) => Promise<void>;
  alive: () => boolean; // false once the user has moved to another conversation
  signal?: AbortSignal;
};

export type Sent = { message: string; userMessagesBefore: number };

function refusal(error: unknown): string {
  if (!(error instanceof ApiError)) return "Something went wrong. Please try again.";
  if (error.code === "RATE_LIMITED") {
    // The day's limit can be hours away, and it is not about speed: the server words that one.
    if (error.details.window === "day") return error.message;
    const wait = Number(error.details.retry_after_s) || 60;
    return `You are sending messages too quickly. Try again in ${wait} s.`;
  }
  if (error.code === "NETWORK") return `${error.message} Check your chats before sending it again.`;
  return error.message;
}

/** The server said no (or could not be reached): put the text back in the box. */
async function refuse(error: unknown, sent: Sent, id: string | null, deps: TurnDeps): Promise<void> {
  deps.dispatch({ type: "rejected", notice: refusal(error) });
  deps.restoreDraft(sent.message);
  if (error instanceof ApiError && error.code === "CONVERSATION_BUSY" && id) {
    // Another tab (or an earlier message) is being answered: show that reply when it arrives.
    await recover(id, null, deps);
    deps.dispatch({ type: "notice", notice: error.message });
  }
}

function settle(conversation: Conversation, sent: Sent | null, deps: TurnDeps): void {
  deps.dispatch({ type: "loaded", conversation });
  deps.reloadCart();
  if (!sent) return;
  const arrived = conversation.messages.filter((m) => m.role === "user").length > sent.userMessagesBefore;
  if (arrived) return;
  deps.restoreDraft(sent.message);
  deps.dispatch({ type: "notice", notice: LOST_TEXT });
}

/** Reads the conversation until no reply is being written. */
export async function recover(id: string, sent: Sent | null, deps: TurnDeps): Promise<void> {
  deps.dispatch({ type: "recovering" });
  for (let poll = 0; poll < MAX_POLLS && deps.alive(); poll++) {
    try {
      const conversation = await deps.load(id);
      if (!deps.alive()) return;
      if (!conversation.busy) return settle(conversation, sent, deps);
    } catch (error) {
      if (error instanceof ApiError && (error.status === 401 || error.status === 404)) break;
      // otherwise still offline: keep trying
    }
    await deps.sleep(POLL_MS);
  }
  if (deps.alive()) deps.dispatch({ type: "gaveUp", notice: GAVE_UP_TEXT });
}

export async function runTurn(sent: Sent, conversationId: string | null, deps: TurnDeps): Promise<void> {
  let id = conversationId;
  let finished = false;
  deps.dispatch({ type: "send", text: sent.message });

  let response: Response;
  try {
    const body = { message: sent.message, ...(id ? { conversation_id: id } : {}) };
    response = await deps.post(body, deps.signal);
  } catch (error) {
    if (!deps.alive()) return;
    // No answer at all: the message may or may not have arrived, so look before saying anything.
    if (error instanceof ApiError && error.code === "NETWORK" && id) return recover(id, sent, deps);
    return refuse(error, sent, id, deps);
  }

  try {
    await readSse(response.body!, (sse) => {
      const action = toAction(sse);
      if (!action || !deps.alive()) return;
      if (action.event === "conversation") deps.onConversation((id = String(action.data.conversation_id)));
      if (action.event === "cart") deps.onCart(action.data.cart as Cart);
      if (action.event === "done" || action.event === "error") finished = true;
      deps.dispatch(action);
    });
  } catch {
    // the connection broke in the middle: handled below, like a stream that just ends
  }
  if (finished || !deps.alive()) return;
  if (id) return recover(id, sent, deps);
  return refuse(new ApiError("NETWORK", "The connection was lost.", 0), sent, null, deps);
}
