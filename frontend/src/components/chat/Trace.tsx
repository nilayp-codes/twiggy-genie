// What Genie did: steps that appear while it works, folded to one line once the reply is there.

"use client";

import { useState } from "react";

import { CheckIcon, ChevronIcon, CrossIcon } from "@/components/icons";
import type { Step } from "@/lib/chatState";
import { describeStep, duration, foldedLine, inRupees } from "@/lib/words";

export function Dots() {
  return (
    <span className="dots inline-flex gap-1" aria-hidden="true">
      {[0, 1, 2].map((i) => <span key={i} className="size-1.5 rounded-full bg-leaf" />)}
    </span>
  );
}

/** `args`: the finished view shows what each tool was called with. `moving`: still the newest reply. */
function StepLine({ step, args, moving }: { step: Step; args: boolean; moving: boolean }) {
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
        {args && (
          <code className="mt-0.5 block font-mono text-xs break-all text-muted">
            {step.name}({inRupees(JSON.stringify(step.args))})
          </code>
        )}
      </span>
    </li>
  );
}

/** Open while the reply is being worked on, one line afterwards. A tap on the line decides from then on. */
export function Trace({ steps, folded, born }: { steps: Step[]; folded: boolean; born: boolean }) {
  const [choice, setChoice] = useState<boolean | null>(null);
  if (steps.length === 0) return null;
  const open = choice ?? !folded;
  // preventDefault: the open state is ours, so the fold and the reader's tap cannot fight.
  const toggle = (event: React.MouseEvent) => {
    event.preventDefault();
    setChoice(!open);
  };
  return (
    <details className="group text-sm" open={open}>
      <summary onClick={toggle} className="flex min-h-11 w-fit max-w-full list-none items-center gap-1 rounded-sm pr-2 text-muted marker:hidden">
        <ChevronIcon className="size-4 shrink-0 transition-transform group-open:rotate-90" />
        <span className="min-w-0 break-words">{folded ? foldedLine(steps) : "Working…"}</span>
      </summary>
      <div role={born && !folded ? "status" : undefined} className="ml-2 border-l-2 border-turmeric pl-3">
        <ol className="space-y-1.5">
          {steps.map((step, i) => <StepLine key={i} step={step} args={folded} moving={born && !folded} />)}
        </ol>
      </div>
    </details>
  );
}
