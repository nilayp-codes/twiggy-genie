"use client";

// Signup in four steps. All values live here, so going back loses nothing; the password stays in
// this component's memory and is sent once, to the same POST /api/auth/signup.

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";

import { FormShell, SubmitRow } from "@/components/FormShell";
import { MenuReady } from "@/components/signup/MenuReady";
import { Motivation } from "@/components/signup/Motivation";
import { Progress } from "@/components/signup/Progress";
import { StepFields } from "@/components/signup/StepFields";
import { api } from "@/lib/api";
import { setToken } from "@/lib/session";
import { firstProblem, SIGNUP_FIELDS, stepOfField, STEPS, summaryQuery, type SignupValues } from "@/lib/signup";
import { useSubmit } from "@/lib/useForm";
import { useSteps } from "@/lib/useSteps";
import { useSummary } from "@/lib/useSummary";

const START: SignupValues = {
  email: "", password: "", name: "", city: "Bengaluru", address: "", diet: "veg", allergens: [], budget: 500,
};
const READY_MS = 1600; // long enough to read "Your menu is ready"

/** Enter moves on from a chip or the city list too, as it does from a text box. */
function enterContinues(event: React.KeyboardEvent<HTMLFormElement>) {
  const control = event.target as HTMLElement;
  if (event.key !== "Enter" || !control.matches("input[type=radio], input[type=checkbox], select")) return;
  event.preventDefault();
  event.currentTarget.requestSubmit();
}

export function SignupForm() {
  const router = useRouter();
  const [values, setValues] = useState(START);
  const [done, setDone] = useState(false);
  const { step, backwards, go } = useSteps();
  const wanted = useRef<string | null>(null); // a field to focus once its step is on screen
  const shownStep = useRef(0);
  const form = useRef<HTMLFormElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const { busy, slow, errors, formError, submit, clearErrors } = useSubmit(SIGNUP_FIELDS, (fields) => {
    const problem = firstProblem(fields);
    if (!problem) return;
    wanted.current = problem.field;
    go(problem.step);
  });
  // Once signed up, the count is the whole menu in their city, without the budget.
  const summary = useSummary(summaryQuery(values, done ? 1 : step));

  // Focus follows the step: the field the server refused, else the new step's heading.
  useEffect(() => {
    const field = wanted.current;
    if (field && stepOfField(field) !== step) return; // that step is still on its way
    if (field) {
      wanted.current = null;
      form.current?.querySelector<HTMLElement>(`#${field}, [name="${field}"]:checked, [name="${field}"]`)?.focus();
    } else if (shownStep.current !== step) {
      heading.current?.focus();
    }
    shownStep.current = step;
  }, [step, errors]);

  useEffect(() => {
    if (!done) return;
    router.prefetch("/chat");
    const timer = setTimeout(() => router.replace("/chat"), READY_MS);
    return () => clearTimeout(timer);
  }, [done, router]);

  function change(next: SignupValues) {
    clearErrors(SIGNUP_FIELDS.filter((key) => next[key as keyof SignupValues] !== values[key as keyof SignupValues]));
    setValues(next);
  }

  function onSubmit(event: React.FormEvent) {
    event.preventDefault();
    if (step < STEPS.length - 1) return go(step + 1);
    if (busy) return;
    void submit(async () => {
      // An emptied budget box becomes null, which the server reads as its default (500).
      const { token } = await api<{ token: string }>("/api/auth/signup", { method: "POST", body: values, auth: false });
      setToken(token);
      setValues((current) => ({ ...current, password: "" }));
      setDone(true);
    });
  }

  if (done) {
    return (
      <FormShell title={values.name.trim() ? `Welcome, ${values.name.trim()}` : "Welcome"} intro="Your account is saved.">
        <MenuReady summary={summary} />
      </FormShell>
    );
  }
  const { title } = STEPS[step]!;
  const last = step === STEPS.length - 1;
  return (
    <FormShell title="Create your account" intro={<>Already have one? <Link href="/login" className="font-bold underline">Log in</Link>.</>}>
      <Progress step={step} total={STEPS.length} title={title} />
      <form ref={form} onSubmit={onSubmit} onKeyDown={enterContinues} noValidate className="card mt-3 overflow-hidden p-5">
        {/* a new key per step, so each one slides in; going back it comes from the other side */}
        <div key={step} className={`space-y-4 ${backwards ? "from-left" : "from-right"}`}>
          <h2 ref={heading} tabIndex={-1} className="text-xl font-bold text-leaf-deep focus-visible:shadow-none focus-visible:outline-none">{title}</h2>
          <StepFields step={step} value={values} onChange={change} errors={errors} />
        </div>
        {/* outside the keyed box, so the number runs on from where it was instead of starting at 0 */}
        <div className="mt-4 empty:hidden">
          <Motivation summary={summary} samples={step === 2} />
        </div>
        <div className="mt-4 flex items-start gap-3">
          {step > 0 && <button type="button" className="btn-secondary" onClick={() => go(step - 1)}>Back</button>}
          <div className="flex-1">
            <SubmitRow busy={busy} slow={slow} error={formError} label={last ? "Create account" : "Continue"} />
          </div>
        </div>
      </form>
    </FormShell>
  );
}
