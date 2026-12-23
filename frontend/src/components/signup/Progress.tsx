export function Progress({ step, total, title }: { step: number; total: number; title: string }) {
  return (
    <div>
      <p className="mb-1 text-sm font-bold text-muted">Step {step + 1} of {total}</p>
      <div role="progressbar" aria-label="Signup progress" aria-valuemin={1} aria-valuemax={total} aria-valuenow={step + 1}
        aria-valuetext={`Step ${step + 1} of ${total}: ${title}`} className="h-2 overflow-hidden rounded-full bg-leaf-soft">
        <div className="h-full origin-left bg-leaf transition-transform duration-300" style={{ transform: `scaleX(${(step + 1) / total})` }} />
      </div>
    </div>
  );
}
