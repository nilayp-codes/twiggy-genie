"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState, useSyncExternalStore } from "react";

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
