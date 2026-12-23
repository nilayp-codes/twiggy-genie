// What Genie did: live steps while it works, one collapsible line afterwards.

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

function StepLine({ step, detail }: { step: Step; detail: boolean }) {
  return (
    <li className="flex gap-2">
      <span className="mt-0.5 grid size-5 shrink-0 place-items-center">
        {step.status === "running" && <Dots />}
        {step.status === "ok" && <CheckIcon className="size-4 text-leaf" />}
        {step.status === "failed" && <CrossIcon className="size-4 text-chili" />}
      </span>
      <span className="min-w-0">
        <span className={step.status === "failed" ? "text-chili" : ""}>{describeStep(step)}</span>
        {step.ms !== undefined && <span className="ml-2 whitespace-nowrap text-muted">{duration(step.ms)}</span>}
        {detail && (
          <code className="mt-0.5 block font-mono text-xs break-all text-muted">
            {step.name}({inRupees(JSON.stringify(step.args))})
          </code>
        )}
      </span>
    </li>
  );
}

export function Trace({ steps, live }: { steps: Step[]; live: boolean }) {
  if (steps.length === 0) return null;
  const list = (detail: boolean) => (
    <ol className="space-y-1.5">
      {steps.map((step, i) => <StepLine key={i} step={step} detail={detail} />)}
    </ol>
  );
  if (live) {
    return <div role="status" className="border-l-2 border-turmeric pl-3 text-sm">{list(false)}</div>;
  }
  return (
    <details className="group text-sm">
      <summary className="flex min-h-11 w-fit list-none items-center gap-1 rounded-sm pr-2 text-muted marker:hidden">
        <ChevronIcon className="size-4 transition-transform group-open:rotate-90" />
        {traceHeadline(steps)}
      </summary>
      <div className="ml-2 border-l-2 border-turmeric pl-3">{list(true)}</div>
    </details>
  );
}
