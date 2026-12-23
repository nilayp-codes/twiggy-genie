"use client";

import { useRouter } from "next/navigation";
import { useCallback, useEffect, useRef, useState, useSyncExternalStore } from "react";

import { getToken } from "./session";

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

const NEAR_BOTTOM_PX = 80;

/**
 * Keeps a scrolling box at its newest end while its content grows (streamed text, a card that loads
 * after a reload), unless the reader has scrolled up. `box` goes on the scroller, whose first child
 * holds the content.
 */
export function useStickToBottom() {
  const box = useRef<HTMLDivElement>(null);
  const pinned = useRef(true);

  useEffect(() => {
    const el = box.current;
    if (!el?.firstElementChild) return;
    // Only a move UP means the reader left the end. A card that grows between our own scroll and its
    // scroll event also leaves a gap, and must not stop the following.
    let lastTop = el.scrollTop;
    const onScroll = () => {
      if (el.scrollHeight - el.scrollTop - el.clientHeight < NEAR_BOTTOM_PX) pinned.current = true;
      else if (el.scrollTop < lastTop) pinned.current = false;
      lastTop = el.scrollTop;
    };
    // Opening a trace is reading, not waiting for more: do not jump away from it.
    const onClick = (event: Event) => {
      if ((event.target as Element).closest("summary")) pinned.current = false;
    };
    const observer = new ResizeObserver(() => {
      if (pinned.current) el.scrollTop = el.scrollHeight;
    });
    observer.observe(el.firstElementChild);
    el.addEventListener("scroll", onScroll, { passive: true });
    el.addEventListener("click", onClick);
    return () => {
      observer.disconnect();
      el.removeEventListener("scroll", onScroll);
      el.removeEventListener("click", onClick);
    };
  }, []);

  /** After the reader sends something, follow again. */
  const pin = useCallback(() => {
    pinned.current = true;
  }, []);
  return { box, pin };
}
