// A small Server-Sent Events reader for a fetch() response. EventSource is not used because it cannot
// send a POST body or an Authorization header.

export type SseEvent = { event: string; data: string };

/**
 * Returns a function to feed with decoded text, in whatever pieces the network delivers: an event may
 * arrive in several pieces, several events in one, and a piece may end in the middle of "\r\n".
 * Lines starting with ":" are comments (the server's ": ping" heartbeat) and are ignored.
 */
export function createSseParser(onEvent: (event: SseEvent) => void): (text: string) => void {
  let buffer = "";
  let name = "";
  let data: string[] = [];

  function line(text: string): void {
    if (text === "") {
      // A blank line ends the event. Without data there is nothing to report.
      if (data.length > 0) onEvent({ event: name || "message", data: data.join("\n") });
      name = "";
      data = [];
      return;
    }
    if (text.startsWith(":")) return;
    const colon = text.indexOf(":");
    const field = colon === -1 ? text : text.slice(0, colon);
    const value = colon === -1 ? "" : text.slice(colon + 1).replace(/^ /, "");
    if (field === "event") name = value;
    if (field === "data") data.push(value);
  }

  return (text) => {
    buffer += text;
    for (;;) {
      const end = /\r\n|\n|\r/.exec(buffer);
      // A lone "\r" at the very end may be the first half of "\r\n": wait for the next piece.
      if (!end || (end[0] === "\r" && end.index === buffer.length - 1)) return;
      line(buffer.slice(0, end.index));
      buffer = buffer.slice(end.index + end[0].length);
    }
  };
}

/** Reads the whole stream. Rejects if the connection breaks. `onData` hears every piece, comments too. */
export async function readSse(
  body: ReadableStream<Uint8Array>,
  onEvent: (event: SseEvent) => void,
  onData?: () => void,
): Promise<void> {
  const reader = body.getReader();
  const decoder = new TextDecoder(); // `stream: true` keeps a character that was cut in two
  const feed = createSseParser(onEvent);
  for (;;) {
    const { done, value } = await reader.read();
    if (done) return;
    onData?.();
    feed(decoder.decode(value, { stream: true }));
  }
}
