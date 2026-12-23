import { describe, expect, it } from "vitest";

import { createSseParser, readSse, type SseEvent } from "./sse";

function parse(...pieces: string[]): SseEvent[] {
  const events: SseEvent[] = [];
  const feed = createSseParser((e) => events.push(e));
  pieces.forEach(feed);
  return events;
}

const TOKEN = 'event: token\ndata: {"text": "hi"}\n\n';
const DONE = 'event: done\ndata: {"ended_by": "answer"}\n\n';
const BOTH = [
  { event: "token", data: '{"text": "hi"}' },
  { event: "done", data: '{"ended_by": "answer"}' },
];

describe("createSseParser", () => {
  it("reads several events delivered in one piece", () => {
    expect(parse(TOKEN + DONE)).toEqual(BOTH);
  });

  it("reads events split at every possible point", () => {
    const stream = TOKEN + DONE;
    for (let at = 0; at <= stream.length; at++) {
      expect(parse(stream.slice(0, at), stream.slice(at))).toEqual(BOTH);
    }
    expect(parse(...stream)).toEqual(BOTH); // one character at a time
  });

  it("ignores ping comments, between events and inside one", () => {
    expect(parse(": ping\n\n", TOKEN, ": ping\n\n", "event: done\n: ping\ndata: {\"ended_by\": \"answer\"}\n\n")).toEqual(BOTH);
  });

  it("accepts \\r\\n, also when it is cut between the two characters", () => {
    const stream = (TOKEN + DONE).replace(/\n/g, "\r\n");
    for (let at = 0; at <= stream.length; at++) {
      expect(parse(stream.slice(0, at), stream.slice(at))).toEqual(BOTH);
    }
  });

  it("does not report an event until its blank line arrives", () => {
    expect(parse('event: token\ndata: {"text": "hi"}\n')).toEqual([]);
  });

  it("joins several data lines and names an unnamed event 'message'", () => {
    expect(parse("data: a\ndata: b\n\n")).toEqual([{ event: "message", data: "a\nb" }]);
  });
});

describe("readSse", () => {
  it("keeps a character whose bytes arrive in two pieces", async () => {
    const bytes = new TextEncoder().encode('event: token\ndata: {"text": "₹300 पनीर"}\n\n');
    const events: SseEvent[] = [];
    const body = new ReadableStream<Uint8Array>({
      start(controller) {
        for (const byte of bytes) controller.enqueue(new Uint8Array([byte]));
        controller.close();
      },
    });
    await readSse(body, (e) => events.push(e));
    expect(events).toEqual([{ event: "token", data: '{"text": "₹300 पनीर"}' }]);
  });
});
