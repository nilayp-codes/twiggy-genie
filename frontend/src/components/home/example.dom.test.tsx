// @vitest-environment jsdom
// The landing page's sample exchange: true to the dataset, types once, and still when asked to be.

import { readFileSync } from "node:fs";
import { join } from "node:path";

import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { DONE_AT, EXAMPLE, TICK_MS } from "@/lib/example";

import { ExampleChat } from "./ExampleChat";

Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });

let reduced = false;
let box: HTMLDivElement;
let root: Root;

beforeEach(() => {
  vi.useFakeTimers();
  reduced = false;
  window.matchMedia = () => ({ matches: reduced, addEventListener: () => undefined, removeEventListener: () => undefined }) as unknown as MediaQueryList;
  box = document.body.appendChild(document.createElement("div"));
  root = createRoot(box);
});

afterEach(() => {
  act(() => root.unmount());
  box.remove();
  vi.useRealTimers();
});

const render = () => act(() => root.render(<ExampleChat />));
const card = () => box.querySelector("figure > div:last-child")!.className;
const visible = () => {
  const copy = box.cloneNode(true) as HTMLElement;
  copy.querySelectorAll(".invisible, .sr-only").forEach((hidden) => hidden.remove());
  return copy.textContent ?? "";
};

describe("the example exchange", () => {
  it("uses a real dish, price and restaurant from the dataset", () => {
    const data = (name: string) => JSON.parse(readFileSync(join(__dirname, "../../../../data/twiggy_genie_v1", name), "utf8"));
    const rows = <T,>(file: unknown, key: string) => (Array.isArray(file) ? file : (file as Record<string, T[]>)[key]) as T[];
    const dish = rows<{ id: string; name: string; price: number; restaurant_id: string; allergens: string[]; spice_level: number }>(
      data("dishes.json"), "dishes").find((d) => d.id === EXAMPLE.dishId)!;
    const restaurant = rows<{ id: string; name: string; city: string }>(data("restaurants.json"), "restaurants")
      .find((r) => r.id === dish.restaurant_id)!;
    expect(dish).toMatchObject({ name: EXAMPLE.dish, price: EXAMPLE.price, spice_level: 4 });
    expect(dish.allergens).not.toContain("peanut");
    expect(restaurant).toMatchObject({ name: EXAMPLE.restaurant, city: "Bengaluru" });
    expect(EXAMPLE.price).toBeLessThan(300);
  });

  it("is labelled, types once, then shows the preview card and stops", () => {
    render();
    expect(box.querySelector("figcaption")!.textContent).toBe("Example");
    expect(box.querySelector(".sr-only")!.textContent).toContain(EXAMPLE.answer);
    act(() => vi.advanceTimersByTime(TICK_MS * 10));
    expect(visible()).toContain(EXAMPLE.ask.slice(0, 8));
    expect(visible()).not.toContain(EXAMPLE.ask);
    expect(card()).toContain("invisible");
    act(() => vi.advanceTimersByTime(TICK_MS * DONE_AT));
    expect(visible()).toContain(EXAMPLE.answer);
    expect(card()).toContain("slide-up");
    expect(vi.getTimerCount()).toBe(0);
  });

  it("is all there at once with reduced motion", () => {
    reduced = true;
    render();
    expect(visible()).toContain(EXAMPLE.answer);
    expect(card()).not.toContain("invisible");
    expect(vi.getTimerCount()).toBe(0);
  });
});
