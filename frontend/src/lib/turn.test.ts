// The rule under test: a message is sent once, whatever goes wrong afterwards.

import { describe, expect, it } from "vitest";

import { ApiError } from "./api";
import { emptyChat, reducer, type ChatState } from "./chatState";
import { conversation, message } from "./testData";
import { GAVE_UP_TEXT, LOST_TEXT, MAX_POLLS, runTurn, type TurnDeps } from "./turn";
import type { Conversation } from "./types";

const sse = (event: string, data: object) => `event: ${event}\ndata: ${JSON.stringify(data)}\n\n`;
const STARTED = sse("conversation", { conversation_id: "c1" });

/** A response whose stream delivers `text` and then ends, or breaks. */
function response(text: string, breaks = false): Response {
  let sent = false;
  return new Response(
    new ReadableStream<Uint8Array>({
      pull(controller) {
        if (!sent) controller.enqueue(new TextEncoder().encode(text));
        else if (breaks) controller.error(new TypeError("network lost"));
        else controller.close();
        sent = true;
      },
    }),
  );
}

function harness(post: () => Promise<Response>, loads: (Conversation | Error)[] = []) {
  const seen = { state: emptyChat as ChatState, posts: 0, loads: 0, draft: "" };
  const deps: TurnDeps = {
    post: () => {
      seen.posts++;
      return post();
    },
    load: async () => {
      const next = loads[Math.min(seen.loads++, loads.length - 1)];
      if (!next || next instanceof Error) throw next ?? new Error("nothing to load");
      return next;
    },
    dispatch: (action) => (seen.state = reducer(seen.state, action)),
    onConversation: () => undefined,
    onCart: () => undefined,
    reloadCart: () => undefined,
    restoreDraft: (text) => (seen.draft = text),
    sleep: async () => undefined,
    alive: () => true,
  };
  return { seen, deps };
}

const SENT = { message: "a dosa", userMessagesBefore: 0 };
const busy = conversation([message(1, "user", "a dosa")], true);
const answered = conversation([message(1, "user", "a dosa"), message(2, "assistant", "Here it is.")]);
const texts = (state: ChatState) => state.items.map((i) => i.text);

describe("runTurn", () => {
  it("a normal reply: one POST, no reading back", async () => {
    const { seen, deps } = harness(async () => response(STARTED + sse("token", { text: "Hi" }) + sse("done", {})));
    await runTurn(SENT, null, deps);
    expect([seen.posts, seen.loads, seen.state.phase]).toEqual([1, 0, "idle"]);
    expect(texts(seen.state)).toEqual(["a dosa", "Hi"]);
  });

  it.each([
    ["the connection breaks", true],
    ["the stream just ends early", false],
  ])("when %s, reads the chat until it is free and never sends again", async (_, breaks) => {
    const { seen, deps } = harness(async () => response(STARTED, breaks), [busy, new ApiError("NETWORK", "off", 0), answered]);
    await runTurn(SENT, null, deps);
    expect([seen.posts, seen.loads]).toEqual([1, 3]);
    expect(texts(seen.state)).toEqual(["a dosa", "Here it is."]);
    expect([seen.state.phase, seen.draft]).toEqual(["idle", ""]);
  });

  it("if the message never arrived, puts it back in the box instead of sending it", async () => {
    const lost = async () => {
      throw new ApiError("NETWORK", "off", 0);
    };
    const { seen, deps } = harness(lost, [conversation([])]);
    await runTurn(SENT, "c1", deps);
    expect([seen.posts, seen.draft, seen.state.notice]).toEqual([1, "a dosa", LOST_TEXT]);
  });

  it("an identical earlier message does not count as this one arriving", async () => {
    const lost = async () => {
      throw new ApiError("NETWORK", "off", 0);
    };
    const earlier = conversation([message(1, "user", "yes"), message(2, "assistant", "Which one?")]);
    const { seen, deps } = harness(lost, [earlier]);
    await runTurn({ message: "yes", userMessagesBefore: 1 }, "c1", deps);
    expect([seen.draft, seen.state.notice]).toEqual(["yes", LOST_TEXT]);
  });

  it("409: gives the text back, then shows the reply that was being written", async () => {
    const refused = async () => {
      throw new ApiError("CONVERSATION_BUSY", "Genie is still answering your last message.", 409);
    };
    const { seen, deps } = harness(refused, [busy, answered]);
    await runTurn(SENT, "c1", deps);
    expect([seen.posts, seen.draft]).toEqual([1, "a dosa"]);
    expect(texts(seen.state)).toEqual(["a dosa", "Here it is."]);
    expect(seen.state.notice).toBe("Genie is still answering your last message.");
  });

  it("429: says how long to wait", async () => {
    const limited = async () => {
      throw new ApiError("RATE_LIMITED", "Too many", 429, { retry_after_s: 12 });
    };
    const { seen, deps } = harness(limited);
    await runTurn(SENT, "c1", deps);
    expect(seen.state.notice).toBe("You are sending messages too quickly. Try again in 12 s.");
    expect([seen.posts, seen.loads, seen.draft, seen.state.items.length]).toEqual([1, 0, "a dosa", 0]);
  });

  it("429 for the day: shows the server's words, not a talk about speed", async () => {
    const words = "You have reached today's chat limit. Try again in about 5 hours.";
    const limited = async () => {
      throw new ApiError("RATE_LIMITED", words, 429, { retry_after_s: 17000, window: "day" });
    };
    const { seen, deps } = harness(limited);
    await runTurn(SENT, "c1", deps);
    expect([seen.state.notice, seen.draft]).toEqual([words, "a dosa"]);
  });

  it("503 when too many are chatting: the busy words, and the text back in the box", async () => {
    const words = "Genie is busy, please try again in a little while. Your cart and this chat are saved.";
    const full = async () => {
      throw new ApiError("GENIE_BUSY", words, 503, { retry_after_s: 30 });
    };
    const { seen, deps } = harness(full);
    await runTurn(SENT, "c1", deps);
    expect([seen.state.notice, seen.draft, seen.posts, seen.state.items.length]).toEqual([words, "a dosa", 1, 0]);
  });

  it("gives up after a while and still does not send again", async () => {
    const { seen, deps } = harness(async () => response(STARTED, true), [busy]);
    await runTurn(SENT, null, deps);
    expect([seen.posts, seen.loads]).toEqual([1, MAX_POLLS]);
    expect([seen.state.phase, seen.state.notice]).toEqual(["idle", GAVE_UP_TEXT]);
  });
});
