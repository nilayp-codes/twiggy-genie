// A message chosen on another page ("Order again"), for the chat to send once. It goes through
// sessionStorage and not the address: a link must not be able to make the app send a message, and a
// reload must not send it twice.

const KEY = "twiggy.say";

export function handOff(message: string): void {
  window.sessionStorage.setItem(KEY, message);
}

/** The waiting message, if there is one. Reading it removes it. */
export function takeHandOff(): string | null {
  const message = window.sessionStorage.getItem(KEY);
  window.sessionStorage.removeItem(KEY);
  return message;
}

export function dropHandOff(): void {
  window.sessionStorage.removeItem(KEY);
}
