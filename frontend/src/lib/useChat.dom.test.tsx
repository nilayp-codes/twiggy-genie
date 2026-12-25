// @vitest-environment jsdom
// The one path where order matters: a change from the cart's buttons reaches the server before the next
// message, so a quick "yes" cannot place the older cart.

import { act, useEffect } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { cartOf, DOSA } from "./testData";
import { NOT_SAVED_TEXT, SAVING_TEXT, useChat } from "./useChat";

const log: string[] = [];
let answer: (ok: boolean) => void;

vi.mock("./api", async (real) => {
  const actual = await real<typeof import("./api")>();
  const api = (path: string, options: { method?: string } = {}) => {
    if (path === "/api/cart") return Promise.resolve(cartOf(DOSA));
    if (options.method !== "PATCH") return Promise.resolve(path === "/api/conversations" ? [] : { card: null });
    log.push("PATCH");
    return new Promise((resolve, reject) => {
      answer = (ok) => (ok ? resolve(cartOf({ ...DOSA, qty: 2 })) : reject(new actual.ApiError("NETWORK", "offline", 0)));
    });
  };
  const send = (_: string, options: { body: { message: string } }) => {
    log.push(`chat ${options.body.message}`);
    return Promise.resolve(new Response('event: done\ndata: {}\n\n'));
  };
  return { ...actual, api, send };
});

Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });

let chat: ReturnType<typeof useChat>;
let root: Root;

function Harness() {
  const value = useChat(true);
  useEffect(() => {
    chat = value;
  });
  return null;
}

const settle = () => act(() => new Promise<void>((resolve) => setTimeout(resolve, 5)));

beforeEach(async () => {
  log.length = 0;
  root = createRoot(document.body.appendChild(document.createElement("div")));
  act(() => root.render(<Harness />));
  await settle();
});

afterEach(() => act(() => root.unmount()));

const plusOne = () => act(() => chat.writer.change(DOSA, 0, 2));

describe("a message right after a cart change", () => {
  it("is sent only once the change is saved, and only once", async () => {
    plusOne();
    act(() => void chat.submit("yes"));
    await settle();
    expect(log).toEqual(["PATCH"]);
    expect(chat.state.notice).toBe(SAVING_TEXT);
    act(() => void chat.submit("yes")); // a second tap while waiting
    await act(async () => answer(true));
    await settle();
    expect(log).toEqual(["PATCH", "chat yes"]);
    expect(chat.state.notice).toBeNull();
    expect(chat.cart!.items[0]!.qty).toBe(2);
  });

  it("is not sent when the change fails, and what was typed stays", async () => {
    act(() => chat.setDraft("yes"));
    plusOne();
    act(() => void chat.submit("yes"));
    await act(async () => answer(false));
    await settle();
    expect(log).toEqual(["PATCH"]);
    expect(chat.draft).toBe("yes");
    expect(chat.state.notice).toBe(NOT_SAVED_TEXT);
  });
});
