// The login token. It is kept in sessionStorage (D-32): it survives a reload, is gone when the tab is
// closed, and is never put in a URL or a cookie.

import { dropHandOff } from "./handoff";

const KEY = "twiggy.token";

export function getToken(): string | null {
  return typeof window === "undefined" ? null : window.sessionStorage.getItem(KEY);
}

export function setToken(token: string): void {
  window.sessionStorage.setItem(KEY, token);
}

export function clearToken(): void {
  window.sessionStorage.removeItem(KEY);
}

/** A full page load on purpose: it drops every piece of the signed-out user's data held in memory. */
export function signOut(to: string = "/"): void {
  clearToken();
  dropHandOff(); // the next person on this tab must not send it
  window.location.assign(to);
}
