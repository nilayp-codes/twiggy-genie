"use client";

import { useRouter } from "next/navigation";
import { useCallback, useEffect, useLayoutEffect, useRef, useState, useSyncExternalStore } from "react";

import { cartChanges, NO_CHANGES, type CartChanges } from "./cartChanges";
import { getToken } from "./session";
import type { Cart } from "./types";

const noSubscription = () => () => undefined;

/** undefined while the page is rendered on the server, then the token or null. */
export function useToken(): string | null | undefined {
  return useSyncExternalStore<string | null | undefined>(noSubscription, getToken, () => undefined);
}

/** For pages that need a signed-in user. Returns true once it is safe to load data. */
export function useSignedIn(): boolean {
  const token = useToken();
  const router = useRouter();
  useEffect(() => {
    if (token === null) router.replace("/login");
  }, [token, router]);
  return Boolean(token);
}

/** True once `pending` has lasted `ms`: the free server sleeps and takes a while to wake. */
export function useSlow(pending: boolean, ms = 3000): boolean {
  const [slow, setSlow] = useState(false);
  useEffect(() => {
    if (!pending) return;
    const timer = setTimeout(() => setSlow(true), ms);
    return () => {
      clearTimeout(timer);
      setSlow(false);
    };
  }, [pending, ms]);
  return pending && slow;
}

const REDUCED = "(prefers-reduced-motion: reduce)";
const watchMotion = (changed: () => void) => {
  const query = window.matchMedia(REDUCED);
  query.addEventListener("change", changed);
  return () => query.removeEventListener("change", changed);
};

export function useReducedMotion(): boolean {
  return useSyncExternalStore(watchMotion, () => window.matchMedia(REDUCED).matches, () => false);
}

/** What changed in the cart since it was last read, for a short highlight. The first read is not a change. */
export function useCartChanges(cart: Cart | null): CartChanges {
  const [seen, setSeen] = useState({ cart, changes: NO_CHANGES });
  // Adjusting state while rendering is React's own pattern for "what was it before?".
  if (seen.cart !== cart) setSeen({ cart, changes: cartChanges(seen.cart, cart, seen.changes) });
  return seen.changes;
}

const NEAR_BOTTOM_PX = 80;

/**
 * Keeps a scrolling box at its newest end while its content grows (streamed text, a card that loads
 * after a reload), unless the reader has scrolled up. `box` goes on the scroller, whose first child
 * holds the content. With `follow` false (an empty chat) it shows the top instead: the greeting and
 * the past order must not start off screen on a phone.
 */
export function useStickToBottom(follow = true) {
  const box = useRef<HTMLDivElement>(null);
  const pinned = useRef(true);
  const following = useRef(follow);

  // A layout effect, so that it is settled before the size observer below runs.
  useLayoutEffect(() => {
    following.current = follow;
    pinned.current = true;
    if (!follow && box.current) box.current.scrollTop = 0;
  }, [follow]);

  useEffect(() => {
    const el = box.current;
    if (!el?.firstElementChild) return;
    // Only a move UP means the reader left the end, however small: text being typed must not pull them
    // back. A card that grows between our own scroll and its scroll event also leaves a gap, and must
    // not stop the following.
    let lastTop = el.scrollTop;
    const onScroll = () => {
      const gap = el.scrollHeight - el.scrollTop - el.clientHeight;
      if (gap < 2) pinned.current = true;
      else if (el.scrollTop < lastTop) pinned.current = false;
      else if (gap < NEAR_BOTTOM_PX) pinned.current = true;
      lastTop = el.scrollTop;
    };
    // The wheel is heard before the scroll: our own scrolling must not undo the reader's first notch.
    const onWheel = (event: WheelEvent) => {
      if (event.deltaY < 0 && el.scrollHeight > el.clientHeight) pinned.current = false;
    };
    // Opening a trace is reading, not waiting for more: do not jump away from it.
    const onClick = (event: Event) => {
      if ((event.target as Element).closest("summary")) pinned.current = false;
    };
    const observer = new ResizeObserver(() => {
      if (pinned.current && following.current) el.scrollTop = el.scrollHeight;
    });
    observer.observe(el.firstElementChild);
    el.addEventListener("scroll", onScroll, { passive: true });
    el.addEventListener("click", onClick);
    el.addEventListener("wheel", onWheel, { passive: true });
    return () => {
      el.removeEventListener("wheel", onWheel);
      observer.disconnect();
      el.removeEventListener("scroll", onScroll);
      el.removeEventListener("click", onClick);
    };
  }, []);

  /** After the reader sends something, go to the end and follow again. Scrolling at once matters: a
      tapped button takes the focus and may move the box a little, and that move, reported after this,
      would read as the reader leaving the end. */
  const pin = useCallback(() => {
    pinned.current = true;
    if (following.current && box.current) box.current.scrollTop = box.current.scrollHeight;
  }, []);
  return { box, pin };
}
