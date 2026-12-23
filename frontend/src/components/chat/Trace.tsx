// What Genie did: steps that appear while it works, folded to one line in a saved chat.

"use client";

import { useState } from "react";

import { CheckIcon, ChevronIcon, CrossIcon } from "@/components/icons";
import type { Step } from "@/lib/chatState";
import { describeStep, duration, inRupees, traceHeadline } from "@/lib/words";

export function Dots() {
  return (
    <span className="dots inline-flex gap-1" aria-hidden="true">
      {[0, 1, 2].map((i) => <span key={i} className="size-1.5 rounded-full bg-leaf" />)}
    </span>
  );
}

/** `fresh`: the watched shape. `moving`: still the newest reply, so it may animate. */
function StepLine({ step, fresh, moving }: { step: Step; fresh: boolean; moving: boolean }) {
  const pop = moving ? "pop" : "";
  return (
    <li className={`flex gap-2 ${moving ? "rise" : ""}`}>
      <span className="mt-0.5 grid size-5 shrink-0 place-items-center">
        {step.status === "running" && <Dots />}
        {step.status === "ok" && <CheckIcon className={`size-4 text-leaf ${pop}`} />}
        {step.status === "failed" && <CrossIcon className={`size-4 text-chili ${pop}`} />}
      </span>
      <span className="min-w-0">
        <span className={step.status === "failed" ? "text-chili" : ""}>{describeStep(step)}</span>
        {step.ms !== undefined && <span className="ml-2 whitespace-nowrap text-muted">{duration(step.ms)}</span>}
        {!fresh && (
          <code className="mt-0.5 block font-mono text-xs break-all text-muted">
            {step.name}({inRupees(JSON.stringify(step.args))})
          </code>
        )}
      </span>
    </li>
  );
}

export function Trace({ steps, working, born }: { steps: Step[]; working: boolean; born: boolean }) {
  // How the reply arrived decides its shape for as long as it is on screen: one that was watched stays
  // open, so nothing folds up under the reader. A saved one is folded, with the arguments inside.
  const [fresh] = useState(born);
  if (steps.length === 0) return null;
  return (
    <details className="group text-sm" open={fresh || undefined}>
      <summary className="flex min-h-11 w-fit list-none items-center gap-1 rounded-sm pr-2 text-muted marker:hidden">
        <ChevronIcon className="size-4 transition-transform group-open:rotate-90" />
        {working ? "Working…" : traceHeadline(steps)}
      </summary>
      <div role={fresh ? "status" : undefined} className="ml-2 border-l-2 border-turmeric pl-3">
        <ol className="space-y-1.5">
          {steps.map((step, i) => <StepLine key={i} step={step} fresh={fresh} moving={born} />)}
        </ol>
      </div>
    </details>
  );
}
