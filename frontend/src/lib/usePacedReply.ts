"use client";

// Drives pacing.ts with animation frames for one reply.

import { useCallback, useEffect, useState } from "react";

import type { AssistantItem, Step } from "./chatState";
import { advance, caughtUp, START, visibleSteps } from "./pacing";

export type Paced = {
  steps: Step[];
  chars: number; // of the reply to show
  done: boolean; // everything is on screen: cards may appear
  skip: () => void;
};

/** `length` is how much text there is to type. Old, reloaded and reduced-motion replies are not paced. */
export function usePacedReply(item: AssistantItem, length: number, reduced: boolean): Paced {
  const [pace, setPace] = useState(START);
  const [skipped, setSkipped] = useState(false);
  const paced = item.fresh && !reduced && !skipped;
  const behind = paced && !caughtUp(pace, item.steps, length);

  useEffect(() => {
    if (!behind) return;
    let frame = 0;
    const tick = () => {
      const now = performance.now(); // read now: React may run the updater later, or several at once
      setPace((current) => advance(current, item.steps, length, now));
      frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [behind, item.steps, length]);

  const skip = useCallback(() => setSkipped(true), []);
  return {
    steps: paced ? visibleSteps(pace, item.steps) : item.steps,
    chars: paced ? pace.chars : length,
    done: !item.live && !behind,
    skip,
  };
}
