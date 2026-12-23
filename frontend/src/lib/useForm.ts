"use client";

// Submitting a form: the busy flag, the slow-server line, and backend errors placed next to fields.

import { useState } from "react";

import { ApiError, fieldProblems } from "./api";
import { useSlow } from "./hooks";

export function useSubmit(fields: readonly string[]) {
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
      // Take a keyboard or screen reader user to the first field that needs fixing.
      const first = placed[0];
      if (first) setTimeout(() => document.getElementById(first.field)?.focus(), 0);
      // Anything that does not belong to a field on this form is shown above the button.
      if (placed.length === 0) setFormError(error instanceof Error ? error.message : "Something went wrong.");
    } finally {
      setBusy(false);
    }
  }

  return { busy, slow, errors, formError, submit };
}
