"use client";

// Which step of a form is showing, kept in step with the browser's Back and Forward buttons, so a
// phone's back gesture goes one step back instead of leaving the form and losing it.
// The history entry holds only the step number, never anything that was typed.

import { useCallback, useEffect, useRef, useState } from "react";

const KEY = "formStep";

export function useSteps() {
  const [at, setAt] = useState({ step: 0, backwards: false });
  const current = useRef(0);
  const reached = useRef(0); // a history entry left over from before a reload must not jump ahead

  const show = useCallback((step: number) => {
    setAt({ step, backwards: step < current.current });
    current.current = step;
  }, []);

  useEffect(() => {
    // Reloaded part way through: what was typed is gone, so go back to the first step's entry.
    const left = Number(window.history.state?.[KEY] ?? 0);
    if (left > 0) window.history.go(-left);
    const onPop = (event: PopStateEvent) => show(Math.min(Number(event.state?.[KEY] ?? 0), reached.current));
    window.addEventListener("popstate", onPop);
    return () => window.removeEventListener("popstate", onPop);
  }, [show]);

  /** Forwards adds one history entry per step; backwards walks them, and `popstate` shows the step. */
  const go = useCallback((step: number) => {
    const from = current.current;
    if (step < from) return window.history.go(step - from);
    reached.current = Math.max(reached.current, step);
    for (let next = from + 1; next <= step; next++) window.history.pushState({ [KEY]: next }, "");
    show(step);
  }, [show]);

  return { ...at, go };
}
