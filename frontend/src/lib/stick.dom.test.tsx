// @vitest-environment jsdom
// Following the newest message: jsdom has no layout, so the box's sizes are given by hand.

import { act, useEffect } from "react";
import { createRoot } from "react-dom/client";
import { describe, expect, it } from "vitest";

import { useStickToBottom } from "./hooks";

Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
Object.assign(globalThis, { ResizeObserver: class { observe() {} disconnect() {} } });

let pin: () => void;

function Box({ follow }: { follow: boolean }) {
  const { box, pin: follows } = useStickToBottom(follow);
  useEffect(() => {
    pin = follows;
  }, [follows]);
  return <div ref={box}><div /></div>;
}

function boxAt(follow: boolean, scrollTop: number): HTMLDivElement {
  const host = document.createElement("div");
  act(() => createRoot(host).render(<Box follow={follow} />));
  const el = host.firstElementChild as HTMLDivElement;
  Object.defineProperty(el, "scrollHeight", { value: 900 });
  Object.defineProperty(el, "scrollTop", { value: scrollTop, writable: true });
  return el;
}

describe("useStickToBottom", () => {
  it("goes to the end at once when the reader sends something", () => {
    const el = boxAt(true, 120);
    act(() => pin());
    expect(el.scrollTop).toBe(900);
  });

  it("leaves an empty chat at its top", () => {
    const el = boxAt(false, 0);
    act(() => pin());
    expect(el.scrollTop).toBe(0);
  });
});
