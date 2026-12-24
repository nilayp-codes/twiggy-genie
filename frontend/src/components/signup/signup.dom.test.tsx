// @vitest-environment jsdom
// The signup steps as a person uses them: moving, going back, errors, and the counts.

import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { SignupForm } from "@/components/SignupForm";
import { errorFrom } from "@/lib/api";

const replace = vi.fn();
const api = vi.fn();

vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace, prefetch: () => undefined, push: replace }),
  usePathname: () => "/signup",
}));
vi.mock("@/lib/api", async (real) => ({ ...(await real<typeof import("@/lib/api")>()), api: (...args: unknown[]) => api(...args) }));

Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });

let box: HTMLDivElement;
let root: Root;
let summaryFails = false;
let signupError: Error | null = null;
const posted: unknown[] = [];

beforeEach(async () => {
  replace.mockClear();
  summaryFails = false;
  signupError = null;
  posted.length = 0;
  sessionStorage.clear();
  localStorage.clear();
  api.mockImplementation(async (path: string, options: { body?: unknown }) => {
    if (path.startsWith("/api/catalog/summary")) {
      if (summaryFails) throw new Error("down");
      return { dish_count: 812, restaurant_count: 14, samples: [{ name: "Masala Dosa", price: 120, restaurant: "Dosa Hut", city: "Pune" }] };
    }
    posted.push(options.body);
    if (signupError) throw signupError;
    return { token: "t-123" };
  });
  window.matchMedia = () => ({ matches: true, addEventListener: () => undefined, removeEventListener: () => undefined }) as unknown as MediaQueryList;
  box = document.body.appendChild(document.createElement("div"));
  root = createRoot(box);
  act(() => root.render(<SignupForm />));
  await pause(); // the test before left history entries: the form rewinds them first
});

afterEach(() => {
  act(() => root.unmount());
  box.remove();
});

const pause = (ms = 30) => act(() => new Promise<void>((done) => setTimeout(done, ms)));
const heading = () => box.querySelector("h2")!.textContent;
const input = (selector: string) => box.querySelector<HTMLInputElement>(selector)!;
const button = (name: string) => [...box.querySelectorAll("button")].find((b) => b.textContent === name)!;
const press = async (name: string) => {
  act(() => button(name).click());
  await pause(); // going back waits for the browser's history
};

function type(selector: string, text: string) {
  const element = input(selector);
  const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!;
  act(() => {
    setter.call(element, text);
    element.dispatchEvent(new Event("input", { bubbles: true }));
  });
}

const chip = (label: string) => [...box.querySelectorAll("label.chip")].find((l) => l.textContent === label)!;
const tap = (label: string) => act(() => chip(label).querySelector("input")!.click());

async function toLastStep() {
  await press("Continue");
  await press("Continue");
  await press("Continue");
}

describe("signup in steps", () => {
  it("shows one step at a time, with progress, and capital letters on the chips", async () => {
    expect(heading()).toBe("Your food");
    expect(box.textContent).toContain("Step 1 of 4");
    expect(chip("Peanut")).toBeDefined();
    expect(chip("Tree nut")).toBeDefined();
    expect(box.querySelector("#email")).toBeNull();
    await press("Continue");
    expect(heading()).toBe("Your place");
    expect(box.querySelector('[role="progressbar"]')!.getAttribute("aria-valuenow")).toBe("2");
  });

  it("moves the focus to each new step, and keeps everything when going back", async () => {
    tap("Peanut");
    await press("Continue");
    expect(document.activeElement).toBe(box.querySelector("h2"));
    type("#address", "12 MG Road");
    await press("Continue");
    type("#name", "Asha");
    await press("Back");
    expect(heading()).toBe("Your place");
    expect(input("#address").value).toBe("12 MG Road");
    await press("Back");
    expect(chip("Peanut").querySelector("input")!.checked).toBe(true);
    await press("Continue");
    await press("Continue");
    expect(input("#name").value).toBe("Asha");
  });

  it("goes back one step with the browser's Back button", async () => {
    await press("Continue");
    await press("Continue");
    await act(async () => window.history.back());
    await pause();
    expect(heading()).toBe("Your place");
  });

  it("continues with Enter from a chip", async () => {
    const radio = chip("Veg").querySelector("input")!;
    act(() => void radio.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true })));
    await pause();
    expect(heading()).toBe("Your place");
  });

  it("returns to the step that holds a refused field and focuses it", async () => {
    signupError = errorFrom(422, { code: "INVALID_INPUT", message: "x", details: { problems: [{ field: "budget", problem: "too large" }] } });
    await toLastStep();
    type("#email", "a@b.in");
    type("#password", "correct horse");
    await press("Create account");
    expect(heading()).toBe("Your budget");
    expect(box.textContent).toContain("Too large");
    expect(document.activeElement).toBe(input("#budget"));
    type("#budget", "400"); // edited: the old message goes
    expect(box.textContent).not.toContain("Too large");
  });

  it("stays on the last step for a taken email", async () => {
    signupError = errorFrom(409, { code: "EMAIL_TAKEN", message: "An account with this email already exists." });
    await toLastStep();
    await press("Create account");
    expect(heading()).toBe("Save it");
    expect(document.activeElement).toBe(input("#email"));
  });

  it("sends the same body as before, never stores the password, then opens the chat", async () => {
    tap("Dairy");
    await toLastStep();
    type("#email", "a@b.in");
    type("#password", "correct horse");
    await press("Create account");
    expect(posted[0]).toEqual({
      email: "a@b.in", password: "correct horse", name: "", city: "Bengaluru", address: "", diet: "veg", allergens: ["dairy"], budget: 500,
    });
    expect(box.textContent).toContain("Your menu is ready");
    const kept = JSON.stringify([{ ...sessionStorage }, { ...localStorage }, window.history.state, window.location.href]);
    expect(kept).not.toContain("correct horse");
    expect(replace).not.toHaveBeenCalled();
    await pause(1700);
    expect(replace).toHaveBeenCalledWith("/chat");
  });

  it("shows the real count with its label, and samples only on the budget step", async () => {
    await pause(320);
    expect(box.textContent).toContain("812 dishes you can eat, from 14 open restaurants in six cities.");
    expect(box.textContent).not.toContain("Masala Dosa");
    await press("Continue");
    await press("Continue");
    await pause(320);
    expect(box.textContent).toContain("812 dishes you can eat at ₹500 or less, from 14 open restaurants in Bengaluru.");
    expect(box.textContent).toContain("Masala Dosa · Dosa Hut");
  });

  it("works with no count at all when the catalog cannot be reached", async () => {
    summaryFails = true;
    await pause(320);
    expect(box.textContent).not.toContain("you can eat");
    await toLastStep();
    expect(heading()).toBe("Save it");
  });
});
