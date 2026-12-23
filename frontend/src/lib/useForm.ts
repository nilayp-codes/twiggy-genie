"use client";

// Submitting a form: the busy flag, the slow-server line, and backend errors placed next to fields.

import { useCallback, useState } from "react";

import { ApiError, fieldProblems } from "./api";
import { useSlow } from "./hooks";

/** Take a keyboard or screen reader user to the first field that needs fixing. */
function focusFirst(fields: string[]): void {
  setTimeout(() => document.getElementById(fields[0] ?? "")?.focus(), 0);
}

export function useSubmit(fields: readonly string[], showProblems: (fields: string[]) => void = focusFirst) {
  const [busy, setBusy] = useState(false);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [formError, setFormError] = useState("");
  const slow = useSlow(busy);

  async function submit(action: () => Promise<void>): Promise<void> {
    setBusy(true);
    setErrors({});
    setFormError("");
    try {
      await action();
    } catch (error) {
      const problems = error instanceof ApiError ? fieldProblems(error) : [];
      const placed = problems.filter((p) => fields.includes(p.field));
      setErrors(Object.fromEntries(placed.map((p) => [p.field, p.message])));
      if (placed.length > 0) showProblems(placed.map((p) => p.field));
      // Anything that does not belong to a field on this form is shown above the button.
      if (placed.length === 0) setFormError(error instanceof Error ? error.message : "Something went wrong.");
    } finally {
      setBusy(false);
    }
  }

  /** Once a refused field has been edited, its old message no longer says anything true. */
  const clearErrors = useCallback((edited: string[]) => {
    setErrors((current) =>
      edited.some((f) => f in current)
        ? Object.fromEntries(Object.entries(current).filter(([field]) => !edited.includes(field)))
        : current,
    );
  }, []);

  return { busy, slow, errors, formError, submit, clearErrors };
}
