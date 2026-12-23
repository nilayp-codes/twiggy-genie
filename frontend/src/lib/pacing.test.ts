import { describe, expect, it } from "vitest";

import type { Step } from "./chatState";
import { advance, caughtUp, START, STEP_HOLD_MS, TYPE_MAX_MS, TYPE_MIN_MS, typingMs, visibleSteps, type Pace } from "./pacing";

const done = (name: string): Step => ({ name, args: {}, status: "ok", summary: "ok", ms: 3 });
const running = (name: string): Step => ({ name, args: {}, status: "running" });

/** Runs frames every 10 ms from `start` until everything is on screen, and returns how long it took. */
function play(steps: Step[], length: number, start = 0): { ms: number; pace: Pace } {
  let pace = START;
  let now = start;
  for (; !caughtUp(pace, steps, length) && now - start < 10_000; now += 10) pace = advance(pace, steps, length, now);
  return { ms: now - 10 - start, pace };
}

describe("tool steps", () => {
  it("appear one at a time, running first, then with their result", () => {
    const steps = [done("search_restaurants"), done("add_to_cart")];
    let pace = advance(START, steps, 0, 1000);
    expect(visibleSteps(pace, steps).map((s) => [s.name, s.status, s.summary])).toEqual([["search_restaurants", "running", undefined]]);
    pace = advance(pace, steps, 0, 1000 + STEP_HOLD_MS);
    expect(visibleSteps(pace, steps).map((s) => s.status)).toEqual(["ok", "running"]);
    pace = advance(pace, steps, 0, 1000 + 2 * STEP_HOLD_MS);
    expect(visibleSteps(pace, steps).map((s) => s.status)).toEqual(["ok", "ok"]);
  });

  it("add at most 0.6 s, however many there are", () => {
    const many = Array.from({ length: 8 }, (_, i) => done(`step${i}`));
    expect(play(many, 0).ms).toBeLessThanOrEqual(600);
  });

  it("add nothing to a step that really took long", () => {
    let pace = advance(START, [running("search_restaurants")], 0, 0);
    pace = advance(pace, [done("search_restaurants")], 0, 5000);
    expect(pace.settled).toBe(1); // at once: it has been on screen long enough
  });
});

describe("typing", () => {
  it.each([[10, TYPE_MIN_MS], [120, 1440], [5000, TYPE_MAX_MS]])("%i characters take %i ms", (length, ms) => {
    expect(typingMs(length)).toBe(ms);
    expect(Math.abs(play([], length).ms - ms)).toBeLessThanOrEqual(20);
  });

  it("starts after the steps and only moves forward", () => {
    const steps = [done("search_restaurants")];
    let pace = advance(START, steps, 100, 0);
    expect(pace.chars).toBe(0);
    pace = advance(pace, steps, 100, STEP_HOLD_MS);
    pace = advance(pace, steps, 100, STEP_HOLD_MS + 500);
    const shown = pace.chars;
    expect(shown).toBeGreaterThan(0);
    pace = advance(pace, steps, 1000, STEP_HOLD_MS + 510); // more text arrived
    expect(pace.chars).toBeGreaterThanOrEqual(shown);
  });

  it("is the same object when nothing moved, so React does not redraw", () => {
    const { pace } = play([], 50);
    expect(advance(pace, [], 50, 99_999)).toBe(pace);
  });
});
