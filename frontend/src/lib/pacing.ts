// How fast a new reply is put on screen. The server has already sent everything (the text only after
// its grounding check); this is a paced display of it, not the model's own stream.

import type { Step } from "./chatState";

export const STEP_HOLD_MS = 200; // a tool step shows "running" at least this long, so it can be read
export const STEPS_HELD = 3; // only the first ones are held: at most 600 ms is ever added
export const TYPE_MIN_MS = 1000;
export const TYPE_MAX_MS = 3000;
const MS_PER_CHAR = 12;

export const typingMs = (length: number) => Math.min(TYPE_MAX_MS, Math.max(TYPE_MIN_MS, length * MS_PER_CHAR));

export type Pace = {
  shown: number; // tool steps on screen
  settled: number; // of those, how many show their result
  since: number; // when the newest step appeared
  typingFrom: number | null;
  chars: number; // of the reply text on screen
};

export const START: Pace = { shown: 0, settled: 0, since: 0, typingFrom: null, chars: 0 };

/** One step moves at a time: it appears, then shows its result, then the next one appears. */
function advanceSteps(pace: Pace, steps: Step[], now: number): Pace {
  let { shown, settled, since } = pace;
  for (;;) {
    if (shown > settled) {
      const step = steps[settled]!;
      const hold = settled < STEPS_HELD ? STEP_HOLD_MS : 0;
      if (step.status === "running" || now - since < hold) break;
      settled += 1;
    } else if (shown < steps.length) {
      shown += 1;
      since = now;
    } else break;
  }
  return shown === pace.shown && settled === pace.settled ? pace : { ...pace, shown, settled, since };
}

/** `length` is the reply's length so far. Returns the same object when nothing moved. */
export function advance(pace: Pace, steps: Step[], length: number, now: number): Pace {
  const next = advanceSteps(pace, steps, now);
  if (next.settled < steps.length || next.chars >= length) return next; // steps first, then the words
  const typingFrom = next.typingFrom ?? now;
  const share = Math.min(1, (now - typingFrom) / typingMs(length));
  const chars = Math.max(next.chars, Math.floor(length * share)); // never goes back if more text arrives
  return chars === next.chars && next.typingFrom !== null ? next : { ...next, typingFrom, chars };
}

export const caughtUp = (pace: Pace, steps: Step[], length: number) =>
  pace.settled >= steps.length && pace.chars >= length;

/** The steps as far as the pace has got: one that has not "settled" yet still looks like it is running. */
export function visibleSteps(pace: Pace, steps: Step[]): Step[] {
  return steps
    .slice(0, pace.shown)
    .map((step, i) => (i < pace.settled ? step : { name: step.name, args: step.args, status: "running" }));
}
