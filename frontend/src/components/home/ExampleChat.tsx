"use client";

// Types itself once, then ends in a preview card. Everything has its place from the start (the
// letters still to come are only invisible), so nothing on the page moves while it types.

import { useEffect, useState } from "react";

import { LeafMark } from "@/components/icons";
import { DONE_AT, EXAMPLE, exampleAt, TICK_MS } from "@/lib/example";
import { useReducedMotion } from "@/lib/hooks";
import { rupees } from "@/lib/words";

function useTicks(still: boolean): number {
  const [ticks, setTicks] = useState(0);
  const running = !still && ticks < DONE_AT;
  useEffect(() => {
    if (!running) return;
    const timer = setInterval(() => setTicks((t) => t + 1), TICK_MS);
    return () => clearInterval(timer);
  }, [running]);
  return still ? DONE_AT : ticks;
}

function Typed({ text, chars }: { text: string; chars: number }) {
  return (
    <>
      {text.slice(0, chars)}
      <span className="invisible">{text.slice(chars)}</span>
    </>
  );
}

function ExampleCard() {
  return (
    <div className="rounded-field border-2 border-leaf bg-card p-3">
      <p className="font-bold text-leaf-deep">Order preview · {EXAMPLE.restaurant}</p>
      <p className="mt-1 flex justify-between gap-3">
        <span>1 × {EXAMPLE.dish}</span> <span>{rupees(EXAMPLE.price)}</span>
      </p>
      <p className="mt-1 flex justify-between gap-3 border-t border-line pt-1 font-bold">
        <span>Total</span> <span>{rupees(EXAMPLE.price)}</span>
      </p>
      <p className="text-muted">About {EXAMPLE.minutes} min to Bengaluru (city centre).</p>
      <p className="mt-1 font-bold">Nothing is ordered until you say yes.</p>
    </div>
  );
}

export function ExampleChat() {
  const reduced = useReducedMotion();
  const shown = exampleAt(useTicks(reduced));
  return (
    <figure className="card p-3 text-sm" aria-labelledby="example-label">
      <figcaption id="example-label" className="mb-2 w-fit rounded-full bg-turmeric px-3 py-0.5 text-xs font-bold">Example</figcaption>
      {/* a screen reader gets the whole exchange at once, not letter by letter */}
      <p className="sr-only">You: {EXAMPLE.ask} Genie: {EXAMPLE.answer}</p>
      <div aria-hidden="true" className="space-y-2">
        <p className="ml-auto w-fit max-w-5/6 rounded-card rounded-br-sm bg-leaf px-3 py-2 text-on-leaf">
          <Typed text={EXAMPLE.ask} chars={shown.ask} />
        </p>
        <div className={`flex gap-2 ${shown.answer ? "" : "invisible"}`}>
          <LeafMark className="mt-0.5 size-6 shrink-0" />
          <p className="min-w-0"><Typed text={EXAMPLE.answer} chars={shown.answer} /></p>
        </div>
      </div>
      <div className={`mt-2 ${shown.card ? "slide-up" : "invisible"}`}>
        <ExampleCard />
      </div>
    </figure>
  );
}
