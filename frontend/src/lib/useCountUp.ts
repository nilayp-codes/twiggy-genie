"use client";

import { useEffect, useRef, useState } from "react";

const COUNT_MS = 500;

/** The number on screen, running from where it is to `target`. `still`: jump there. */
export function useCountUp(target: number, still: boolean): number {
  const [shown, setShown] = useState(0);
  const latest = useRef(0);

  useEffect(() => {
    if (still) {
      latest.current = target;
      return;
    }
    const from = latest.current;
    const started = performance.now();
    let frame = requestAnimationFrame(function tick(now: number) {
      const share = Math.min(1, Math.max(0, (now - started) / COUNT_MS));
      latest.current = Math.round(from + (target - from) * share);
      setShown(latest.current);
      if (share < 1) frame = requestAnimationFrame(tick);
    });
    return () => cancelAnimationFrame(frame);
  }, [target, still]);

  return still ? target : shown;
}
